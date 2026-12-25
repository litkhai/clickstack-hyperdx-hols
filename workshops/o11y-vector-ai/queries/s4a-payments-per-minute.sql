-- When did payments stop, and what fails instead?
SELECT
    toStartOfMinute(Timestamp) AS minute,
    countIf(ServiceName = 'payment-service' AND SpanKind = 'Server') AS payments,
    countIf(ServiceName = 'inventory-service' AND StatusMessage = 'Insufficient stock') AS out_of_stock
FROM otel_traces
WHERE Timestamp >= now() - INTERVAL 1 HOUR
  AND ServiceName IN ('payment-service', 'inventory-service')
GROUP BY minute
ORDER BY minute
