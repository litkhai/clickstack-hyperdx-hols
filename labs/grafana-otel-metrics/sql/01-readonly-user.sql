-- A read-only ClickHouse user for Grafana (run as an admin; replace the password and database).
-- readonly = 1 blocks writes and DDL; the plugin sets max_execution_time per query, so that one
-- setting stays changeable (Grafana ClickHouse plugin docs, "Configure ClickHouse users").
CREATE SETTINGS PROFILE IF NOT EXISTS grafana_lab_reader
    SETTINGS readonly = 1, max_execution_time CHANGEABLE_IN_READONLY;

CREATE USER IF NOT EXISTS grafana_lab_ro
    IDENTIFIED WITH sha256_password BY '<password>'
    SETTINGS PROFILE 'grafana_lab_reader';

GRANT SELECT ON game_ops.* TO grafana_lab_ro;   -- the database that holds otel_metrics_gauge

-- Remove:
-- DROP USER IF EXISTS grafana_lab_ro;
-- DROP SETTINGS PROFILE IF EXISTS grafana_lab_reader;
