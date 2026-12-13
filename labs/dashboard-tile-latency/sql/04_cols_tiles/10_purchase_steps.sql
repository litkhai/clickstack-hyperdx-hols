-- columns version of backend/10_purchase_steps.sql: Purchase · time per step (purchase's calls, avg ms)
SELECT toDateTime(toStartOfInterval(Timestamp, INTERVAL {intervalSeconds:Int64} second)) AS ts, splitByChar('.', `span.server.address`)[1] AS step, round(avg(Duration) / 1e6, 1) AS avg_ms
FROM tile_lab.otel_traces_cols
WHERE ServiceName = 'purchase' AND SpanKind = 'Client' AND `span.http.request.method` != '' AND Timestamp >= fromUnixTimestamp64Milli({startDateMilliseconds:Int64}) AND Timestamp < fromUnixTimestamp64Milli({endDateMilliseconds:Int64})
GROUP BY step, ts ORDER BY ts
