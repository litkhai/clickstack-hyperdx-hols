-- Every query reads the five tables at once; `v` is the variant. s_all is the reference.
SELECT '== 1. What is stored' FORMAT TSVRaw;
SELECT v, traces, spans, round(100 * spans / max(spans) OVER (), 1) AS pct_spans, size, bytes_per_span
FROM
(
    SELECT substring(_database, 3) AS v, uniqExact(TraceId) AS traces, count() AS spans
    FROM merge(REGEXP('^s_'), '^otel_traces$') GROUP BY v
) AS a
INNER JOIN
(
    SELECT substring(database, 3) AS v, formatReadableSize(sum(data_compressed_bytes)) AS size,
           round(sum(data_compressed_bytes) / sum(rows), 1) AS bytes_per_span
    FROM system.parts WHERE active AND database LIKE 's\_%' AND table = 'otel_traces' GROUP BY v
) AS b USING (v)
ORDER BY indexOf(['all', 'head', 'tail', 'split', 'short'], v) FORMAT PrettyCompactMonoBlock;

-- "whole" = every span the generator sent for that trace is stored (lab.trace_spans). Errors and slow
-- traces are looked up in s_all, so a trace that lost its failing span still counts as an error trace.
SELECT '== 2. Error and slow traces kept whole, and traces with missing spans' FORMAT TSVRaw;
WITH
    truth AS (SELECT TraceId, max(StatusCode IN ('Error', 'STATUS_CODE_ERROR')) AS err,
                     maxIf(Duration, ParentSpanId = '') > 1e9 AS slow
              FROM s_all.otel_traces GROUP BY TraceId),
    kept AS (SELECT substring(_database, 3) AS v, TraceId, count() = any(toUInt32(SpanAttributes['lab.trace_spans'])) AS whole
             FROM merge(REGEXP('^s_'), '^otel_traces$') GROUP BY v, TraceId)
SELECT v, countIf(err AND whole) AS error_whole, countIf(err AND NOT whole) AS error_partial,
       countIf(slow AND whole) AS slow_whole, countIf(slow AND NOT whole) AS slow_partial,
       count() AS traces, countIf(NOT whole) AS partial, round(100 * partial / traces, 1) AS pct_partial
FROM kept INNER JOIN truth USING (TraceId)
GROUP BY v ORDER BY indexOf(['all', 'head', 'tail', 'split', 'short'], v) FORMAT PrettyCompactMonoBlock;

SELECT '== 3. Requests and error rate on `web`: stored rows, then weighted by SampleRate' FORMAT TSVRaw;
SELECT substring(_database, 3) AS v, count() AS requests, sum(SampleRate) AS requests_w,
       round(100 * countIf(StatusCode IN ('Error', 'STATUS_CODE_ERROR')) / requests, 2) AS error_pct,
       round(100 * sumIf(SampleRate, StatusCode IN ('Error', 'STATUS_CODE_ERROR')) / requests_w, 2) AS error_pct_w
FROM merge(REGEXP('^s_'), '^otel_traces$') WHERE ServiceName = 'web' AND SpanKind IN ('Server', 'SPAN_KIND_SERVER')
GROUP BY v ORDER BY indexOf(['all', 'head', 'tail', 'split', 'short'], v) FORMAT PrettyCompactMonoBlock;

SELECT '== 4. Latency of `web` in ms: stored rows, then weighted' FORMAT TSVRaw;
SELECT substring(_database, 3) AS v,
       arrayMap(x -> round(x / 1e6), quantilesExact(0.5, 0.95, 0.99, 0.999)(Duration)) AS p50_p95_p99_p999,
       arrayMap(x -> round(x / 1e6), quantilesExactWeighted(0.5, 0.95, 0.99, 0.999)(Duration, SampleRate)) AS weighted
FROM merge(REGEXP('^s_'), '^otel_traces$') WHERE ServiceName = 'web' AND SpanKind IN ('Server', 'SPAN_KIND_SERVER')
GROUP BY v ORDER BY indexOf(['all', 'head', 'tail', 'split', 'short'], v) FORMAT PrettyCompactMonoBlock;

-- The join the ClickStack 2.49.0 service map uses (useServiceMap.tsx): server spans to their client parent.
SELECT '== 5. Service map: edges, rare partner edges (14 exist), calls on api -> auth' FORMAT TSVRaw;
WITH
    srv AS (SELECT _database AS d, TraceId, ParentSpanId, ServiceName, SampleRate FROM merge(REGEXP('^s_'), '^otel_traces$')
            WHERE SpanKind IN ('Server', 'SPAN_KIND_SERVER')),
    cli AS (SELECT _database AS d, TraceId, SpanId, ServiceName FROM merge(REGEXP('^s_'), '^otel_traces$')
            WHERE SpanKind IN ('Client', 'SPAN_KIND_CLIENT'))
SELECT substring(srv.d, 3) AS v, uniqExactIf((cli.ServiceName, srv.ServiceName), cli.ServiceName != '') AS edges,
       uniqExactIf(srv.ServiceName, cli.ServiceName != '' AND srv.ServiceName LIKE 'partner-%') AS partner_edges,
       countIf(cli.ServiceName = 'api' AND srv.ServiceName = 'auth') AS auth_calls,
       sumIf(srv.SampleRate, cli.ServiceName = 'api' AND srv.ServiceName = 'auth') AS auth_calls_w
FROM srv LEFT JOIN cli ON srv.d = cli.d AND srv.TraceId = cli.TraceId AND srv.ParentSpanId = cli.SpanId
GROUP BY v ORDER BY indexOf(['all', 'head', 'tail', 'split', 'short'], v) FORMAT PrettyCompactMonoBlock;

SELECT '== 6. The thresholds the collectors wrote' FORMAT TSVRaw;
SELECT substring(_database, 3) AS v, TraceState, SampleRate, uniqExact(TraceId) AS traces
FROM merge(REGEXP('^s_'), '^otel_traces$') GROUP BY v, TraceState, SampleRate
ORDER BY indexOf(['all', 'head', 'tail', 'split', 'short'], v), TraceState FORMAT PrettyCompactMonoBlock;
