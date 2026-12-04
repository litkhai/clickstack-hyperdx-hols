-- labs/managed-db-logs-gcs: Cloud Logging export files → ClickPipes → raw table → MV → db_logs (ClickStack log source)
CREATE DATABASE IF NOT EXISTS dblog_lab;

-- One raw table per ClickPipe. ClickPipes writes each LogEntry (format JSONAsObject) into `entry`.
-- raw_any:  "Any order" pipe (event notifications), the one ClickStack reads through the MV.
-- raw_lexi: "Lexicographical order" pipe, only counted, to show which files it skips.
CREATE TABLE IF NOT EXISTS dblog_lab.raw_any
(
    entry JSON,
    _file String DEFAULT '',
    _inserted_at DateTime DEFAULT now()
)
ENGINE = MergeTree ORDER BY _inserted_at
TTL _inserted_at + INTERVAL 7 DAY;

CREATE TABLE IF NOT EXISTS dblog_lab.raw_lexi AS dblog_lab.raw_any;

-- OTel log schema, so ClickStack fills the source form by itself.
CREATE TABLE IF NOT EXISTS dblog_lab.db_logs
(
    `Timestamp` DateTime64(9) CODEC(Delta(8), ZSTD(1)),
    `TimestampTime` DateTime DEFAULT toDateTime(Timestamp),
    `TraceId` String DEFAULT '',
    `SpanId` String DEFAULT '',
    `TraceFlags` UInt8 DEFAULT 0,
    `SeverityText` LowCardinality(String),
    `SeverityNumber` UInt8,
    `ServiceName` LowCardinality(String),
    `Body` String CODEC(ZSTD(1)),
    `ResourceSchemaUrl` LowCardinality(String) DEFAULT '',
    `ResourceAttributes` Map(LowCardinality(String), String),
    `ScopeSchemaUrl` LowCardinality(String) DEFAULT '',
    `ScopeName` String DEFAULT '',
    `ScopeVersion` LowCardinality(String) DEFAULT '',
    `ScopeAttributes` Map(LowCardinality(String), String) DEFAULT map(),
    `LogAttributes` Map(LowCardinality(String), String),
    -- the audit fields as columns too: cheap filters and GROUP BY in dashboards
    `LogType` LowCardinality(String) MATERIALIZED LogAttributes['log.type'],
    `DbUser` LowCardinality(String) MATERIALIZED LogAttributes['db.user'],
    `DbOperation` LowCardinality(String) MATERIALIZED LogAttributes['db.operation.name'],
    `DbTable` LowCardinality(String) MATERIALIZED LogAttributes['db.collection.name'],
    INDEX idx_body Body TYPE tokenbf_v1(32768, 3, 0) GRANULARITY 8,
    INDEX idx_log_attr_value mapValues(LogAttributes) TYPE bloom_filter(0.01) GRANULARITY 1
)
ENGINE = MergeTree
PARTITION BY toDate(Timestamp)
ORDER BY (ServiceName, LogType, TimestampTime)
TTL toDate(Timestamp) + INTERVAL 30 DAY;

-- Parse every LogEntry. Field paths of the audit entry are in one place (`r`), so they are easy to
-- change once a live entry has been seen; only request.query and request.ip are in Google's docs.
CREATE MATERIALIZED VIEW IF NOT EXISTS dblog_lab.mv_db_logs TO dblog_lab.db_logs AS
WITH
    entry.logName::String AS log_name,
    decodeURLComponent(splitByString('/logs/', log_name)[2]) AS log_id,
    multiIf(log_id LIKE '%data_access', 'audit',
            log_id LIKE '%mysql-general.log', 'general',
            log_id LIKE '%mysql-slow.log', 'slow',
            log_id LIKE '%mysql.err', 'error', 'other') AS log_type,
    entry.textPayload::String AS text,
    entry.protoPayload.request.query::String AS a_query,
    entry.protoPayload.request.privUser::String AS a_user,
    entry.protoPayload.request.ip::String AS a_ip,
    entry.protoPayload.request.cmd::String AS a_cmd,
    entry.protoPayload.request.db::String AS a_db,
    entry.protoPayload.request.errCode::String AS a_err,
    entry.protoPayload.request.status::String AS a_status,
    -- general log line: "<time>\t<thread> Query\t<sql>"
    extract(text, '^\\S+\\t\\s*\\d+ (\\w+)\\t') AS g_command,
    if(log_type = 'general', extract(text, '^\\S+\\t\\s*\\d+ \\w+\\t(.*)$'), '') AS g_arg,
    -- slow log block
    extract(text, '# User@Host: (\\w+)\\[') AS s_user,
    extract(text, '# User@Host: \\S+ @\\s+\\[([^\\]]*)\\]') AS s_ip,
    extract(text, 'Query_time: ([0-9.]+)') AS s_qtime,
    extract(text, 'Rows_examined: (\\d+)') AS s_rows,
    arrayElement(splitByChar('\n', text), -1) AS s_sql,
    multiIf(log_type = 'audit', a_query, log_type = 'slow', trimRight(s_sql, ';'),
            log_type = 'general' AND g_command = 'Query', g_arg, '') AS stmt,
    upper(extract(stmt, '^\\s*(\\w+)')) AS op,
    extract(stmt, '(?i)(?:\\bFROM|\\bINTO|^\\s*UPDATE|\\bTABLE)\\s+`?([A-Za-z0-9_]+)`?') AS tbl,
    entry.severity::String AS sev,
    multiIf(log_type = 'audit' AND a_err NOT IN ('', '0'), 'ERROR',
            log_type = 'slow', 'WARN',
            log_type = 'error' AND position(text, '[ERROR]') > 0, 'ERROR',
            log_type = 'error', 'WARN',
            sev IN ('ERROR', 'CRITICAL', 'ALERT', 'EMERGENCY'), 'ERROR',
            sev = 'WARNING', 'WARN', 'INFO') AS severity_text
SELECT
    parseDateTime64BestEffort(entry.timestamp::String, 9) AS Timestamp,
    severity_text AS SeverityText,
    multiIf(severity_text = 'ERROR', 17, severity_text = 'WARN', 13, 9) AS SeverityNumber,
    splitByChar(':', entry.resource.labels.database_id::String)[2] AS ServiceName,
    if(stmt != '', stmt, text) AS Body,
    map('cloud.provider', 'gcp',
        'cloud.region', entry.resource.labels.region::String,
        'cloud.account.id', entry.resource.labels.project_id::String,
        'gcp.resource.type', entry.resource.type::String,
        'db.system', 'mysql') AS ResourceAttributes,
    'cloud-logging-export' AS ScopeName,
    mapFilter((k, v) -> v != '', map(
        'log.type', log_type,
        'gcp.log_id', log_id,
        'gcp.insert_id', entry.insertId::String,
        'db.user', multiIf(log_type = 'audit', a_user, log_type = 'slow', s_user, ''),
        'client.address', multiIf(log_type = 'audit', a_ip, log_type = 'slow', s_ip, ''),
        'db.namespace', if(log_type = 'audit', a_db, ''),
        'db.operation.name', if(op IN ('SELECT', 'INSERT', 'UPDATE', 'DELETE', 'ALTER', 'DROP', 'CREATE',
                                       'GRANT', 'REVOKE', 'TRUNCATE', 'REPLACE'), op, ''),
        'db.collection.name', tbl,
        'db.response.status_code', if(log_type = 'audit', a_err, ''),
        'db.audit.status', if(log_type = 'audit', a_status, ''),
        'mysql.audit.cmd', if(log_type = 'audit', a_cmd, ''),
        'mysql.general.command', if(log_type = 'general', g_command, ''),
        'db.query.duration_s', s_qtime,
        'db.rows_examined', s_rows)) AS LogAttributes
FROM dblog_lab.raw_any;
