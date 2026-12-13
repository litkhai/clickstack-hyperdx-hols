# Slow dashboard tiles: find them by log_comment, then fix the few that matter

[English](#english) | [한국어](#한국어)

## English

A ClickStack dashboard that feels slow is usually a few tiles, not all of them. ClickStack tags each tile query with a
`log_comment` JSON (`surface`, `dashboard`, `tile`), so `system.query_log` can be grouped by tile. This lab runs every
tile of the two game-ops dashboards (`labs/game-ops`, 44 SQL tiles) the way the dashboard does, over 1h, 24h, 7d and 30d,
cold and warm, groups query_log by tile, and measures three fixes on the slowest ones:

| Fix | Applied to | Files |
|---|---|---|
| Per-minute rollup (`AggregatingMergeTree` fed by an MV) | request, error-rate, p95 and throughput tiles | `sql/01_rollup_and_columns.sql`, `sql/03_rollup_tiles/` |
| `MATERIALIZED` columns for the map attributes the tiles read | the attribute-heavy S1 and purchase tiles | `sql/01_rollup_and_columns.sql`, `sql/04_cols_tiles/` (`bin/make_cols_tiles.py`) |
| Query fix: read each CTE once (`AS MATERIALIZED` + `enable_materialized_cte = 1`) | the two S1 tiles built on reused CTEs | `sql/05_query_fix/` |

### Conditions

- 2026-12-13, ClickHouse Cloud 26.8.1.969, 2 replicas × 16 GiB / 4 vCPU (autoscaling range 8–120 GiB; 16 GiB for the whole run), AWS ap-northeast-2. The service is
  shared: the game-ops generator keeps inserting during the runs, and other labs ran in the same hours. Single runs,
  so expect noise of a few hundred ms on small tiles.
- Data: `game_ops.otel_traces` 17.7M spans over 30 days (859 MiB compressed, 76 parts). The rollup holds 1.94M rows
  (84 MiB); the column copy 17.7M rows (865 MiB).
- `bin/run_tiles.py` runs each tile with the dashboard's parameters (`startDateMilliseconds`, `endDateMilliseconds`,
  `intervalSeconds` = 60 / 900 / 3600 / 21600 s for the four ranges). Cold = filesystem, uncompressed, query-condition
  and query caches off; warm = the same query right after, query cache off.

### Results (2026-12-13, conditions above)

All 44 tiles, original SQL:

| Range | Tiles | Cold p50 | Cold avg | Cold max | Warm p50 | Warm max | Tiles over 10 s cold |
|---|---|---|---|---|---|---|---|
| 1h | 44 | 72 ms | 99 ms | 0.9 s | 10 ms | 0.2 s | 0 |
| 24h | 44 | 184 ms | 329 ms | 4.2 s | 30 ms | 0.5 s | 0 |
| 7d | 44 | 471 ms | 2.0 s | 33.1 s | 80 ms | 2.0 s | 2 |
| 30d | 44 | 2.9 s | 9.1 s | 148.1 s | 214 ms | 14.3 s | 10 |

Slowest tiles at 30d, original SQL:

| Tile | Cold | Warm | Rows read | Memory |
|---|---|---|---|---|
| S1 · where the time goes, per user endpoint | 148.1 s | 14.3 s | 92.8M | 5.57 GiB |
| S1 · the same split by service and pod | 46.9 s | 3.7 s | 27.4M | 783 MiB |
| S1 · SQL statements per user request, by endpoint | 26.0 s | 2.3 s | 23.0M | 1.03 GiB |
| Purchase p95 and payment-gateway call p95 | 17.4 s | 1.7 s | 3.6M | 257 MiB |
| S1 · time in SQL by statement | 17.3 s | 1.2 s | 9.3M | 271 MiB |

Fixes, cold / warm at 30d (and 24h where it differs):

| Tile | Original | Fix | Fixed | Rows read |
|---|---|---|---|---|
| Requests | 5.0 s / 69 ms | rollup | 1.7 s / 33 ms | 5.3M → 1.9M |
| Error rate | 6.2 s / 392 ms | rollup | 1.0 s / 32 ms | 5.3M → 1.9M |
| p95 latency | 6.1 s / 71 ms | rollup | 3.3 s / 173 ms | 3.4M → 1.9M |
| Throughput | 11.3 s / 756 ms | rollup | 0.4 s / 402 ms | 17.7M → 1.9M |
| p95 per endpoint | 7.1 s / 115 ms | rollup | 3.5 s / 197 ms | 3.4M → 1.9M |
| Purchase p95 + gateway | 17.4 s / 1.7 s | columns | 4.8 s / 482 ms | 3.6M → 2.9M |
| Purchase steps | 3.0 s / 221 ms | columns | 1.5 s / 62 ms | 1.6M → 1.7M |
| S1 per user endpoint | 148.1 s / 14.3 s | columns | 147.2 s / 10.1 s | 92.8M → 101.1M |
| S1 by service and pod | 46.9 s / 3.7 s | columns | 42.9 s / 2.6 s | 27.4M → 26.9M |
| S1 time in SQL by statement | 17.3 s / 1.2 s | columns | 27.1 s / 0.7 s | 9.3M → 35.4M |
| S1 per user endpoint | 148.1 s / 14.3 s | columns + CTEs once | 61.7 s / 6.1 s (memory 5.57 → 3.20 GiB) | 92.8M → 76.3M |
| S1 by service and pod | 46.9 s / 3.7 s | columns + CTEs once | 36.2 s / 3.3 s | 27.4M → 26.8M |
| S1 per user endpoint, 7d | 33.1 s / 2.0 s | columns + CTEs once | 12.0 s / 1.0 s | 23.0M → 18.4M |
| S1 per user endpoint, 24h | 4.2 s / 0.5 s | columns + CTEs once | 1.2–1.6 s / 0.3 s (two runs) | 3.5M → 2.7M |

Raw output: `results/2026-12-13-t1213a.txt`.

### Findings

1. **Group query_log by the tile tag first.** At 30d, 10 of 44 tiles take over 10 s cold and one takes 148 s; the
   median tile takes 2.9 s. The slow dashboard is a handful of tiles, and the grouping names them.
2. **The time range is the biggest lever.** The same 44 tiles average 0.33 s cold at 24h and 9.1 s at 30d. A dashboard
   that opens on 30d pays for every tile on every open; defaulting to 24h removes most of the wait before any change
   to tables.
3. **Cold reads cost about 10× warm.** p50 2.9 s cold vs 0.2 s warm at 30d. A dashboard opened once an hour reads from
   object storage most of the time, which is closer to the cold column.
4. **A rollup helps the request and latency tiles, less than its size suggests.** 30d cold drops 2–26× (throughput
   11.3 s → 0.4 s). A one-minute rollup still has 1.9M rows here because each minute holds one row per service,
   endpoint and status; a coarser grain for long ranges would shrink it further (not measured).
5. **MATERIALIZED columns alone do little, and can lose an index.** Two purchase tiles got 2–3.6× faster cold; the S1
   tiles did not change. "Time in SQL by statement" read 4× more rows from the column copy: the original filters
   `SpanAttributes['db.statement'] IN (...)`, which the bloom filter on `mapValues(SpanAttributes)` can skip on, while
   the new column has no index (likely cause, not checked with EXPLAIN).
6. **The slowest tile pays for its CTEs once per use.** ClickHouse inlines a CTE wherever it is referenced, and the
   S1 tile uses its `roots` and `parts` CTEs in four joins: at 30d it reads 92.8M rows from a 17.7M-row table. With
   `enable_materialized_cte = 1` and `AS MATERIALIZED` (setting off by default on 26.8), the tile ran 2.4× faster cold
   at 30d (148.1 s → 61.7 s), 2.8× at 7d and 24h, with 43% less memory. Rows read fell only 18%, so most of the gain is
   not re-running the joins and aggregations. The result is the same except for the approximate `quantile` columns
   (p95 8.81 vs 8.83 ms in one check). It is still 62 s at 30d: for this tile the range (finding 2) matters more.

### Larger volume (estimate)

A tile that scans spans grows with the spans in its range. At 30× the spans of this demo (estimate, linear in rows read,
same service size), the 24h S1 tile would read ~105M rows and take 2–3 min cold with the original SQL (about 40 s with the CTE fix),
which matches tiles that average tens of seconds. The rollup tiles grow with the number of services and endpoints, not
spans, so they would stay near the numbers above. These are projections from one demo, not measurements.

### What this does not show

- One shared service and single runs; no concurrency of several viewers.
- A coarser rollup, projections, and a rollup for the S1 tiles were not built.
- The dashboard UI was not timed; only the queries it sends.

### Run

```bash
set -a; . <your service env: CH_HOST, CH_USER, CH_PASSWORD>; set +a
sed "s/{CUTOFF}/$(date -u '+%Y-%m-%d %H:%M:00')/g" sql/01_rollup_and_columns.sql \
  | clickhouse client --host "$CH_HOST" --secure --user "$CH_USER" --password "$CH_PASSWORD" --multiquery
python3 bin/run_tiles.py --run-id R                                    # all tiles, original SQL
python3 bin/run_tiles.py --run-id R --variant rollup --sql-dir sql/03_rollup_tiles
python3 bin/run_tiles.py --run-id R --variant cols --sql-dir sql/04_cols_tiles
python3 bin/run_tiles.py --run-id R --variant mcte --sql-dir sql/05_query_fix
sed 's/RUN_ID/R/' sql/02_results.sql | clickhouse client --host "$CH_HOST" --secure --user "$CH_USER" --password "$CH_PASSWORD"
clickhouse client ... -q "DROP DATABASE tile_lab"
```

## 한국어

느린 ClickStack 대시보드는 대개 타일 전부가 아니라 몇 개 때문입니다. ClickStack은 타일 쿼리마다 `log_comment` JSON
(`surface`, `dashboard`, `tile`)을 붙이므로 `system.query_log`를 타일별로 묶을 수 있습니다. 이 실습은 game-ops 대시보드
두 개(`labs/game-ops`, SQL 타일 44개)의 타일을 대시보드와 같은 방식으로 1h·24h·7d·30d, cold·warm으로 실행해 타일별로 묶고,
가장 느린 타일에 세 가지 해결책을 측정합니다.

| 해결책 | 대상 | 파일 |
|---|---|---|
| 1분 rollup(MV가 채우는 `AggregatingMergeTree`) | 요청 수·오류율·p95·처리량 타일 | `sql/01_rollup_and_columns.sql`, `sql/03_rollup_tiles/` |
| 타일이 읽는 map 속성의 `MATERIALIZED` 컬럼 | 속성을 많이 읽는 S1·구매 타일 | `sql/01_rollup_and_columns.sql`, `sql/04_cols_tiles/`(`bin/make_cols_tiles.py`) |
| 쿼리 수정: CTE를 한 번만 읽기(`AS MATERIALIZED` + `enable_materialized_cte = 1`) | 재사용 CTE로 만든 S1 타일 2개 | `sql/05_query_fix/` |

### 조건

- 2026-12-13, ClickHouse Cloud 26.8.1.969, 레플리카 2개 × 16 GiB / vCPU 4(자동 확장 범위 8–120 GiB, 실행 내내 16 GiB), AWS ap-northeast-2. 공유 서비스라
  실행 중에도 game-ops 생성기가 계속 적재했고, 같은 시간에 다른 실습도 돌았습니다. 한 번씩만 실행했으므로 작은 타일은
  수백 ms 정도 흔들립니다.
- 데이터: `game_ops.otel_traces` 30일치 span 1,770만 개(압축 859 MiB, 파트 76개). rollup은 194만 행(84 MiB), 컬럼 사본은
  1,770만 행(865 MiB).
- `bin/run_tiles.py`는 대시보드와 같은 파라미터(`startDateMilliseconds`, `endDateMilliseconds`, 네 범위의 `intervalSeconds`
  = 60 / 900 / 3600 / 21600초)로 타일을 실행합니다. cold = 파일시스템·비압축·query condition·query cache 끔, warm = 바로 이어
  같은 쿼리(query cache 끔).

### 결과 (2026-12-13, 위 조건)

수치는 위 English 표와 같습니다. 요약:

- 타일 44개 원래 SQL: cold 평균 1h 99 ms, 24h 329 ms, 7d 2.0초, 30d 9.1초. 30d에서 cold 10초를 넘는 타일 10개, 최대 148.1초.
- 30d에서 가장 느린 타일: "S1 · 사용자 엔드포인트별 시간 분해" cold 148.1초 / warm 14.3초, 9,280만 행, 5.57 GiB.
- rollup: 요청·오류율·p95·처리량 타일의 30d cold가 2–26배 빨라짐(처리량 11.3초 → 0.4초), 읽는 행 530만–1,770만 → 194만.
- 컬럼: 구매 타일 2개는 cold 2–3.6배 빨라졌고, S1 타일은 거의 그대로. "statement별 SQL 시간"은 오히려 4배 많은 행을 읽음.
- CTE 한 번 읽기: S1 사용자 엔드포인트 타일 30d cold 148.1초 → 61.7초, 7d 33.1초 → 12.0초, 24h 4.2초 → 1.2–1.6초, 메모리 5.57 → 3.20 GiB.

### 발견

1. **먼저 query_log를 타일 태그로 묶으세요.** 30d에서 44개 중 10개가 cold 10초를 넘고 하나는 148초입니다. 중간값 타일은
   2.9초입니다. 느린 대시보드는 타일 몇 개 때문이고, 묶으면 그 이름이 나옵니다.
2. **시간 범위가 가장 큰 레버입니다.** 같은 44개 타일이 24h에서는 cold 평균 0.33초, 30d에서는 9.1초입니다. 30d로 열리는
   대시보드는 열 때마다 모든 타일 값을 치릅니다. 기본 범위를 24h로 두면 테이블을 바꾸기 전에 대부분의 대기가 사라집니다.
3. **cold는 warm의 약 10배입니다.** 30d에서 p50 cold 2.9초, warm 0.2초. 한 시간에 한 번 여는 대시보드는 대부분 object
   storage에서 읽으므로 cold 쪽에 가깝습니다.
4. **rollup은 요청·지연 타일에 도움이 되지만 크기만큼은 아닙니다.** 30d cold가 2–26배 줄었습니다. 1분 rollup도 분마다
   서비스·엔드포인트·상태별로 한 행씩이라 여기서 194만 행입니다. 긴 범위용으로 더 거친 단위를 두면 더 줄어듭니다(측정 안 함).
5. **MATERIALIZED 컬럼만으로는 효과가 작고, 인덱스를 잃을 수 있습니다.** 구매 타일 2개는 cold 2–3.6배 빨라졌고 S1 타일은
   그대로였습니다. "statement별 SQL 시간"은 컬럼 사본에서 4배 많은 행을 읽었습니다. 원래 쿼리의
   `SpanAttributes['db.statement'] IN (...)`는 `mapValues(SpanAttributes)` bloom filter로 건너뛸 수 있지만 새 컬럼에는 인덱스가
   없기 때문으로 보입니다(EXPLAIN으로 확인하지 않음).
6. **가장 느린 타일은 CTE를 쓸 때마다 값을 치릅니다.** ClickHouse는 CTE를 참조하는 곳마다 펼치고, S1 타일은 `roots`·`parts`
   CTE를 JOIN 네 곳에서 씁니다. 30d에서 1,770만 행 테이블로부터 9,280만 행을 읽습니다. `enable_materialized_cte = 1`과
   `AS MATERIALIZED`(26.8 기본값은 꺼짐)로 30d cold가 2.4배(148.1초 → 61.7초), 7d와 24h는 2.8배 빨라졌고 메모리는 43% 줄었습니다.
   읽는 행은 18%만 줄어, 대부분의 이득은 JOIN과 집계를 다시 돌리지 않는 데서 옵니다. 결과는 근사 `quantile` 열을 빼면 같습니다
   (한 번 확인에서 p95 8.81 대 8.83 ms). 30d에서는 여전히 62초라, 이 타일에는 범위(발견 2)가 더 중요합니다.

### 더 큰 데이터 (추정)

span을 훑는 타일은 범위 안의 span 수에 비례해 커집니다. 이 데모의 30배 span이라면(추정, 읽는 행에 선형, 같은 서비스 크기)
원래 SQL의 24h S1 타일은 약 1억 500만 행을 읽고 cold 2–3분(CTE 수정 시 약 40초)이 걸려, 평균 수십 초인 타일과 맞습니다. rollup 타일은 span이
아니라 서비스·엔드포인트 수에 따라 커지므로 위 수치 근처에 머뭅니다. 데모 하나에서 낸 예측이지 측정이 아닙니다.

### 보여주지 않는 것

- 공유 서비스 하나에서 한 번씩 실행했고, 여러 사람이 동시에 보는 경우는 없습니다.
- 더 거친 rollup, projection, S1 타일용 rollup은 만들지 않았습니다.
- 대시보드 UI 시간은 재지 않았고, UI가 보내는 쿼리만 쟀습니다.

### 실행

위 English 절의 명령과 같습니다.
