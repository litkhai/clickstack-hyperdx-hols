-- labs/attribute-filters — one table per attribute layout, same columns and sort key.
-- The sort key and partition match the ClickStack logs table; only the attribute indexes differ.
-- ClickHouse 26.8 (Cloud). Run with: clickhouse client --multiquery < sql/01_schema.sql

CREATE DATABASE IF NOT EXISTS attr_filter_lab;

-- a_none: no attribute index (baseline)
CREATE TABLE IF NOT EXISTS attr_filter_lab.a_none
(
    Timestamp     DateTime64(9) CODEC(Delta(8), ZSTD(1)),
    ServiceName   LowCardinality(String) CODEC(ZSTD(1)),
    SeverityText  LowCardinality(String) CODEC(ZSTD(1)),
    Body          String CODEC(ZSTD(1)),
    LogAttributes Map(LowCardinality(String), String) CODEC(ZSTD(1))
)
ENGINE = MergeTree
PARTITION BY toDate(Timestamp)
ORDER BY (toStartOfFiveMinutes(Timestamp), ServiceName, Timestamp)
SETTINGS index_granularity = 8192;

-- a_bloom: older ClickStack default, bloom filters on keys and values
CREATE TABLE IF NOT EXISTS attr_filter_lab.a_bloom AS attr_filter_lab.a_none;
ALTER TABLE attr_filter_lab.a_bloom
    ADD INDEX idx_log_attr_key   mapKeys(LogAttributes)   TYPE bloom_filter(0.01) GRANULARITY 1,
    ADD INDEX idx_log_attr_value mapValues(LogAttributes) TYPE bloom_filter(0.01) GRANULARITY 1;

-- b_kv: what Managed ClickStack creates today, text(array) on keys and values
CREATE TABLE IF NOT EXISTS attr_filter_lab.b_kv AS attr_filter_lab.a_none;
ALTER TABLE attr_filter_lab.b_kv
    ADD INDEX idx_log_attr_key   mapKeys(LogAttributes)   TYPE text(tokenizer = 'array'),
    ADD INDEX idx_log_attr_value mapValues(LogAttributes) TYPE text(tokenizer = 'array');

-- b_items: the OSS schema page, keys + key=value pairs (HyperDX renders has(LogAttributeItems, ...) for quoted terms)
CREATE TABLE IF NOT EXISTS attr_filter_lab.b_items
(
    Timestamp     DateTime64(9) CODEC(Delta(8), ZSTD(1)),
    ServiceName   LowCardinality(String) CODEC(ZSTD(1)),
    SeverityText  LowCardinality(String) CODEC(ZSTD(1)),
    Body          String CODEC(ZSTD(1)),
    LogAttributes Map(LowCardinality(String), String) CODEC(ZSTD(1)),
    LogAttributeItems Array(String) ALIAS arrayMap((arr) -> concat(arr.1, '=', arr.2), LogAttributes::Array(Tuple(String, String))),
    INDEX idx_log_attr_key   mapKeys(LogAttributes) TYPE text(tokenizer = 'array'),
    INDEX idx_log_attr_items LogAttributeItems      TYPE text(tokenizer = 'array')
)
ENGINE = MergeTree
PARTITION BY toDate(Timestamp)
ORDER BY (toStartOfFiveMinutes(Timestamp), ServiceName, Timestamp)
SETTINGS index_granularity = 8192;

-- c_cols: b_kv + the 10 most used keys as columns (filled on insert)
CREATE TABLE IF NOT EXISTS attr_filter_lab.c_cols
(
    Timestamp     DateTime64(9) CODEC(Delta(8), ZSTD(1)),
    ServiceName   LowCardinality(String) CODEC(ZSTD(1)),
    SeverityText  LowCardinality(String) CODEC(ZSTD(1)),
    Body          String CODEC(ZSTD(1)),
    LogAttributes Map(LowCardinality(String), String) CODEC(ZSTD(1)),
    `attr.event.name`   LowCardinality(String) MATERIALIZED LogAttributes['event.name'],
    `attr.result`       LowCardinality(String) MATERIALIZED LogAttributes['result'],
    `attr.platform`     LowCardinality(String) MATERIALIZED LogAttributes['platform'],
    `attr.region`       LowCardinality(String) MATERIALIZED LogAttributes['region'],
    `attr.app.version`  LowCardinality(String) MATERIALIZED LogAttributes['app.version'],
    `attr.game.title`   LowCardinality(String) MATERIALIZED LogAttributes['game.title'],
    `attr.server.id`    LowCardinality(String) MATERIALIZED LogAttributes['server.id'],
    `attr.http.status_code` LowCardinality(String) MATERIALIZED LogAttributes['http.status_code'],
    `attr.user.id`      String MATERIALIZED LogAttributes['user.id'],
    `attr.session.id`   String MATERIALIZED LogAttributes['session.id'],
    INDEX idx_log_attr_key   mapKeys(LogAttributes)   TYPE text(tokenizer = 'array'),
    INDEX idx_log_attr_value mapValues(LogAttributes) TYPE text(tokenizer = 'array'),
    INDEX idx_user_id    `attr.user.id`    TYPE text(tokenizer = 'array'),
    INDEX idx_session_id `attr.session.id` TYPE text(tokenizer = 'array')
)
ENGINE = MergeTree
PARTITION BY toDate(Timestamp)
ORDER BY (toStartOfFiveMinutes(Timestamp), ServiceName, Timestamp)
SETTINGS index_granularity = 8192;

-- e_buckets: b_kv + bucketed Map serialization (reading one key reads one bucket, not the whole map)
CREATE TABLE IF NOT EXISTS attr_filter_lab.e_buckets
(
    Timestamp     DateTime64(9) CODEC(Delta(8), ZSTD(1)),
    ServiceName   LowCardinality(String) CODEC(ZSTD(1)),
    SeverityText  LowCardinality(String) CODEC(ZSTD(1)),
    Body          String CODEC(ZSTD(1)),
    LogAttributes Map(LowCardinality(String), String) CODEC(ZSTD(1)),
    INDEX idx_log_attr_key   mapKeys(LogAttributes)   TYPE text(tokenizer = 'array'),
    INDEX idx_log_attr_value mapValues(LogAttributes) TYPE text(tokenizer = 'array')
)
ENGINE = MergeTree
PARTITION BY toDate(Timestamp)
ORDER BY (toStartOfFiveMinutes(Timestamp), ServiceName, Timestamp)
SETTINGS index_granularity = 8192,
         map_serialization_version = 'with_buckets',
         map_serialization_version_for_zero_level_parts = 'with_buckets',
         map_buckets_min_avg_size = 8;

-- d_json: JSON attributes, no index (reference only; ClickStack JSON support is beta)
CREATE TABLE IF NOT EXISTS attr_filter_lab.d_json
(
    Timestamp     DateTime64(9) CODEC(Delta(8), ZSTD(1)),
    ServiceName   LowCardinality(String) CODEC(ZSTD(1)),
    SeverityText  LowCardinality(String) CODEC(ZSTD(1)),
    Body          String CODEC(ZSTD(1)),
    LogAttributes JSON CODEC(ZSTD(1))
)
ENGINE = MergeTree
PARTITION BY toDate(Timestamp)
ORDER BY (toStartOfFiveMinutes(Timestamp), ServiceName, Timestamp)
SETTINGS index_granularity = 8192;
