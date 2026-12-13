-- A fifth service the static "Service" list does not name, to compare an empty selection with "All".
INSERT INTO default.otel_traces (Timestamp, TraceId, SpanId, SpanName, SpanKind, ServiceName, ResourceAttributes, SpanAttributes, Duration, StatusCode)
SELECT now64(9) - toIntervalSecond(3600) + toIntervalSecond(number * 3), lower(hex(MD5(concat('inv-', toString(number))))),
       substring(lower(hex(MD5(concat('inv-span-', toString(number))))), 1, 16), 'GET /stock', 'SPAN_KIND_SERVER', 'inventory',
       map('service.name', 'inventory', 'deployment.environment', 'prod'), map('http.route', '/stock'), 30000000, 'STATUS_CODE_UNSET'
FROM numbers(1200);
SELECT ServiceName, count() FROM default.otel_traces WHERE Timestamp > now() - INTERVAL 1 HOUR GROUP BY 1 ORDER BY 1;
