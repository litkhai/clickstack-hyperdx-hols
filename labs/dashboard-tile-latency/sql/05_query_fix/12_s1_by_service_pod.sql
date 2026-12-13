-- query fix (CTEs read once: AS MATERIALIZED) on the columns version of backend/12_s1_by_service_pod.sql: S1 · the same split by service and pod
WITH
    roots AS MATERIALIZED
    (
        SELECT TraceId, SpanName AS endpoint, Duration AS root_ns
        FROM tile_lab.otel_traces_cols
        WHERE ServiceName = 'game-gateway' AND SpanKind = 'Server' AND ParentSpanId = ''
          AND StatusCode != 'Error'
          AND Timestamp >= fromUnixTimestamp64Milli({startDateMilliseconds:Int64}) AND Timestamp < fromUnixTimestamp64Milli({endDateMilliseconds:Int64})
    ),
    totals AS (SELECT endpoint, sum(root_ns) AS root_ns FROM roots GROUP BY endpoint)
SELECT r.endpoint AS endpoint, p.ServiceName AS service, p.`res.k8s.pod.name` AS pod,
    round(sumIf(p.Duration, p.SpanKind = 'Internal' AND p.SpanName LIKE '%.getConnection') / any(t.root_ns), 4) AS conn_wait_share,
    round(sumIf(p.Duration, p.SpanKind = 'Client' AND p.`span.db.system` = 'mysql') / any(t.root_ns), 4) AS sql_share
FROM tile_lab.otel_traces_cols AS p
INNER JOIN roots AS r ON p.TraceId = r.TraceId
INNER JOIN totals AS t ON r.endpoint = t.endpoint
WHERE p.Timestamp >= fromUnixTimestamp64Milli({startDateMilliseconds:Int64}) AND p.Timestamp < fromUnixTimestamp64Milli({endDateMilliseconds:Int64}) + INTERVAL 1 MINUTE
  AND p.SpanKind IN ('Client', 'Internal')
  AND p.ServiceName NOT IN (SELECT service FROM game_ops.topo_services WHERE area = 'async')
GROUP BY endpoint, service, pod
HAVING conn_wait_share > 0 OR sql_share > 0
ORDER BY endpoint, service, pod

SETTINGS enable_materialized_cte = 1
