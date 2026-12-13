-- labs/dashboard-tile-latency — tile latency grouped the way any ClickStack service's query_log can be grouped: by the ClickStack
-- log_comment JSON (dashboard, tile). Replace RUN_ID. The lab key inside the JSON adds run, variant, range and phase.
SELECT
    JSONExtractString(log_comment, 'tile') AS tile,
    splitByChar(':', JSONExtractString(log_comment, 'lab'))[3] AS variant,
    splitByChar(':', JSONExtractString(log_comment, 'lab'))[4] AS range,
    maxIf(query_duration_ms, splitByChar(':', JSONExtractString(log_comment, 'lab'))[5] = 'cold') AS cold_ms,
    maxIf(query_duration_ms, splitByChar(':', JSONExtractString(log_comment, 'lab'))[5] = 'warm') AS warm_ms,
    maxIf(read_rows, splitByChar(':', JSONExtractString(log_comment, 'lab'))[5] = 'warm') AS rows_read,
    formatReadableSize(maxIf(read_bytes, splitByChar(':', JSONExtractString(log_comment, 'lab'))[5] = 'warm')) AS bytes_read,
    formatReadableSize(maxIf(memory_usage, splitByChar(':', JSONExtractString(log_comment, 'lab'))[5] = 'warm')) AS memory
FROM clusterAllReplicas(default, system.query_log)
WHERE type = 'QueryFinish' AND event_date >= today() - 1
  AND JSONExtractString(log_comment, 'surface') = 'dashboard'
  AND startsWith(JSONExtractString(log_comment, 'lab'), 'tile:RUN_ID:')
GROUP BY tile, variant, range
ORDER BY range, cold_ms DESC;
