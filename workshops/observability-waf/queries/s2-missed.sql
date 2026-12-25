-- Which attacks got past the WAF, and which services handled them? The WAF's outgoing span marks
-- a miss; every backend Server span in the same trace is a service the request reached.
WITH missed AS (
    SELECT TraceId, SpanAttributes['security.attack_name'] AS attack
    FROM otel_traces
    WHERE SpanAttributes['security.false_negative'] = 'true'
      AND Timestamp >= now() - INTERVAL 1 HOUR
)
SELECT
    m.attack AS attack,
    uniq(m.TraceId) AS missed_requests,
    uniq(b.ServiceName) AS services_reached,
    arrayStringConcat(arraySlice(topK(3)(b.ServiceName), 1, 3), ', ') AS most_often
FROM missed AS m
INNER JOIN otel_traces AS b ON b.TraceId = m.TraceId
WHERE b.SpanKind = 'Server' AND b.SpanName != 'waf.request'
  AND b.Timestamp >= now() - INTERVAL 1 HOUR
GROUP BY attack
ORDER BY missed_requests DESC
