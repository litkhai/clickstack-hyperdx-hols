# Dashboard variables, "All", links and exemplars in ClickStack 2.48

[English](#english) | [한국어](#한국어)

## English

ClickStack 2.48.0 (2026-12-09) adds four dashboard features: an "All" option on static-list and SQL-query filters,
data source variables that a tile can use in place of a source, row-click links that carry the clicked row and the time
range to another dashboard or to an external URL, and exemplar markers on metric charts. This lab runs all four on a
local all-in-one container with synthetic data, and reads `system.query_log` to see what each one sends to ClickHouse.

### Conditions

- 2026-12-13, `clickhouse/clickstack-all-in-one:2.48.0` (bundled ClickHouse 26.10.3.7), local Docker (16 GiB VM),
  `NEXT_PUBLIC_ENABLE_EXEMPLARS=true`. Browser: the HyperDX UI at `localhost:29080`, time zone Asia/Seoul.
- Data (`sql/01-data.sql`, relative to load time): 43,200 root spans over 6 hours (4 services, 2% errors, 1% slow tail),
  one log per span in `default.otel_logs` (prod), 4,338 logs in `lab.otel_logs_staging` (staging, same schema),
  5,764 points of an `http.server.request.duration` histogram (ms, per service every 15 s, delta) whose exemplar is the
  slowest span of each window. `sql/02-unlisted-service.sql` adds 1,200 spans of a fifth service, `inventory`, which the
  static filter list does not name.
- Dashboards are created through the app's API by `bin/setup.py` (session login as a local test user).

### Run

```bash
cd labs/dashboard-variables-links
bin/up.sh      # container, data, test user (.env), "Logs (staging)" source, two dashboards
# open http://localhost:29080/dashboards — the test user is in .env
bin/down.sh    # container + volume + .env
```

### What it builds

| Piece | Where | What |
|---|---|---|
| Service (static list, "All" on) | `bin/setup.py` | options `cart`, `checkout`, `search`, `payment`; variable `$svc` |
| Route (SQL-query filter, "All" on) | `bin/setup.py` | `SELECT DISTINCT SpanAttributes['http.route'] …`; variable `$route` |
| Log source (data source variable) | `bin/setup.py` | `allowedSourceKinds: [log]`, saved value `Logs`; variable `$logs` |
| Raw SQL tiles | `bin/setup.py` | `$__filter(ServiceName, $svc)`, `$__conditionalAll(…, $route)`, `FROM $logs`, `${logs.name}` |
| Builder tile on `$logs` | `bin/setup.py` | `source: "$logs"`, count grouped by service |
| Links | `bin/setup.py` | row click → "Service detail" with `variableTemplate` `svc = {{ServiceName}}`; row click → external URL with `{{__from}}`, `{{__to}}`, `{{__timezone}}`, `formatDate` |
| Exemplars | `bin/setup.py` | two p95 histogram tiles with `enableExemplars` and `exemplarTraceSourceId` = Traces: one series, and grouped by service |

### Results (2026-12-13, conditions above; `results/2026-12-13-local.txt`)

| Check | What ClickHouse received / what the UI showed |
|---|---|
| Static list, nothing selected | `$__filter(ServiceName, $svc)` → `1 = 1`; the table lists all five services, `inventory` included (1,178 spans in the hour) |
| Static list, "All" | `$__filter(ServiceName, $svc)` → `ServiceName IN ('cart', 'checkout', 'payment', 'search')`; `inventory` drops out |
| Static list, "All", with `$__conditionalAll(ServiceName IN ($svc), $svc)` | → `1 = 1`; `inventory` stays (1,154 spans) |
| SQL-query filter, nothing / "All" | `$__conditionalAll(…, $route)` → `1 = 1` both times; the list offers "All" above the queried routes |
| Data source variable, `Logs` → `Logs (staging)` | raw SQL `FROM $logs` and the builder tile on `$logs` both moved from `default.otel_logs` (13 queries) to `lab.otel_logs_staging` (6 queries); only `cart` and `search` remain, as in the staging data |
| `${logs.name}`, `${logs.database}`, `${logs.table}` in SQL | `${logs.name}` → `'Logs'` (a string); `${logs.database}` / `${logs.table}` → `default` / `otel_logs` as identifiers, so `SELECT ${logs.database} AS db` failed with code 47; `${logs.database:sqlstring}` → `'default'` |
| `${logs.name}` in a tile title | shown as the literal text `${logs.name}` |
| Row click → another dashboard | opened "Service detail" with the same `from` / `to` and `filters=[{"name":"svc","type":"variable","values":["cart"]}]` |
| Row click → external URL | `https://example.com/incidents?service=payment&from=2026-12-13T04:21:41.000Z&to=2026-12-13T05:21:41.000Z&tz=Asia%2FSeoul` (the lab caught the URL instead of opening it) |
| Exemplars, one series | markers on the p95 line; hover card: trace id, value 3261.6, service, span `GET /pay`, duration, status, **Inspect trace**. 5 exemplar queries (`ARRAY JOIN` over `Exemplars.*`), at most 5,138 rows read, 39 ms |
| Exemplars, Group By service | no markers and no exemplar query (0 in query_log) |

### Findings

- **"All" is not "no filter" for `$__filter`.** It expands to the listed options, so a value the list does not name
  (a new service) is excluded. To make "All" mean "everything", write the condition through
  `$__conditionalAll(<expr> IN ($var), $var)`, which expands to `1 = 1` for "All" and for an empty selection. For a
  SQL-query filter the list comes from the query, so this matters only when the query does not return every value
  (the UI caps "All" at 1,000 options).
- **Data source variables switch builder and raw SQL tiles together.** A builder tile takes `source: "$logs"`; a raw
  SQL tile writes `FROM $logs`. `${logs.database}` and `${logs.table}` are identifiers; add `:sqlstring` to show them as
  values.
- **References resolve in query text, not in tile titles** (2.48.0, observed).
- **Exemplars need one histogram series.** The exemplar query runs only for a single, non-grouped histogram series
  with `quantile`, `avg`, `max`, `min`, `last_value`, `any` or `none` (source:
  `isExemplarEligible` in `common-utils/src/core/renderChartConfig.ts` at `@hyperdx/app@2.48.0`); the grouped tile
  ran none. The UI flag `NEXT_PUBLIC_ENABLE_EXEMPLARS=true` is required. The stack's default Metrics source has no linked
  trace source, so the tiles set `exemplarTraceSourceId` to the Traces source for the card's trace lookup.
- **Link globals.** `{{__from}}` / `{{__to}}` are epoch ms; `formatDate … 'iso'` gives UTC ISO strings, and
  `{{__timezone}}` the viewer's zone.

### Not checked

- Managed ClickStack in ClickHouse Cloud (this lab is OSS 2.48.0 only); CONNECTION variables (one connection here);
  `includeCurrentFilters: true` on a dashboard link; exemplars on PromQL or trace sources; the team `maxExemplars`
  setting; one query at 05:23:58 that ran with `IN ('cart')` during back-navigation from "Service detail" (the table on
  screen afterwards showed all five services).

### Images

| | |
|---|---|
| ![Service overview dashboard](images/01-overview.jpg) | ![Service and Route set to All](images/02-all-selected.jpg) |
| ![Service All: four services](images/03a-service-all.png) | ![Service empty: inventory appears](images/03b-service-empty.png) |
| ![Log source switched to staging](images/04-source-staging.jpg) | ![Row click opened Service detail for cart](images/05-row-click-detail.jpg) |
| ![Exemplar hover card](images/06-exemplar-card.png) | ![conditionalAll tile with All selected](images/07-conditionalall-all.jpg) |
| ![Source fields in SQL text](images/08-sql-text-fields.png) | |

---

## 한국어

ClickStack 2.48.0(2026-12-09)은 대시보드 기능 네 가지를 더했다. 정적 목록·SQL 쿼리 필터의 "All" 옵션, 타일이 소스 자리에
쓰는 데이터 소스 변수, 클릭한 행과 시간 범위를 다른 대시보드나 외부 URL로 넘기는 행 클릭 링크, 메트릭 차트의 exemplar
표시다. 이 실습은 네 가지를 로컬 all-in-one 컨테이너에서 합성 데이터로 돌리고, `system.query_log`로 각 기능이 ClickHouse에
보내는 쿼리를 확인한다.

### 조건

- 2026-12-13, `clickhouse/clickstack-all-in-one:2.48.0`(내장 ClickHouse 26.10.3.7), 로컬 Docker(VM 16 GiB),
  `NEXT_PUBLIC_ENABLE_EXEMPLARS=true`. 브라우저: `localhost:29080`의 HyperDX UI, 시간대 Asia/Seoul.
- 데이터(`sql/01-data.sql`, 적재 시점 기준): 6시간 동안 루트 span 43,200개(서비스 4개, 오류 2%, 느린 꼬리 1%),
  `default.otel_logs`에 span마다 로그 1건(prod), `lab.otel_logs_staging`에 로그 4,338건(staging, 같은 스키마),
  `http.server.request.duration` 히스토그램 5,764포인트(ms, 서비스별 15초마다, delta). exemplar는 구간마다 가장 느린 span이다.
  `sql/02-unlisted-service.sql`은 정적 필터 목록에 없는 다섯 번째 서비스 `inventory`의 span 1,200개를 더한다.
- 대시보드는 `bin/setup.py`가 앱 API로 만든다(로컬 테스트 사용자로 세션 로그인).

### 실행

```bash
cd labs/dashboard-variables-links
bin/up.sh      # 컨테이너, 데이터, 테스트 사용자(.env), "Logs (staging)" 소스, 대시보드 2개
# http://localhost:29080/dashboards 접속 — 테스트 사용자는 .env에 있다
bin/down.sh    # 컨테이너 + 볼륨 + .env 삭제
```

### 결과 (2026-12-13, 위 조건; `results/2026-12-13-local.txt`)

| 확인 | ClickHouse가 받은 쿼리 / UI에 나온 것 |
|---|---|
| 정적 목록, 선택 없음 | `$__filter(ServiceName, $svc)` → `1 = 1`. 표에 서비스 5개가 다 나오고 `inventory`도 포함(1시간 1,178 span) |
| 정적 목록, "All" | `$__filter(ServiceName, $svc)` → `ServiceName IN ('cart', 'checkout', 'payment', 'search')`. `inventory`가 빠진다 |
| 정적 목록, "All", `$__conditionalAll(ServiceName IN ($svc), $svc)` | → `1 = 1`. `inventory`가 남는다(1,154 span) |
| SQL 쿼리 필터, 선택 없음 / "All" | `$__conditionalAll(…, $route)` → 둘 다 `1 = 1`. 목록 맨 위에 "All"이 나온다 |
| 데이터 소스 변수, `Logs` → `Logs (staging)` | raw SQL `FROM $logs`와 `$logs` 빌더 타일이 함께 `default.otel_logs`(쿼리 13건)에서 `lab.otel_logs_staging`(6건)으로 바뀌었다. staging 데이터대로 `cart`, `search`만 남는다 |
| SQL 안의 `${logs.name}`, `${logs.database}`, `${logs.table}` | `${logs.name}` → `'Logs'`(문자열). `${logs.database}` / `${logs.table}` → 식별자 `default` / `otel_logs`라서 `SELECT ${logs.database} AS db`는 코드 47로 실패. `${logs.database:sqlstring}` → `'default'` |
| 타일 제목의 `${logs.name}` | 글자 그대로 `${logs.name}`로 보인다 |
| 행 클릭 → 다른 대시보드 | 같은 `from` / `to`와 `filters=[{"name":"svc","type":"variable","values":["cart"]}]`로 "Service detail"이 열렸다 |
| 행 클릭 → 외부 URL | `https://example.com/incidents?service=payment&from=2026-12-13T04:21:41.000Z&to=2026-12-13T05:21:41.000Z&tz=Asia%2FSeoul`(실습에서는 열지 않고 URL만 잡았다) |
| exemplar, 시리즈 1개 | p95 선 위에 표시. 마우스를 올리면 trace id, 값 3261.6, 서비스, span `GET /pay`, 소요 시간, 상태, **Inspect trace**. exemplar 쿼리 5건(`Exemplars.*` `ARRAY JOIN`), 최대 5,138행, 39 ms |
| exemplar, 서비스별 Group By | 표시도 없고 exemplar 쿼리도 없다(query_log 0건) |

### 알게 된 것

- **`$__filter`에서 "All"은 "필터 없음"이 아니다.** 목록에 있는 값으로 펼쳐지므로 목록에 없는 값(새 서비스)은 빠진다.
  "All"을 "전부"로 쓰려면 조건을 `$__conditionalAll(<식> IN ($var), $var)`로 쓴다. "All"과 선택 없음 모두 `1 = 1`이 된다.
  SQL 쿼리 필터는 목록을 쿼리로 만들기 때문에, 쿼리가 모든 값을 돌려주지 않을 때만 문제가 된다(UI의 "All"은 최대 1,000개).
- **데이터 소스 변수는 빌더 타일과 raw SQL 타일을 함께 바꾼다.** 빌더 타일은 `source: "$logs"`, raw SQL 타일은 `FROM $logs`.
  `${logs.database}`, `${logs.table}`은 식별자이므로 값으로 보이려면 `:sqlstring`을 붙인다.
- **참조는 쿼리 텍스트에서 풀리고 타일 제목에서는 풀리지 않는다**(2.48.0에서 확인).
- **exemplar는 히스토그램 시리즈 하나일 때만 나온다.** Group By가 없는 단일 히스토그램 시리즈에 `quantile`, `avg`, `max`, `min`,
  `last_value`, `any`, `none` 중 하나일 때만 exemplar 쿼리가 돈다(`@hyperdx/app@2.48.0`의
  `common-utils/src/core/renderChartConfig.ts` `isExemplarEligible`). 묶은 타일은 쿼리를 하나도 보내지 않았다. UI 플래그
  `NEXT_PUBLIC_ENABLE_EXEMPLARS=true`가 필요하다. 기본 Metrics 소스에는 연결된 trace 소스가 없어서, 카드의 trace 조회를 위해
  타일에 `exemplarTraceSourceId`(Traces 소스)를 넣었다.
- **링크 전역 변수.** `{{__from}}` / `{{__to}}`는 epoch ms, `formatDate … 'iso'`는 UTC ISO 문자열, `{{__timezone}}`은 보는 사람의 시간대다.

### 확인하지 않은 것

- ClickHouse Cloud의 Managed ClickStack(이 실습은 OSS 2.48.0만), CONNECTION 변수(연결이 하나뿐), 대시보드 링크의
  `includeCurrentFilters: true`, PromQL·trace 소스의 exemplar, 팀 설정 `maxExemplars`, "Service detail"에서 뒤로 돌아올 때
  05:23:58에 `IN ('cart')`로 한 번 돈 쿼리(이후 화면의 표에는 서비스 5개가 다 보였다).

이미지는 English 절의 표를 본다.
