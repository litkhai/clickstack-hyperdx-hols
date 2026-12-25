-- Who calls analytics-service, and what does it call? Client span of the caller, Server span of
-- the callee, joined as HyperDX's Service Map does.
SELECT
    c.ServiceName AS caller,
    s.ServiceName AS callee,
    count() AS calls,
    uniq(s.TraceId) AS traces
FROM otel_traces AS s
INNER JOIN otel_traces AS c
    ON c.TraceId = s.TraceId AND c.SpanId = s.ParentSpanId
WHERE s.SpanKind = 'Server' AND c.SpanKind = 'Client'
  AND s.Timestamp >= now() - INTERVAL 1 HOUR
  AND 'analytics-service' IN (c.ServiceName, s.ServiceName)
GROUP BY caller, callee
ORDER BY calls DESC
