-- labs/dashboard-tile-latency — two fixes for slow tiles, built beside the game-ops tables (which stay untouched).
-- Replace {CUTOFF} with the current minute (UTC) before running (README "Run"): the MVs take spans from then on, the backfill everything before.

CREATE DATABASE IF NOT EXISTS tile_lab;

-- Fix 1: a per-minute rollup of the spans the count / rate / p95 tiles read. One row per minute and span shape.
CREATE TABLE IF NOT EXISTS tile_lab.traces_1m
(
    minute DateTime,
    ServiceName LowCardinality(String),
    SpanKind LowCardinality(String),
    SpanName LowCardinality(String),
    is_root UInt8,
    is_error UInt8,
    ext_addr LowCardinality(String),           -- server.address of an external HTTP client call, else ''
    calls SimpleAggregateFunction(sum, UInt64),
    duration_q AggregateFunction(quantilesTDigest(0.5, 0.95), UInt64)
)
ENGINE = AggregatingMergeTree
PARTITION BY toDate(minute)
ORDER BY (minute, ServiceName, SpanKind, is_root, SpanName, is_error, ext_addr);

CREATE MATERIALIZED VIEW IF NOT EXISTS tile_lab.traces_1m_mv TO tile_lab.traces_1m AS
SELECT toStartOfMinute(Timestamp) AS minute, ServiceName, SpanKind,
       if(SpanKind IN ('Server', 'Client'), SpanName, '') AS SpanName,
       ParentSpanId = '' AS is_root, StatusCode = 'Error' AS is_error,
       if(SpanKind = 'Client' AND SpanAttributes['http.request.method'] != ''
          AND NOT endsWith(SpanAttributes['server.address'], '.svc.cluster.local'), SpanAttributes['server.address'], '') AS ext_addr,
       count() AS calls, quantilesTDigestState(0.5, 0.95)(Duration) AS duration_q
FROM game_ops.otel_traces
WHERE Timestamp >= toDateTime('{CUTOFF}')
GROUP BY minute, ServiceName, SpanKind, SpanName, is_root, is_error, ext_addr;

INSERT INTO tile_lab.traces_1m
SELECT toStartOfMinute(Timestamp) AS minute, ServiceName, SpanKind,
       if(SpanKind IN ('Server', 'Client'), SpanName, '') AS SpanName,
       ParentSpanId = '' AS is_root, StatusCode = 'Error' AS is_error,
       if(SpanKind = 'Client' AND SpanAttributes['http.request.method'] != ''
          AND NOT endsWith(SpanAttributes['server.address'], '.svc.cluster.local'), SpanAttributes['server.address'], '') AS ext_addr,
       count() AS calls, quantilesTDigestState(0.5, 0.95)(Duration) AS duration_q
FROM game_ops.otel_traces
WHERE Timestamp < toDateTime('{CUTOFF}')
GROUP BY minute, ServiceName, SpanKind, SpanName, is_root, is_error, ext_addr
SETTINGS log_comment = 'tile_lab:backfill:traces_1m';

-- Fix 2: the span attributes the tiles filter and group by, as MATERIALIZED columns, on a copy of the spans.
CREATE TABLE IF NOT EXISTS tile_lab.otel_traces_cols AS game_ops.otel_traces;
ALTER TABLE tile_lab.otel_traces_cols
    ADD COLUMN IF NOT EXISTS `span.db.system` LowCardinality(String) MATERIALIZED SpanAttributes['db.system'],
    ADD COLUMN IF NOT EXISTS `span.db.statement` String MATERIALIZED SpanAttributes['db.statement'],
    ADD COLUMN IF NOT EXISTS `span.db.sql.table` LowCardinality(String) MATERIALIZED SpanAttributes['db.sql.table'],
    ADD COLUMN IF NOT EXISTS `span.server.address` LowCardinality(String) MATERIALIZED SpanAttributes['server.address'],
    ADD COLUMN IF NOT EXISTS `span.http.request.method` LowCardinality(String) MATERIALIZED SpanAttributes['http.request.method'],
    ADD COLUMN IF NOT EXISTS `res.k8s.pod.name` LowCardinality(String) MATERIALIZED ResourceAttributes['k8s.pod.name'];
INSERT INTO tile_lab.otel_traces_cols SELECT * FROM game_ops.otel_traces WHERE Timestamp < toDateTime('{CUTOFF}')
SETTINGS log_comment = 'tile_lab:backfill:otel_traces_cols';
OPTIMIZE TABLE tile_lab.otel_traces_cols FINAL;
