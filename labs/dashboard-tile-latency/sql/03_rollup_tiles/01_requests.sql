-- rollup version of backend/01_requests.sql (minute buckets: the range edges round to the minute)
SELECT sum(calls) AS requests
FROM tile_lab.traces_1m
WHERE ServiceName = 'game-gateway' AND SpanKind = 'Server' AND is_root = 1 AND minute >= toStartOfMinute(fromUnixTimestamp64Milli({startDateMilliseconds:Int64})) AND minute < fromUnixTimestamp64Milli({endDateMilliseconds:Int64})
