-- rollup version of backend/06_p95_endpoint.sql
SELECT toDateTime(toStartOfInterval(minute, INTERVAL {intervalSeconds:Int64} second)) AS ts, SpanName AS endpoint,
       round(quantilesTDigestMerge(0.5, 0.95)(duration_q)[2] / 1e6, 1) AS p95_ms
FROM tile_lab.traces_1m
WHERE ServiceName = 'game-gateway' AND SpanKind = 'Server' AND is_root = 1 AND minute >= toStartOfMinute(fromUnixTimestamp64Milli({startDateMilliseconds:Int64})) AND minute < fromUnixTimestamp64Milli({endDateMilliseconds:Int64})
GROUP BY endpoint, ts ORDER BY ts
