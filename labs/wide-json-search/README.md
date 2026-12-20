# 20-condition search on JSON logs with thousands of paths: JSON settings vs the Map layouts

[English](#english) | [한국어](#한국어)

## English

[`labs/attribute-filters`](../attribute-filters/) measured 20-condition ad hoc filters on 10M log rows with 2,253
distinct attribute keys. Its JSON table was a reference only: default `JSON`, no index, still mid-merge, and the
slowest layout. This lab asks whether that was the type or the setup. It runs the same rows and the same four
queries on four `JSON` layouts and the two Map layouts that won there, all rebuilt in one run.

> **Run: 2026-12-20, ClickHouse Cloud (AWS ap-northeast-2), ClickHouse 26.8.1.969, 2 replicas × 54 GiB (autoscaled
> up from 16 GiB while the tables were built), `max_threads` 4 on every statement** (as in attribute-filters, so the
> thread count does not follow the replica size). Data: the attribute-filters generator (`sql/02_load.sql`), 10,000,000
> rows in one day, 2,253 distinct keys; every table has one part after `OPTIMIZE FINAL`. Search shape: 24 h range,
> `ORDER BY Timestamp DESC LIMIT 200`. Each cell ran in one session on one replica: **cold** with the filesystem,
> uncompressed, query-condition and text-index caches off, then warm (best of two runs with the query-condition cache
> off). Run id `r1220c`; full output in [`results/2026-12-20-r1220c.txt`](results/2026-12-20-r1220c.txt). Two earlier
> runs on the same tables at the default thread count (`r1220a`, `r1220b`) ranked the layouts the same way.
> The service is shared. Not measured: insert and merge cost (the replicas were replaced after the tables were built,
> and `query_log` went with them), concurrent users, more than one day of data.

### Layouts (`sql/01_schema.sql`)

| Layout | Attribute column |
|---|---|
| `b_kv` | `Map` + `text(array)` on keys and values — **what Managed ClickStack creates today** |
| `b_items` | `Map` + keys index + `LogAttributeItems` (`key=value`) with a text index |
| `j_default` | `JSON` with the 26.8 defaults (shared data `advanced`, 128 paths kept as subcolumns), fully merged |
| `j_typed` | `JSON(...)` with type hints for the 10 most-used paths (`user.id`, `event.name`, `result`, …) |
| `j_map_shared` | `j_default` with shared data stored as `map` instead of `advanced` |
| `j_index` | `j_default` + text index on `JSONAllPaths` (key exists) and on `toJSONString` tokens (value appears) |

In all four JSON tables 128 paths are subcolumns and 2,125 sit in shared data (`j_typed`: 10 typed + 128 + 2,115).
A layout with room for every path as a subcolumn (`max_dynamic_paths = 4096`) was built and then dropped: its insert
ran for minutes per million rows, one attempt was cut short by a replica replacement, and the table was left out
of the run. On 26.8 a `JSON` column cannot be cast to `Map` (`TYPE_MISMATCH`), so JSON has no `key=value` items index.

### Query forms (`bin/run_queries.py`)

The same four filters as attribute-filters (20 terms each): **Q1** common values, **Q2** one rare `user.id` + 19
values of that row, **Q3** OR-heavy (one item across 5 event payloads), **Q4** 10 rare keys ORed AND 10 pairs.
For JSON a term becomes `LogAttributes.a.b::String ILIKE '%v%'` (unquoted) or `= 'v'` (quoted); typed paths skip
the cast. `j_index` quoted adds `indexHint(hasAllTokens(toJSONString(LogAttributes), 'v'))` — hand-written SQL;
the ClickStack search bar does not render it.

### Results (warm ms / cold ms, rows read of 10,000,000)

| | Form | b_kv | b_items | j_default | j_typed | j_map_shared | j_index |
|---|---|---|---|---|---|---|---|
| Q1 common | unquoted | 2,124 / 7,820 | 1,357 / 4,630 | 1,284 / 13,985 | 831 / 10,399 | 1,134 / 16,160 | 1,429 / 13,063 |
| | quoted | 1,449 / 5,962 | **154** / 2,461 | 1,193 / 13,279 | 821 / 9,959 | 1,551 / 13,662 | 927 / 17,761 |
| Q2 rare value | unquoted | 760 / 1,690 (106k) | 977 / 3,915 | 379 / 6,695 | 302 / 4,962 | 355 / 4,812 | 567 / 5,255 |
| | quoted | **44** / 1,633 (106k) | 52 / 1,739 (106k) | 247 / 11,364 | 197 / 9,650 | 249 / 4,572 | 209 / 3,487 (57k) |
| Q3 OR-heavy | unquoted | 2,574 / 7,821 | 2,051 / 6,057 | 10,365 / 20,774 | 9,421 / 17,560 | 6,558 / 15,356 | 7,434 / 17,447 |
| | quoted | 1,218 / 4,975 (8.1M) | **283** / 2,375 (2.3M) | 2,323 / 12,720 | 1,474 / 9,762 | 3,079 / 11,557 | 3,341 / 13,221 |
| Q4 rare keys + pairs | unquoted | 1,725 / 4,772 (6.9M) | 1,573 / 4,618 | 692 / 6,085 | 659 / 6,103 | 1,811 / 5,105 | 1,059 / 5,175 |
| | quoted | 1,153 / 3,349 (6.9M) | **32** / 1,228 (33k) | 957 / 6,198 | 644 / 5,653 | 1,813 / 4,967 | 654 / 4,351 (4.8M) |

Rows read is 10M unless shown. Storage for the same 10M rows: data `b_kv` / `b_items` 505 MiB, `j_default` 908 MiB,
`j_typed` 863 MiB, `j_map_shared` 549 MiB, `j_index` 910 MiB; indexes `b_kv` 640 MiB, `b_items` 852 MiB,
`j_index` 671 MiB. Peak memory of a cold query: Map layouts 8–98 MiB, JSON 190–940 MiB.

### What it shows

1. **Fully merged JSON is not the slow layout when warm, but it pays on cold.** Without a value index JSON reads only
   the paths in the filter, so a scan reads fewer bytes than the Map (Q1: 1.34 GiB against 3.5 GiB; `j_typed` 337 MiB)
   and on Q1, Q2 and Q4 most JSON warm times match or beat `b_kv`. Cold, JSON took 3.5–21 s against 1.2–7.8 s for the Map layouts,
   with 3–10× the memory. The first search after a restart or a pod replacement is the one users feel.
2. **Type hints are the cheapest JSON setting that helps.** `j_typed` was the fastest JSON layout in 7 of 8 rows
   and read 4× fewer bytes on common values. It costs no extra storage (863 MiB against 908 MiB).
3. **A rare value still needs an index, and only the Map layouts have one ClickStack uses.** Q2 quoted: `b_kv`
   44 ms warm and 1.6 s cold (106k rows read); every JSON layout without an index read all 10M rows (197–249 ms warm,
   4.6–11.4 s cold). The token index on `toJSONString` (`j_index`) pruned to 13 of 2,292 granules (209 ms, 3.5 s cold),
   but only through hand-written `indexHint` SQL, for 671 MiB of index.
4. **Unquoted terms on JSON are the expensive case.** Q3 unquoted read 14.8–16.7 GiB on every JSON layout (against
   1.4–2.9 GiB quoted) and ran 6.6–10.4 s warm. On the Map layouts the same filter read 3.7 GiB and ran 2.1–2.6 s.
5. **`key=value` items still win the combinations.** `b_items` quoted: Q4 in 32 ms (33k rows) and Q3 in 283 ms (2.3M
   rows). No JSON setting has an equivalent on 26.8; the closest, `j_index`, read 4.8M rows on Q4.
6. **`map` shared data saves 40 % of storage and costs time on sparse keys.** `j_map_shared` is 549 MiB against
   908 MiB, about the same on Q1 and Q2, and 2–3× slower on Q4 (1.8 s against 0.6–1.0 s warm), where most terms are in
   shared data.

So for ClickStack search on many keys the Map schema with the items index stays the default; if logs are already
`JSON`, merge fully, add type hints for the hot paths, and teach users the quoted form.

### Run it

```bash
export CH_HOST=... CH_USER=... CH_PASSWORD=...   # a ClickHouse Cloud service
clickhouse client --host $CH_HOST --secure --user $CH_USER --password "$CH_PASSWORD" --multiquery < sql/01_schema.sql
clickhouse client ... --multiquery < sql/02_load.sql      # 10M rows into src
clickhouse client ... --multiquery < sql/02b_copy.sql     # same rows into every layout + OPTIMIZE FINAL
python3 bin/run_queries.py --run-id r1                    # Q1–Q4 × layouts × forms, cold + warm, max_threads 4
sed 's/RUN_ID/r1/' sql/04_results.sql | clickhouse client ... --multiquery --format Markdown
clickhouse client ... -q "DROP DATABASE wide_json_lab"
```

Use `--format Markdown` or `TSV` for the results: a Pretty format left two rows out of the 48-row table in this run.

## 한국어

[`labs/attribute-filters`](../attribute-filters/)는 속성 키가 2,253종인 로그 1,000만 행에 조건 20개짜리 ad hoc
필터를 걸어 측정했습니다. 거기서 JSON 테이블은 참고용이었습니다. 기본 `JSON`에 색인이 없었고 머지도 끝나지 않은
상태였으며, 가장 느렸습니다. 이 랩은 그 결과가 타입 때문인지 설정 때문인지를 봅니다. 같은 행과 같은 쿼리 4개를
`JSON` 구성 4가지와, 거기서 가장 좋았던 Map 구성 2가지에서 한 번에 다시 만들어 측정합니다.

> **실행: 2026-12-20, ClickHouse Cloud (AWS ap-northeast-2), ClickHouse 26.8.1.969, 레플리카 2개 × 54 GiB
> (테이블을 만드는 동안 16 GiB에서 오토스케일), 모든 쿼리에 `max_threads` 4** (attribute-filters와 같게 맞춰 레플리카
> 크기에 따라 스레드 수가 바뀌지 않게 했습니다). 데이터: attribute-filters 생성기(`sql/02_load.sql`), 하루치
> 1,000만 행, 키 2,253종. 모든 테이블은 `OPTIMIZE FINAL` 후 part 1개입니다. 검색 형태: 24시간 범위,
> `ORDER BY Timestamp DESC LIMIT 200`. 각 칸은 한 레플리카의 한 세션에서 실행했습니다. **cold**는 filesystem,
> uncompressed, query-condition, text-index 캐시를 끈 상태이고, warm은 query-condition 캐시를 끈 두 번 중 빠른
> 값입니다. 실행 id `r1220c`, 전체 출력은 [`results/2026-12-20-r1220c.txt`](results/2026-12-20-r1220c.txt).
> 같은 테이블에서 기본 스레드 수로 돌린 이전 두 번(`r1220a`, `r1220b`)도 구성 간 순위는 같았습니다. 공유 서비스입니다.
> 측정하지 않은 것: insert와 머지 비용(테이블을 만든 뒤 레플리카가 교체되면서 `query_log`가 함께 사라짐), 동시 사용자,
> 하루보다 긴 데이터.

### 구성 (`sql/01_schema.sql`)

| 구성 | 속성 컬럼 |
|---|---|
| `b_kv` | `Map` + 키와 값에 `text(array)` — **Managed ClickStack이 현재 만드는 구성** |
| `b_items` | `Map` + 키 색인 + `LogAttributeItems`(`key=value`) text 색인 |
| `j_default` | 26.8 기본값 `JSON`(shared data `advanced`, 서브컬럼 128개), 머지 완료 |
| `j_typed` | 가장 많이 쓰는 경로 10개(`user.id`, `event.name`, `result` 등)에 타입 힌트를 준 `JSON(...)` |
| `j_map_shared` | `j_default`에서 shared data를 `advanced` 대신 `map`으로 저장 |
| `j_index` | `j_default` + `JSONAllPaths`(키 존재)와 `toJSONString` 토큰(값 포함)에 text 색인 |

JSON 테이블 4개 모두 경로 128개가 서브컬럼이고 2,125개는 shared data에 있습니다(`j_typed`: 타입 10개 + 128 + 2,115).
모든 경로를 서브컬럼으로 두는 구성(`max_dynamic_paths = 4096`)도 만들었다가 뺐습니다. insert가 100만 행마다 몇 분씩
걸렸고, 한 번은 레플리카 교체로 중간에 끊겨 이번 실행에서 제외했습니다. 26.8에서는 `JSON` 컬럼을 `Map`으로 캐스트할 수
없어서(`TYPE_MISMATCH`) JSON에는 `key=value` items 색인이 없습니다.

### 검색 방식 (`bin/run_queries.py`)

attribute-filters와 같은 필터 4개(각 조건 20개)입니다. **Q1** 흔한 값, **Q2** 드문 `user.id` 하나 + 같은 행의 값 19개,
**Q3** OR 위주(이벤트 payload 5종에 걸친 아이템 하나), **Q4** 드문 키 10개 OR + 키·값 쌍 10개. JSON에서는 조건이
`LogAttributes.a.b::String ILIKE '%v%'`(따옴표 없음) 또는 `= 'v'`(따옴표)가 되고, 타입 힌트가 있는 경로는 캐스트를
생략합니다. `j_index` 따옴표 형식은 `indexHint(hasAllTokens(toJSONString(LogAttributes), 'v'))`를 덧붙인 직접 쓴
SQL입니다. ClickStack 검색창은 이 SQL을 만들지 않습니다.

### 결과 (warm ms / cold ms, 읽은 행 / 10,000,000)

| | 형식 | b_kv | b_items | j_default | j_typed | j_map_shared | j_index |
|---|---|---|---|---|---|---|---|
| Q1 흔한 값 | 따옴표 없음 | 2,124 / 7,820 | 1,357 / 4,630 | 1,284 / 13,985 | 831 / 10,399 | 1,134 / 16,160 | 1,429 / 13,063 |
| | 따옴표 | 1,449 / 5,962 | **154** / 2,461 | 1,193 / 13,279 | 821 / 9,959 | 1,551 / 13,662 | 927 / 17,761 |
| Q2 드문 값 | 따옴표 없음 | 760 / 1,690 (106k) | 977 / 3,915 | 379 / 6,695 | 302 / 4,962 | 355 / 4,812 | 567 / 5,255 |
| | 따옴표 | **44** / 1,633 (106k) | 52 / 1,739 (106k) | 247 / 11,364 | 197 / 9,650 | 249 / 4,572 | 209 / 3,487 (57k) |
| Q3 OR 위주 | 따옴표 없음 | 2,574 / 7,821 | 2,051 / 6,057 | 10,365 / 20,774 | 9,421 / 17,560 | 6,558 / 15,356 | 7,434 / 17,447 |
| | 따옴표 | 1,218 / 4,975 (8.1M) | **283** / 2,375 (2.3M) | 2,323 / 12,720 | 1,474 / 9,762 | 3,079 / 11,557 | 3,341 / 13,221 |
| Q4 드문 키 + 쌍 | 따옴표 없음 | 1,725 / 4,772 (6.9M) | 1,573 / 4,618 | 692 / 6,085 | 659 / 6,103 | 1,811 / 5,105 | 1,059 / 5,175 |
| | 따옴표 | 1,153 / 3,349 (6.9M) | **32** / 1,228 (33k) | 957 / 6,198 | 644 / 5,653 | 1,813 / 4,967 | 654 / 4,351 (4.8M) |

따로 적지 않은 칸은 1,000만 행을 모두 읽었습니다. 같은 1,000만 행의 저장 크기: 데이터 `b_kv` / `b_items` 505 MiB,
`j_default` 908 MiB, `j_typed` 863 MiB, `j_map_shared` 549 MiB, `j_index` 910 MiB. 색인 `b_kv` 640 MiB,
`b_items` 852 MiB, `j_index` 671 MiB. cold 쿼리의 최대 메모리: Map 구성 8–98 MiB, JSON 190–940 MiB.

### 확인한 것

1. **머지가 끝난 JSON은 warm에서는 느리지 않지만 cold에서 비용을 치릅니다.** 값 색인이 없으면 JSON은 필터에 나온
   경로만 읽기 때문에 스캔에서 읽는 바이트가 Map보다 적고(Q1: 1.34 GiB 대 3.5 GiB, `j_typed` 337 MiB) Q1·Q2·Q4에서는
   JSON 대부분의 warm 시간이 `b_kv`와 같거나 더 빠릅니다. cold에서는 JSON이 3.5–21초로, Map 구성의 1.2–7.8초보다 오래 걸렸고 메모리도 3–10배
   썼습니다. 재시작이나 pod 교체 뒤 첫 검색이 사용자가 체감하는 시간입니다.
2. **JSON 설정 중 비용 없이 효과가 있는 것은 타입 힌트입니다.** `j_typed`는 8개 행 중 7개에서 가장 빠른 JSON 구성이었고,
   흔한 값 검색에서 읽은 바이트가 4분의 1이었습니다. 저장 공간은 늘지 않았습니다(863 MiB 대 908 MiB).
3. **드문 값은 여전히 색인이 필요하고, ClickStack이 쓰는 색인은 Map 구성에만 있습니다.** Q2 따옴표: `b_kv`는 warm 44 ms,
   cold 1.6초(106k 행). 색인이 없는 JSON 구성은 모두 1,000만 행을 읽었습니다(warm 197–249 ms, cold 4.6–11.4초).
   `toJSONString` 토큰 색인(`j_index`)은 2,292개 granule 중 13개로 줄였지만(209 ms, cold 3.5초), 직접 쓴 `indexHint`
   SQL로만 가능했고 색인이 671 MiB였습니다.
4. **JSON에서 따옴표 없는 조건이 가장 비쌉니다.** Q3 따옴표 없음은 모든 JSON 구성에서 14.8–16.7 GiB를 읽었고(따옴표는
   1.4–2.9 GiB) warm 6.6–10.4초가 걸렸습니다. Map 구성에서는 같은 필터가 3.7 GiB, 2.1–2.6초였습니다.
5. **조건 조합은 여전히 `key=value` items가 가장 빠릅니다.** `b_items` 따옴표: Q4 32 ms(33k 행), Q3 283 ms(2.3M 행).
   26.8의 JSON 설정에는 이에 해당하는 것이 없고, 가장 가까운 `j_index`도 Q4에서 4.8M 행을 읽었습니다.
6. **shared data를 `map`으로 두면 저장 공간이 40 % 줄고 드문 키 검색이 느려집니다.** `j_map_shared`는 549 MiB(908 MiB 대비),
   Q1·Q2는 비슷하고, 조건 대부분이 shared data에 있는 Q4에서 2–3배 느렸습니다(warm 1.8초 대 0.6–1.0초).

정리하면, 키가 많은 ClickStack 검색에는 items 색인을 둔 Map 스키마가 계속 기본값입니다. 로그가 이미 `JSON`이라면
머지를 끝내고, 자주 쓰는 경로에 타입 힌트를 주고, 사용자에게 따옴표 검색을 쓰도록 안내합니다.

### 실행

```bash
export CH_HOST=... CH_USER=... CH_PASSWORD=...   # ClickHouse Cloud 서비스
clickhouse client --host $CH_HOST --secure --user $CH_USER --password "$CH_PASSWORD" --multiquery < sql/01_schema.sql
clickhouse client ... --multiquery < sql/02_load.sql      # src에 1,000만 행
clickhouse client ... --multiquery < sql/02b_copy.sql     # 같은 행을 모든 구성에 복사 + OPTIMIZE FINAL
python3 bin/run_queries.py --run-id r1                    # Q1–Q4 × 구성 × 형식, cold + warm, max_threads 4
sed 's/RUN_ID/r1/' sql/04_results.sql | clickhouse client ... --multiquery --format Markdown
clickhouse client ... -q "DROP DATABASE wide_json_lab"
```

결과는 `--format Markdown`이나 `TSV`로 보세요. 이번 실행에서 Pretty 형식은 48행 표 중 2행을 빼고 보여 줬습니다.
