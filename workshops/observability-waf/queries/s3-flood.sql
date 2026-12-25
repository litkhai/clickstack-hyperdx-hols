-- Who sends far more than everyone else? Requests per source address and minute.
SELECT
    toStartOfMinute(Timestamp) AS minute,
    SpanAttributes['client.ip'] AS source_ip,
    count() AS requests,
    countIf(StatusCode = 'Error') AS blocked,
    any(SpanAttributes['http.user_agent']) AS user_agent
FROM otel_traces
WHERE SpanName = 'waf.request' AND Timestamp >= now() - INTERVAL 1 HOUR
GROUP BY minute, source_ip
HAVING requests > 50
ORDER BY minute DESC, requests DESC
LIMIT 15
