-- Where does a checkout spend its time? Every span of the checkouts that reached payment,
-- with its share of the whole request. Shares overlap: a parent contains its children.
WITH
    paid AS (
        SELECT TraceId FROM otel_traces
        WHERE ServiceName = 'payment-service' AND SpanKind = 'Server'
          AND Timestamp >= now() - INTERVAL 1 HOUR
    ),
    root AS (
        SELECT sum(Duration) AS total FROM otel_traces
        WHERE TraceId IN paid AND ParentSpanId = '' AND Timestamp >= now() - INTERVAL 1 HOUR
    )
SELECT
    ServiceName AS service,
    SpanName AS span,
    count() AS spans,
    round(avg(Duration) / 1e6) AS avg_ms,
    round(100 * sum(Duration) / (SELECT total FROM root)) AS pct_of_checkout
FROM otel_traces
WHERE TraceId IN paid AND Timestamp >= now() - INTERVAL 1 HOUR
  AND SpanName NOT LIKE '% http %'      -- the ASGI send/receive spans
GROUP BY service, span
ORDER BY pct_of_checkout DESC
