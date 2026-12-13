-- query fix (CTEs read once: AS MATERIALIZED) on the columns version of backend/11_s1_by_endpoint.sql: S1 · where the time goes, per user endpoint (SQL / connection wait / external / N+1)
WITH
    roots AS MATERIALIZED
    (
        SELECT TraceId, SpanName AS endpoint, Duration AS root_ns
        FROM tile_lab.otel_traces_cols
        WHERE ServiceName = 'game-gateway' AND SpanKind = 'Server' AND ParentSpanId = ''
          AND StatusCode != 'Error'            -- transactions that failed at the edge (5xx) are an error-rate story; S1 explains the slow ones that succeeded
          AND Timestamp >= fromUnixTimestamp64Milli({startDateMilliseconds:Int64}) AND Timestamp < fromUnixTimestamp64Milli({endDateMilliseconds:Int64})
    ),
    parts AS MATERIALIZED
    (
        SELECT TraceId, ServiceName AS svc, `res.k8s.pod.name` AS pod,
            SpanKind = 'Client' AND `span.db.system` = 'mysql' AS is_db,
            SpanKind = 'Internal' AND SpanName LIKE '%.getConnection' AS is_conn,
            SpanKind = 'Client' AND `span.http.request.method` != '' AND NOT endsWith(`span.server.address`, '.svc.cluster.local') AS is_ext,
            `span.db.statement` AS stmt,
            `span.db.sql.table` AS tbl,
            `span.server.address` AS addr,
            Duration
        FROM tile_lab.otel_traces_cols
        WHERE Timestamp >= fromUnixTimestamp64Milli({startDateMilliseconds:Int64}) AND Timestamp < fromUnixTimestamp64Milli({endDateMilliseconds:Int64}) + INTERVAL 1 MINUTE
          AND SpanKind IN ('Client', 'Internal')
          AND ServiceName NOT IN (SELECT service FROM game_ops.topo_services WHERE area = 'async')   -- the async side is block 3
          AND TraceId IN (SELECT TraceId FROM roots)
    ),
    per_trace AS MATERIALIZED
    (
        SELECT TraceId, sumIf(Duration, is_db) AS sql_ns, countIf(is_db) AS db_spans,
            sumIf(Duration, is_conn) AS conn_ns, sumIf(Duration, is_ext) AS ext_ns
        FROM parts GROUP BY TraceId
    ),
    shape AS MATERIALIZED
    (
        SELECT r.endpoint AS endpoint, count() AS traces,
            round(quantile(0.5)(r.root_ns) / 1e6, 2) AS p50_ms, round(quantile(0.95)(r.root_ns) / 1e6, 2) AS p95_ms,
            round(sum(t.sql_ns) / sum(r.root_ns), 3) AS sql_share,
            round(sum(t.conn_ns) / sum(r.root_ns), 3) AS conn_wait_share,
            round(sum(t.ext_ns) / sum(r.root_ns), 3) AS external_share,
            round(sum(t.db_spans) / count(), 2) AS db_spans_per_trace
        FROM roots AS r LEFT JOIN per_trace AS t USING (TraceId)
        GROUP BY endpoint
    ),
    statements AS MATERIALIZED
    (
        SELECT r.endpoint AS endpoint, p.svc AS svc, p.stmt AS stmt, any(p.tbl) AS tbl,
            sum(p.Duration) / 1e6 AS total_ms, count() AS executions
        FROM parts AS p INNER JOIN roots AS r USING (TraceId)
        WHERE p.is_db
        GROUP BY endpoint, svc, stmt
    ),
    best_stmt AS MATERIALIZED
    (
        SELECT endpoint,
            argMax(stmt, total_ms) AS top_statement, argMax(svc, total_ms) AS top_statement_service,
            argMax(tbl, total_ms) AS top_statement_table, round(max(total_ms), 1) AS top_statement_ms,
            argMax(stmt, executions) AS repeated_statement, argMax(svc, executions) AS repeated_service, max(executions) AS repeated_executions
        FROM statements GROUP BY endpoint
    ),
    conn_by_pod AS MATERIALIZED
    (
        SELECT r.endpoint AS endpoint, p.svc AS svc, p.pod AS pod, sum(p.Duration) / 1e6 AS wait_ms
        FROM parts AS p INNER JOIN roots AS r USING (TraceId)
        WHERE p.is_conn
        GROUP BY endpoint, svc, pod
    ),
    best_conn AS MATERIALIZED
    (
        SELECT endpoint, argMax(svc, wait_ms) AS conn_wait_service, argMax(pod, wait_ms) AS conn_wait_pod
        FROM conn_by_pod GROUP BY endpoint
    ),
    ext_calls AS MATERIALIZED
    (
        SELECT r.endpoint AS endpoint, p.addr AS addr, sum(p.Duration) / 1e6 AS total_ms
        FROM parts AS p INNER JOIN roots AS r USING (TraceId)
        WHERE p.is_ext
        GROUP BY endpoint, addr
    ),
    best_ext AS MATERIALIZED
    (
        SELECT endpoint, argMax(addr, total_ms) AS slowest_call_address FROM ext_calls GROUP BY endpoint
    )
SELECT s.endpoint AS endpoint, s.traces AS traces, s.p50_ms AS p50_ms, s.p95_ms AS p95_ms, s.sql_share AS sql_share, s.conn_wait_share AS conn_wait_share, s.external_share AS external_share, s.db_spans_per_trace AS db_spans_per_trace,
    b.top_statement, b.top_statement_service, b.top_statement_table, b.top_statement_ms,
    b.repeated_statement, b.repeated_service, round(b.repeated_executions / s.traces, 2) AS repeats_per_trace,
    c.conn_wait_service, c.conn_wait_pod, e.slowest_call_address
FROM shape AS s
LEFT JOIN best_stmt AS b ON s.endpoint = b.endpoint
LEFT JOIN best_conn AS c ON s.endpoint = c.endpoint
LEFT JOIN best_ext AS e ON s.endpoint = e.endpoint
ORDER BY s.endpoint

SETTINGS enable_materialized_cte = 1
