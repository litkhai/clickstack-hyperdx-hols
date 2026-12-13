-- rollup version of backend/15_external_calls.sql
SELECT toDateTime(toStartOfInterval(minute, INTERVAL {intervalSeconds:Int64} second)) AS ts, concat(ServiceName, ' → ', ext_addr) AS call,
       round(quantilesTDigestMerge(0.5, 0.95)(duration_q)[2] / 1e6, 1) AS p95_ms
FROM tile_lab.traces_1m
WHERE SpanKind = 'Client' AND ext_addr != '' AND minute >= toStartOfMinute(fromUnixTimestamp64Milli({startDateMilliseconds:Int64})) AND minute < fromUnixTimestamp64Milli({endDateMilliseconds:Int64})
GROUP BY call, ts ORDER BY ts
