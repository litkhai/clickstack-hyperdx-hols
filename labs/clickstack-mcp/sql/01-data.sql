-- Synthetic logs for three services over the last 2 hours, relative to now(). Load once per volume.
-- payment logs errors (status 502) in the last 30 minutes; the other services stay healthy.
INSERT INTO default.otel_logs (Timestamp, TraceId, SpanId, SeverityText, SeverityNumber, ServiceName, Body, ResourceAttributes, LogAttributes)
SELECT
    now64(9) - toIntervalMillisecond(number * 240) AS Timestamp,
    lower(hex(cityHash64(number, 't'))) AS TraceId,
    lower(hex(cityHash64(number, 's'))) AS SpanId,
    if(is_err, 'ERROR', 'INFO') AS SeverityText,
    if(is_err, 17, 9) AS SeverityNumber,
    svc AS ServiceName,
    if(is_err, concat('upstream card gateway returned 502 for order ', toString(number % 5000)),
               concat(['GET /cart', 'POST /checkout', 'POST /charge'][svc_i + 1], ' completed in ', toString(20 + number % 180), ' ms')) AS Body,
    map('service.name', svc, 'deployment.environment.name', 'prod') AS ResourceAttributes,
    map('http.status_code', if(is_err, '502', '200'), 'region', ['ap-northeast-2', 'ap-northeast-1'][number % 2 + 1],
        'customer.tier', ['free', 'pro', 'enterprise'][number % 3 + 1]) AS LogAttributes
FROM
(
    SELECT number, number % 3 AS svc_i, ['cart', 'checkout', 'payment'][svc_i + 1] AS svc,
           svc = 'payment' AND number * 240 < 30 * 60 * 1000 AND number % 4 = 0 AS is_err
    FROM numbers(30000)
);

-- A materialized column with a comment, which clickstack_describe_source returns since 2.49.0.
ALTER TABLE default.otel_logs
    ADD COLUMN IF NOT EXISTS `Region` LowCardinality(String) MATERIALIZED LogAttributes['region']
    COMMENT 'Cloud region of the pod, from LogAttributes[''region'']';
ALTER TABLE default.otel_logs MATERIALIZE COLUMN `Region`;

-- A table that is not a HyperDX source, to see what clickstack_sql can read.
CREATE DATABASE IF NOT EXISTS lab;
CREATE TABLE IF NOT EXISTS lab.billing_notes (customer String, note String) ENGINE = MergeTree ORDER BY customer;
INSERT INTO lab.billing_notes VALUES ('acme-test', 'credit hold until invoice 1042 is paid'), ('globex-test', 'discount 20 % approved');
