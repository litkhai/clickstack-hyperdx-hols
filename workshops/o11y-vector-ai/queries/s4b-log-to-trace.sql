-- From the error log to the cause: the last failed reservations in the shop's log, each with
-- inventory-service's reserve_inventory span from the same trace.
SELECT
    l.Timestamp AS time,
    substring(l.Body, 1, 58) AS shop_log,
    i.ServiceName AS failed_in,
    i.StatusMessage AS cause,
    i.SpanAttributes['product.id'] AS product,
    i.SpanAttributes['quantity'] AS quantity
FROM otel_logs AS l
INNER JOIN otel_traces AS i
    ON i.TraceId = l.TraceId AND i.ServiceName = 'inventory-service' AND i.SpanName = 'reserve_inventory'
WHERE l.ServiceName = 'sample-ecommerce-app'
  AND l.Body LIKE 'Failed to reserve inventory%'
  AND l.Timestamp >= now() - INTERVAL 1 HOUR
ORDER BY time DESC
LIMIT 5
