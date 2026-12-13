-- rollup version of backend/02_error_rate.sql
SELECT round(100 * sumIf(calls, is_error = 1) / greatest(sum(calls), 1), 2) AS error_pct
FROM tile_lab.traces_1m
WHERE ServiceName = 'game-gateway' AND SpanKind = 'Server' AND is_root = 1 AND minute >= toStartOfMinute(fromUnixTimestamp64Milli({startDateMilliseconds:Int64})) AND minute < fromUnixTimestamp64Milli({endDateMilliseconds:Int64})
