# Grafana on ClickStack OTel metrics: host dashboards from the same tables

[English](#english) | [한국어](#한국어)

## English

Teams that already work in Grafana can keep it for infrastructure dashboards while ClickStack
holds the data: Grafana reads the OpenTelemetry metric tables (`otel_metrics_gauge`, …) of the
ClickHouse Cloud service directly through the ClickHouse data source plugin. This lab sets that
up with a read-only user and a four-panel host dashboard (CPU, memory, filesystem, load).

> **Verified on** 2026-12-03, one run: Grafana 13.0.14 (Docker, local) with
> `grafana-clickhouse-datasource` 4.24.0, against our ClickHouse Cloud Seoul service with
> Managed ClickStack (ClickHouse 26.8.1.969). Data: the 12 synthetic game servers
> `gs-kr-01..12` of [`labs/game-ops`](../game-ops/README.md) in `game_ops.otel_metrics_gauge`
> (hostmetrics shape). Step log and checks:
> [`results/2026-12-03-local-grafana.md`](results/2026-12-03-local-grafana.md).

### Result

- The data source test passes over the native protocol with TLS (port 9440), as a user that can
  only `SELECT` from one database.
- The dashboard draws one series per host from the `ResourceAttributes['host.name']` map key; a
  `host` variable filters to any set of hosts.
- The panel values match the same query run directly in ClickHouse (CPU used for gs-kr-01..03 at
  17:06Z: 64.6 / 46.2 / 56.4% in both).
- The read-only user is refused `CREATE TABLE` (`ACCESS_DENIED`) and sees no other database.

### Step by step

**1. A read-only user.** Run [`sql/01-readonly-user.sql`](sql/01-readonly-user.sql) as an admin
(SQL console). `readonly = 1` blocks writes and DDL; the plugin changes `max_execution_time` per
query, so the profile leaves that one setting changeable — without it, queries fail with
"Setting is locked". Grant `SELECT` on the database that holds the OTel tables only.

**2. Install the plugin.** Administration → Plugins and data → Plugins → ClickHouse → Install
(here: `grafana cli plugins install grafana-clickhouse-datasource 4.24.0` in the container,
then a restart). 4.25.0 came out on 2026-12-02 and was not used.

![Plugin page: ClickHouse, Installed Version 4.24.0, Latest Version 4.25.0, Grafana 11.6.0 or later](images/01-plugin.webp)

**3. The data source.** Connections → Data sources → Add → ClickHouse. Server address: the
service host from the Cloud console (Connect), port **9440**, protocol **Native**, Secure
Connection **on**; leave TLS verify on. Credentials: the read-only user. Default database:
the OTel database. (HTTP on 8443 is the other choice; not run here.)

![Data source settings: Server address hidden, Server port 9440](images/02-datasource-server.webp)

![Protocol Native, Secure Connection on, Skip TLS Verify off](images/03-datasource-tls.webp)

**4. Save & test.** "Data source is working".

![Bottom of the data source page: Data source is working](images/04-datasource-test.webp)

This lab provisions the data source from
[`grafana/provisioning/datasources/clickhouse.yaml`](grafana/provisioning/datasources/clickhouse.yaml),
so the screens show the same form read-only ("Provisioned data source"); the fields are the ones
you fill in by hand.

**5. The dashboard.** [`grafana/dashboards/host-metrics.json`](grafana/dashboards/host-metrics.json):
variables `database` and `host` (multi-select, All), four time-series panels, one series per host.

![Dashboard, all 12 hosts: CPU, memory, filesystem and load average per host for the last hour](images/05-dashboard-first.webp)

![The same dashboard with the host variable set to gs-kr-01, 02 and 03](images/06-dashboard-hosts.webp)

**6. The SQL behind a panel.** Edit panel → SQL Editor, Query Type **Time Series**:

![Panel editor: CPU used per host, SQL Editor with the query below](images/07-panel-sql.webp)

```sql
SELECT $__timeInterval(TimeUnix) AS time, ResourceAttributes['host.name'] AS host, 1 - avg(Value) AS cpu_used
FROM ${database}.otel_metrics_gauge
WHERE MetricName = 'system.cpu.utilization' AND Attributes['state'] = 'idle'
  AND ResourceAttributes['host.name'] IN (${host:singlequote}) AND $__timeFilter(TimeUnix)
GROUP BY time, host
ORDER BY time
```

The other panels change the metric and the filter:

| Panel | MetricName | Filter | Value |
|---|---|---|---|
| CPU used | `system.cpu.utilization` | `Attributes['state'] = 'idle'` | `1 - avg(Value)` |
| Memory used | `system.memory.utilization` | `Attributes['state'] = 'used'` | `avg(Value)` |
| Filesystem used | `system.filesystem.utilization` | — | `max(Value)` (fullest mount) |
| Load 1m | `system.cpu.load_average.1m` | — | `avg(Value)` |

### What to know before rolling it out

- **Time Series query type with a `host` column** gives one series per host (the plugin turns
  long rows into wide frames); the panel's display name `${__field.labels.host}` keeps the legend
  to the host name.
- **`$__timeFilter(TimeUnix)` keeps the scan to the dashboard range** and
  `$__timeInterval(TimeUnix)` sizes the buckets to the panel width. Keep `MetricName` in the
  WHERE: it is in the sort key of the default OTel tables.
- **Map keys go in single quotes:** `ResourceAttributes['host.name']`. The `host` variable uses
  `${host:singlequote}` so a multi-select becomes `'a','b'`.
- **The plugin's bundled OTel dashboards cover logs and traces,** not host metrics; that is why
  this lab ships its own.
- **Read-only means Grafana cannot change anything** in ClickHouse, whoever edits a panel's SQL.
  Alerting in Grafana on these panels was not run.

### Run it

```bash
# 1. sql/01-readonly-user.sql in the SQL console (set the password)
# 2. Grafana with the provisioning in this lab; GF_CH_* are read by the provisioning file
docker run -d --name grafana-otel-lab -p 127.0.0.1:3000:3000 \
  -e GF_CH_HOST=<service host> -e GF_CH_PASSWORD=<password> -e GF_CH_DATABASE=game_ops \
  -v "$PWD/grafana/provisioning:/etc/grafana/provisioning:ro" \
  -v "$PWD/grafana/dashboards:/var/lib/grafana/dashboards:ro" \
  grafana/grafana:13.0.14
docker exec grafana-otel-lab grafana cli plugins install grafana-clickhouse-datasource 4.24.0
docker restart grafana-otel-lab        # then http://localhost:3000 → Dashboards → OTel host metrics
docker rm -f grafana-otel-lab          # when done; then the DROP lines in sql/01-readonly-user.sql
```

The run behind the screens also set `GF_AUTH_ANONYMOUS_ENABLED=true`,
`GF_AUTH_ANONYMOUS_ORG_ROLE=Admin` and `GF_AUTH_DISABLE_LOGIN_FORM=true` so the local Grafana
opened without a login; do not use those outside a laptop.

| File | What |
|---|---|
| `sql/01-readonly-user.sql` | settings profile, user, grant; the DROP lines |
| `grafana/provisioning/datasources/clickhouse.yaml` | the data source (native, 9440, TLS) |
| `grafana/provisioning/dashboards/lab.yaml`, `grafana/dashboards/host-metrics.json` | the dashboard |
| `results/2026-12-03-local-grafana.md` | step log, checks |
| `images/` | the screens above, from the same run |

Not covered: Grafana Cloud or a Grafana behind the customer's network (PrivateLink), the HTTP
protocol, Grafana alerting, importing the JSON through the UI (the run used file provisioning),
Windows performance-counter metrics, and plugin 4.25.0.

---

## 한국어

Grafana를 이미 쓰는 팀은 데이터를 ClickStack에 두고도 인프라 대시보드는 Grafana에서 계속 볼 수
있습니다. Grafana가 ClickHouse data source 플러그인으로 ClickHouse Cloud 서비스의 OpenTelemetry 메트릭
테이블(`otel_metrics_gauge` 등)을 바로 읽습니다. 이 실습은 읽기 전용 사용자와 호스트 대시보드(CPU,
메모리, 파일시스템, load 패널 4개)로 이를 구성합니다.

> **검증:** 2026-12-03, 1회. Grafana 13.0.14(Docker, 로컬)와 `grafana-clickhouse-datasource` 4.24.0,
> 대상은 Managed ClickStack이 켜진 우리 ClickHouse Cloud 서울 서비스(ClickHouse 26.8.1.969). 데이터는
> [`labs/game-ops`](../game-ops/README.md)의 합성 게임 서버 12대 `gs-kr-01..12`
> (`game_ops.otel_metrics_gauge`, hostmetrics 모양). 단계 기록과 확인:
> [`results/2026-12-03-local-grafana.md`](results/2026-12-03-local-grafana.md).

### 결과

- data source 테스트가 native 프로토콜 + TLS(9440 포트)로 통과합니다. 사용자는 데이터베이스 하나에
  `SELECT`만 할 수 있습니다.
- 대시보드는 `ResourceAttributes['host.name']` 맵 키로 호스트마다 시계열 하나를 그립니다. `host` 변수로
  원하는 호스트만 고를 수 있습니다.
- 패널 값이 ClickHouse에서 같은 쿼리를 직접 돌린 값과 같습니다(17:06Z gs-kr-01..03 CPU 사용률: 둘 다
  64.6 / 46.2 / 56.4%).
- 읽기 전용 사용자는 `CREATE TABLE`이 거부되고(`ACCESS_DENIED`) 다른 데이터베이스는 보이지 않습니다.

### 따라 하기

**1. 읽기 전용 사용자.** 관리자로 [`sql/01-readonly-user.sql`](sql/01-readonly-user.sql)을 실행합니다
(SQL 콘솔). `readonly = 1`이 쓰기와 DDL을 막습니다. 플러그인이 쿼리마다 `max_execution_time`을 바꾸므로
profile에서 이 설정 하나만 바꿀 수 있게 둡니다. 이것이 없으면 "Setting is locked"로 쿼리가 실패합니다.
`SELECT` 권한은 OTel 테이블이 있는 데이터베이스에만 줍니다.

**2. 플러그인 설치.** Administration → Plugins and data → Plugins → ClickHouse → Install
(여기서는 컨테이너에서 `grafana cli plugins install grafana-clickhouse-datasource 4.24.0` 후 재시작).
4.25.0은 2026-12-02에 나왔고 이번에는 쓰지 않았습니다.

![플러그인 페이지: ClickHouse, Installed Version 4.24.0, Latest Version 4.25.0, Grafana 11.6.0 이상](images/01-plugin.webp)

**3. data source.** Connections → Data sources → Add → ClickHouse. Server address는 Cloud 콘솔(Connect)의
서비스 호스트, 포트 **9440**, 프로토콜 **Native**, Secure Connection **켬**, TLS 검증은 켠 채로 둡니다.
Credentials는 읽기 전용 사용자, Default database는 OTel 데이터베이스. (8443의 HTTP도 고를 수 있지만
이번에는 실행하지 않았습니다.)

![data source 설정: Server address 가림, Server port 9440](images/02-datasource-server.webp)

![Protocol Native, Secure Connection 켬, Skip TLS Verify 끔](images/03-datasource-tls.webp)

**4. Save & test.** "Data source is working".

![data source 페이지 아래: Data source is working](images/04-datasource-test.webp)

이 실습은 data source를
[`grafana/provisioning/datasources/clickhouse.yaml`](grafana/provisioning/datasources/clickhouse.yaml)로
넣었기 때문에 화면에는 같은 양식이 읽기 전용("Provisioned data source")으로 보입니다. 손으로 채우는 칸은
같습니다.

**5. 대시보드.** [`grafana/dashboards/host-metrics.json`](grafana/dashboards/host-metrics.json):
변수 `database`, `host`(다중 선택, All), 시계열 패널 4개, 호스트마다 시계열 하나.

![대시보드, 호스트 12대 전체: 지난 1시간의 호스트별 CPU, 메모리, 파일시스템, load average](images/05-dashboard-first.webp)

![같은 대시보드에서 host 변수를 gs-kr-01, 02, 03으로 고른 화면](images/06-dashboard-hosts.webp)

**6. 패널 뒤의 SQL.** Edit panel → SQL Editor, Query Type **Time Series**:

![패널 편집기: CPU used per host, 아래 쿼리가 들어간 SQL Editor](images/07-panel-sql.webp)

```sql
SELECT $__timeInterval(TimeUnix) AS time, ResourceAttributes['host.name'] AS host, 1 - avg(Value) AS cpu_used
FROM ${database}.otel_metrics_gauge
WHERE MetricName = 'system.cpu.utilization' AND Attributes['state'] = 'idle'
  AND ResourceAttributes['host.name'] IN (${host:singlequote}) AND $__timeFilter(TimeUnix)
GROUP BY time, host
ORDER BY time
```

다른 패널은 메트릭과 필터만 바뀝니다.

| 패널 | MetricName | 필터 | 값 |
|---|---|---|---|
| CPU 사용률 | `system.cpu.utilization` | `Attributes['state'] = 'idle'` | `1 - avg(Value)` |
| 메모리 사용률 | `system.memory.utilization` | `Attributes['state'] = 'used'` | `avg(Value)` |
| 파일시스템 사용률 | `system.filesystem.utilization` | — | `max(Value)`(가장 찬 마운트) |
| Load 1분 | `system.cpu.load_average.1m` | — | `avg(Value)` |

### 적용 전에 알아 둘 것

- **Query Type을 Time Series로 하고 `host` 열을 두면** 호스트마다 시계열이 하나씩 나옵니다(플러그인이
  긴 행을 넓은 프레임으로 바꿉니다). 패널 display name을 `${__field.labels.host}`로 두면 범례에 호스트
  이름만 나옵니다.
- **`$__timeFilter(TimeUnix)`가 대시보드 기간만 읽게 하고**, `$__timeInterval(TimeUnix)`가 패널 너비에
  맞춰 구간을 정합니다. WHERE에 `MetricName`은 꼭 두세요. 기본 OTel 테이블의 정렬 키에 있습니다.
- **맵 키는 작은따옴표로 씁니다:** `ResourceAttributes['host.name']`. `host` 변수는
  `${host:singlequote}`로 써서 여러 개를 고르면 `'a','b'`가 됩니다.
- **플러그인에 들어 있는 OTel 대시보드는 로그와 trace용**이고 호스트 메트릭용은 없습니다. 그래서 이
  실습에서 따로 만들었습니다.
- **읽기 전용이면 누가 패널 SQL을 고치든 Grafana로 ClickHouse의 데이터를 바꿀 수 없습니다.** 이
  패널들로 Grafana 알림을 거는 것은 실행하지 않았습니다.

### 실행

```bash
# 1. SQL 콘솔에서 sql/01-readonly-user.sql (비밀번호를 정해서)
# 2. 이 실습의 provisioning으로 Grafana 실행. GF_CH_* 값은 provisioning 파일이 읽음
docker run -d --name grafana-otel-lab -p 127.0.0.1:3000:3000 \
  -e GF_CH_HOST=<service host> -e GF_CH_PASSWORD=<password> -e GF_CH_DATABASE=game_ops \
  -v "$PWD/grafana/provisioning:/etc/grafana/provisioning:ro" \
  -v "$PWD/grafana/dashboards:/var/lib/grafana/dashboards:ro" \
  grafana/grafana:13.0.14
docker exec grafana-otel-lab grafana cli plugins install grafana-clickhouse-datasource 4.24.0
docker restart grafana-otel-lab        # 그 뒤 http://localhost:3000 → Dashboards → OTel host metrics
docker rm -f grafana-otel-lab          # 끝나면. 그다음 sql/01-readonly-user.sql의 DROP 줄
```

화면을 찍은 실행에서는 로컬 Grafana가 로그인 없이 열리도록 `GF_AUTH_ANONYMOUS_ENABLED=true`,
`GF_AUTH_ANONYMOUS_ORG_ROLE=Admin`, `GF_AUTH_DISABLE_LOGIN_FORM=true`도 넣었습니다. 노트북 밖에서는
쓰지 마세요.

| 파일 | 내용 |
|---|---|
| `sql/01-readonly-user.sql` | settings profile, 사용자, 권한, DROP 줄 |
| `grafana/provisioning/datasources/clickhouse.yaml` | data source(native, 9440, TLS) |
| `grafana/provisioning/dashboards/lab.yaml`, `grafana/dashboards/host-metrics.json` | 대시보드 |
| `results/2026-12-03-local-grafana.md` | 단계 기록, 확인 |
| `images/` | 위 화면, 같은 실행 |

다루지 않은 것: Grafana Cloud나 고객 네트워크 안의 Grafana(PrivateLink), HTTP 프로토콜, Grafana 알림,
UI로 JSON 가져오기(이번 실행은 파일 provisioning), Windows 성능 카운터 메트릭, 플러그인 4.25.0.
