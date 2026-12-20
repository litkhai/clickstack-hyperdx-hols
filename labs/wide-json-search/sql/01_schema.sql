-- labs/wide-json-search — the same log rows as labs/attribute-filters, stored as JSON in five ways, next to two Map controls.
-- Sort key and partition match the ClickStack logs table; only the attribute column and its indexes differ.
-- ClickHouse 26.8 (Cloud). Run with: clickhouse client --multiquery < sql/01_schema.sql

CREATE DATABASE IF NOT EXISTS wide_json_lab;

-- src: the generated rows (Map, no index). Only the copy source; not measured.
CREATE TABLE IF NOT EXISTS wide_json_lab.src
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

-- ---- Map controls (as in labs/attribute-filters) ----------------------------------------------------

-- b_kv: what Managed ClickStack creates today, text(array) on keys and values
CREATE TABLE IF NOT EXISTS wide_json_lab.b_kv AS wide_json_lab.src;
ALTER TABLE wide_json_lab.b_kv
    ADD INDEX idx_log_attr_key   mapKeys(LogAttributes)   TYPE text(tokenizer = 'array'),
    ADD INDEX idx_log_attr_value mapValues(LogAttributes) TYPE text(tokenizer = 'array');

-- b_items: keys + key=value pairs (HyperDX renders has(LogAttributeItems, ...) for quoted terms)
CREATE TABLE IF NOT EXISTS wide_json_lab.b_items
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

-- ---- JSON layouts -------------------------------------------------------------------------------------

-- j_default: JSON with the 26.8 defaults (shared data 'advanced'; at most 128 paths kept as subcolumns per part,
-- the rest go to shared data). The attribute-filters d_json table, but measured fully merged.
CREATE TABLE IF NOT EXISTS wide_json_lab.j_default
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

-- j_typed: type hints for the 10 most used paths (the same keys labs/attribute-filters c_cols made columns).
-- A typed path is stored as its own column, never in shared data.
CREATE TABLE IF NOT EXISTS wide_json_lab.j_typed
(
    Timestamp     DateTime64(9) CODEC(Delta(8), ZSTD(1)),
    ServiceName   LowCardinality(String) CODEC(ZSTD(1)),
    SeverityText  LowCardinality(String) CODEC(ZSTD(1)),
    Body          String CODEC(ZSTD(1)),
    LogAttributes JSON(
        `event.name`       LowCardinality(String),
        `result`           LowCardinality(String),
        `platform`         LowCardinality(String),
        `region`           LowCardinality(String),
        `app.version`      LowCardinality(String),
        `game.title`       LowCardinality(String),
        `server.id`        LowCardinality(String),
        `http.status_code` LowCardinality(String),
        `user.id`          String,
        `session.id`       String
    ) CODEC(ZSTD(1))
)
ENGINE = MergeTree
PARTITION BY toDate(Timestamp)
ORDER BY (toStartOfFiveMinutes(Timestamp), ServiceName, Timestamp)
SETTINGS index_granularity = 8192;

-- j_map_shared: j_default with shared data stored as one Map(String, String) ('map') instead of 'advanced'.
CREATE TABLE IF NOT EXISTS wide_json_lab.j_map_shared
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
SETTINGS index_granularity = 8192,
         object_shared_data_serialization_version = 'map',
         object_shared_data_serialization_version_for_zero_level_parts = 'map';

-- j_index: j_default + two text indexes. The path list (for "key exists") and every token of the document
-- (for "value appears anywhere", used as an index hint next to the exact path check).
-- JSON cannot be cast to Map on 26.8 (TYPE_MISMATCH), so there is no key=value items index for JSON here.
CREATE TABLE IF NOT EXISTS wide_json_lab.j_index
(
    Timestamp     DateTime64(9) CODEC(Delta(8), ZSTD(1)),
    ServiceName   LowCardinality(String) CODEC(ZSTD(1)),
    SeverityText  LowCardinality(String) CODEC(ZSTD(1)),
    Body          String CODEC(ZSTD(1)),
    LogAttributes JSON CODEC(ZSTD(1)),
    INDEX idx_json_paths JSONAllPaths(LogAttributes)  TYPE text(tokenizer = 'array'),
    INDEX idx_json_doc   toJSONString(LogAttributes)  TYPE text(tokenizer = 'splitByNonAlpha')
)
ENGINE = MergeTree
PARTITION BY toDate(Timestamp)
ORDER BY (toStartOfFiveMinutes(Timestamp), ServiceName, Timestamp)
SETTINGS index_granularity = 8192;
