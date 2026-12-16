# Log stream fan-out: what 10x costs ClickHouse Cloud

[English](#english) | [한국어](#한국어)

## English

What does a log stream cost ClickHouse Cloud when it grows 10x? Two things grow, and this lab measures them apart:

1. **Ingest** — more rows, and more senders each sending small batches: more inserts, more parts, more merges.
2. **Reads** — the same dashboard and search queries over 1 h, 24 h, 7 d and 30 d windows, cold and warm.

### Conditions

- Target shape (1x): about 1,100 rows/s in total, 94% gateway access rows and 6% app rows; 17 senders, each flushing
  both tables every 2 s, so about 17 inserts/s with `async_insert=1`. 10x is 11,000 rows/s from 170 senders. This is a
  chosen target shape for the test, not a measurement of any system.
- Two tables in database `fanout`, `access_logs` (narrow rows) and `app_logs` (a JSON body of about 1.5 KB and three
  attributes), with the columns, `ORDER BY`, `PARTITION BY` and codecs of `labs/vector-gke-psc/sql/schema.sql`, TTL 35 days.
- All data is generated and invented: generic service names, `gw.example.test`, no real traffic.
- Senders are threads of `bin/fanout.py` (Python 3 standard library), one HTTP connection each, gzip bodies,
  `async_insert` and `wait_for_async_insert=1` as query settings, `log_comment='fanout:<run-id>'`. Each flush sends at
  least one row per table, so at very low rates the app share runs above its setting; the achieved rows/s is printed.
- CPU is user + system time from `ProfileEvents` divided by the window, as in `labs/vector-ingest-sizing`, and the whole
  server's cgroup CPU from `system.asynchronous_metric_log` (see Results for why both).
- Reads run on `fanout_hist`, filled server side by `bin/backfill.sh` (same two tables, `INSERT ... SELECT FROM numbers()`).
  The newest slice ends at the top of the hour the fill started, so the 1 h window sees a partial hour.

### Run

Credentials come from the environment only (`CH_HOST`, `CH_USER`, `CH_PASSWORD`; `CH_URL=http://...` for a local
server). The user must be allowed to set `log_comment` (not `readonly=1`); `SYSTEM DROP ... CACHE` is tried before each
cold pass and reported if refused. `CLUSTER` defaults to `default`; `CLUSTER=local` reads plain system tables on a single node.
Needs `python3` only.

```bash
cd labs/vector-fanout-scaling
bin/run_ingest.sh 1100 17 900 1        # 1x:  rows/s, senders, seconds, async_insert
bin/run_ingest.sh 11000 170 900 1      # 10x
bin/backfill.sh 30                     # 30 days at 95,000,000 rows/day; resumable (ANCHOR=<printed value> to continue)
bin/run_queries.sh 1h 24h 7d 30d       # five queries x windows x three passes, then the cost table
bin/analysts.py --run c10 --users 10 --secs 180 --windows 7d,30d   # 10 analysts at once
```

Local check (ClickHouse 26.x in Docker; the image needs `CLICKHOUSE_SKIP_USER_SETUP=1` for a passwordless `default`):

```bash
docker run -d --name ch-fanout -e CLICKHOUSE_SKIP_USER_SETUP=1 -p 18123:8123 clickhouse/clickhouse-server:26.8
export CH_URL=http://localhost:18123 CH_USER=default CH_PASSWORD= CLUSTER=local
bin/run_ingest.sh 200 5 60 1 && bin/backfill.sh 2 1000000 && bin/run_queries.sh 1h 24h
```

Files: `sql/01_schema.sql`, `sql/02_ingest_results.sql`, `sql/03_backfill.sql`, `sql/04_queries.sql`,
`bin/ch.py` (HTTP SQL runner, no client needed), `bin/analysts.py` (concurrent readers).

### Results

2026-12-16 (UTC), ClickHouse Cloud on AWS ap-northeast-2, Scale, 2 replicas × 16 GiB (4 vCPU each), ClickHouse
26.6.1.2708. One laptop sent over the internet. Raw output: `results/2026-12-16-ingest.txt` and
`results/2026-12-16-queries.txt`; console captures in `results/screens/`. Run at commit `96deab7` plus `bin/analysts.py`;
the sample API and service names changed afterwards (catalog, playback, recs → orders, checkout, inventory), not re-run.

**Ingest**, 15 minutes each. Server CPU is user + system time of the whole server (`CGroupUserTime` +
`CGroupSystemTime`), both replicas added; it matches the console chart.

| Run | rows/s | inserts/s | new parts | merges | server CPU (cores, of 8) |
|---|---|---|---|---|---|
| 1x, 17 senders | 1,060 | 16.4 | 2,932 | 587 | 0.40 |
| 10x rows, 17 senders | 9,469 | 14.6 | 7,057 | 1,368 | 0.71 |
| 10x rows, 170 senders | 9,706 | 150 | 3,424 | 727 | 0.85 |
| 10x rows, 170 senders, `async_insert=0` | 10,995 | 170 | 152,966 | 21,039 | 5.32 |

- With `async_insert=1` the sender stayed about 12% under 11,000 rows/s: each insert waits about 1 s for its flush.
- Compressed size: `access_logs` 17–19 B/row, `app_logs` about 700 B/row. Active parts stayed between 4 and 11.
- In the `async_insert=0` run each replica reached its 4 vCPU at p95, and the console logged "Cluster can not be scaled
  up" (maximum fixed at 16 GiB) and recommended 24 GiB / 6 vCPU per replica.
- `ProfileEvents` CPU (query, flush and merge threads only) reads 0.07, 0.26, 0.29 and 1.36 cores for the same runs. It
  leaves out the rest of the server, so size with the cgroup figure.

**Backfill**: 30 days × 95,000,000 rows = 2.85 billion rows, 156 GiB compressed (`access_logs` 18.3 B/row,
`app_logs` 693 B/row), 146–201 s per day of data.

**Single queries**, 1x data. Rows read, then duration and CPU seconds over the three passes (pass 1 cold).

| Query | 24 h | 7 d | 30 d |
|---|---|---|---|
| q1 count by time and status | 84 M; 0.5–2.7 s; 1.9–4.7 CPU-s | 620 M; 3.6–16 s; 14–30 | 2.67 B; 15–69 s; 58–126 |
| q3 p95 by API | 84 M; 0.9–2.3 s; 3.6–5.4 | 620 M; 6.8–19 s; 22–34 | 2.67 B; 27–52 s; 106–124 |
| q2 latest 5xx of one API | 8.7 M; 0.07–0.6 s | 63 M; 0.3–3.9 s | 272 M; 1.4–17 s |
| q4 rare word in the body | 7.3 GiB; 2–16 s | 42 GiB; 13–82 s | 66–74 GiB; 24–161 s |
| q5 attribute = value | 5.7 M; 0.3–2.0 s | 40 M; 0.4–6.9 s | 171 M; 1.3–26 s |

- 1 h returned no rows (the fill ended at 09:00 UTC and the queries ran from 10:30); 24 h covers about 22.5 hours.
- Peak memory per query was 100–720 MiB.

**Concurrent analysts** (`bin/analysts.py`): each picks q1–q5 and 7 d or 30 d at random, waits 2 s between queries,
for 180 s.

| Analysts | queries/s | 7 d p50 / p95 (s) | 30 d p50 / p95 (s) | CPU per replica (of 4) | errors |
|---|---|---|---|---|---|
| 1 | 0.02 | 67 (one query) | 30 / 74 | 1.1 / 1.1 | 0 |
| 5 | 0.09 | 4.9 / 24 | 104 / 112 | 3.9 / 1.5 | 0 |
| 10 | 0.18 | 29 / 81 | 91 / 134 | 3.8 / 3.9 | 0 |
| 20 | 0.17 | 55 / 149 | 165 / 256 | 3.9 / 3.6 | 0 |
| 40 | 0.13 | 12 / 255 | 35 / 240 | 3.9 / 3.5 | 22 client timeouts at 290 s |

The client figures leave out the 22 queries that timed out at 40 analysts; the server's `query_log` for that run gives
30 d p50 240 s and p95 357 s. Memory stayed under 3.8 GiB per replica. During these runs the console recommended
32 GiB / 8 vCPU per replica.

### Findings

1. With `async_insert=1`, 10x the rows cost about 2x the ingest CPU (0.40 → 0.85 cores), and 10x the senders did not
   add parts: the server joined the small inserts into fewer flushes (3,424 parts with 170 senders, 7,057 with 17).
2. Without it, the same 10x stream wrote one part per insert: 45x the parts, 29x the merges, 5.3 of 8 cores, and the
   service hit its configured maximum. Batching, not the row count, decided the ingest cost.
3. Read cost followed rows read: the aggregates took 22–64 CPU seconds per billion rows at 24 h, 7 d and 30 d, over all three passes. A 10x
   read estimate is that figure times the rows; it is an extrapolation, not a measurement.
4. Reads were bound by CPU, not memory: one aggregate used all 4 vCPU of a replica and under 1 GiB.
5. At 8 vCPU, 7 d and 30 d queries reached their highest throughput at about 10 analysts (0.18 queries/s); more
   analysts only made each query slower, and at 40 queries began to time out.
6. Rare-word search over a `tokenbf_v1` index read 42–74 GiB for 7–30 days, the heaviest query here. The managed
   ClickStack text index on `lower(Body)` was not tested in this lab.

### What this does not show

- A flat load: no daily peak. Real traffic can peak well above its average.
- Generated rows are about half the raw size of real gateway and app rows; CPU per row may be higher on real data.
- Reads ran on 1x density only. Every 10x read figure is extrapolated from rows read.
- No materialized views or rollups, and no text index on the body.

## 한국어

로그 스트림이 10배로 커지면 ClickHouse Cloud 비용이 어떻게 달라지는가. 커지는 두 가지를 따로 잰다.

1. **적재** — 행이 늘고, 작은 배치를 보내는 송신자가 늘어 insert, part, merge가 늘어난다.
2. **조회** — 같은 대시보드·검색 쿼리를 1시간, 24시간, 7일, 30일 범위로 콜드/웜 상태에서 실행한다.

### 조건

- 목표 형태(1x): 전체 약 1,100 rows/s, 게이트웨이 접근 로그 94%, 앱 로그 6%. 송신자 17개가 2초마다 두 테이블에
  flush하므로 `async_insert=1`로 초당 약 17회 insert. 10x는 송신자 170개, 11,000 rows/s. 시험용으로 정한 목표
  형태이며 어떤 시스템의 측정값도 아니다.
- `fanout` 데이터베이스의 두 테이블 `access_logs`(좁은 행), `app_logs`(약 1.5 KB JSON 본문, 속성 3개). 컬럼,
  `ORDER BY`, `PARTITION BY`, 코덱은 `labs/vector-gke-psc/sql/schema.sql`과 같고 TTL은 35일.
- 모든 데이터는 만들어낸 것이다. 일반적인 서비스 이름과 `gw.example.test`만 쓰고 실제 트래픽은 없다.
- 송신자는 `bin/fanout.py`(Python 3 표준 라이브러리)의 스레드이고 각자 HTTP 연결 하나, gzip 본문,
  쿼리 설정 `async_insert`와 `wait_for_async_insert=1`, `log_comment='fanout:<run-id>'`를 쓴다. flush마다 테이블당 최소
  1행을 보내므로 매우 낮은 속도에서는 앱 비율이 설정보다 높아진다. 달성한 rows/s를 출력한다.
- CPU는 `labs/vector-ingest-sizing`과 같이 `ProfileEvents`의 user + system 시간을 구간 길이로 나눈 값, 그리고
  `system.asynchronous_metric_log`의 서버 전체 cgroup CPU다(둘을 함께 보는 이유는 결과 절).
- 조회는 `bin/backfill.sh`가 서버 쪽에서 채운 `fanout_hist`(같은 두 테이블, `INSERT ... SELECT FROM numbers()`)에서
  실행한다. 가장 최근 구간은 채우기를 시작한 시각의 정시에서 끝나므로 1시간 범위는 일부만 채워져 있다.

### 실행

자격 증명은 환경 변수로만 받는다(`CH_HOST`, `CH_USER`, `CH_PASSWORD`, 로컬은 `CH_URL=http://...`). 사용자는
`log_comment`를 설정할 수 있어야 한다(`readonly=1` 불가). 콜드 패스 전에 `SYSTEM DROP ... CACHE`를 시도하고 거부되면
출력한다. `CLUSTER` 기본값은 `default`, `CLUSTER=local`은 단일 노드의 시스템 테이블을 그대로 읽는다. `python3`만 필요하다.

```bash
cd labs/vector-fanout-scaling
bin/run_ingest.sh 1100 17 900 1        # 1x:  rows/s, 송신자 수, 초, async_insert
bin/run_ingest.sh 11000 170 900 1      # 10x
bin/backfill.sh 30                     # 30일, 하루 95,000,000행. 이어 하기: ANCHOR=<출력된 값>
bin/run_queries.sh 1h 24h 7d 30d       # 쿼리 5개 x 범위 x 3회, 이어서 비용 표 출력
bin/analysts.py --run c10 --users 10 --secs 180 --windows 7d,30d   # 분석가 10명 동시
```

로컬 확인(Docker의 ClickHouse 26.x, 비밀번호 없는 `default`는 `CLICKHOUSE_SKIP_USER_SETUP=1` 필요)은 위 English 절의 명령을 쓴다.

### 결과

2026-12-16(UTC), AWS ap-northeast-2의 ClickHouse Cloud, Scale, 레플리카 2개 × 16 GiB(각 4 vCPU), ClickHouse
26.6.1.2708. 노트북 한 대에서 인터넷으로 보냈다. 원본 출력은 `results/2026-12-16-ingest.txt`,
`results/2026-12-16-queries.txt`, 콘솔 화면은 `results/screens/`. 커밋 `96deab7`과 `bin/analysts.py`로 실행했고,
그 뒤 샘플 API·서비스 이름을 바꿨다(catalog, playback, recs → orders, checkout, inventory). 바꾼 뒤 다시 실행하지 않았다.

**적재**, 각 15분. 서버 CPU는 서버 전체의 user + system 시간(`CGroupUserTime` + `CGroupSystemTime`)을 두 레플리카
합한 값이고, 콘솔 그래프와 맞는다.

| 실행 | rows/s | insert/s | 새 part | merge | 서버 CPU(코어, 8 중) |
|---|---|---|---|---|---|
| 1x, 송신자 17 | 1,060 | 16.4 | 2,932 | 587 | 0.40 |
| 10x 행, 송신자 17 | 9,469 | 14.6 | 7,057 | 1,368 | 0.71 |
| 10x 행, 송신자 170 | 9,706 | 150 | 3,424 | 727 | 0.85 |
| 10x 행, 송신자 170, `async_insert=0` | 10,995 | 170 | 152,966 | 21,039 | 5.32 |

- `async_insert=1`에서는 insert마다 flush를 약 1초 기다려 송신 속도가 11,000 rows/s보다 약 12% 낮았다.
- 압축 크기: `access_logs` 행당 17–19 B, `app_logs` 약 700 B. 활성 part는 4–11개를 유지했다.
- `async_insert=0`에서는 레플리카마다 p95에서 4 vCPU에 닿았고, 콘솔에 "Cluster can not be scaled up"(최대를
  16 GiB로 고정)이 기록되며 레플리카당 24 GiB / 6 vCPU를 권장했다.
- `ProfileEvents` CPU(쿼리·flush·merge 스레드만)는 같은 실행에서 0.07, 0.26, 0.29, 1.36코어다. 서버의 나머지를
  빼므로 사이징에는 cgroup 값을 쓴다.

**백필**: 30일 × 95,000,000행 = 28.5억 행, 압축 후 156 GiB(`access_logs` 행당 18.3 B, `app_logs` 693 B), 하루치에
146–201초.

**단일 쿼리**, 1x 데이터. 읽은 행, 그리고 3회(1회차는 콜드)의 소요 시간과 CPU 초.

| 쿼리 | 24시간 | 7일 | 30일 |
|---|---|---|---|
| q1 시간·상태별 건수 | 8,400만; 0.5–2.7초; CPU 1.9–4.7초 | 6.2억; 3.6–16초; 14–30 | 26.7억; 15–69초; 58–126 |
| q3 API별 p95 | 8,400만; 0.9–2.3초; 3.6–5.4 | 6.2억; 6.8–19초; 22–34 | 26.7억; 27–52초; 106–124 |
| q2 한 API의 최근 5xx | 870만; 0.07–0.6초 | 6,300만; 0.3–3.9초 | 2.7억; 1.4–17초 |
| q4 본문의 드문 단어 | 7.3 GiB; 2–16초 | 42 GiB; 13–82초 | 66–74 GiB; 24–161초 |
| q5 속성 = 값 | 570만; 0.3–2.0초 | 4,000만; 0.4–6.9초 | 1.7억; 1.3–26초 |

- 1시간 범위는 0행이다(채우기가 09:00 UTC에 끝났고 쿼리는 10:30부터 실행). 24시간은 약 22.5시간을 덮는다.
- 쿼리 하나의 최대 메모리는 100–720 MiB였다.

**동시 분석가**(`bin/analysts.py`): 각자 q1–q5와 7일·30일을 무작위로 골라 쿼리 사이에 2초씩 쉬며 180초 동안 실행.

| 분석가 | queries/s | 7일 p50 / p95(초) | 30일 p50 / p95(초) | 레플리카별 CPU(4 중) | 오류 |
|---|---|---|---|---|---|
| 1 | 0.02 | 67(1건) | 30 / 74 | 1.1 / 1.1 | 0 |
| 5 | 0.09 | 4.9 / 24 | 104 / 112 | 3.9 / 1.5 | 0 |
| 10 | 0.18 | 29 / 81 | 91 / 134 | 3.8 / 3.9 | 0 |
| 20 | 0.17 | 55 / 149 | 165 / 256 | 3.9 / 3.6 | 0 |
| 40 | 0.13 | 12 / 255 | 35 / 240 | 3.9 / 3.5 | 290초 클라이언트 타임아웃 22건 |

클라이언트 값은 분석가 40명에서 타임아웃된 22건을 뺀 것이다. 그 실행의 서버 `query_log`로는 30일 p50 240초, p95 357초다.
메모리는 레플리카당 3.8 GiB 아래였다. 이 구간에서 콘솔은 레플리카당 32 GiB / 8 vCPU를 권장했다.

### 발견

1. `async_insert=1`이면 행이 10배여도 적재 CPU는 약 2배(0.40 → 0.85코어)였고, 송신자가 10배여도 part가 늘지 않았다.
   서버가 작은 insert를 묶어 더 적게 flush했다(송신자 170개에서 part 3,424개, 17개에서 7,057개).
2. 끄면 같은 10배 스트림이 insert마다 part를 하나씩 만들었다. part 45배, merge 29배, 8코어 중 5.3코어를 쓰고
   설정한 최대에 닿았다. 적재 비용을 정한 것은 행 수가 아니라 배치였다.
3. 조회 비용은 읽은 행 수를 따랐다. 집계 쿼리는 24시간·7일·30일, 3회 모두에서 10억 행당 CPU 22–64초였다. 10배 조회
   추정은 이 값에 행 수를 곱한 것이며, 측정이 아니라 외삽이다.
4. 조회는 메모리가 아니라 CPU에 묶였다. 집계 하나가 레플리카의 4 vCPU를 다 쓰고 메모리는 1 GiB 미만이었다.
5. 8 vCPU에서 7일·30일 쿼리는 분석가 약 10명에서 처리량이 가장 높았다(0.18 queries/s). 더 늘리면 쿼리마다 느려지기만
   했고 40명에서는 타임아웃이 났다.
6. `tokenbf_v1` 인덱스로 드문 단어를 찾는 쿼리가 7–30일에 42–74 GiB를 읽어 가장 무거웠다. managed ClickStack의
   `lower(Body)` text 인덱스는 이 실습에서 시험하지 않았다.

### 보여주지 않는 것

- 일정한 부하다. 하루 피크가 없고, 실제 트래픽은 평균보다 훨씬 높게 튈 수 있다.
- 생성한 행은 실제 게이트웨이·앱 로그 원본의 약 절반 크기다. 실제 데이터에서는 행당 CPU가 더 클 수 있다.
- 조회는 1x 밀도에서만 실행했다. 10배 조회 값은 모두 읽은 행 수로 외삽한 것이다.
- materialized view, rollup, 본문 text 인덱스가 없다.
