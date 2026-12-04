# Vector sink tables as ClickStack sources on ClickHouse Cloud

[English](#english) | [한국어](#한국어)

## English

Vector writes Kong access logs and API pod logs into two tables of its own
([`labs/vector-gke-psc`](../vector-gke-psc/)): `kong_access` with Kong's columns and
`app_logs` with OTel-like column names. Neither is an OTel table. This lab registers both as
**log sources in Managed ClickStack** and uses them the way a team would instead of writing
saved queries in the SQL console: Lucene search over a time range, a saved search and a
dashboard. Every step has a screenshot.

> **Verified on** Managed ClickStack v2.47.0 on a ClickHouse Cloud service in AWS Seoul
> (ClickHouse 26.8.1.969), 2026-12-04 01:08–01:31 UTC, one run by the organization's admin user.
> Counts on screen were checked with SQL against the same tables:
> [`results/2026-12-04-counts.md`](results/2026-12-04-counts.md). Step log with times and the
> messages on screen: [`results/2026-12-04-steps.md`](results/2026-12-04-steps.md).
>
> Managed ClickStack is the same product on AWS and GCP services: the console's Observability
> entry and the screens below do not depend on the cloud. This run used an AWS service; a GCP
> service was not opened.

### Files

| File | What it does |
|---|---|
| [`sql/01-schema.sql`](sql/01-schema.sql) | The two tables of `labs/vector-gke-psc/sql/schema.sql`, in database `vector_sources_lab` |
| [`bin/lab.py`](bin/lab.py) | `schema`, `load [HOURS]` (sample rows ending now), `counts` (the SQL checks), `cleanup`, `sql …` |
| [`sql/99-cleanup.sql`](sql/99-cleanup.sql) | `DROP DATABASE vector_sources_lab` |

`bin/lab.py` reads `CH_HOST`, `CH_USER`, `CH_PASSWORD` from the env file named by `LAB_ENV`
(an admin user, HTTPS 8443). `load 3` writes three hours of rows in the shape the Vector remaps
write: Kong calls on the external and internal gateways for `band`, `home`, `live`, `catalog`,
`search` (about 3% 4xx and 0.2% 5xx in the background), JSON logs from band, home and catalog and
Spring Boot text lines from live and search. Two incidents are planted:

- **I1** catalog on the internal gateway answers 5xx for 15 minutes (45 to 30 minutes before the
  end); catalog logs `ERROR … connection pool exhausted`.
- **I2** search takes 1.2–4 s for 20 minutes (80 to 60 minutes before the end), some 504;
  search logs `WARN … index shard response slow`.

```bash
export LAB_ENV=~/path/to/clickhouse-cloud.env   # CH_HOST, CH_USER, CH_PASSWORD
bin/lab.py schema
bin/lab.py load 3
bin/lab.py counts
```

In the run: 16,961 `kong_access` rows, 7,193 `app_logs` rows, 2026-12-03 22:08 to
2026-12-04 01:08 UTC.

### 1. Open ClickStack from the Cloud console

Open the service, then the product switcher (the grid icon at the top left) →
**Observability — Logs, metrics, and traces**. ClickStack opens in a new tab on Search.

![Cloud console product switcher with Databases, Agents, Observability, AI engineering, Security](images/02-observability-menu.webp)

![ClickStack Search page opened from the console, left nav with Search, Saved searches, Dashboards, Team settings](images/03-clickstack-opens.webp)

### 2. Team settings → Sources → Add source

![Team settings, Data, Sources: 'Tables to read logs, traces, metrics, and sessions from.'](images/04-team-settings-sources.webp)

At the end of the list, **+ Add source** opens an empty form: Source Data Type Logs, Server
Connection Default.

![Empty Source Settings form, Logs selected](images/06-new-source-form.webp)

### 3. `kong_access`: map the fields by hand

Name `Kong access`, Database `vector_sources_lab`, Table `kong_access`. ClickStack fills only the
timestamp: "Automatically inferred source configuration from table schema.", Timestamp Column
`Timestamp`.

![Table kong_access picked, toast 'Automatically inferred source configuration from table schema.', Timestamp Column Timestamp](images/09-kong-inferred.webp)

Under **Configure Optional Fields** every expression is empty (the grey text is an OTel
placeholder, not a value). Enter:

| Field | Value |
|---|---|
| Default Select | `Timestamp, Gateway, Api, Method, Path, Status, RequestTime` |
| Service Name Expression | `Api` |
| Log Level Expression | `if(Status >= 500, 'error', 'info')` |
| Body Expression | `concat(Method, ' ', Path, ' ', toString(Status))` |

Each expression shows "Expression is valid." Press Escape after typing an expression before
moving to the next field: the autocomplete otherwise inserts its suggestion (in the run, Service
Name became `arrayReverseSplit(if(…` once).

![Optional fields for kong_access: Service Name Api, Log Level if(Status >= 500, 'error', 'info'), Body concat(...), each 'Expression is valid.'](images/11-kong-mapping.webp)

**Save New Source** opens **Review source configuration**: "Body Expression is set but Implicit
Column Expression is empty. Bare-text Lucene search will fall back to Body Expression." **Use this
value** puts the Body expression into Implicit Column Expression and saves the source at once
("Source created").

![Dialog 'Review source configuration' with Use this value, Cancel, Save anyway](images/12-kong-review-dialog.webp)

### 4. `app_logs`: apply the detected columns

Name `API app logs`, Table `app_logs`. The same toast appears, but the optional fields stay empty.
Each one shows a hint instead: "Detected `ServiceName` — apply", and the same for `SeverityText`,
`Body`, `LogAttributes`. Resource Attributes also suggests `LogAttributes`; leave that one empty,
the table has no resource attributes.

![app_logs optional fields with 'Detected … — apply' hints](images/15-app-detected.webp)

Apply Service Name, Log Level, Body, Log Attributes and Implicit Column Expression (`Body`). Default
Select: `Timestamp, ServiceName, SeverityText, Format, Pod, Body`. Save: "Source created", no
review dialog this time.

![Sources list ending with Kong access (kong_access) and API app logs (app_logs)](images/18-sources-created.webp)

### 5. Search

Pick the source at the top of Search. The ORDER BY box is filled from the table's sort key
(`(toStartOfMinute(Timestamp), Timestamp) DESC` for `kong_access`) and the histogram is split by the
log level expression, so 5xx shows red.

| # | Source | Range | Lucene | On screen | SQL |
|---|---|---|---|---|---|
| Q1 | Kong access | Dec 4 00:20–00:40 UTC | `Api:catalog` | 440 results | 440 (55 with Status ≥ 500) |
| Q2 | Kong access | Last 6 hours | `Gateway:internal Status:>=500` | 68 | 68 |
| Q3 | Kong access | Last 6 hours | `RequestTime:>1` | 145, all search | 145 |
| Q4 | API app logs | Last 6 hours | `"connection pool exhausted"` | 59 | 59 |
| Q5 | API app logs | Last 6 hours | `Format:text SeverityText:WARN "shard response slow"` | 82 | 82 |

For a fixed range, type it into the range box (`Dec 4 00:20:00 - Dec 4 00:40:00`) and press
Return; the UTC button in the picker sets the zone. Typing into the calendar's start and end
fields garbled them.

![Q1: Api:catalog between 00:20 and 00:40 UTC, 440 results, red bars during the catalog incident](images/21-q1-catalog-window.webp)

![Q2: Gateway:internal Status:>=500 over 6 hours, 68 results](images/22-q2-internal-5xx.webp)

![Q3: RequestTime:>1, 145 results, all search](images/23-q3-slow.webp)

A bare phrase searches the Implicit Column (`Body`). On a JSON line the row detail shows the
fields Vector put in `LogAttributes`:

![Q4 row detail: Body, ServiceName catalog, Log Attributes with 9 keys](images/25-app-row-detail.webp)

![Q5: text lines from search, the whole Spring Boot line in Body](images/26-q5-app-text.webp)

### 6. Save a search

With Q2 on screen: **Save** → Name `Internal gateway 5xx`. It appears under Saved searches for the
team. After saving, the page went back to the browser's local time zone.

![Save Search dialog showing FROM vector_sources_lab.kong_access WHERE Gateway:internal Status:>=500](images/27-save-search-dialog.webp)

![Saved search Internal gateway 5xx, 68 results](images/28-saved-search.webp)

### 7. A dashboard

Dashboards → **New Dashboard** → Saved Dashboard ("Persisted for your team"). Three tiles, all
on Kong access:

| Tile | Builder |
|---|---|
| Requests per API | Time Series, Count of Events, Group By `Api` |
| 5xx ratio | Series A Count of Events where `Status:>=500`, series B Count of Events, **As Ratio** on |
| p95 request time | 95th Percentile of `RequestTime`, Group By `Api` |

Click **Run** once more if the preview says "Run the query to see the preview": the first click
only closed the Group By editor.

![Tile editor: 5xx ratio with two series and As Ratio](images/32-tile-5xx-ratio.webp)

![Dashboard Kong APIs: requests per API, 5xx ratio, p95 request time over 6 hours](images/34-dashboard.webp)

Over 6 hours the tiles bucket by 5 minutes. At that bucket, SQL gives the 5xx ratio peak 0.0525
(00:25), search p95 3.905 s (23:55) and the busiest home bucket 162 calls, which match the tiles.

### 8. Notebooks

**AI notebooks** (Beta) in the left nav: New Private Notebook / New Shared Notebook. Not used in
this run.

![AI notebooks list, names pixelated](images/35-notebooks.webp)

### What differs from the local OSS screens

The earlier `labs/vector-route-dual-write` registered the same kind of tables on a local
clickstack-all-in-one 2.44.0. On Managed ClickStack v2.47.0:

| | Local 2.44.0 | Managed v2.47.0 |
|---|---|---|
| Entry | a local URL | Cloud console product switcher → Observability, new tab |
| `app_logs` (OTel-like names) | filled itself when the table was picked | timestamp only; "Detected … — apply" per field, one wrong suggestion (Resource Attributes) |
| Save with no Implicit Column | saved | "Review source configuration" dialog; Use this value saves |
| Version | 2.44.0 | Help → "What's new in v2.47.0" |

### Keep or clean up

The sources, saved search and dashboard live in ClickStack; the rows live in ClickHouse. To keep
using the sources on real Vector tables, point a source's Database and Table at them (`logs` in
`labs/vector-gke-psc`) and drop only the lab database.

Cleanup used in the run:

1. Dashboards → the lab dashboard → … → Delete → Delete Dashboard.
2. Saved searches → Internal gateway 5xx → … → Delete.
3. Team settings → Sources → Kong access → Delete → Confirm Delete; the same for API app logs.
4. `bin/lab.py cleanup`, then `bin/lab.py sql "SELECT count() FROM system.databases WHERE name='vector_sources_lab'"` → 0.

The run deleted the sources before dropping the database; what a source does when its table is
gone was not tried.

## 한국어

Vector는 Kong 접근 로그와 API Pod 로그를 자체 테이블 둘에 씁니다
([`labs/vector-gke-psc`](../vector-gke-psc/)). Kong 컬럼 그대로인 `kong_access`와 OTel과
비슷한 컬럼 이름을 쓴 `app_logs`이고, 둘 다 OTel 테이블은 아닙니다. 이 실습은 두 테이블을
**Managed ClickStack의 로그 소스**로 등록하고, SQL 콘솔에 저장 쿼리를 쌓는 대신 팀이 쓰는
방식으로 써 봅니다. 시간 범위를 정한 Lucene 검색, 저장 검색, 대시보드입니다. 단계마다 화면이
있습니다.

> **검증** AWS 서울 ClickHouse Cloud 서비스(ClickHouse 26.8.1.969)의 Managed ClickStack
> v2.47.0, 2026-12-04 01:08–01:31 UTC, 조직 관리자 계정으로 1회 실행. 화면의 건수는 같은
> 테이블에 SQL로 확인했습니다: [`results/2026-12-04-counts.md`](results/2026-12-04-counts.md).
> 시각과 화면 메시지를 적은 단계 기록: [`results/2026-12-04-steps.md`](results/2026-12-04-steps.md).
>
> Managed ClickStack은 AWS 서비스와 GCP 서비스에서 같은 제품입니다. 콘솔의 Observability
> 진입점과 아래 화면은 클라우드와 관계가 없습니다. 이번 실행은 AWS 서비스에서 했고 GCP
> 서비스는 열지 않았습니다.

### 파일

| 파일 | 하는 일 |
|---|---|
| [`sql/01-schema.sql`](sql/01-schema.sql) | `labs/vector-gke-psc/sql/schema.sql`의 테이블 둘을 `vector_sources_lab` 데이터베이스에 |
| [`bin/lab.py`](bin/lab.py) | `schema`, `load [HOURS]`(지금까지의 예시 행), `counts`(SQL 확인), `cleanup`, `sql …` |
| [`sql/99-cleanup.sql`](sql/99-cleanup.sql) | `DROP DATABASE vector_sources_lab` |

`bin/lab.py`는 `LAB_ENV`가 가리키는 env 파일에서 `CH_HOST`, `CH_USER`, `CH_PASSWORD`를
읽습니다(관리자 사용자, HTTPS 8443). `load 3`은 Vector remap이 쓰는 모양으로 3시간치 행을
넣습니다. external·internal gateway의 `band`, `home`, `live`, `catalog`, `search` 호출(배경으로
4xx 약 3%, 5xx 0.2%), band·home·catalog의 JSON 로그, live·search의 Spring Boot 텍스트 로그입니다.
장애 둘을 심어 둡니다.

- **I1** internal gateway의 catalog가 15분 동안 5xx(끝나기 45분 전부터 30분 전까지). catalog
  로그에 `ERROR … connection pool exhausted`.
- **I2** search가 20분 동안 1.2–4초(끝나기 80분 전부터 60분 전까지), 일부 504. search 로그에
  `WARN … index shard response slow`.

```bash
export LAB_ENV=~/path/to/clickhouse-cloud.env   # CH_HOST, CH_USER, CH_PASSWORD
bin/lab.py schema
bin/lab.py load 3
bin/lab.py counts
```

실행 결과 `kong_access` 16,961행, `app_logs` 7,193행, 2026-12-03 22:08부터
2026-12-04 01:08 UTC까지입니다.

### 1. Cloud 콘솔에서 ClickStack 열기

서비스를 열고 왼쪽 위 격자 아이콘(제품 전환) → **Observability — Logs, metrics, and traces**.
ClickStack이 새 탭의 Search 화면으로 열립니다.

![Cloud 콘솔 제품 전환 메뉴: Databases, Agents, Observability, AI engineering, Security](images/02-observability-menu.webp)

![콘솔에서 연 ClickStack Search 화면, 왼쪽 메뉴에 Search, Saved searches, Dashboards, Team settings](images/03-clickstack-opens.webp)

### 2. Team settings → Sources → Add source

![Team settings, Data, Sources: 'Tables to read logs, traces, metrics, and sessions from.'](images/04-team-settings-sources.webp)

목록 끝의 **+ Add source**를 누르면 빈 양식이 열립니다. Source Data Type Logs, Server
Connection Default.

![빈 Source Settings 양식, Logs 선택](images/06-new-source-form.webp)

### 3. `kong_access`: 필드를 직접 매핑

Name `Kong access`, Database `vector_sources_lab`, Table `kong_access`. ClickStack은 타임스탬프만
채웁니다. "Automatically inferred source configuration from table schema.", Timestamp Column
`Timestamp`.

![kong_access 선택 후 토스트 'Automatically inferred source configuration from table schema.', Timestamp Column Timestamp](images/09-kong-inferred.webp)

**Configure Optional Fields**를 열면 식이 모두 비어 있습니다(회색 글자는 OTel 자리 표시일 뿐
값이 아닙니다). 다음을 넣습니다.

| 필드 | 값 |
|---|---|
| Default Select | `Timestamp, Gateway, Api, Method, Path, Status, RequestTime` |
| Service Name Expression | `Api` |
| Log Level Expression | `if(Status >= 500, 'error', 'info')` |
| Body Expression | `concat(Method, ' ', Path, ' ', toString(Status))` |

식마다 "Expression is valid."가 나옵니다. 식을 입력한 뒤 다음 필드로 가기 전에 Escape를
누르세요. 누르지 않으면 자동 완성이 제안을 넣어 버립니다(실행 중 한 번 Service Name이
`arrayReverseSplit(if(…`가 됐습니다).

![kong_access 선택 필드: Service Name Api, Log Level if(Status >= 500, 'error', 'info'), Body concat(...), 각각 'Expression is valid.'](images/11-kong-mapping.webp)

**Save New Source**를 누르면 **Review source configuration** 창이 뜹니다. "Body Expression is
set but Implicit Column Expression is empty. Bare-text Lucene search will fall back to Body
Expression." **Use this value**를 누르면 Body 식이 Implicit Column Expression에 들어가고 소스가
바로 저장됩니다("Source created").

![Review source configuration 창: Use this value, Cancel, Save anyway](images/12-kong-review-dialog.webp)

### 4. `app_logs`: 감지된 컬럼 적용

Name `API app logs`, Table `app_logs`. 같은 토스트가 뜨지만 선택 필드는 비어 있고, 대신 필드마다
"Detected `ServiceName` — apply" 같은 힌트가 나옵니다(`SeverityText`, `Body`, `LogAttributes`도
같음). Resource Attributes에도 `LogAttributes`가 제안되는데, 이 테이블에는 리소스 속성이 없으니
비워 둡니다.

![app_logs 선택 필드의 'Detected … — apply' 힌트](images/15-app-detected.webp)

Service Name, Log Level, Body, Log Attributes, Implicit Column Expression(`Body`)을 적용합니다.
Default Select는 `Timestamp, ServiceName, SeverityText, Format, Pod, Body`. 저장하면 "Source
created"가 뜨고, 이번에는 검토 창이 없습니다.

![Sources 목록 끝에 Kong access(kong_access)와 API app logs(app_logs)](images/18-sources-created.webp)

### 5. 검색

Search 위쪽에서 소스를 고릅니다. ORDER BY 칸은 테이블 정렬 키에서 채워지고(`kong_access`는
`(toStartOfMinute(Timestamp), Timestamp) DESC`), 히스토그램은 로그 레벨 식으로 나뉘어 5xx가
빨갛게 보입니다.

| # | 소스 | 범위 | Lucene | 화면 | SQL |
|---|---|---|---|---|---|
| Q1 | Kong access | Dec 4 00:20–00:40 UTC | `Api:catalog` | 440 results | 440 (Status ≥ 500은 55) |
| Q2 | Kong access | Last 6 hours | `Gateway:internal Status:>=500` | 68 | 68 |
| Q3 | Kong access | Last 6 hours | `RequestTime:>1` | 145, 모두 search | 145 |
| Q4 | API app logs | Last 6 hours | `"connection pool exhausted"` | 59 | 59 |
| Q5 | API app logs | Last 6 hours | `Format:text SeverityText:WARN "shard response slow"` | 82 | 82 |

고정 범위는 범위 입력칸에 `Dec 4 00:20:00 - Dec 4 00:40:00`처럼 쓰고 Return을 누릅니다. 시간대는
선택기의 UTC 버튼으로 정합니다. 달력의 시작·끝 칸에 직접 입력하면 값이 깨졌습니다.

![Q1: 00:20–00:40 UTC의 Api:catalog, 440 results, catalog 장애 구간이 빨간 막대](images/21-q1-catalog-window.webp)

![Q2: 6시간 동안 Gateway:internal Status:>=500, 68 results](images/22-q2-internal-5xx.webp)

![Q3: RequestTime:>1, 145 results, 모두 search](images/23-q3-slow.webp)

따옴표만 쓴 문구는 Implicit Column(`Body`)을 검색합니다. JSON 줄의 행 상세에는 Vector가
`LogAttributes`에 넣은 필드가 보입니다.

![Q4 행 상세: Body, ServiceName catalog, 키 9개의 Log Attributes](images/25-app-row-detail.webp)

![Q5: search의 텍스트 줄, Body에 Spring Boot 한 줄 전체](images/26-q5-app-text.webp)

### 6. 검색 저장

Q2를 띄운 채 **Save** → Name `Internal gateway 5xx`. 팀의 Saved searches에 나타납니다. 저장한
뒤 화면이 브라우저의 지역 시간대로 돌아갔습니다.

![Save Search 창: FROM vector_sources_lab.kong_access WHERE Gateway:internal Status:>=500](images/27-save-search-dialog.webp)

![저장 검색 Internal gateway 5xx, 68 results](images/28-saved-search.webp)

### 7. 대시보드

Dashboards → **New Dashboard** → Saved Dashboard("Persisted for your team"). 타일 셋, 모두 Kong
access 소스입니다.

| 타일 | 빌더 |
|---|---|
| Requests per API | Time Series, Count of Events, Group By `Api` |
| 5xx ratio | 시리즈 A Count of Events where `Status:>=500`, 시리즈 B Count of Events, **As Ratio** 켬 |
| p95 request time | `RequestTime`의 95th Percentile, Group By `Api` |

미리보기에 "Run the query to see the preview"가 남아 있으면 **Run**을 한 번 더 누르세요. 첫 클릭은
Group By 편집기를 닫기만 했습니다.

![타일 편집기: 시리즈 둘과 As Ratio로 만든 5xx ratio](images/32-tile-5xx-ratio.webp)

![대시보드 Kong APIs: 6시간 동안 API별 요청, 5xx 비율, p95 요청 시간](images/34-dashboard.webp)

6시간 범위에서 타일은 5분 단위로 묶습니다. 같은 단위로 SQL을 돌리면 5xx 비율 최고 0.0525(00:25),
search p95 3.905초(23:55), home 최다 구간 162건으로 타일과 맞습니다.

### 8. 노트북

왼쪽 메뉴의 **AI notebooks**(Beta): New Private Notebook / New Shared Notebook. 이번 실행에서는
쓰지 않았습니다.

![AI notebooks 목록, 이름은 모자이크](images/35-notebooks.webp)

### 로컬 OSS 화면과 다른 점

앞선 `labs/vector-route-dual-write`는 같은 종류의 테이블을 로컬 clickstack-all-in-one 2.44.0에
등록했습니다. Managed ClickStack v2.47.0에서는 이렇게 달랐습니다.

| | 로컬 2.44.0 | Managed v2.47.0 |
|---|---|---|
| 진입 | 로컬 URL | Cloud 콘솔 제품 전환 → Observability, 새 탭 |
| `app_logs`(OTel 비슷한 이름) | 테이블을 고르자 저절로 채워짐 | 타임스탬프만. 필드마다 "Detected … — apply", 잘못된 제안 하나(Resource Attributes) |
| Implicit Column 없이 저장 | 저장됨 | "Review source configuration" 창, Use this value가 저장까지 함 |
| 버전 | 2.44.0 | Help → "What's new in v2.47.0" |

### 남길지 지울지

소스·저장 검색·대시보드는 ClickStack에, 행은 ClickHouse에 있습니다. 실제 Vector 테이블에 계속
쓰려면 소스의 Database와 Table을 그 테이블(`labs/vector-gke-psc`의 `logs`)로 바꾸고 실습
데이터베이스만 지우면 됩니다.

실행에서 쓴 정리 순서:

1. Dashboards → 실습 대시보드 → … → Delete → Delete Dashboard.
2. Saved searches → Internal gateway 5xx → … → Delete.
3. Team settings → Sources → Kong access → Delete → Confirm Delete. API app logs도 같게.
4. `bin/lab.py cleanup` 후 `bin/lab.py sql "SELECT count() FROM system.databases WHERE name='vector_sources_lab'"` → 0.

실행에서는 데이터베이스보다 소스를 먼저 지웠습니다. 테이블이 없어진 소스가 어떻게 되는지는
해 보지 않았습니다.
