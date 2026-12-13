# Ad hoc filters on Map log attributes: index layouts and ClickStack query forms

[English](#english) | [한국어](#한국어)

## English

A ClickStack user who filters logs by 20 attribute conditions at once (`user.id`, `event.name`, `result`, event payload
fields, rare keys) is querying `LogAttributes Map(LowCardinality(String), String)`. This lab measures how much the index
layout and the way the filter is typed change the cost of that search, on the same 10M rows.

> **Run: 2026-12-13, ClickHouse Cloud (AWS ap-northeast-2), ClickHouse 26.8.1.969, 2 replicas × 16 GiB (4 vCPU,
> `max_threads` 4; autoscaling had moved the service from 8 GiB before the run).** Data: 10,000,000 synthetic game-log rows in one day (`sql/02_load.sql`), 22.6 attribute keys per
> row on average, 2,253 distinct keys; one part per table after `OPTIMIZE FINAL` (`d_json`: 6 parts, merge still
> running). Search shape: what the ClickStack search page sends — 24 h range, `ORDER BY Timestamp DESC LIMIT 200`.
> Each cell ran in one session on one replica: **cold** with the filesystem cache, uncompressed cache, query-condition
> cache and text-index caches off, then twice **warm** (the best is shown). Run id `r1213b`; full output in
> [`results/2026-12-13-r1213b.txt`](results/2026-12-13-r1213b.txt). The service is shared: the game-ops demo generator wrote to it throughout, and the last part of the run overlapped with another lab's dashboard queries; an earlier full run (`r1213a`, cut short by a replica replacement) gave the same picture within ±50 %. Not measured: a real resume from idle (the service
> has idling off and is shared), concurrent users, more than one day of data.

### Layouts (`sql/01_schema.sql`)

| Layout | What it adds to the ClickStack log table |
|---|---|
| `a_none` | No attribute index |
| `a_bloom` | `bloom_filter(0.01)` on `mapKeys` and `mapValues` (the older ClickStack default) |
| `b_kv` | `text(tokenizer = 'array')` on `mapKeys` and `mapValues` — **what Managed ClickStack creates today** |
| `b_items` | `mapKeys` text index + `LogAttributeItems Array(String) ALIAS 'key=value'` with a text index (the OSS ClickStack schema option) |
| `c_cols` | `b_kv` + the 10 most-used keys as `MATERIALIZED` columns (text index on `user.id`, `session.id`) |
| `e_buckets` | `b_kv` + `map_serialization_version = 'with_buckets'` |
| `d_json` | `LogAttributes JSON`, no index (reference only) |

The `keyValuePairs` text tokenizer in the docs is not available on 26.8: `Unknown tokenizer: 'keyValuePairs'`.

### Query forms (`bin/run_queries.py`)

ClickStack turns the search bar into SQL in two ways (read from the HyperDX source, `queryParser.ts`):

- **`field:term` (unquoted)** → `LogAttributes['field'] ILIKE '%term%' AND indexHint(mapContains(LogAttributes, 'field'))`.
- **`field:"term"` (quoted)** → `LogAttributes['field'] = 'term' AND indexHint(...)`; when the table has the
  `LogAttributeItems` text index, ClickStack sends `has(LogAttributeItems, concat('field', '=', 'term'))` instead.

Four filters of 20 terms each: **Q1** 20 common values (AND); **Q2** one rare `user.id` + 19 values of the same row;
**Q3** OR-heavy (one item across 5 event payloads); **Q4** 10 rare keys ORed AND 10 `key=value` pairs.

### Results (warm ms / cold ms, rows read of 10,000,000)

| | Form | a_none | a_bloom | b_kv | b_items | c_cols | e_buckets | d_json |
|---|---|---|---|---|---|---|---|---|
| Q1 common | unquoted | 1,023 / 3,317 | 1,439 / 4,151 | 2,313 / 6,297 | 1,526 / 4,667 | 1,413 / 6,702 | 1,602 / 5,526 | 2,096 / 25,984 |
| | quoted | 1,719 / 3,543 | 2,383 / 5,345 | 1,133 / 4,802 | **375** / 2,465 | 899 / 5,639 | 1,677 / 5,352 | 3,110 / 26,046 |
| Q2 rare value | unquoted | 1,405 / 3,597 | 971 / 3,075 | 775 / 2,055 (106k) | 1,544 / 4,524 | 337 / 1,723 (106k) | 512 / 1,523 (106k) | 597 / 6,997 |
| | quoted | 1,815 / 3,659 | 200 / 1,123 (213k) | **45** / 1,410 (106k) | 61 / 1,749 (106k) | **27** / 793 (106k) | 88 / 1,624 (106k) | 365 / 5,296 |
| Q3 OR-heavy | unquoted | 2,116 / 5,181 | 1,481 / 4,358 | 2,632 / 7,295 | 1,671 / 5,489 | 1,415 / 5,973 | 4,378 / 9,002 | 8,738 / 26,890 |
| | quoted | 1,507 / 4,203 | 2,015 / 4,224 (8.1M) | 2,040 / 5,500 (8.1M) | **276** / 2,496 (2.3M) | 1,427 / 5,025 (8.1M) | 1,321 / 5,054 (8.1M) | 4,021 / 22,628 |
| Q4 rare keys + pairs | unquoted | 1,618 / 3,734 | 2,224 / 4,470 | 1,858 / 4,455 (6.9M) | 1,684 / 4,750 | 2,699 / 5,501 (6.9M) | 1,813 / 4,488 (6.9M) | 1,575 / 13,209 |
| | quoted | 1,651 / 3,546 | 1,757 / 3,432 (7.1M) | 1,898 / 4,194 (6.9M) | **34** / 1,183 (33k) | 1,157 / 3,679 (6.9M) | 1,752 / 4,265 (6.9M) | not run |

Rows read is 10M unless shown. Storage for the same 10M rows: data 505 MiB (`c_cols` 613 MiB, `d_json` 881 MiB);
indexes `a_bloom` 55 MiB, `b_kv` / `e_buckets` 640 MiB, `b_items` 852 MiB, `c_cols` 755 MiB.

### What it shows

1. **Quoted `field:"value"` is the cheap habit.** With the index Managed ClickStack already creates (`b_kv`), a
   selective value read 106,496 rows (13 of 1,221 granules): 45 ms warm against 1,815 ms with no index.
2. **Unquoted `field:value` can use the value index too, but only for a rare whole value.** On 26.8 the `mapValues`
   text index prunes `ILIKE '%u448744%'` to 13 granules (EXPLAIN, mode `All`, by scanning its dictionary), and the
   query took 775 ms. A substring that matches many values (`'%4487%'`) pruned nothing (1,221/1,221).
3. **Only the `key=value` items index prunes combinations of pairs.** With 10 pairs (Q4) `b_items` read 32,768 rows in
   34 ms; every other layout still read 6.9M+ rows (1.2–1.9 s). For OR-heavy filters (Q3), 2.3M rows and 276 ms against
   8.1M and about 2 s. It costs 852 MiB of index for 505 MiB of data, and the pairs only help in the quoted form.
4. **Filters on common values scan anyway.** When all 20 values occur in every granule (Q1), no index skips a granule.
   What helps is reading fewer bytes: `MATERIALIZED` columns (`c_cols`, 1.5 GiB read against 3.5 GiB, 0.9 s warm) or the
   items index used as a filter (`b_items` quoted, 295 MiB read, 375 ms).
5. **`with_buckets` Map serialization changed nothing measurable here** (same size; Q1–Q4 within noise of `b_kv`).
6. **JSON is the slowest when the keys are many.** With 2,253 distinct keys, cold runs took 13–27 s and used up to
   1.2 GiB per query.
7. **Cold is 2–4× warm for scans and 20–50× for indexed lookups.** The cold column is what the first search after a
   resume, a restart or a pod replacement pays (the replicas of this service were replaced during the first run, which
   is why the run was repeated). One warm-up run of the same search brings the next one to the warm column.

### Run it

```bash
export CH_HOST=... CH_USER=... CH_PASSWORD=...   # a ClickHouse Cloud service
clickhouse client --host $CH_HOST --secure --user $CH_USER --password "$CH_PASSWORD" --multiquery < sql/01_schema.sql
clickhouse client ... --multiquery < sql/02_load.sql      # 10M rows into a_none (70 s here)
clickhouse client ... --multiquery < sql/02b_copy.sql     # same rows into every layout + OPTIMIZE
python3 bin/run_queries.py --run-id r1                    # Q1–Q4 × layouts × forms, cold + warm
sed 's/RUN_ID/r1/' sql/04_results.sql | clickhouse client ... --multiquery
clickhouse client ... -q "DROP DATABASE attr_filter_lab"
```

## 한국어

ClickStack에서 속성 조건 20개(`user.id`, `event.name`, `result`, 이벤트 payload 필드, 드문 키)를 한 번에 걸어 로그를 찾으면
`LogAttributes Map(LowCardinality(String), String)`을 조회하게 된다. 이 랩은 같은 1,000만 행에서 색인 구성과 필터를 입력하는
방식에 따라 그 검색 비용이 얼마나 달라지는지 잰다.

> **실행: 2026-12-13, ClickHouse Cloud(AWS ap-northeast-2), ClickHouse 26.8.1.969, replica 2개 × 16 GiB(vCPU 4,
> `max_threads` 4. 실행 전에 자동 확장으로 8 GiB에서 올라가 있었음).** 데이터: 하루치 합성 게임 로그 10,000,000행(`sql/02_load.sql`), 행당 속성 키 평균 22.6개, 서로 다른 키
> 2,253개. `OPTIMIZE FINAL` 뒤 테이블마다 part 1개(`d_json`은 6개, 병합 진행 중). 검색 형태는 ClickStack 검색 화면이 보내는 것과
> 같다 — 24시간 범위, `ORDER BY Timestamp DESC LIMIT 200`. 칸마다 replica 하나의 한 세션에서 **cold**(filesystem cache,
> uncompressed cache, query condition cache, text index cache 끔)로 한 번, **warm**으로 두 번 돌렸다(빠른 값). run id `r1213b`,
> 전체 출력은 [`results/2026-12-13-r1213b.txt`](results/2026-12-13-r1213b.txt). 서비스는 공용이다: 실행 내내 game-ops 데모 생성기가 쓰고 있었고, 끝부분은 다른 랩의 대시보드 쿼리와 겹쳤다. 앞선 전체 실행(`r1213a`, replica 교체로 일부 기록이 사라짐)도 ±50 % 안에서 같은 그림이었다. 재지 않은 것: idle에서 실제로 깨어나는 경우(이
> 서비스는 idling이 꺼져 있고 공용이다), 동시 사용자, 하루보다 긴 데이터.

### 구성 (`sql/01_schema.sql`)

| 구성 | ClickStack 로그 테이블에 더한 것 |
|---|---|
| `a_none` | 속성 색인 없음 |
| `a_bloom` | `mapKeys`·`mapValues`에 `bloom_filter(0.01)`(예전 ClickStack 기본값) |
| `b_kv` | `mapKeys`·`mapValues`에 `text(tokenizer = 'array')` — **지금 Managed ClickStack이 만드는 구성** |
| `b_items` | `mapKeys` text 색인 + `LogAttributeItems Array(String) ALIAS 'key=value'`와 그 text 색인(OSS ClickStack 스키마 옵션) |
| `c_cols` | `b_kv` + 가장 많이 거는 키 10개를 `MATERIALIZED` 컬럼으로(`user.id`, `session.id`에 text 색인) |
| `e_buckets` | `b_kv` + `map_serialization_version = 'with_buckets'` |
| `d_json` | `LogAttributes JSON`, 색인 없음(참고용) |

문서에 있는 `keyValuePairs` text tokenizer는 26.8에서 쓸 수 없다: `Unknown tokenizer: 'keyValuePairs'`.

### 검색 방식 (`bin/run_queries.py`)

ClickStack은 검색창 입력을 두 가지로 SQL로 바꾼다(HyperDX 소스 `queryParser.ts`에서 확인):

- **`field:term`(따옴표 없음)** → `LogAttributes['field'] ILIKE '%term%' AND indexHint(mapContains(LogAttributes, 'field'))`.
- **`field:"term"`(따옴표)** → `LogAttributes['field'] = 'term' AND indexHint(...)`. 테이블에 `LogAttributeItems` text 색인이
  있으면 대신 `has(LogAttributeItems, concat('field', '=', 'term'))`를 보낸다.

조건 20개짜리 필터 네 개: **Q1** 흔한 값 20개(AND), **Q2** 드문 `user.id` 하나 + 같은 행의 값 19개, **Q3** OR이 많은 필터(아이템 하나를
이벤트 payload 5곳에서), **Q4** 드문 키 10개 OR + `key=value` 쌍 10개 AND.

### 결과 (warm ms / cold ms, 읽은 행 / 10,000,000)

| | 방식 | a_none | a_bloom | b_kv | b_items | c_cols | e_buckets | d_json |
|---|---|---|---|---|---|---|---|---|
| Q1 흔한 값 | 따옴표 없음 | 1,023 / 3,317 | 1,439 / 4,151 | 2,313 / 6,297 | 1,526 / 4,667 | 1,413 / 6,702 | 1,602 / 5,526 | 2,096 / 25,984 |
| | 따옴표 | 1,719 / 3,543 | 2,383 / 5,345 | 1,133 / 4,802 | **375** / 2,465 | 899 / 5,639 | 1,677 / 5,352 | 3,110 / 26,046 |
| Q2 드문 값 | 따옴표 없음 | 1,405 / 3,597 | 971 / 3,075 | 775 / 2,055 (106k) | 1,544 / 4,524 | 337 / 1,723 (106k) | 512 / 1,523 (106k) | 597 / 6,997 |
| | 따옴표 | 1,815 / 3,659 | 200 / 1,123 (213k) | **45** / 1,410 (106k) | 61 / 1,749 (106k) | **27** / 793 (106k) | 88 / 1,624 (106k) | 365 / 5,296 |
| Q3 OR 많음 | 따옴표 없음 | 2,116 / 5,181 | 1,481 / 4,358 | 2,632 / 7,295 | 1,671 / 5,489 | 1,415 / 5,973 | 4,378 / 9,002 | 8,738 / 26,890 |
| | 따옴표 | 1,507 / 4,203 | 2,015 / 4,224 (8.1M) | 2,040 / 5,500 (8.1M) | **276** / 2,496 (2.3M) | 1,427 / 5,025 (8.1M) | 1,321 / 5,054 (8.1M) | 4,021 / 22,628 |
| Q4 드문 키 + 쌍 | 따옴표 없음 | 1,618 / 3,734 | 2,224 / 4,470 | 1,858 / 4,455 (6.9M) | 1,684 / 4,750 | 2,699 / 5,501 (6.9M) | 1,813 / 4,488 (6.9M) | 1,575 / 13,209 |
| | 따옴표 | 1,651 / 3,546 | 1,757 / 3,432 (7.1M) | 1,898 / 4,194 (6.9M) | **34** / 1,183 (33k) | 1,157 / 3,679 (6.9M) | 1,752 / 4,265 (6.9M) | 실행 안 함 |

표시가 없으면 10M행을 읽었다. 같은 10M행의 저장 크기: 데이터 505 MiB(`c_cols` 613 MiB, `d_json` 881 MiB), 색인 `a_bloom` 55 MiB,
`b_kv`·`e_buckets` 640 MiB, `b_items` 852 MiB, `c_cols` 755 MiB.

### 확인한 것

1. **따옴표를 쳐서 `field:"value"`로 거는 습관이 가장 싸다.** Managed ClickStack이 이미 만드는 색인(`b_kv`)에서 선택도가 높은
   값은 106,496행(granule 1,221개 중 13개)만 읽었고, warm 45 ms였다. 색인이 없으면 1,815 ms.
2. **따옴표 없는 `field:value`도 값 색인을 쓰지만, 드문 값 전체를 쳤을 때만이다.** 26.8에서 `mapValues` text 색인은
   `ILIKE '%u448744%'`를 granule 13개로 줄였고(EXPLAIN, mode `All`, 사전을 훑어서) 775 ms였다. 여러 값에 걸리는 부분 문자열
   (`'%4487%'`)은 하나도 줄이지 못했다(1,221/1,221).
3. **쌍 여러 개를 함께 거는 조건은 `key=value` items 색인만 줄인다.** 쌍 10개(Q4)에서 `b_items`는 32,768행을 34 ms에 읽었고, 다른
   구성은 모두 6.9M행 이상(1.2–1.9 s)을 읽었다. OR이 많은 필터(Q3)는 2.3M행·276 ms 대 8.1M행·약 2 s. 대가는 데이터 505 MiB에
   색인 852 MiB이고, 쌍은 따옴표 방식에서만 쓰인다.
4. **흔한 값만 거는 필터는 어차피 전체를 읽는다.** 20개 값이 모든 granule에 있으면(Q1) 어떤 색인도 granule을 건너뛰지 못한다.
   도움이 되는 건 읽는 바이트를 줄이는 것이다: `MATERIALIZED` 컬럼(`c_cols`, 3.5 GiB 대신 1.5 GiB, warm 0.9 s) 또는 items 색인을
   필터로 쓰는 것(`b_items` 따옴표, 295 MiB, 375 ms).
5. **Map `with_buckets` 직렬화는 여기서 차이가 없었다**(크기 같음, Q1–Q4 모두 `b_kv`와 오차 범위).
6. **키가 많으면 JSON이 가장 느리다.** 서로 다른 키 2,253개에서 cold 13–27 s, 쿼리당 메모리 최대 1.2 GiB.
7. **cold는 전체 스캔에서 warm의 2–4배, 색인으로 줄인 조회에서 20–50배다.** cold 열이 resume, 재시작, pod 교체 직후 첫 검색이 치르는
   값이다(첫 실행 도중 이 서비스의 replica가 교체되어 다시 돌렸다). 같은 검색을 한 번 미리 돌리면 다음 검색은 warm 열이 된다.

### 실행

```bash
export CH_HOST=... CH_USER=... CH_PASSWORD=...   # ClickHouse Cloud 서비스
clickhouse client --host $CH_HOST --secure --user $CH_USER --password "$CH_PASSWORD" --multiquery < sql/01_schema.sql
clickhouse client ... --multiquery < sql/02_load.sql      # a_none에 1,000만 행(여기서 70초)
clickhouse client ... --multiquery < sql/02b_copy.sql     # 같은 행을 모든 구성에 + OPTIMIZE
python3 bin/run_queries.py --run-id r1                    # Q1–Q4 × 구성 × 방식, cold + warm
sed 's/RUN_ID/r1/' sql/04_results.sql | clickhouse client ... --multiquery
clickhouse client ... -q "DROP DATABASE attr_filter_lab"
```
