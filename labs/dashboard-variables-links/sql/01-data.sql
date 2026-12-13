-- Six hours of synthetic data ending now, written straight into the OTel tables of the all-in-one image.
-- Re-running appends another copy; drop the rows first (99-down.sh removes the whole volume).
--   traces : 4 services, one root span every 2 s each (43,200 spans), 2% errors, a slow tail per service
--   logs   : one log per span in default.otel_logs (deployment.environment = prod) and a smaller copy for
--            staging in lab.otel_logs_staging (same schema), so a data source variable has two log sources to pick
--   metric : http.server.request.duration (ms) histogram, per service every 15 s, delta temporality,
--            with the slowest span of each 15 s window as its exemplar (trace id + span id + value)
CREATE DATABASE IF NOT EXISTS lab;

INSERT INTO default.otel_traces (Timestamp, TraceId, SpanId, ParentSpanId, SpanName, SpanKind, ServiceName,
                                 ResourceAttributes, SpanAttributes, Duration, StatusCode, StatusMessage)
WITH ['cart', 'checkout', 'search', 'payment'] AS svcs,
     [40, 120, 25, 200] AS base_ms,
     ['/cart', '/checkout', '/search', '/pay'] AS routes
SELECT
  now64(9) - toIntervalSecond(21600) + toIntervalMillisecond(n * 2000 / 4 + (n % 4) * 7) AS ts,
  lower(hex(MD5(concat('trace-', toString(n))))) AS trace_id,
  substring(lower(hex(MD5(concat('span-', toString(n))))), 1, 16) AS span_id,
  '' AS parent,
  concat('GET ', routes[n % 4 + 1]) AS name,
  'SPAN_KIND_SERVER' AS kind,
  svcs[n % 4 + 1] AS svc,
  map('service.name', svc, 'deployment.environment', 'prod') AS res,
  map('http.route', routes[n % 4 + 1], 'http.request.method', 'GET',
      'http.response.status_code', if(cityHash64(n, 'e') % 50 = 0, '500', '200')) AS attrs,
  toUInt64(1e6 * (base_ms[n % 4 + 1] * (0.6 + (cityHash64(n) % 1000) / 1000.0)
                  * if(cityHash64(n, 's') % 100 = 0, 12, 1))) AS dur_ns,
  if(cityHash64(n, 'e') % 50 = 0, 'STATUS_CODE_ERROR', 'STATUS_CODE_UNSET') AS status,
  '' AS msg
FROM (SELECT number AS n FROM numbers(43200));

INSERT INTO default.otel_logs (Timestamp, TraceId, SpanId, SeverityText, SeverityNumber, ServiceName, Body,
                               ResourceAttributes, LogAttributes)
SELECT Timestamp, TraceId, SpanId,
       if(StatusCode = 'STATUS_CODE_ERROR', 'error', 'info'), if(StatusCode = 'STATUS_CODE_ERROR', 17, 9),
       ServiceName,
       concat(SpanName, ' ', SpanAttributes['http.response.status_code'], ' in ', toString(intDiv(Duration, 1000000)), ' ms'),
       ResourceAttributes, map('http.route', SpanAttributes['http.route'])
FROM default.otel_traces WHERE ResourceAttributes['deployment.environment'] = 'prod';

CREATE TABLE IF NOT EXISTS lab.otel_logs_staging AS default.otel_logs;
INSERT INTO lab.otel_logs_staging (Timestamp, TraceId, SpanId, SeverityText, SeverityNumber, ServiceName, Body,
                                   ResourceAttributes, LogAttributes)
SELECT Timestamp + toIntervalMillisecond(3), '', '', SeverityText, SeverityNumber, ServiceName,
       concat('[staging] ', Body), mapUpdate(ResourceAttributes, map('deployment.environment', 'staging')), LogAttributes
FROM default.otel_logs
WHERE ResourceAttributes['deployment.environment'] = 'prod' AND ServiceName IN ('cart', 'search') AND cityHash64(TraceId) % 5 = 0;

INSERT INTO default.otel_metrics_histogram (ResourceAttributes, ServiceName, MetricName, MetricDescription, MetricUnit,
  Attributes, StartTimeUnix, TimeUnix, Count, Sum, BucketCounts, ExplicitBounds,
  `Exemplars.FilteredAttributes`, `Exemplars.TimeUnix`, `Exemplars.Value`, `Exemplars.SpanId`, `Exemplars.TraceId`,
  Flags, Min, Max, AggregationTemporality)
WITH [5., 10, 25, 50, 100, 250, 500, 1000, 2500] AS bounds
SELECT map('service.name', ServiceName, 'deployment.environment', 'prod'), ServiceName,
       'http.server.request.duration', 'Duration of HTTP server requests', 'ms',
       map('http.route', any(SpanAttributes['http.route'])),
       w, w + 15, count(), sum(ms),
       sumForEach(arrayMap(i -> toUInt64(i = bucket), range(1, length(bounds) + 2))),
       bounds,
       [map()], [toDateTime(argMax(Timestamp, Duration))], [max(ms)], [argMax(SpanId, Duration)], [argMax(TraceId, Duration)],
       0, min(ms), max(ms), 1
FROM (SELECT *, Duration / 1e6 AS ms, toDateTime(toStartOfInterval(Timestamp, INTERVAL 15 SECOND)) AS w,
             if(arrayFirstIndex(x -> ms <= x, bounds) = 0, length(bounds) + 1, arrayFirstIndex(x -> ms <= x, bounds)) AS bucket
      FROM default.otel_traces
      WHERE ResourceAttributes['deployment.environment'] = 'prod')
GROUP BY ServiceName, w;

SELECT 'traces' AS t, count() FROM default.otel_traces
UNION ALL SELECT 'logs prod', count() FROM default.otel_logs
UNION ALL SELECT 'logs staging', count() FROM lab.otel_logs_staging
UNION ALL SELECT 'histogram points', count() FROM default.otel_metrics_histogram;
