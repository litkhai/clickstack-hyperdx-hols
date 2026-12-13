-- columns version of backend/07_sql_time_by_statement.sql: S1 · time in SQL by statement (ms per interval, top 6)
-- db.statement is the agent default; with otel.semconv-stability.opt-in=database read db.query.text.
WITH top AS
(
    SELECT `span.db.statement` AS stmt
    FROM tile_lab.otel_traces_cols
    WHERE SpanKind = 'Client' AND `span.db.system` = 'mysql' AND Timestamp >= fromUnixTimestamp64Milli({startDateMilliseconds:Int64}) AND Timestamp < fromUnixTimestamp64Milli({endDateMilliseconds:Int64})
    GROUP BY stmt ORDER BY sum(Duration) DESC LIMIT 6
)
SELECT toDateTime(toStartOfInterval(Timestamp, INTERVAL {intervalSeconds:Int64} second)) AS ts, concat(ServiceName, ' · ', left(`span.db.statement`, 80)) AS statement, round(sum(Duration) / 1e6, 1) AS sql_ms
FROM tile_lab.otel_traces_cols
WHERE SpanKind = 'Client' AND `span.db.system` = 'mysql' AND Timestamp >= fromUnixTimestamp64Milli({startDateMilliseconds:Int64}) AND Timestamp < fromUnixTimestamp64Milli({endDateMilliseconds:Int64})
  AND `span.db.statement` IN (SELECT stmt FROM top)
GROUP BY statement, ts ORDER BY ts
