-- One day of logs and spans, taken from the server's own text_log and opentelemetry_span_log: real messages, IDs and
-- durations. Synthetic: the Kubernetes attributes, the grouping into services, and time, which is stretched to 24 hours.
CREATE DATABASE IF NOT EXISTS lab;
DROP TABLE IF EXISTS lab.src_logs;
DROP TABLE IF EXISTS lab.src_traces;

CREATE TABLE lab.src_logs ENGINE = MergeTree ORDER BY Timestamp AS
WITH assumeNotNull((SELECT (toUnixTimestamp64Micro(min(event_time_microseconds)), toUnixTimestamp64Micro(max(event_time_microseconds)) + 1)
      FROM system.text_log WHERE query_id != '')) AS span,
     multiIf(logger_name LIKE 'TCP%' OR logger_name LIKE 'HTTP%', 'gateway',
             logger_name IN ('executeQuery', 'DynamicQueryHandler'), 'query',
             logger_name LIKE '%lan%' OR logger_name ILIKE '%join%' OR logger_name ILIKE '%optimiz%', 'planner',
             logger_name LIKE 'Memory%' OR logger_name LIKE 'Concurrency%', 'resources', 'storage') AS svc,
     cityHash64(svc, thread_id) % 4 AS pod
SELECT fromUnixTimestamp64Nano(toInt64((toUnixTimestamp64Micro(event_time_microseconds) - span.1) / (span.2 - span.1) * 86400e9)
           + toInt64(toUnixTimestamp(toDate('2026-01-01'))) * 1000000000) AS Timestamp,
       if(query_id = '', '', lower(hex(MD5(query_id)))) AS TraceId,
       if(query_id = '', '', left(lower(hex(MD5(concat(query_id, toString(thread_id))))), 16)) AS SpanId,
       toUInt8(1) AS TraceFlags,
       toString(level) AS SeverityText,
       toUInt8(multiIf(level = 'Error', 17, level = 'Warning', 13, level = 'Information', 9, level = 'Debug', 5, 1)) AS SeverityNumber,
       svc AS ServiceName,
       message AS Body,
       map('k8s.cluster.name', 'prod-1', 'k8s.namespace.name', 'shop', 'k8s.deployment.name', svc,
           'k8s.pod.name', concat(svc, '-', left(hex(MD5(concat(svc, toString(pod)))), 10)),
           'k8s.pod.uid', toString(toUUID(UUIDNumToString(MD5(concat(svc, toString(pod)))))),
           'k8s.node.name', concat('node-', toString(pod)), 'k8s.container.name', svc,
           'deployment.environment.name', 'production', 'service.name', svc) AS ResourceAttributes,
       map('thread.id', toString(thread_id), 'thread.name', thread_name, 'code.function.name', logger_name,
           'code.file.path', source_file, 'code.line.number', toString(source_line), 'query.id', query_id) AS LogAttributes
FROM system.text_log
WHERE event_time_microseconds BETWEEN fromUnixTimestamp64Micro(span.1) AND fromUnixTimestamp64Micro(span.2 - 1);

CREATE TABLE lab.src_traces ENGINE = MergeTree ORDER BY Timestamp AS
WITH assumeNotNull((SELECT (min(start_time_us), max(start_time_us) + 1) FROM system.opentelemetry_span_log)) AS span,
     multiIf(operation_name LIKE 'TCP%', 'gateway', operation_name = 'query', 'query',
             operation_name LIKE '%MergeTree%', 'storage', 'pipeline') AS svc,
     cityHash64(svc, trace_id) % 4 AS pod
SELECT fromUnixTimestamp64Nano(toInt64((start_time_us - span.1) / (span.2 - span.1) * 86400e9)
           + toInt64(toUnixTimestamp(toDate('2026-01-01'))) * 1000000000) AS Timestamp,
       lower(hex(trace_id)) AS TraceId,
       lower(hex(span_id)) AS SpanId,
       if(parent_span_id = 0, '', lower(hex(parent_span_id))) AS ParentSpanId,
       operation_name AS SpanName,
       toString(kind) AS SpanKind,
       svc AS ServiceName,
       map('k8s.cluster.name', 'prod-1', 'k8s.namespace.name', 'shop', 'k8s.deployment.name', svc,
           'k8s.pod.name', concat(svc, '-', left(hex(MD5(concat(svc, toString(pod)))), 10)),
           'k8s.node.name', concat('node-', toString(pod)), 'deployment.environment.name', 'production', 'service.name', svc) AS ResourceAttributes,
       CAST(attribute, 'Map(LowCardinality(String), String)') AS SpanAttributes,
       toUInt64(finish_time_us - start_time_us) * 1000 AS Duration,
       if(attribute['clickhouse.exception_code'] NOT IN ('', '0'), 'Error', 'Unset') AS StatusCode
FROM system.opentelemetry_span_log;

SELECT 'logs' AS source, count() AS rows, uniq(TraceId) AS traces, round(avg(length(Body))) AS avg_body, uniq(Body) AS bodies,
       min(Timestamp) AS first, max(Timestamp) AS last FROM lab.src_logs
UNION ALL
SELECT 'spans', count(), uniq(TraceId), 0, 0, min(Timestamp), max(Timestamp) FROM lab.src_traces;
