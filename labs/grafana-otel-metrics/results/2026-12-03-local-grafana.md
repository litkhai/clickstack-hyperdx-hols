# Grafana on ClickStack OTel metrics — run of 2026-12-03

Conditions: Grafana 13.0.14 (`grafana/grafana:13.0.14`, Docker on a MacBook, 127.0.0.1:3000),
`grafana-clickhouse-datasource` 4.24.0, our ClickHouse Cloud Seoul service with Managed ClickStack
(ClickHouse 26.8.1.969). Data: `game_ops.otel_metrics_gauge` from `labs/game-ops` (12 synthetic
game servers `gs-kr-01..12`, sorting key `ServiceName, MetricName, Attributes, TimeUnix`).
Times are UTC; the Grafana screens show the browser's local time (UTC−8).

## Step log

| # | Step | Outcome | Screen |
|---|---|---|---|
| 1 | `sql/01-readonly-user.sql` as the admin user (password generated, kept outside the repo) | profile `grafana_lab_reader`, user `grafana_lab_ro`, `SELECT ON game_ops.*` | — (SQL) |
| 2 | `docker run … grafana/grafana:13.0.14`, `grafana cli plugins install grafana-clickhouse-datasource 4.24.0`, restart | plugin page: Installed 4.24.0, Latest 4.25.0 | `images/01-plugin.webp` |
| 3 | data source from `grafana/provisioning/datasources/clickhouse.yaml` | Native, 9440, Secure Connection on, Skip TLS Verify off | `images/02-datasource-server.webp`, `images/03-datasource-tls.webp` |
| 4 | Save & test | "Data source is working" | `images/04-datasource-test.webp` |
| 5 | dashboard `OTel host metrics` from file provisioning, last 1 h, host = All | 4 panels × 12 series | `images/05-dashboard-first.webp` |
| 6 | display name `${__field.labels.host}` added (dashboard version 2), host = gs-kr-01..03 | legends show host names only | `images/06-dashboard-hosts.webp` |
| 7 | Edit panel on CPU used | SQL Editor, Time Series, the query in the README | `images/07-panel-sql.webp` |

## Checks

Panel against direct SQL (admin user, HTTPS), CPU used = `1 - avg(Value)` of `state = 'idle'`,
minute 17:06Z (09:06 on the screens):

| Host | Grafana legend "Last" | Direct SQL |
|---|---|---|
| gs-kr-01 | 64.6% | 0.646 |
| gs-kr-02 | 46.2% | 0.462 |
| gs-kr-03 | 56.4% | 0.564 |

As `grafana_lab_ro` over HTTPS:

| Query | Result |
|---|---|
| `SELECT count() FROM game_ops.otel_metrics_gauge WHERE TimeUnix > now() - INTERVAL 1 HOUR` | 38494 |
| `CREATE TABLE game_ops.ro_probe (x UInt8) ENGINE=Memory` | `Code: 497 … Not enough privileges … (ACCESS_DENIED)` |
| `SELECT count() FROM system.tables WHERE database='renotify_ack_lab'` (another lab database on the same service) | 0 |
| `SELECT getSetting('readonly'), getSetting('max_execution_time') SETTINGS max_execution_time=30` | `1  30` |

## Cleanup

`docker rm -f grafana-otel-lab`; `DROP USER grafana_lab_ro`, `DROP SETTINGS PROFILE grafana_lab_reader`.
