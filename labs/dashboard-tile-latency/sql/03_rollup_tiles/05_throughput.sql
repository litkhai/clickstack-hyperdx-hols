-- rollup version of backend/05_throughput.sql
SELECT toDateTime(toStartOfInterval(minute, INTERVAL {intervalSeconds:Int64} second)) AS ts, ServiceName, sum(calls) AS requests
FROM tile_lab.traces_1m
WHERE SpanKind = 'Server' AND minute >= toStartOfMinute(fromUnixTimestamp64Milli({startDateMilliseconds:Int64})) AND minute < fromUnixTimestamp64Milli({endDateMilliseconds:Int64})
GROUP BY ServiceName, ts ORDER BY ts
