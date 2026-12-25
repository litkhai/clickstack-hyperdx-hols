-- What attacked, and how much of it was blocked? The attack is on the waf.inspection span and
-- the verdict on waf.decision, so bring each trace back to one row first.
SELECT
    attack,
    owasp_2021,
    severity,
    count() AS requests,
    countIf(action = 'block') AS blocked,
    round(100 * blocked / requests, 1) AS block_pct
FROM
(
    SELECT
        TraceId,
        anyIf(SpanAttributes['waf.attack_name'], SpanName = 'waf.inspection') AS attack,
        anyIf(SpanAttributes['waf.owasp_id'], SpanName = 'waf.inspection') AS owasp_2021,
        anyIf(SpanAttributes['waf.severity'], SpanName = 'waf.inspection') AS severity,
        anyIf(SpanAttributes['waf.action'], SpanName = 'waf.decision') AS action
    FROM otel_traces
    WHERE SpanName IN ('waf.inspection', 'waf.decision')
      AND Timestamp >= now() - INTERVAL 1 HOUR
    GROUP BY TraceId
)
GROUP BY attack, owasp_2021, severity
ORDER BY requests DESC
