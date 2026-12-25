# ClickStack service map and trace walkthrough with a small shop

[English](#english) | [한국어](#한국어)

> **Related notes · 관련 글**: [HyperDX / ClickStack 소개](https://clickhouse.litkhai.dev/articles/clickstack/hyperdx-clickstack/)

## English

An online shop made of three Python services sends traces, logs and metrics to the local ClickStack
in [`_base/`](../../_base/). It has one slow dependency and two faults built in. Four scenarios find
them, each from a question to the query, the screen and the reason.

> **Verified on:** ClickHouse 26.8.7.19, ClickStack/HyperDX 2.39.1 (the local all-in-one in `_base/`), 2026-12-25:
> `bin/check.sh --restock`, 11 of 11, output in [`results/check.txt`](results/check.txt). OTLP was published
> on another host port for that run (see [Port 4318 is taken](#port-4318-is-taken)).
> The [ClickHouse Cloud](#optional-clickhouse-cloud) section was not run.

| # | Question | Where you look |
|---|---|---|
| [1](#1-which-service-calls-which) | Which service calls which? | Service Map |
| [2](#2-why-does-a-checkout-take-most-of-a-second) | Why does a checkout take most of a second? | one trace |
| [3](#3-why-do-half-of-the-add-to-cart-requests-fail) | Why do half of the add-to-cart requests fail? | error search, then a trace |
| [4](#4-why-did-payments-stop) | Why did payments stop, and why does payment-service say nothing about it? | error log, then its trace |

### What runs

```
data-generator ──HTTP──> sample-app ──HTTP──> inventory-service
(not instrumented)          │
                            └────────HTTP──> payment-service

the three services ──OTLP/HTTP──> _base: collector ──> ClickHouse <── HyperDX
```

| Compose service | `ServiceName` in the data | Sends |
|---|---|---|
| `sample-app` | `sample-ecommerce-app` | traces, logs, metrics |
| `inventory-service` | `inventory-service` | traces, its own spans `cache_lookup`, `database_query`, `database_transaction` |
| `payment-service` | `payment-service` | traces, its own spans `payment_gateway_call`, `fraud_check` |

The generator sends one request every 0.2 to 1 second: 50% `GET /products`, 30% `POST /cart/add` with a
random product id from 1 to 10, 20% `POST /checkout`. The database, cache and payment gateway are
`sleep` calls, so their durations are made up; the trace structure is real.

### Start

You need Docker with Compose, `curl` and about 2 GB of free memory.

**1.** Start ClickStack.

```bash
cd _base
cp .env.example .env && chmod 600 .env
docker compose up -d
```

**2.** Open http://localhost:8080 and create the first user. The collector does not accept OTLP before that.

**3.** Copy **Team Settings → API Keys → Ingestion API Key** into `HYPERDX_INGESTION_KEY=` in `_base/.env`.

**4.** Start the shop.

```bash
cd ../workshops/o11y-vector-ai
./start-demo.sh
```

**5.** Wait about 8 minutes, then run the checks. Scenarios 1 to 3 have data after two minutes; payments
stop (scenario 4) after about five.

```bash
bin/check.sh
```

Every query below is a file: `bin/sql.sh queries/<file>` runs it against the ClickHouse in `_base/.env`.
The tables come from the verified run ([`results/queries.txt`](results/queries.txt)); your counts will differ.

### 1. Which service calls which?

**Run**

```bash
bin/sql.sh queries/s1-service-map.sql
```

```
┌─caller───────────────┬─callee───────────────┬─calls─┬─server_errors─┬─p95_ms─┐
│                      │ sample-ecommerce-app │   727 │           203 │    157 │
│ sample-ecommerce-app │ inventory-service    │   695 │             0 │    146 │
│ sample-ecommerce-app │ payment-service      │    29 │             3 │    973 │
└──────────────────────┴──────────────────────┴───────┴───────────────┴────────┘
```

**In HyperDX**: open **Service Map**.

![Service map with the shop calling inventory-service and payment-service, the shop and payment-service in red](images/service-map.webp)

**Why it works**: an outgoing HTTP call is a `Client` span in the caller. The callee's `Server` span has
that span as its parent. Joining the two gives an edge:

```sql
FROM otel_traces AS s
LEFT JOIN otel_traces AS c
    ON c.TraceId = s.TraceId AND c.SpanId = s.ParentSpanId AND c.SpanKind = 'Client'
WHERE s.SpanKind = 'Server'
```

The empty `caller` is the generator, which sends no spans. The map samples 10% of traces by default, so
its counts are estimates and a rare edge can be missing; the **Sampling** slider changes that.

**Read the colours with care.** A node is red when its `Server` spans have status `Error`.
`payment-service` is red because 5% of gateway calls time out at random (a 500); that is background noise.
`inventory-service` is grey here, yet scenarios 3 and 4 both end in it. It answers 404 and 400, and by the
OpenTelemetry HTTP conventions a 4xx leaves the server span's status unset.

**Check**: the shop calls the two services (1P); neither of them calls anything (1N).

### 2. Why does a checkout take most of a second?

**Run**

```bash
bin/sql.sh queries/s2-slow-checkout.sql
```

```
┌─service──────────────┬─span────────────────────────┬─spans─┬─avg_ms─┬─pct_of_checkout─┐
│ sample-ecommerce-app │ checkout                    │    29 │    860 │             100 │
│ sample-ecommerce-app │ POST /checkout              │    29 │    863 │             100 │
│ sample-ecommerce-app │ POST                        │    58 │    429 │              99 │
│ sample-ecommerce-app │ process_payment_request     │    29 │    755 │              88 │
│ payment-service      │ POST /process               │    29 │    752 │              87 │
│ payment-service      │ process_payment_transaction │    29 │    749 │              87 │
│ payment-service      │ payment_gateway_call        │    29 │    577 │              67 │
│ payment-service      │ fraud_check                 │    26 │    191 │              20 │
│ inventory-service    │ database_transaction        │    29 │    100 │              12 │
│ inventory-service    │ reserve_inventory           │    29 │    101 │              12 │
│ inventory-service    │ POST /reserve               │    29 │    102 │              12 │
│ sample-ecommerce-app │ reserve_inventory           │    29 │    104 │              12 │
└──────────────────────┴─────────────────────────────┴───────┴────────┴─────────────────┘
```

**In HyperDX**: **Search**, source **Traces**, switch the filter to SQL, enter
`SpanName = 'payment_gateway_call'` and open a row.

![Trace of one checkout with payment_gateway_call as the longest bar at the bottom of the call chain](images/slow-checkout-trace.webp)

**Why**: start at the top and follow the longest child each time. `checkout`, `process_payment_request`,
`POST /process` and `process_payment_transaction` are all long, but only because they wait for the next
one. The first span with no long child is `payment_gateway_call`. Shares in the table overlap for the
same reason: a parent's duration contains its children's.

`fraud_check` starts after the gateway call ends. The two are independent here, so running them in
parallel would save the shorter one's time; reserving stock first would still come before both.

**Check**: `payment_gateway_call` is more than half of the checkouts' time (2P); `GET /products` traces
have no payment span (2N).

### 3. Why do half of the add-to-cart requests fail?

**Run**

```bash
bin/sql.sh queries/s3-failed-cart.sql
```

```
┌─product_id─┬─requests─┬─failed_503─┬─reason_in_inventory─┐
│          1 │       22 │          0 │                     │
│          2 │       20 │          0 │                     │
│          3 │       22 │          0 │                     │
│          4 │       20 │          0 │                     │
│          5 │       19 │          0 │                     │
│          6 │       16 │         16 │ Product not found   │
│          7 │       29 │         29 │ Product not found   │
│          8 │       28 │         28 │ Product not found   │
│          9 │       27 │         27 │ Product not found   │
│         10 │       23 │         23 │ Product not found   │
└────────────┴──────────┴────────────┴─────────────────────┘
```

**In HyperDX**: **Search**, source **Traces**, SQL filter
`SpanName = 'add_to_cart' AND StatusCode = 'Error'`, open a row.

![Trace of a failed add-to-cart request, red from the shop down to check_product_availability in inventory-service](images/failed-cart-trace.webp)

**Why**: the client gets `503 Inventory service unavailable`, which points at an outage. The trace says
otherwise. `inventory-service` answered quickly, and its `check_product_availability` span has status
`Error` with the message `Product not found`. The generator asks for products 1 to 10 and the inventory
has 1 to 5. The shop turns every failed call into a 503, including a 404.

The fix belongs in the shop: pass the 404 on, and keep 503 for calls that got no answer.

**Check**: all requests for products 6 to 10 fail with 503 (3P); none for 1 to 5 do (3N).

### 4. Why did payments stop?

After about five minutes there are no more payments, and `payment-service` reports nothing, not even its
usual errors.

**Run**

```bash
bin/sql.sh queries/s4a-payments-per-minute.sql
bin/sql.sh queries/s4b-log-to-trace.sql
```

```
┌──────────────minute─┬─payments─┬─out_of_stock─┐
│ 2026-12-25 13:06:00 │        0 │            0 │
│ 2026-12-25 13:07:00 │        7 │            0 │
│ 2026-12-25 13:08:00 │        9 │            0 │
│ 2026-12-25 13:09:00 │        5 │            0 │
│ 2026-12-25 13:10:00 │        7 │            0 │
│ 2026-12-25 13:11:00 │        1 │           20 │
│ 2026-12-25 13:12:00 │        0 │           18 │
│ 2026-12-25 13:13:00 │        0 │           12 │
│ 2026-12-25 13:14:00 │        0 │           14 │
│ 2026-12-25 13:15:00 │        0 │           13 │
└─────────────────────┴──────────┴──────────────┘

┌──────────────────────────time─┬─shop_log───────────────────────────────────────────────────┬─failed_in─────────┬─cause──────────────┬─product─┬─quantity─┐
│ 2026-12-25 13:15:40.009022464 │ Failed to reserve inventory: 400 Client Error: Bad Request │ inventory-service │ Insufficient stock │ 1       │ 56       │
│ 2026-12-25 13:15:21.876662528 │ Failed to reserve inventory: 400 Client Error: Bad Request │ inventory-service │ Insufficient stock │ 1       │ 54       │
│ 2026-12-25 13:15:17.916457216 │ Failed to reserve inventory: 400 Client Error: Bad Request │ inventory-service │ Insufficient stock │ 1       │ 54       │
│ 2026-12-25 13:15:14.606941184 │ Failed to reserve inventory: 400 Client Error: Bad Request │ inventory-service │ Insufficient stock │ 1       │ 53       │
│ 2026-12-25 13:15:13.454828544 │ Failed to reserve inventory: 400 Client Error: Bad Request │ inventory-service │ Insufficient stock │ 1       │ 53       │
└───────────────────────────────┴────────────────────────────────────────────────────────────┴───────────────────┴────────────────────┴─────────┴──────────┘
```

**In HyperDX**: **Search**, source **Logs**, SQL filter `Body LIKE 'Failed to reserve inventory%'`. Open a
row and select **View Trace**.

![Error log in the shop with its trace id and the View Trace button](images/out-of-stock-log.webp)

![The trace behind that log, with reserve_inventory in inventory-service as the failing span and no payment-service span](images/out-of-stock-trace.webp)

**Why**: the log only says `400 Client Error`. Its `TraceId` leads to the span that failed,
`reserve_inventory` in `inventory-service`, with status message `Insufficient stock`. Every checkout
reserves product 1, whatever is in the cart (a simplification in `sample-app/main.py`), and only 50 units
exist. The checkout stops there, so `payment-service` is never called and has nothing to report. A
failed checkout also keeps its cart, so the next one asks for even more.

Only the shop sends logs; the other two write to stdout. The log-to-trace step is what gets you across
that gap.

**Fix**: stock and carts are in memory, so restart both services.

```bash
docker compose --env-file ../../_base/.env restart inventory-service sample-app
```

`bin/check.sh --restock` does the same and checks that payments come back within 90 seconds. They stop
again when the 50 units are gone.

**Check**: error logs lead to an `Insufficient stock` span (4P); those traces have no payment span (4N);
payments resume after the restart (4F).

### Checks

```bash
bin/check.sh              # 10 checks, on the last hour of data
bin/check.sh --restock    # 11, with scenario 4's fix
```

Each scenario has a positive check (P), what should be there, and a negative one (N), what should not.
4P fails if you run it before payments have stopped.

### If something is missing

**No data at all.** `docker compose --env-file ../../_base/.env logs sample-app` shows export errors. `401` means the
ingestion key is wrong; a closed connection usually means no HyperDX user exists yet. After changing
the key, run `./start-demo.sh` again.

#### Port 4318 is taken

If another collector on your machine already uses 4317/4318, publish `_base`'s on other ports with a
Compose override file, and tell the shop where they are:

```bash
OTLP_HTTP_ENDPOINT=http://host.docker.internal:24318 ./start-demo.sh
```

**The service map is empty.** Check `SELECT DISTINCT SpanKind FROM otel_traces`. ClickStack's collector
writes `Client` and `Server`. Collector-contrib builds before 0.109.0 wrote `SPAN_KIND_CLIENT`
([change](https://github.com/open-telemetry/opentelemetry-collector-contrib/pull/34799)). HyperDX 2.39.1
accepts both (read from its source), so the views and `replaceAll` expressions in the older version
of this workshop are no longer needed.

### Stop

```bash
./stop-demo.sh                          # the shop; its data stays in _base
cd ../../_base && docker compose down   # add -v to delete the data too
```

Use a fresh `_base` before the [WAF workshop](../observability-waf/): both have a `payment-service` and an
`inventory-service`, and they would mix on the service map.

### Optional: ClickHouse Cloud

**Not run.** Put together from the ClickStack
[collector docs](https://clickhouse.com/docs/clickstack/ingesting-data/opentelemetry) and the image's
configuration. The shop does not change; you run the collector, and it writes to your service.

**1.** In `_base/.env`, set `CH_URL` (`https://…:8443`), `CH_USER`, `CH_PASSWORD` and `CH_DATABASE`, a database
of your own ([`_base/sql/00-database.sql`](../../_base/sql/00-database.sql)). Set
`HYPERDX_INGESTION_KEY` to a long random string.

**2.** Start a collector that expects that string as its token.

```bash
set -a; . ../../_base/.env; set +a
docker run -d --name clickstack-cloud-collector -p 4318:4318 \
  -e CLICKHOUSE_ENDPOINT="$CH_URL" -e CLICKHOUSE_USER="$CH_USER" \
  -e CLICKHOUSE_PASSWORD="$CH_PASSWORD" \
  -e HYPERDX_OTEL_EXPORTER_CLICKHOUSE_DATABASE="$CH_DATABASE" \
  -e OTLP_AUTH_TOKEN="$HYPERDX_INGESTION_KEY" \
  clickhouse/clickstack-otel-collector:2.39.1
```

**3.** `./start-demo.sh`, then use ClickStack in the Cloud console with sources on that database.

This writes to a billed service. Afterwards, remove the collector and drop the database.

### Where the older version went

This page replaces twelve documents, most of them notes on one service-map problem that current versions
do not have. They are kept at the
[`pre-split-2026-10` tag](https://github.com/litkhai/clickhouse-hols/tree/pre-split-2026-10/workshop/o11y-vector-ai).
The directory name is kept for existing links; the workshop uses neither Vector nor AI.

### License

[MIT](../../LICENSE), same as the rest of the repository.

## 한국어

Python 서비스 세 개로 된 온라인 쇼핑몰이 트레이스, 로그, 메트릭을 로컬 ClickStack([`_base/`](../../_base/))으로
보냅니다. 느린 의존성 하나와 장애 두 가지를 미리 넣어 두었습니다. 네 가지 시나리오에서 질문을 던지고, 쿼리와
화면으로 확인하고, 원인을 찾습니다.

> **검증 환경:** ClickHouse 26.8.7.19, ClickStack/HyperDX 2.39.1(`_base/`의 로컬 all-in-one), 2026-12-25:
> `bin/check.sh --restock` 11개 중 11개 통과, 출력은 [`results/check.txt`](results/check.txt). 이 실행에서는
> OTLP를 다른 호스트 포트로 열었습니다([4318 포트를 이미 쓰고 있을 때](#4318-포트를-이미-쓰고-있을-때)).
> [ClickHouse Cloud](#선택-clickhouse-cloud) 부분은 실행하지 않았습니다.

| # | 질문 | 보는 곳 |
|---|---|---|
| [1](#1-어느-서비스가-어느-서비스를-호출하나) | 어느 서비스가 어느 서비스를 호출하나? | Service Map |
| [2](#2-결제에-왜-1초-가까이-걸리나) | 결제에 왜 1초 가까이 걸리나? | 트레이스 하나 |
| [3](#3-장바구니-담기는-왜-절반이-실패하나) | 장바구니 담기는 왜 절반이 실패하나? | 에러 검색 → 트레이스 |
| [4](#4-결제가-왜-멈췄나) | 결제가 왜 멈췄고, payment-service에는 왜 기록이 없나? | 에러 로그 → 트레이스 |

### 구성

```
data-generator ──HTTP──> sample-app ──HTTP──> inventory-service
(계측하지 않음)             │
                            └────────HTTP──> payment-service

세 서비스 ──OTLP/HTTP──> _base: 컬렉터 ──> ClickHouse <── HyperDX
```

| Compose 서비스 | 데이터의 `ServiceName` | 보내는 것 |
|---|---|---|
| `sample-app` | `sample-ecommerce-app` | 트레이스, 로그, 메트릭 |
| `inventory-service` | `inventory-service` | 트레이스. 직접 만든 스팬은 `cache_lookup`, `database_query`, `database_transaction` |
| `payment-service` | `payment-service` | 트레이스. 직접 만든 스팬은 `payment_gateway_call`, `fraud_check` |

생성기는 0.2~1초마다 요청을 하나씩 보냅니다. 50%는 `GET /products`, 30%는 1~10번 중 임의의 상품을 담는
`POST /cart/add`, 20%는 `POST /checkout`입니다. 데이터베이스, 캐시, 결제 게이트웨이는 `sleep`으로 흉내 낸
것이라 소요 시간은 가상의 값이지만, 트레이스 구조는 실제 호출 그대로입니다.

### 시작하기

Compose가 포함된 Docker, `curl`, 여유 메모리 약 2GB가 필요합니다.

**1.** ClickStack을 시작합니다.

```bash
cd _base
cp .env.example .env && chmod 600 .env
docker compose up -d
```

**2.** http://localhost:8080 을 열고 첫 사용자를 만듭니다. 사용자가 생기기 전에는 컬렉터가 OTLP를 받지 않습니다.

**3.** **Team Settings → API Keys → Ingestion API Key** 값을 `_base/.env`의 `HYPERDX_INGESTION_KEY=`에 넣습니다.

**4.** 쇼핑몰을 시작합니다.

```bash
cd ../workshops/o11y-vector-ai
./start-demo.sh
```

**5.** 8분쯤 기다린 뒤 검증 스크립트를 실행합니다. 시나리오 1~3은 2분이면 볼 수 있고, 결제가 멈추는 시나리오 4는
5분쯤 걸립니다.

```bash
bin/check.sh
```

아래 쿼리는 모두 파일로 들어 있습니다. `bin/sql.sh queries/<파일>`로 `_base/.env`에 적힌 ClickHouse에서
실행합니다. 결과 표는 검증 실행에서 나온 값([`results/queries.txt`](results/queries.txt))이므로 건수는 실행할
때마다 다릅니다.

### 1. 어느 서비스가 어느 서비스를 호출하나

**실행**

```bash
bin/sql.sh queries/s1-service-map.sql
```

```
┌─caller───────────────┬─callee───────────────┬─calls─┬─server_errors─┬─p95_ms─┐
│                      │ sample-ecommerce-app │   727 │           203 │    157 │
│ sample-ecommerce-app │ inventory-service    │   695 │             0 │    146 │
│ sample-ecommerce-app │ payment-service      │    29 │             3 │    973 │
└──────────────────────┴──────────────────────┴───────┴───────────────┴────────┘
```

**HyperDX에서**: **Service Map**을 엽니다.

![쇼핑몰이 inventory-service와 payment-service를 호출하는 서비스 맵. 쇼핑몰과 payment-service가 빨간색](images/service-map.webp)

**원리**: 밖으로 나가는 HTTP 호출은 호출하는 쪽에 `Client` 스팬으로 남고, 호출받은 쪽의 `Server` 스팬은 그
스팬을 부모로 가집니다. 둘을 조인하면 서비스 사이의 연결선이 나옵니다.

```sql
FROM otel_traces AS s
LEFT JOIN otel_traces AS c
    ON c.TraceId = s.TraceId AND c.SpanId = s.ParentSpanId AND c.SpanKind = 'Client'
WHERE s.SpanKind = 'Server'
```

`caller`가 빈 행은 스팬을 보내지 않는 생성기입니다. 서비스 맵은 기본으로 트레이스의 10%만 샘플링하므로 건수는
추정치이고, 드문 호출은 빠질 수 있습니다. **Sampling** 슬라이더로 비율을 바꿉니다.

**색은 주의해서 읽어야 합니다.** 노드는 `Server` 스팬의 상태가 `Error`일 때 빨갛게 표시됩니다.
`payment-service`가 빨간 것은 게이트웨이 호출의 5%가 무작위로 시간 초과(500)되기 때문이며, 늘 있는 잡음입니다. 그림에서
`inventory-service`는 회색이지만, 시나리오 3과 4의 원인은 모두 이 서비스에 있습니다. 이 서비스는 404와 400으로
응답하는데, OpenTelemetry HTTP 규약에서는 4xx 응답일 때 서버 스팬의 상태를 설정하지 않습니다.

**검증**: 쇼핑몰이 두 서비스를 호출합니다(1P). 두 서비스는 아무것도 호출하지 않습니다(1N).

### 2. 결제에 왜 1초 가까이 걸리나

**실행**

```bash
bin/sql.sh queries/s2-slow-checkout.sql
```

```
┌─service──────────────┬─span────────────────────────┬─spans─┬─avg_ms─┬─pct_of_checkout─┐
│ sample-ecommerce-app │ checkout                    │    29 │    860 │             100 │
│ sample-ecommerce-app │ POST /checkout              │    29 │    863 │             100 │
│ sample-ecommerce-app │ POST                        │    58 │    429 │              99 │
│ sample-ecommerce-app │ process_payment_request     │    29 │    755 │              88 │
│ payment-service      │ POST /process               │    29 │    752 │              87 │
│ payment-service      │ process_payment_transaction │    29 │    749 │              87 │
│ payment-service      │ payment_gateway_call        │    29 │    577 │              67 │
│ payment-service      │ fraud_check                 │    26 │    191 │              20 │
│ inventory-service    │ database_transaction        │    29 │    100 │              12 │
│ inventory-service    │ reserve_inventory           │    29 │    101 │              12 │
│ inventory-service    │ POST /reserve               │    29 │    102 │              12 │
│ sample-ecommerce-app │ reserve_inventory           │    29 │    104 │              12 │
└──────────────────────┴─────────────────────────────┴───────┴────────┴─────────────────┘
```

**HyperDX에서**: **Search**에서 소스를 **Traces**로 고르고, 필터를 SQL로 바꿔
`SpanName = 'payment_gateway_call'`을 입력한 뒤 행 하나를 엽니다.

![결제 한 건의 트레이스. 호출 사슬 맨 아래의 payment_gateway_call 막대가 가장 길다](images/slow-checkout-trace.webp)

**원인**: 맨 위에서 시작해 가장 긴 자식 스팬을 따라 내려갑니다. `checkout`, `process_payment_request`,
`POST /process`, `process_payment_transaction`이 모두 길지만, 다음 단계를 기다리느라 길 뿐입니다. 긴 자식이 더
없는 첫 스팬이 `payment_gateway_call`입니다. 표의 비율을 더하면 100%가 넘는 것도 같은 이유입니다. 부모의 소요
시간에는 자식의 시간이 들어 있습니다.

`fraud_check`는 게이트웨이 호출이 끝난 뒤에 시작합니다. 여기서는 둘이 서로 의존하지 않으므로 동시에 실행하면
짧은 쪽만큼 시간이 줄어듭니다. 재고 예약은 그래도 둘보다 먼저 끝나야 합니다.

**검증**: `payment_gateway_call`이 결제 시간의 절반을 넘습니다(2P). `GET /products` 트레이스에는 결제 스팬이
없습니다(2N).

### 3. 장바구니 담기는 왜 절반이 실패하나

**실행**

```bash
bin/sql.sh queries/s3-failed-cart.sql
```

```
┌─product_id─┬─requests─┬─failed_503─┬─reason_in_inventory─┐
│          1 │       22 │          0 │                     │
│          2 │       20 │          0 │                     │
│          3 │       22 │          0 │                     │
│          4 │       20 │          0 │                     │
│          5 │       19 │          0 │                     │
│          6 │       16 │         16 │ Product not found   │
│          7 │       29 │         29 │ Product not found   │
│          8 │       28 │         28 │ Product not found   │
│          9 │       27 │         27 │ Product not found   │
│         10 │       23 │         23 │ Product not found   │
└────────────┴──────────┴────────────┴─────────────────────┘
```

**HyperDX에서**: **Search**, 소스 **Traces**, SQL 필터 `SpanName = 'add_to_cart' AND StatusCode = 'Error'`로
검색해 행 하나를 엽니다.

![실패한 장바구니 담기 트레이스. 쇼핑몰부터 inventory-service의 check_product_availability까지 빨간색](images/failed-cart-trace.webp)

**원인**: 클라이언트가 받는 응답은 `503 Inventory service unavailable`이라 재고 서비스가 죽은 것처럼 보입니다.
트레이스를 보면 다릅니다. `inventory-service`는 바로 응답했고, `check_product_availability` 스팬의 상태는
`Error`, 메시지는 `Product not found`입니다. 생성기는 1~10번 상품을 요청하는데 재고에는 1~5번만 있습니다.
쇼핑몰은 404를 포함해 실패한 호출을 모두 503으로 바꿔 응답합니다.

고칠 곳은 쇼핑몰입니다. 404는 그대로 전달하고, 503은 응답을 받지 못한 경우에만 써야 합니다.

**검증**: 6~10번 상품 요청은 모두 503으로 실패합니다(3P). 1~5번 상품 요청에는 503이 없습니다(3N).

### 4. 결제가 왜 멈췄나

5분쯤 지나면 결제가 더 이상 들어오지 않습니다. 그때부터 `payment-service`에는 평소에 있던 에러조차 남지 않습니다.

**실행**

```bash
bin/sql.sh queries/s4a-payments-per-minute.sql
bin/sql.sh queries/s4b-log-to-trace.sql
```

```
┌──────────────minute─┬─payments─┬─out_of_stock─┐
│ 2026-12-25 13:06:00 │        0 │            0 │
│ 2026-12-25 13:07:00 │        7 │            0 │
│ 2026-12-25 13:08:00 │        9 │            0 │
│ 2026-12-25 13:09:00 │        5 │            0 │
│ 2026-12-25 13:10:00 │        7 │            0 │
│ 2026-12-25 13:11:00 │        1 │           20 │
│ 2026-12-25 13:12:00 │        0 │           18 │
│ 2026-12-25 13:13:00 │        0 │           12 │
│ 2026-12-25 13:14:00 │        0 │           14 │
│ 2026-12-25 13:15:00 │        0 │           13 │
└─────────────────────┴──────────┴──────────────┘

┌──────────────────────────time─┬─shop_log───────────────────────────────────────────────────┬─failed_in─────────┬─cause──────────────┬─product─┬─quantity─┐
│ 2026-12-25 13:15:40.009022464 │ Failed to reserve inventory: 400 Client Error: Bad Request │ inventory-service │ Insufficient stock │ 1       │ 56       │
│ 2026-12-25 13:15:21.876662528 │ Failed to reserve inventory: 400 Client Error: Bad Request │ inventory-service │ Insufficient stock │ 1       │ 54       │
│ 2026-12-25 13:15:17.916457216 │ Failed to reserve inventory: 400 Client Error: Bad Request │ inventory-service │ Insufficient stock │ 1       │ 54       │
│ 2026-12-25 13:15:14.606941184 │ Failed to reserve inventory: 400 Client Error: Bad Request │ inventory-service │ Insufficient stock │ 1       │ 53       │
│ 2026-12-25 13:15:13.454828544 │ Failed to reserve inventory: 400 Client Error: Bad Request │ inventory-service │ Insufficient stock │ 1       │ 53       │
└───────────────────────────────┴────────────────────────────────────────────────────────────┴───────────────────┴────────────────────┴─────────┴──────────┘
```

**HyperDX에서**: **Search**, 소스 **Logs**, SQL 필터 `Body LIKE 'Failed to reserve inventory%'`로 검색합니다. 행을
열고 **View Trace**를 누릅니다.

![쇼핑몰의 에러 로그. 트레이스 ID와 View Trace 버튼이 보인다](images/out-of-stock-log.webp)

![그 로그의 트레이스. inventory-service의 reserve_inventory 스팬이 실패했고 payment-service 스팬은 없다](images/out-of-stock-trace.webp)

**원인**: 로그에는 `400 Client Error`만 남아 있습니다. 로그의 `TraceId`를 따라가면 실제로 실패한 스팬,
`inventory-service`의 `reserve_inventory`가 나오고 상태 메시지는 `Insufficient stock`입니다. 장바구니에 무엇이
있든 결제할 때는 항상 1번 상품을 예약하는데(`sample-app/main.py`에서 단순화한 부분), 재고는 50개뿐입니다. 결제
요청이 여기서 끝나므로 `payment-service`는 호출되지 않고, 남길 기록도 없습니다. 실패하면 장바구니가 비워지지
않아서 다음 요청은 더 많은 수량을 요구합니다.

로그를 보내는 서비스는 쇼핑몰뿐이고, 나머지 둘은 표준 출력에만 씁니다. 로그에서 트레이스로 넘어가야 이 빈틈을
건널 수 있습니다.

**조치**: 재고와 장바구니가 메모리에 있으므로 두 서비스를 함께 다시 시작합니다.

```bash
docker compose --env-file ../../_base/.env restart inventory-service sample-app
```

`bin/check.sh --restock`은 같은 재시작을 실행하고 90초 안에 결제가 다시 들어오는지 확인합니다. 50개가 다시
소진되면 결제도 다시 멈춥니다.

**검증**: 에러 로그가 `Insufficient stock` 스팬으로 이어집니다(4P). 그 트레이스에는 결제 스팬이 없습니다(4N).
재시작하면 결제가 다시 들어옵니다(4F).

### 검증 스크립트

```bash
bin/check.sh              # 최근 1시간 데이터로 10개 항목
bin/check.sh --restock    # 시나리오 4의 조치까지 11개 항목
```

시나리오마다 있어야 할 것을 보는 항목(P)과 없어야 할 것을 보는 항목(N)이 하나씩 있습니다. 결제가 멈추기 전에
실행하면 4P가 실패합니다.

### 데이터가 보이지 않을 때

**데이터가 전혀 없습니다.** `docker compose --env-file ../../_base/.env logs sample-app`에서 전송 에러를 봅니다. `401`이면 수집
키가 틀린 것이고, 연결이 끊긴다면 대개 HyperDX 사용자를 아직 만들지 않은 것입니다. 키를 바꾼 뒤에는
`./start-demo.sh`를 다시 실행합니다.

#### 4318 포트를 이미 쓰고 있을 때

이미 다른 컬렉터가 4317/4318을 쓰고 있다면 Compose 오버라이드 파일로 `_base`의 포트를 바꾸고, 쇼핑몰에 그 주소를
알려 줍니다.

```bash
OTLP_HTTP_ENDPOINT=http://host.docker.internal:24318 ./start-demo.sh
```

**서비스 맵이 비어 있습니다.** `SELECT DISTINCT SpanKind FROM otel_traces`를 확인합니다. ClickStack 컬렉터는
`Client`, `Server`로 저장합니다. 0.109.0 이전의 collector-contrib는 `SPAN_KIND_CLIENT`로 저장했습니다
([변경 내역](https://github.com/open-telemetry/opentelemetry-collector-contrib/pull/34799)). HyperDX 2.39.1은 두
표기를 모두 받으므로(소스 코드에서 확인) 이 워크숍의 예전 버전에 있던 뷰와 `replaceAll` 식은 더 이상 필요하지
않습니다.

### 종료

```bash
./stop-demo.sh                          # 쇼핑몰만 종료, 데이터는 _base에 남음
cd ../../_base && docker compose down   # 데이터까지 지우려면 -v 추가
```

[WAF 워크숍](../observability-waf/)을 하기 전에는 `_base`를 새로 만드세요. 두 워크숍에 모두 `payment-service`와
`inventory-service`가 있어 서비스 맵에서 섞입니다.

### 선택: ClickHouse Cloud

**실행해 보지 않았습니다.** ClickStack
[컬렉터 문서](https://clickhouse.com/docs/clickstack/ingesting-data/opentelemetry)와 이미지에 든 설정을 바탕으로
정리했습니다. 쇼핑몰은 그대로 두고, 직접 띄운 컬렉터가 Cloud 서비스에 저장합니다.

**1.** `_base/.env`에 `CH_URL`(`https://…:8443`), `CH_USER`, `CH_PASSWORD`, 그리고 전용 데이터베이스
([`_base/sql/00-database.sql`](../../_base/sql/00-database.sql))를 `CH_DATABASE`로 넣습니다.
`HYPERDX_INGESTION_KEY`에는 긴 임의 문자열을 넣습니다.

**2.** 그 문자열을 토큰으로 받는 컬렉터를 띄웁니다.

```bash
set -a; . ../../_base/.env; set +a
docker run -d --name clickstack-cloud-collector -p 4318:4318 \
  -e CLICKHOUSE_ENDPOINT="$CH_URL" -e CLICKHOUSE_USER="$CH_USER" \
  -e CLICKHOUSE_PASSWORD="$CH_PASSWORD" \
  -e HYPERDX_OTEL_EXPORTER_CLICKHOUSE_DATABASE="$CH_DATABASE" \
  -e OTLP_AUTH_TOKEN="$HYPERDX_INGESTION_KEY" \
  clickhouse/clickstack-otel-collector:2.39.1
```

**3.** `./start-demo.sh`를 실행하고, Cloud 콘솔의 ClickStack에서 그 데이터베이스를 소스로 지정해 봅니다.

과금되는 서비스에 데이터를 씁니다. 끝나면 컬렉터를 지우고 데이터베이스를 삭제하세요.

### 이전 버전

이 문서 하나가 이전 문서 12개를 대신합니다. 대부분은 서비스 맵 문제 하나를 다룬 메모였고, 지금 버전에는 그 문제가
없습니다. 원본은
[`pre-split-2026-10` 태그](https://github.com/litkhai/clickhouse-hols/tree/pre-split-2026-10/workshop/o11y-vector-ai)에
있습니다. 디렉터리 이름은 기존 링크 때문에 그대로 두었으며, 이 워크숍은 Vector도 AI도 쓰지 않습니다.

### 라이선스

[MIT](../../LICENSE). 저장소의 나머지와 같습니다.
