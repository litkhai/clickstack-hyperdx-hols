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
- CPU is user + system time from `ProfileEvents` divided by the window, as in `labs/vector-ingest-sizing`.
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
```

Local check (ClickHouse 26.x in Docker; the image needs `CLICKHOUSE_SKIP_USER_SETUP=1` for a passwordless `default`):

```bash
docker run -d --name ch-fanout -e CLICKHOUSE_SKIP_USER_SETUP=1 -p 18123:8123 clickhouse/clickhouse-server:26.8
export CH_URL=http://localhost:18123 CH_USER=default CH_PASSWORD= CLUSTER=local
bin/run_ingest.sh 200 5 60 1 && bin/backfill.sh 2 1000000 && bin/run_queries.sh 1h 24h
```

Files: `sql/01_schema.sql`, `sql/02_ingest_results.sql`, `sql/03_backfill.sql`, `sql/04_queries.sql`,
`bin/ch.py` (HTTP SQL runner, no client needed).

### Results

Not run on Cloud yet.

### Findings

Not run on Cloud yet.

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
- CPU는 `labs/vector-ingest-sizing`과 같이 `ProfileEvents`의 user + system 시간을 구간 길이로 나눈 값이다.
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
```

로컬 확인(Docker의 ClickHouse 26.x, 비밀번호 없는 `default`는 `CLICKHOUSE_SKIP_USER_SETUP=1` 필요)은 위 English 절의 명령을 쓴다.

### 결과

Cloud에서 아직 실행하지 않았다.

### 발견

Cloud에서 아직 실행하지 않았다.
