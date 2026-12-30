-- One database per variant. Columns as clickhouseexporter 0.167.0 inserts them, plus SampleRate:
-- how many traces a stored span stands for, decoded from the sampling threshold in TraceState.
--   ot=th:e666 -> 1 / (1 - 0xe666 / 0x10000) = 9.9991 -> 10      ot=th:0 or no th -> 1
-- It is rounded to an integer on purpose: ClickStack reads the rate with toUInt64OrZero(toString(...)),
-- so '9.9991' would become 0 and then weigh 1.
CREATE DATABASE IF NOT EXISTS s_all;
CREATE DATABASE IF NOT EXISTS s_head;
CREATE DATABASE IF NOT EXISTS s_tail;
CREATE DATABASE IF NOT EXISTS s_split;
CREATE DATABASE IF NOT EXISTS s_short;

CREATE TABLE IF NOT EXISTS s_all.otel_traces
(
    Timestamp DateTime64(9) CODEC(Delta(8), ZSTD(1)),
    TraceId String CODEC(ZSTD(1)),
    SpanId String CODEC(ZSTD(1)),
    ParentSpanId String CODEC(ZSTD(1)),
    TraceState String CODEC(ZSTD(1)),
    SpanName LowCardinality(String) CODEC(ZSTD(1)),
    SpanKind LowCardinality(String) CODEC(ZSTD(1)),
    ServiceName LowCardinality(String) CODEC(ZSTD(1)),
    ResourceAttributes Map(LowCardinality(String), String) CODEC(ZSTD(1)),
    ScopeName String CODEC(ZSTD(1)),
    ScopeVersion String CODEC(ZSTD(1)),
    SpanAttributes Map(LowCardinality(String), String) CODEC(ZSTD(1)),
    Duration UInt64 CODEC(ZSTD(1)),
    StatusCode LowCardinality(String) CODEC(ZSTD(1)),
    StatusMessage String CODEC(ZSTD(1)),
    Events Nested (Timestamp DateTime64(9), Name LowCardinality(String), Attributes Map(LowCardinality(String), String)) CODEC(ZSTD(1)),
    Links Nested (TraceId String, SpanId String, TraceState String, Attributes Map(LowCardinality(String), String)) CODEC(ZSTD(1)),
    SampleRate UInt32 MATERIALIZED toUInt32(round(1 / (1 - reinterpretAsUInt64(reverse(unhex(
        rightPad(extract(TraceState, 'th:([0-9a-f]+)'), 14, '0')))) / pow(2, 56)))),
    INDEX idx_trace_id TraceId TYPE bloom_filter(0.001) GRANULARITY 1,
    INDEX idx_duration Duration TYPE minmax GRANULARITY 1
)
ENGINE = MergeTree
PARTITION BY toDate(Timestamp)
ORDER BY (ServiceName, SpanName, toDateTime(Timestamp))
TTL toDate(Timestamp) + toIntervalDay(30)
SETTINGS ttl_only_drop_parts = 1;

CREATE TABLE IF NOT EXISTS s_head.otel_traces AS s_all.otel_traces;
CREATE TABLE IF NOT EXISTS s_tail.otel_traces AS s_all.otel_traces;
CREATE TABLE IF NOT EXISTS s_split.otel_traces AS s_all.otel_traces;
CREATE TABLE IF NOT EXISTS s_short.otel_traces AS s_all.otel_traces;
