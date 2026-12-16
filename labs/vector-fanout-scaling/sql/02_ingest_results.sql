-- labs/vector-fanout-scaling — ingest results for one window. bin/run_ingest.sh replaces {START} and {END} (UTC),
-- {RUN} (the log_comment suffix 'fanout:<run-id>') and {QUERY_LOG} / {PART_LOG}: the plain system tables when
-- CLUSTER=local, else clusterAllReplicas('<CLUSTER>', system.query_log) / (..., system.part_log).
-- CPU is user + system time from ProfileEvents, divided by the window: the average vCPU the work kept busy.

-- 1a. Rows that arrived in the window (it includes the 15 s settle after the senders stop, so rows_per_s reads low), and raw in-memory bytes
SELECT 'access_logs' AS tbl, count() AS rows,
    round(count() / dateDiff('second', toDateTime('{START}'), toDateTime('{END}'))) AS rows_per_s,
    formatReadableSize(sum(byteSize(Timestamp, Cluster, Gateway, Api, Method, Path, Status, BytesSent, Host, UserAgent,
        Country, UpstreamConnectTime, UpstreamHeaderTime, UpstreamResponseTime, RequestTime, Pod, Node))) AS raw_bytes
FROM fanout.access_logs WHERE Timestamp BETWEEN '{START}' AND '{END}'
UNION ALL
SELECT 'app_logs', count(), round(count() / dateDiff('second', toDateTime('{START}'), toDateTime('{END}'))),
    formatReadableSize(sum(byteSize(Timestamp, Cluster, Namespace, Pod, ServiceName, SeverityText, Format, Body, LogAttributes)))
FROM fanout.app_logs WHERE Timestamp BETWEEN '{START}' AND '{END}';

-- 1b. Storage of the whole table (use fresh tables for a clean bytes/row) and active parts
SELECT table, sum(rows) AS stored_rows, formatReadableSize(sum(data_compressed_bytes)) AS compressed,
    round(sum(data_compressed_bytes) / sum(rows), 1) AS compressed_bytes_per_row,
    round(sum(data_uncompressed_bytes) / sum(data_compressed_bytes), 1) AS column_ratio,
    count() AS active_parts
FROM system.parts WHERE database = 'fanout' AND table IN ('access_logs', 'app_logs') AND active
GROUP BY table ORDER BY table;

-- 2. Inserts (one per sender flush and table). With async_insert=1 these only buffer; the flush is in 3.
SELECT count() AS inserts,
    round(count() / dateDiff('second', toDateTime('{START}'), toDateTime('{END}')), 2) AS inserts_per_s,
    round(quantile(0.5)(query_duration_ms)) AS p50_ms,
    round(quantile(0.95)(query_duration_ms)) AS p95_ms,
    countIf(type != 'QueryFinish') AS failed,
    round(sum(ProfileEvents['UserTimeMicroseconds'] + ProfileEvents['SystemTimeMicroseconds']) / 1e6
        / dateDiff('second', toDateTime('{START}'), toDateTime('{END}')), 3) AS avg_vcpu
FROM {QUERY_LOG}
WHERE event_time BETWEEN '{START}' AND '{END}' AND query_kind = 'Insert' AND log_comment = 'fanout:{RUN}'
  AND type IN ('QueryFinish', 'ExceptionWhileProcessing', 'ExceptionBeforeStart');

-- 3. Async flushes (the server writing the buffered inserts as parts)
SELECT count() AS async_flushes,
    round(sum(ProfileEvents['UserTimeMicroseconds'] + ProfileEvents['SystemTimeMicroseconds']) / 1e6
        / dateDiff('second', toDateTime('{START}'), toDateTime('{END}')), 3) AS avg_vcpu
FROM {QUERY_LOG}
WHERE event_time BETWEEN '{START}' AND '{END}' AND query_kind = 'AsyncInsertFlush'
  AND (has(tables, 'fanout.access_logs') OR has(tables, 'fanout.app_logs'))
  AND type = 'QueryFinish';

-- 4. Background merges of the two tables, and the parts the inserts created
SELECT countIf(event_type = 'MergeParts') AS merges,
    round(sumIf(ProfileEvents['UserTimeMicroseconds'] + ProfileEvents['SystemTimeMicroseconds'], event_type = 'MergeParts') / 1e6
        / dateDiff('second', toDateTime('{START}'), toDateTime('{END}')), 3) AS avg_vcpu,
    formatReadableSize(maxIf(peak_memory_usage, event_type = 'MergeParts')) AS max_merge_memory,
    countIf(event_type = 'NewPart') AS new_parts
FROM {PART_LOG}
WHERE event_time BETWEEN '{START}' AND '{END}' AND database = 'fanout' AND table IN ('access_logs', 'app_logs');
