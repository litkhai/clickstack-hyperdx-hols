-- columns version of backend/08_db_statements_per_request.sql: S1 · SQL statements per user request, by endpoint (N+1 shows here)
SELECT toDateTime(toStartOfInterval(r.Timestamp, INTERVAL {intervalSeconds:Int64} second)) AS ts, r.SpanName AS endpoint,
    round(avg(c.n), 2) AS sql_statements_per_request
FROM
(
    SELECT TraceId, Timestamp, SpanName FROM tile_lab.otel_traces_cols
    WHERE ServiceName = 'game-gateway' AND SpanKind = 'Server' AND ParentSpanId = '' AND Timestamp >= fromUnixTimestamp64Milli({startDateMilliseconds:Int64}) AND Timestamp < fromUnixTimestamp64Milli({endDateMilliseconds:Int64})
) AS r
LEFT JOIN
(
    SELECT TraceId, countIf(SpanKind = 'Client' AND `span.db.system` = 'mysql') AS n
    FROM tile_lab.otel_traces_cols
    WHERE Timestamp >= fromUnixTimestamp64Milli({startDateMilliseconds:Int64}) AND Timestamp < fromUnixTimestamp64Milli({endDateMilliseconds:Int64}) + INTERVAL 1 MINUTE
    GROUP BY TraceId
) AS c USING (TraceId)
GROUP BY endpoint, ts ORDER BY ts
