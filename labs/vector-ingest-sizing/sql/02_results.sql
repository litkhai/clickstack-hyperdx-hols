-- labs/vector-ingest-sizing — results for one window. bin/run.sh replaces {START} and {END} (UTC).
-- CPU is user + system time from ProfileEvents, divided by the window: the average vCPU the work kept busy.

-- 1. What arrived: rows, raw bytes (body + attribute keys and values, as Vector sends them), storage and ratio
SELECT
    count() AS rows,
    round(count() / dateDiff('second', toDateTime('{START}'), toDateTime('{END}'))) AS rows_per_s,
    formatReadableSize(sum(length(Body) + length(ServiceName) + length(SeverityText) + length(TraceId) + length(SpanId)
        + arraySum(arrayMap(x -> length(x), mapKeys(LogAttributes))) + arraySum(arrayMap(x -> length(x), mapValues(LogAttributes)))
        + arraySum(arrayMap(x -> length(x), mapKeys(ResourceAttributes))) + arraySum(arrayMap(x -> length(x), mapValues(ResourceAttributes))))) AS raw_bytes,
    round(sum(length(Body) + length(ServiceName) + length(SeverityText) + length(TraceId) + length(SpanId)
        + arraySum(arrayMap(x -> length(x), mapKeys(LogAttributes))) + arraySum(arrayMap(x -> length(x), mapValues(LogAttributes)))
        + arraySum(arrayMap(x -> length(x), mapKeys(ResourceAttributes))) + arraySum(arrayMap(x -> length(x), mapValues(ResourceAttributes))))
        / dateDiff('second', toDateTime('{START}'), toDateTime('{END}')) / 1e6, 2) AS raw_MB_per_s,
    round(avg(length(Body))) AS avg_body_bytes
FROM vector_sizing.otel_logs;

SELECT
    formatReadableSize(sum(data_compressed_bytes)) AS data_compressed,
    formatReadableSize(sum(data_uncompressed_bytes)) AS data_uncompressed,
    formatReadableSize(sum(secondary_indices_compressed_bytes)) AS text_indexes,
    round(sum(data_uncompressed_bytes) / sum(data_compressed_bytes), 1) AS column_ratio,
    count() AS active_parts
FROM system.parts WHERE database = 'vector_sizing' AND table = 'otel_logs' AND active;

-- 2. Inserts (one per Vector batch)
SELECT
    count() AS inserts,
    round(avg(written_rows)) AS rows_per_insert,
    round(quantile(0.5)(query_duration_ms)) AS p50_ms,
    round(quantile(0.95)(query_duration_ms)) AS p95_ms,
    formatReadableSize(max(memory_usage)) AS max_memory,
    round(sum(ProfileEvents['UserTimeMicroseconds'] + ProfileEvents['SystemTimeMicroseconds']) / 1e6
        / dateDiff('second', toDateTime('{START}'), toDateTime('{END}')), 3) AS avg_vcpu,
    countIf(type != 'QueryFinish') AS failed
FROM clusterAllReplicas(default, system.query_log)
WHERE event_time BETWEEN '{START}' AND '{END}' AND query_kind = 'Insert' AND has(tables, 'vector_sizing.otel_logs')
  AND type IN ('QueryFinish', 'ExceptionWhileProcessing', 'ExceptionBeforeStart');

-- 3. Background merges of the same table
SELECT
    countIf(event_type = 'MergeParts') AS merges,
    round(sumIf(ProfileEvents['UserTimeMicroseconds'] + ProfileEvents['SystemTimeMicroseconds'], event_type = 'MergeParts') / 1e6
        / dateDiff('second', toDateTime('{START}'), toDateTime('{END}')), 3) AS avg_vcpu,
    formatReadableSize(maxIf(peak_memory_usage, event_type = 'MergeParts')) AS max_merge_memory,
    countIf(event_type = 'NewPart') AS new_parts
FROM clusterAllReplicas(default, system.part_log)
WHERE event_time BETWEEN '{START}' AND '{END}' AND database = 'vector_sizing' AND table = 'otel_logs';
