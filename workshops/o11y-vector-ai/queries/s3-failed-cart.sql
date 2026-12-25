-- Which add-to-cart requests answer 503? The shop's root span has the status code, its
-- add_to_cart span has the product, and the inventory span has the reason.
SELECT
    toUInt32(cart.SpanAttributes['product.id']) AS product_id,
    count() AS requests,
    countIf(root.SpanAttributes['http.status_code'] = '503') AS failed_503,
    anyIf(inv.StatusMessage, inv.StatusCode = 'Error') AS reason_in_inventory
FROM otel_traces AS cart
INNER JOIN otel_traces AS root ON root.TraceId = cart.TraceId AND root.ParentSpanId = ''
LEFT JOIN otel_traces AS inv
    ON inv.TraceId = cart.TraceId AND inv.SpanName = 'check_product_availability'
WHERE cart.SpanName = 'add_to_cart' AND cart.Timestamp >= now() - INTERVAL 1 HOUR
GROUP BY product_id
ORDER BY product_id
