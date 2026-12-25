-- Which service calls which? The same join HyperDX's Service Map makes: a Server span whose
-- parent is a Client span of another service. An empty caller is traffic from outside
-- (the generator is not instrumented).
SELECT
    c.ServiceName AS caller,
    s.ServiceName AS callee,
    count() AS calls,
    countIf(s.StatusCode = 'Error') AS server_errors,
    round(quantile(0.95)(s.Duration) / 1e6) AS p95_ms
FROM otel_traces AS s
LEFT JOIN otel_traces AS c
    ON c.TraceId = s.TraceId AND c.SpanId = s.ParentSpanId AND c.SpanKind = 'Client'
WHERE s.SpanKind = 'Server'
  AND s.ServiceName IN ('sample-ecommerce-app', 'inventory-service', 'payment-service')
  AND s.Timestamp >= now() - INTERVAL 1 HOUR
GROUP BY caller, callee
ORDER BY calls DESC
