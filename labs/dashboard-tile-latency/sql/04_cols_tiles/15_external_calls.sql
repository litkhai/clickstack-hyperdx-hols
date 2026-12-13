-- columns version of backend/15_external_calls.sql: External calls p95 by address (ms)
SELECT toDateTime(toStartOfInterval(Timestamp, INTERVAL {intervalSeconds:Int64} second)) AS ts, concat(ServiceName, ' → ', `span.server.address`) AS call, round(quantile(0.95)(Duration) / 1e6, 1) AS p95_ms
FROM tile_lab.otel_traces_cols
WHERE SpanKind = 'Client' AND `span.http.request.method` != ''
  AND `span.server.address` NOT LIKE '%.svc.cluster.local' AND Timestamp >= fromUnixTimestamp64Milli({startDateMilliseconds:Int64}) AND Timestamp < fromUnixTimestamp64Milli({endDateMilliseconds:Int64})
GROUP BY call, ts ORDER BY ts
