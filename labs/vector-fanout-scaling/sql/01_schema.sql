-- labs/vector-fanout-scaling — two log tables, same columns, ORDER BY, PARTITION BY and codecs as
-- labs/vector-gke-psc/sql/schema.sql (kong_access is access_logs here). TTL 35 days. Run as an admin user.
CREATE DATABASE IF NOT EXISTS fanout;

CREATE TABLE IF NOT EXISTS fanout.access_logs
(
    Timestamp            DateTime64(3) CODEC(Delta, ZSTD(1)),
    Cluster              LowCardinality(String),
    Gateway              LowCardinality(String),
    Api                  LowCardinality(String),
    Method               LowCardinality(String),
    Path                 String CODEC(ZSTD(1)),
    Status               UInt16,
    BytesSent            UInt64,
    Host                 LowCardinality(String),
    UserAgent            String CODEC(ZSTD(1)),
    Country              LowCardinality(String),
    UpstreamConnectTime  Nullable(Float32),
    UpstreamHeaderTime   Nullable(Float32),
    UpstreamResponseTime Nullable(Float32),
    RequestTime          Nullable(Float32),
    Pod                  LowCardinality(String),
    Node                 LowCardinality(String)
)
ENGINE = MergeTree
PARTITION BY toDate(Timestamp)
ORDER BY (Gateway, Api, toStartOfMinute(Timestamp), Status)
TTL toDateTime(Timestamp) + INTERVAL 35 DAY;

CREATE TABLE IF NOT EXISTS fanout.app_logs
(
    Timestamp     DateTime64(9) CODEC(Delta, ZSTD(1)),
    Cluster       LowCardinality(String),
    Namespace     LowCardinality(String),
    Pod           LowCardinality(String),
    ServiceName   LowCardinality(String),
    SeverityText  LowCardinality(String),
    Format        LowCardinality(String),
    Body          String CODEC(ZSTD(1)),
    LogAttributes Map(LowCardinality(String), String) CODEC(ZSTD(1)),
    INDEX idx_body Body TYPE tokenbf_v1(32768, 3, 0) GRANULARITY 8
)
ENGINE = MergeTree
PARTITION BY toDate(Timestamp)
ORDER BY (ServiceName, SeverityText, toStartOfMinute(Timestamp))
TTL toDateTime(Timestamp) + INTERVAL 35 DAY;
