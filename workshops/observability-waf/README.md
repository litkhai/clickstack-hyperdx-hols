# WAF telemetry in ClickStack: attacks, misses, floods and dependencies

[English](#english) | [한국어](#한국어)

> **Related notes · 관련 글**: [HyperDX / ClickStack 소개](https://clickhouse.litkhai.dev/articles/clickstack/hyperdx-clickstack/)

## English

A generator plays a retail platform behind three web application firewalls (WAFs) named after AWS WAF,
Azure WAF and GCP Cloud Armor. It sends their traces, logs and metrics, and those of 20 backend
services, to the local ClickStack in [`_base/`](../../_base/). Four scenarios answer the questions a
security or platform on-call asks first.

> **Verified on:** ClickHouse 26.8.7.19, ClickStack/HyperDX 2.39.1 (the local all-in-one in `_base/`), 2026-12-25:
> `bin/check.sh`, 9 of 9, output in [`results/check.txt`](results/check.txt). OTLP was published on
> another host port for that run (see [Port 4318 is taken](#port-4318-is-taken)).
> The [ClickHouse Cloud](#optional-clickhouse-cloud) section was not run.

| # | Question | Where you look |
|---|---|---|
| [1](#1-what-attacked-us-and-was-it-blocked) | What attacked us, and was it blocked? | trace search |
| [2](#2-what-got-past-the-waf-and-where-did-it-go) | What got past the WAF, and where did it go? | one trace |
| [3](#3-who-is-flooding-us) | Who is flooding us? | search histogram |
| [4](#4-who-depends-on-analytics-service) | Who depends on `analytics-service`? | Service Map |

### What is simulated

No cloud account, WAF or backend is involved: one Python process writes all the telemetry. Attack names,
span structure and service calls follow the pattern of a real setup, but durations mean nothing, because
the backends do no work. Use this workshop for structure and counts, and the
[shop workshop](../o11y-vector-ai/) for latency.

One request is one trace:

```
waf.request                      Server    client.ip, http.url, waf.is_attack
├── waf.inspection               Internal  waf.attack_name, waf.severity, waf.owasp_id, waf.matched_rule
├── waf.decision                 Internal  waf.action = allow | block
└── <backend>                    Client    only when allowed
    └── HTTP <method>            Server    in the backend's own ServiceName
        └── <next backend> ...   Client    30% of the time, one or two calls
```

| Traffic | Share or timing | Missed by the WAF |
|---|---|---|
| normal requests | 80% | never blocked |
| ten attack types | 20% | 1% critical, 2% high, 4% medium severity |
| flood from five addresses | 30% of requests for 30 seconds, every 5 minutes | 10% |

- Requests are split 6 : 1 : 3 over `aws-waf`, `azure-waf` and `gcp-cloud-armor`.
- `waf.owasp_id` holds ids from the [OWASP Top 10 of 2021](https://owasp.org/Top10/2021/).
- Logs: `WAF request received`, `Threat detected: …`, `Request blocked`, `FALSE NEGATIVE: …`, each with its trace id.
- Metrics: `waf.requests.total`, `waf.requests.blocked`, `waf.response.time`.

### Start

You need Docker with Compose, `curl` and about 2 GB of free memory. If the shop workshop ran on this
`_base`, start again from an empty one (`docker compose down -v`, which deletes its data): both have a
`payment-service` and an `inventory-service`.

**1.** Start ClickStack.

```bash
cd _base
cp .env.example .env && chmod 600 .env
docker compose up -d
```

**2.** Open http://localhost:8080 and create the first user. The collector does not accept OTLP before that.

**3.** Copy **Team Settings → API Keys → Ingestion API Key** into `HYPERDX_INGESTION_KEY=` in `_base/.env`.

**4.** Start the generator, then the traffic: either **Start Generation** on http://localhost:9873, or `curl`.

```bash
cd ../workshops/observability-waf
./start.sh
curl -X POST http://localhost:9873/api/start
```

**5.** Wait at least 6 minutes, so that one flood is in the data, then run the checks.

```bash
bin/check.sh
```

Every query below is a file: `bin/sql.sh queries/<file>` runs it against the ClickHouse in `_base/.env`.
The tables come from the verified run ([`results/queries.txt`](results/queries.txt)); your counts will differ.

### 1. What attacked us, and was it blocked?

**Run**

```bash
bin/sql.sh queries/s1-attacks.sql
```

```
┌─attack────────────────────────────┬─owasp_2021─┬─severity─┬─requests─┬─blocked─┬─block_pct─┐
│                                   │            │          │    31410 │       0 │         0 │
│ DDoS Attack                       │ N/A        │ critical │      832 │     752 │      90.4 │
│ Local File Inclusion              │ A03:2021   │ high     │      817 │     792 │      96.9 │
│ Remote Code Execution             │ A03:2021   │ critical │      813 │     805 │        99 │
│ SQL Injection                     │ A03:2021   │ high     │      807 │     790 │      97.9 │
│ LDAP Injection                    │ A03:2021   │ medium   │      805 │     769 │      95.5 │
│ Server-Side Request Forgery       │ A10:2021   │ high     │      789 │     769 │      97.5 │
│ XML External Entity (XXE)         │ A05:2021   │ high     │      781 │     764 │      97.8 │
│ Command Injection                 │ A03:2021   │ critical │      763 │     754 │      98.8 │
│ Cross-Site Request Forgery (CSRF) │ A01:2021   │ medium   │      762 │     726 │      95.3 │
│ Path Traversal                    │ A01:2021   │ high     │      753 │     740 │      98.3 │
│ Cross-Site Scripting (XSS)        │ A03:2021   │ high     │      748 │     741 │      99.1 │
└───────────────────────────────────┴────────────┴──────────┴──────────┴─────────┴───────────┘
```

**In HyperDX**: **Search**, source **Traces**, switch the filter to SQL and enter
`SpanName = 'waf.inspection' AND SpanAttributes['waf.attack_name'] != ''`. To see the attack in the table,
add `SpanAttributes['waf.attack_name'] AS attack` to **SELECT**.

![Search results for inspected attacks with their name, severity and matched rule, and a histogram with a peak during the flood](images/attacks-search.webp)

**Why the query groups by trace**: the attack is on `waf.inspection` and the verdict on `waf.decision`,
two rows in `otel_traces`. A filter that asks for both on one row finds nothing. The query first brings
each trace back to one row:

```sql
SELECT
    TraceId,
    anyIf(SpanAttributes['waf.attack_name'], SpanName = 'waf.inspection') AS attack,
    anyIf(SpanAttributes['waf.action'], SpanName = 'waf.decision') AS action
FROM otel_traces
WHERE SpanName IN ('waf.inspection', 'waf.decision')
GROUP BY TraceId
```

The row with no attack name is normal traffic. The lowest rates are the flood's and the two
medium-severity attacks', as configured. With a few hundred requests per type, differences of a point
or two are noise.

**Check**: more than 90% of attack requests are blocked (1P); no normal request is (1N).

### 2. What got past the WAF, and where did it go?

**Run**

```bash
bin/sql.sh queries/s2-missed.sql
```

```
┌─attack────────────────────────────┬─missed_requests─┬─services_reached─┬─most_often─────────────────────────────────────────────┐
│ DDoS Attack                       │              80 │               20 │ product-service, auth-service, inventory-service       │
│ Cross-Site Request Forgery (CSRF) │              36 │               19 │ notification-service, user-service, product-service    │
│ LDAP Injection                    │              36 │               18 │ shipping-service, user-service, product-service        │
│ Local File Inclusion              │              24 │               18 │ product-service, inventory-service, warehouse-service  │
│ Server-Side Request Forgery       │              20 │               14 │ product-service, notification-service, payment-service │
│ XML External Entity (XXE)         │              17 │               16 │ inventory-service, analytics-service, payment-service  │
│ SQL Injection                     │              17 │               12 │ ml-service, shipping-service, user-service             │
│ Path Traversal                    │              13 │               11 │ notification-service, product-service, cache-service   │
│ Command Injection                 │               9 │               13 │ inventory-service, notification-service, order-service │
│ Remote Code Execution             │               8 │                8 │ payment-service, product-service, notification-service │
│ Cross-Site Scripting (XSS)        │               7 │                7 │ order-service, audit-service, shipping-service         │
└───────────────────────────────────┴─────────────────┴──────────────────┴────────────────────────────────────────────────────────┘
```

**In HyperDX**: **Search**, source **Traces**, SQL filter
`SpanAttributes['security.false_negative'] = 'true'`, open a row.

![Trace of a missed attack that continues from the WAF into a backend service](images/missed-attack-trace.webp)

**Why the trace matters**: a WAF log ends at the verdict. The trace goes on into the backend, so it
lists every service that handled the request, including those called further down. Those are the
services to look at first.

**What a real WAF cannot tell you**: `security.false_negative` exists because the generator knows which
requests it made as attacks. A real WAF does not label its own misses. There you would start from evidence
in the backend (an unexpected error, a known payload in `http.url`) and follow the trace up to the WAF.
The join is the same, in the other direction.

**Check**: every missed attack has a backend `Server` span (2P); blocked traces have none (2N).

### 3. Who is flooding us?

**Run**

```bash
bin/sql.sh queries/s3-flood.sql
```

```
┌──────────────minute─┬─source_ip────┬─requests─┬─blocked─┬─user_agent────────┐
│ 2026-12-25 13:01:00 │ 203.0.113.2  │      178 │     160 │ Mozilla/5.0 (Bot) │
│ 2026-12-25 13:01:00 │ 198.51.100.2 │      169 │     150 │ Mozilla/5.0 (Bot) │
│ 2026-12-25 13:01:00 │ 203.0.113.1  │      164 │     149 │ Mozilla/5.0 (Bot) │
│ 2026-12-25 13:01:00 │ 198.51.100.1 │      163 │     147 │ Mozilla/5.0 (Bot) │
│ 2026-12-25 13:01:00 │ 203.0.113.3  │      158 │     146 │ Mozilla/5.0 (Bot) │
└─────────────────────┴──────────────┴──────────┴─────────┴───────────────────┘
```

**In HyperDX**: **Search**, source **Traces**, SQL filter `SpanName = 'waf.request'`.

![Histogram of all requests with a constant height and more red during the flood](images/flood-all-requests.webp)

Then narrow it to the addresses from the query, with `AND SpanAttributes['client.ip'] IN (…)`.

![Histogram of the five addresses only, with traffic in one half-minute and nothing before or after](images/flood-five-sources.webp)

**Why the total does not show it**: the generator keeps its request rate, so the flood replaces other
traffic. The bars stay the same height and only the blocked (red) share grows. What stands out is
requests *per source*: five addresses send over 150 a minute each, while no other address sends more than one.
Against real traffic, watch both.

The flood falls in seconds 60 to 90 of each 5-minute block of the clock (12:01:00 to 12:01:30, 12:06:00
and so on). The addresses are from ranges [reserved for documentation](https://datatracker.ietf.org/doc/html/rfc5737).
Other clients get random addresses that belong to someone; do not look them up or block them.

**Check**: exactly those five addresses exceed 50 requests a minute (3P); every other address stays at 5
or below (3N).

### 4. Who depends on analytics-service?

You want to take `analytics-service` down for maintenance. Who notices?

**Run**

```bash
bin/sql.sh queries/s4-dependents.sql
```

```
┌─caller──────────────────┬─callee────────────┬─calls─┬─traces─┐
│ pricing-service         │ analytics-service │   736 │    735 │
│ recommendation-service  │ analytics-service │   557 │    548 │
│ aws-waf                 │ analytics-service │   545 │    545 │
│ gcp-cloud-armor         │ analytics-service │   281 │    281 │
│ fraud-detection-service │ analytics-service │   279 │    279 │
│ azure-waf               │ analytics-service │    85 │     85 │
└─────────────────────────┴───────────────────┴───────┴────────┘
```

**In HyperDX**: open **Service Map** and pick `analytics-service` under **All Services**. Without that
filter the map has 23 nodes and is hard to read.

![Service map filtered to analytics-service with six callers and no outgoing calls](images/analytics-dependents.webp)

**Why**: the map joins each `Server` span to its parent `Client` span, and so does the query. Three
backend services call it, and the three WAFs route requests to it directly. It never appears as a
caller, so nothing further down is affected.

These are the direct callers only. `product-service` calls `pricing-service`, so it depends on
`analytics-service` indirectly. To go up one level, pick `pricing-service` in the map. Two things to
remember: the map samples 10% of traces by default, and a dependency that was not used in the time range
is in neither view.

**Check**: the backend callers are `fraud-detection-service`, `pricing-service` and
`recommendation-service` (4P); `analytics-service` calls nothing (4N).

### Settings

Set them in the shell before `./start.sh`.

| Variable | Default | |
|---|---|---|
| `EVENTS_PER_SECOND` | `100` | target; the verified run reached about 87 |
| `NORMAL_TRAFFIC_RATIO` | `0.80` | share of normal requests outside a flood |
| `WAF_FALSE_NEGATIVE_RATE` | `0.02` | miss rate for high severity; half for critical, double for medium |
| `DDOS_FALSE_NEGATIVE_RATE` | `0.10` | miss rate for the flood |
| `AWS_RATIO`, `AZURE_RATIO`, `GCP_RATIO` | `6`, `1`, `3` | split over the WAFs |
| `WEB_UI_PORT` | `9873` | port of the start/stop page |

Try `WAF_FALSE_NEGATIVE_RATE=0.2`: check 1P should fail, because it expects more than 90% blocked. This was not run.

### If something is missing

**No data at all.** Traffic starts only after step 4's second command. Then look at
`docker compose --env-file ../../_base/.env logs waf-generator`: `401` means the ingestion key is wrong, a closed
connection usually means no HyperDX user exists yet. After changing the key, run `./start.sh` again and
start the traffic.

**Check 3P fails.** No flood has happened yet, or it began before you started. Wait 5 minutes.

#### Port 4318 is taken

If another collector on your machine already uses 4317/4318, publish `_base`'s on other ports with a
Compose override file, and tell the generator where they are:

```bash
OTLP_HTTP_ENDPOINT=http://host.docker.internal:24318 ./start.sh
```

### Stop

```bash
curl -X POST http://localhost:9873/api/stop   # traffic only
./stop.sh                                     # the containers; the data stays in _base
cd ../../_base && docker compose down         # add -v to delete the data too
```

### Optional: ClickHouse Cloud

**Not run.** The generator does not change; you run the collector, and it writes to your service. The
steps are the same as in the shop workshop's
[Cloud section](../o11y-vector-ai/README.md#optional-clickhouse-cloud), with `./start.sh` in place of
`./start-demo.sh`. At the default rate the generator sends several hundred spans a second to a billed
service, so stop it when you are done, remove the collector and drop the database.

### Where the older version went

The earlier README (1,474 lines) and its SQL files are kept at the
[`pre-split-2026-10` tag](https://github.com/litkhai/clickhouse-hols/tree/pre-split-2026-10/workshop/observability-waf).
Do not copy queries from there: many use columns that `otel_traces` does not have. The versions in
`queries/` were run.

### License

[MIT](../../LICENSE), same as the rest of the repository.

## 한국어

생성기가 웹 애플리케이션 방화벽(WAF) 세 개 뒤에 있는 리테일 플랫폼을 흉내 냅니다. WAF의 이름은 AWS WAF, Azure WAF,
GCP Cloud Armor에서 따왔습니다. WAF와 백엔드 서비스 20개의 트레이스, 로그, 메트릭이 로컬
ClickStack([`_base/`](../../_base/))에 쌓입니다. 보안이나 플랫폼 당직자가 가장 먼저 던질 만한 질문 네 가지에 답해 봅니다.

> **검증 환경:** ClickHouse 26.8.7.19, ClickStack/HyperDX 2.39.1(`_base/`의 로컬 all-in-one), 2026-12-25:
> `bin/check.sh` 9개 중 9개 통과, 출력은 [`results/check.txt`](results/check.txt). 이 실행에서는 OTLP를 다른
> 호스트 포트로 열었습니다([4318 포트를 이미 쓰고 있을 때](#4318-포트를-이미-쓰고-있을-때)).
> [ClickHouse Cloud](#선택-clickhouse-cloud) 부분은 실행하지 않았습니다.

| # | 질문 | 보는 곳 |
|---|---|---|
| [1](#1-어떤-공격이-들어왔고-막았나) | 어떤 공격이 들어왔고, 막았나? | 트레이스 검색 |
| [2](#2-waf를-통과한-공격은-어디까지-갔나) | WAF를 통과한 공격은 어디까지 갔나? | 트레이스 하나 |
| [3](#3-누가-요청을-쏟아붓고-있나) | 누가 요청을 쏟아붓고 있나? | 검색 히스토그램 |
| [4](#4-analytics-service에-의존하는-서비스는) | `analytics-service`에 의존하는 서비스는? | Service Map |

### 무엇을 흉내 내나

클라우드 계정도, 실제 WAF나 백엔드도 쓰지 않습니다. 텔레메트리는 모두 Python 프로세스 하나가 만듭니다. 공격 이름,
스팬 구조, 서비스 호출 관계는 실제 환경의 형태를 따르지만, 백엔드가 하는 일이 없으므로 소요 시간에는 의미가
없습니다. 여기서는 구조와 건수를 보고, 지연 시간은 [쇼핑몰 워크숍](../o11y-vector-ai/)에서 보세요.

요청 하나가 트레이스 하나입니다.

```
waf.request                      Server    client.ip, http.url, waf.is_attack
├── waf.inspection               Internal  waf.attack_name, waf.severity, waf.owasp_id, waf.matched_rule
├── waf.decision                 Internal  waf.action = allow | block
└── <백엔드>                     Client    허용된 요청만
    └── HTTP <메서드>            Server    ServiceName은 해당 백엔드
        └── <다음 백엔드> ...    Client    30% 확률로 한두 번 호출
```

| 트래픽 | 비중과 시점 | WAF가 놓치는 비율 |
|---|---|---|
| 정상 요청 | 80% | 차단되지 않음 |
| 공격 10종 | 20% | 심각도 critical 1%, high 2%, medium 4% |
| 주소 5개에서 오는 대량 요청 | 5분마다 30초 동안 요청의 30% | 10% |

- 요청은 `aws-waf`, `azure-waf`, `gcp-cloud-armor`에 6 : 1 : 3으로 나뉩니다.
- `waf.owasp_id`의 값은 [OWASP Top 10 2021년판](https://owasp.org/Top10/2021/)의 번호입니다.
- 로그: `WAF request received`, `Threat detected: …`, `Request blocked`, `FALSE NEGATIVE: …`. 모두 트레이스 ID가 있습니다.
- 메트릭: `waf.requests.total`, `waf.requests.blocked`, `waf.response.time`.

### 시작하기

Compose가 포함된 Docker, `curl`, 여유 메모리 약 2GB가 필요합니다. 이 `_base`에서 쇼핑몰 워크숍을 이미 했다면 빈
상태로 다시 시작하세요(`docker compose down -v`, 데이터가 지워집니다). 두 워크숍에 모두 `payment-service`와
`inventory-service`가 있습니다.

**1.** ClickStack을 시작합니다.

```bash
cd _base
cp .env.example .env && chmod 600 .env
docker compose up -d
```

**2.** http://localhost:8080 을 열고 첫 사용자를 만듭니다. 사용자가 생기기 전에는 컬렉터가 OTLP를 받지 않습니다.

**3.** **Team Settings → API Keys → Ingestion API Key** 값을 `_base/.env`의 `HYPERDX_INGESTION_KEY=`에 넣습니다.

**4.** 생성기를 띄운 뒤 트래픽을 시작합니다. http://localhost:9873 의 **Start Generation** 버튼을 눌러도 됩니다.

```bash
cd ../workshops/observability-waf
./start.sh
curl -X POST http://localhost:9873/api/start
```

**5.** 대량 요청이 한 번은 들어가도록 6분 이상 기다린 뒤 검증 스크립트를 실행합니다.

```bash
bin/check.sh
```

아래 쿼리는 모두 파일로 들어 있습니다. `bin/sql.sh queries/<파일>`로 `_base/.env`에 적힌 ClickHouse에서
실행합니다. 결과 표는 검증 실행에서 나온 값([`results/queries.txt`](results/queries.txt))이므로 건수는 실행할
때마다 다릅니다.

### 1. 어떤 공격이 들어왔고, 막았나

**실행**

```bash
bin/sql.sh queries/s1-attacks.sql
```

```
┌─attack────────────────────────────┬─owasp_2021─┬─severity─┬─requests─┬─blocked─┬─block_pct─┐
│                                   │            │          │    31410 │       0 │         0 │
│ DDoS Attack                       │ N/A        │ critical │      832 │     752 │      90.4 │
│ Local File Inclusion              │ A03:2021   │ high     │      817 │     792 │      96.9 │
│ Remote Code Execution             │ A03:2021   │ critical │      813 │     805 │        99 │
│ SQL Injection                     │ A03:2021   │ high     │      807 │     790 │      97.9 │
│ LDAP Injection                    │ A03:2021   │ medium   │      805 │     769 │      95.5 │
│ Server-Side Request Forgery       │ A10:2021   │ high     │      789 │     769 │      97.5 │
│ XML External Entity (XXE)         │ A05:2021   │ high     │      781 │     764 │      97.8 │
│ Command Injection                 │ A03:2021   │ critical │      763 │     754 │      98.8 │
│ Cross-Site Request Forgery (CSRF) │ A01:2021   │ medium   │      762 │     726 │      95.3 │
│ Path Traversal                    │ A01:2021   │ high     │      753 │     740 │      98.3 │
│ Cross-Site Scripting (XSS)        │ A03:2021   │ high     │      748 │     741 │      99.1 │
└───────────────────────────────────┴────────────┴──────────┴──────────┴─────────┴───────────┘
```

**HyperDX에서**: **Search**에서 소스를 **Traces**로 고르고, 필터를 SQL로 바꿔
`SpanName = 'waf.inspection' AND SpanAttributes['waf.attack_name'] != ''`를 입력합니다. 표에서 공격 이름을 보려면
**SELECT**에 `SpanAttributes['waf.attack_name'] AS attack`을 추가합니다.

![탐지된 공격의 이름, 심각도, 규칙이 나온 검색 결과. 히스토그램은 대량 요청 구간에서 솟아 있다](images/attacks-search.webp)

**트레이스로 묶는 이유**: 공격 정보는 `waf.inspection`에, 판정은 `waf.decision`에 있어서 `otel_traces`에서는 서로 다른
행입니다. 한 행에서 둘을 함께 찾는 필터는 아무것도 찾지 못합니다. 그래서 트레이스마다 한 행으로 먼저 모읍니다.

```sql
SELECT
    TraceId,
    anyIf(SpanAttributes['waf.attack_name'], SpanName = 'waf.inspection') AS attack,
    anyIf(SpanAttributes['waf.action'], SpanName = 'waf.decision') AS action
FROM otel_traces
WHERE SpanName IN ('waf.inspection', 'waf.decision')
GROUP BY TraceId
```

공격 이름이 빈 행은 정상 트래픽입니다. 차단율이 가장 낮은 것은 대량 요청과 심각도가 medium인 공격 두 가지로, 설정한
그대로입니다. 종류마다 요청이 수백 건이므로 1~2%p 차이는 우연으로 봐야 합니다.

**검증**: 공격 요청의 90% 넘게 차단됩니다(1P). 정상 요청은 하나도 차단되지 않습니다(1N).

### 2. WAF를 통과한 공격은 어디까지 갔나

**실행**

```bash
bin/sql.sh queries/s2-missed.sql
```

```
┌─attack────────────────────────────┬─missed_requests─┬─services_reached─┬─most_often─────────────────────────────────────────────┐
│ DDoS Attack                       │              80 │               20 │ product-service, auth-service, inventory-service       │
│ Cross-Site Request Forgery (CSRF) │              36 │               19 │ notification-service, user-service, product-service    │
│ LDAP Injection                    │              36 │               18 │ shipping-service, user-service, product-service        │
│ Local File Inclusion              │              24 │               18 │ product-service, inventory-service, warehouse-service  │
│ Server-Side Request Forgery       │              20 │               14 │ product-service, notification-service, payment-service │
│ XML External Entity (XXE)         │              17 │               16 │ inventory-service, analytics-service, payment-service  │
│ SQL Injection                     │              17 │               12 │ ml-service, shipping-service, user-service             │
│ Path Traversal                    │              13 │               11 │ notification-service, product-service, cache-service   │
│ Command Injection                 │               9 │               13 │ inventory-service, notification-service, order-service │
│ Remote Code Execution             │               8 │                8 │ payment-service, product-service, notification-service │
│ Cross-Site Scripting (XSS)        │               7 │                7 │ order-service, audit-service, shipping-service         │
└───────────────────────────────────┴─────────────────┴──────────────────┴────────────────────────────────────────────────────────┘
```

**HyperDX에서**: **Search**, 소스 **Traces**, SQL 필터 `SpanAttributes['security.false_negative'] = 'true'`로 검색해 행
하나를 엽니다.

![WAF가 놓친 공격의 트레이스. WAF에서 백엔드 서비스까지 이어진다](images/missed-attack-trace.webp)

**트레이스가 필요한 이유**: WAF 로그는 판정에서 끝납니다. 트레이스는 백엔드까지 이어지므로, 그 요청을 처리한 서비스가
뒤에서 호출된 것까지 모두 나옵니다. 먼저 점검할 서비스가 바로 이 목록입니다.

**실제 WAF는 알려 주지 못하는 것**: `security.false_negative`가 있는 이유는 어떤 요청이 공격인지 생성기가 알고 있기
때문입니다. 실제 WAF는 자신이 놓친 요청을 표시하지 않습니다. 실제로는 백엔드의 흔적(예상치 못한 에러, `http.url`에 든
알려진 페이로드)에서 시작해 트레이스를 WAF 쪽으로 거슬러 올라갑니다. 조인은 같고 방향만 반대입니다.

**검증**: 놓친 공격에는 모두 백엔드 `Server` 스팬이 있습니다(2P). 차단된 트레이스에는 없습니다(2N).

### 3. 누가 요청을 쏟아붓고 있나

**실행**

```bash
bin/sql.sh queries/s3-flood.sql
```

```
┌──────────────minute─┬─source_ip────┬─requests─┬─blocked─┬─user_agent────────┐
│ 2026-12-25 13:01:00 │ 203.0.113.2  │      178 │     160 │ Mozilla/5.0 (Bot) │
│ 2026-12-25 13:01:00 │ 198.51.100.2 │      169 │     150 │ Mozilla/5.0 (Bot) │
│ 2026-12-25 13:01:00 │ 203.0.113.1  │      164 │     149 │ Mozilla/5.0 (Bot) │
│ 2026-12-25 13:01:00 │ 198.51.100.1 │      163 │     147 │ Mozilla/5.0 (Bot) │
│ 2026-12-25 13:01:00 │ 203.0.113.3  │      158 │     146 │ Mozilla/5.0 (Bot) │
└─────────────────────┴──────────────┴──────────┴─────────┴───────────────────┘
```

**HyperDX에서**: **Search**, 소스 **Traces**, SQL 필터 `SpanName = 'waf.request'`로 봅니다.

![전체 요청 히스토그램. 막대 높이는 일정하고 대량 요청 구간에서 빨간 부분만 커진다](images/flood-all-requests.webp)

이어서 쿼리에서 찾은 주소로 좁힙니다. 필터에 `AND SpanAttributes['client.ip'] IN (…)`을 덧붙입니다.

![주소 5개만 본 히스토그램. 30초 동안만 요청이 있고 앞뒤로는 없다](images/flood-five-sources.webp)

**전체 요청 수로는 보이지 않는 이유**: 생성기는 요청 속도를 일정하게 유지하므로 대량 요청이 다른 트래픽의 자리를
차지합니다. 막대 높이는 그대로이고 차단된(빨간) 비율만 늘어납니다. 눈에 띄는 것은 *출발지별* 요청 수입니다. 주소 5개는
1분에 150건 넘게 보내는데, 다른 주소는 한 건을 넘지 않습니다. 실제 트래픽에서는 둘 다 봐야 합니다.

대량 요청은 시계 기준 5분 구간의 60~90초에 들어옵니다(12:01:00~12:01:30, 12:06:00부터 30초, …). 이 주소들은
[문서용으로 예약된 대역](https://datatracker.ietf.org/doc/html/rfc5737)입니다. 나머지 클라이언트 주소는 임의로 만든
값이라 실제 주인이 있을 수 있으니, 조회하거나 차단하지 마세요.

**검증**: 1분에 50건을 넘는 주소는 정확히 그 5개입니다(3P). 다른 주소는 모두 5건 이하입니다(3N).

### 4. analytics-service에 의존하는 서비스는

점검하려고 `analytics-service`를 잠시 내려야 합니다. 영향을 받는 서비스는 어디일까요?

**실행**

```bash
bin/sql.sh queries/s4-dependents.sql
```

```
┌─caller──────────────────┬─callee────────────┬─calls─┬─traces─┐
│ pricing-service         │ analytics-service │   736 │    735 │
│ recommendation-service  │ analytics-service │   557 │    548 │
│ aws-waf                 │ analytics-service │   545 │    545 │
│ gcp-cloud-armor         │ analytics-service │   281 │    281 │
│ fraud-detection-service │ analytics-service │   279 │    279 │
│ azure-waf               │ analytics-service │    85 │     85 │
└─────────────────────────┴───────────────────┴───────┴────────┘
```

**HyperDX에서**: **Service Map**을 열고 **All Services**에서 `analytics-service`를 고릅니다. 필터가 없으면 노드가
23개라 알아보기 어렵습니다.

![analytics-service로 좁힌 서비스 맵. 호출하는 쪽이 여섯, 나가는 호출은 없다](images/analytics-dependents.webp)

**원리**: 서비스 맵은 `Server` 스팬을 부모인 `Client` 스팬과 조인하고, 쿼리도 똑같이 합니다. 백엔드 서비스 세 개가 이
서비스를 호출하고, WAF 세 개도 요청을 직접 보냅니다. 호출하는 쪽으로는 나타나지 않으므로 그 아래로 번질 영향은
없습니다.

여기 나온 것은 직접 호출하는 서비스뿐입니다. `product-service`는 `pricing-service`를 호출하므로 `analytics-service`에
간접으로 의존합니다. 한 단계 위를 보려면 맵에서 `pricing-service`를 고릅니다. 두 가지를 기억하세요. 서비스 맵은
기본으로 트레이스의 10%만 샘플링하고, 조회 기간에 쓰이지 않은 의존 관계는 맵에도 쿼리에도 나오지 않습니다.

**검증**: 호출하는 백엔드는 `fraud-detection-service`, `pricing-service`, `recommendation-service`입니다(4P).
`analytics-service`는 아무것도 호출하지 않습니다(4N).

### 설정

`./start.sh`를 실행하기 전에 셸에서 지정합니다.

| 변수 | 기본값 | |
|---|---|---|
| `EVENTS_PER_SECOND` | `100` | 목표치. 검증 실행에서는 약 87 |
| `NORMAL_TRAFFIC_RATIO` | `0.80` | 대량 요청 구간 밖에서 정상 요청의 비율 |
| `WAF_FALSE_NEGATIVE_RATE` | `0.02` | 심각도 high를 놓치는 비율. critical은 절반, medium은 두 배 |
| `DDOS_FALSE_NEGATIVE_RATE` | `0.10` | 대량 요청을 놓치는 비율 |
| `AWS_RATIO`, `AZURE_RATIO`, `GCP_RATIO` | `6`, `1`, `3` | WAF별 배분 |
| `WEB_UI_PORT` | `9873` | 시작/중지 페이지의 포트 |

`WAF_FALSE_NEGATIVE_RATE=0.2`로 바꿔 보세요. 1P는 차단율 90% 초과를 기대하므로 실패해야 합니다. 이 설정은 실행해
보지 않았습니다.

### 데이터가 보이지 않을 때

**데이터가 전혀 없습니다.** 4단계의 두 번째 명령까지 실행해야 트래픽이 시작됩니다. 그다음
`docker compose --env-file ../../_base/.env logs waf-generator`를 봅니다. `401`이면 수집 키가 틀린 것이고, 연결이 끊긴다면 대개
HyperDX 사용자를 아직 만들지 않은 것입니다. 키를 바꾼 뒤에는 `./start.sh`를 다시 실행하고 트래픽을 시작합니다.

**3P가 실패합니다.** 대량 요청이 아직 없었거나 시작하기 전에 지나갔습니다. 5분 더 기다립니다.

#### 4318 포트를 이미 쓰고 있을 때

이미 다른 컬렉터가 4317/4318을 쓰고 있다면 Compose 오버라이드 파일로 `_base`의 포트를 바꾸고, 생성기에 그 주소를
알려 줍니다.

```bash
OTLP_HTTP_ENDPOINT=http://host.docker.internal:24318 ./start.sh
```

### 종료

```bash
curl -X POST http://localhost:9873/api/stop   # 트래픽만 중지
./stop.sh                                     # 컨테이너 종료, 데이터는 _base에 남음
cd ../../_base && docker compose down         # 데이터까지 지우려면 -v 추가
```

### 선택: ClickHouse Cloud

**실행해 보지 않았습니다.** 생성기는 그대로 두고, 직접 띄운 컬렉터가 Cloud 서비스에 저장합니다. 순서는 쇼핑몰
워크숍의 [Cloud 부분](../o11y-vector-ai/README.md#선택-clickhouse-cloud)과 같고, `./start-demo.sh` 대신 `./start.sh`를
씁니다. 기본 설정이면 과금되는 서비스에 초당 수백 개의 스팬을 보냅니다. 끝나면 생성기를 멈추고, 컬렉터를 지우고,
데이터베이스를 삭제하세요.

### 이전 버전

이전 README(1,474줄)와 SQL 파일은
[`pre-split-2026-10` 태그](https://github.com/litkhai/clickhouse-hols/tree/pre-split-2026-10/workshop/observability-waf)에
있습니다. 그 쿼리는 복사해 쓰지 마세요. `otel_traces`에 없는 컬럼을 쓰는 것이 많습니다. `queries/`에 있는 쿼리는
직접 실행해 확인한 것입니다.

### 라이선스

[MIT](../../LICENSE). 저장소의 나머지와 같습니다.
