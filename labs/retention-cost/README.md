# Retention cost: codecs and TTL on the OTel tables

[English](#english) | [한국어](#한국어)

## English

How long you keep logs and traces is paid for twice: in bytes on disk, and in the work of getting rid of them. This lab measures both on
the tables ClickStack creates itself. It changes one thing at a time and reads the cost from `system.parts` and `system.part_log`.

> **Verified on 2026-12-30**: ClickStack/HyperDX 2.49.0 all-in-one (ClickHouse 26.10.3.7), Docker Desktop on macOS, 6 CPUs and 6 GB.
> Data: the server's own `text_log` and `opentelemetry_span_log` while it ran 120,000 queries, so messages, IDs and durations are real; the Kubernetes
> attributes and the 24-hour spread are synthetic. 2.52 million log rows and 582,160 spans. All output: [`results/2026-12-30-local.txt`](results/2026-12-30-local.txt).
> Not measured: Managed ClickStack, object storage, replicas. Other work was running on the machine, so read the CPU columns as ranges, not to the decimal.

### Results

**Codecs.** Same rows, one merged part. ClickStack ships `ZSTD(3)` on every large column. CPU is the median of three rounds.

| | Logs, MiB (columns + indexes) | vs shipped | insert / merge CPU s | Traces, MiB (columns + indexes) | vs shipped |
|---|---|---|---|---|---|
| `LZ4` | 37.9 + 31.5 | +31 % | 3.8 / 1.6 | 37.1 + 8.9 | +51 % |
| `ZSTD(1)` | 23.9 + 31.5 | +5 % | 4.2 / 2.1 | 22.7 + 8.9 | +4 % |
| **`ZSTD(3)`, shipped** | 21.3 + 31.5 | | 3.3 / 2.2 | 21.5 + 8.9 | |
| `ZSTD(6)` | 16.5 + 31.5 | −9 % | 4.3 / 3.5 | 19.9 + 8.9 | −5 % |
| `ZSTD(9)` | 16.1 + 31.5 | −10 % | 5.4 / 4.3 | 20.3 + 8.9 | −4 % |
| `DoubleDelta` on `Timestamp` | 22.6 + 31.5 | +3 % | 4.2 / 2.2 | 22.5 + 8.9 | +3 % |
| `ZSTD(3)` for the indexes too | 21.1 + 29.7 | −4 % | 3.9 / 2.2 | 21.5 + 7.0 | −6 % |
| no text indexes | 21.0 + 0 | **−60 %** | 1.6 / 1.4 | 21.5 + 0 | −29 % |

**Expiring data.** Seven days of logs, one part per day, 1,139,481 rows and 134 MiB per table.

| Goal | How | Rows read | MiB written | CPU s | Result |
|---|---|---|---|---|---|
| Keep 3 days | shipped: `ttl_only_drop_parts = 1` | 0 | 0 | 0.05 | expired days dropped |
| | `ttl_only_drop_parts = 0` | 162,783 | 22 | 0.6 | also deletes inside the day that is half expired |
| One service 1 day, the rest 30 | `TTL … DELETE WHERE`, shipped setting | 0 | 0 | 0 | **nothing is deleted** |
| | the same, `ttl_only_drop_parts = 0` | 1,139,481 | **157** | 4.2 | works, every day rewritten |
| | the service in its own partitions | 0 | 0.1 | 0.07 | works |
| Shorten 30 to 3 days | `ALTER … MODIFY TTL`, shipped setting | 1,139,481 (one column) | 0.3 | 0.2 | works |
| | the same, `ttl_only_drop_parts = 0` | 1,259,085 | 75 | 3.8 | works, kept days rewritten |
| Empty `Body` after 3 days | column TTL, either setting | 813,915 | 116 | 2.6–2.9 | 134 → 114 MiB |
| `ZSTD(9)` after 3 days | `TTL … RECOMPRESS`, shipped columns | 651,132 | 66 | 1.7 | **columns unchanged**, indexes smaller: 134 → 124 MiB |
| | the same, big columns without a codec | 651,132 | 62 | 2.8 | 161 → 131 MiB |

### What it shows

1. **In the log table, most of the space is text indexes.** They take 60 % of the logs and 29 % of the traces, and about half of the insert CPU. No column codec
   touches them. They earn it: finding one word in a day of logs took 3 ms and 4 ms of CPU, against 37 ms and 122 ms without. If you never search a
   field, its index is the first thing to remove.
2. **The shipped `ZSTD(3)` is a good default.** `LZ4` costs 31–51 % more space. `ZSTD(9)` saves 10 % of the logs for twice the merge CPU, and nothing over `ZSTD(6)` on traces.
3. **The indexes are stored with the table's default codec, which is `LZ4`.** `default_compression_codec = 'ZSTD(3)'` as a table setting saved 4 % and 6 % with the same
   search time. It applies to parts written afterwards.
4. **Dropping whole parts is free; deleting rows is not.** With `ttl_only_drop_parts = 0` a day is rewritten again and again as it expires. Sped up 960 times
   (24 h to 90 s, the 4-hour merge interval to 15 s), one day was read 4.4 times and 107 MiB were written before it was gone. With the shipped setting: one job, nothing read.
5. **A per-service TTL is silently ignored on the shipped table.** `TTL … DELETE WHERE` never starts a merge while `ttl_only_drop_parts = 1`. It is applied only if the part is
   merged for another reason: after `OPTIMIZE … FINAL` the service went from 352,226 rows to 37,733. Do not rely on it.
6. **Put short-lived data in its own partition.** Then whole parts expire, and nothing is rewritten (below). A separate table does the same.
7. **`RECOMPRESS` does not touch a column that names its own codec**, and ClickStack's columns do: `Body` and `LogAttributes` were the same size before and after, for 66 MiB of writes.
   Without their codecs those columns start as `LZ4`, so the table is larger until the rule runs, and ends larger than the shipped one recompressed (131 against 124 MiB).
8. **Changing `HYPERDX_OTEL_EXPORTER_TABLES_TTL` later changes nothing.** It is used when the tables are created. Restarted on the same data with `168h` instead of `72h`, every table kept 3 days.
   Use `ALTER`, and remember the rollup tables (`otel_logs_kv_rollup_15m`, `otel_traces_kv_rollup_15m`) and the metric tables have their own TTL.

### The part to copy

Shorten retention. Cheap with the shipped setting:

```sql
ALTER TABLE otel_logs MODIFY TTL toDateTime(Timestamp) + toIntervalDay(7);
ALTER TABLE otel_logs_kv_rollup_15m MODIFY TTL Timestamp + toIntervalDay(7);
```

One noisy service for 1 day, everything else for 30. The partition key cannot be altered, so this needs a new table:

```sql
PARTITION BY (toDate(Timestamp), ServiceName = 'storage')
TTL toDateTime(Timestamp) + if(ServiceName = 'storage', toIntervalDay(1), toIntervalDay(30))
SETTINGS ttl_only_drop_parts = 1
```

Every part now belongs to one group, so there are up to twice as many parts. Keep the number of groups small.

### Run it

Needs Docker (up to 6 GB of memory) and Python 3. Port 29123 on localhost. About 12 minutes in total.

```bash
cd labs/retention-cost
bin/up.sh                    # ClickStack, 120,000 queries, one day of logs and spans
python3 bin/codecs.py        # codecs and indexes: logs, traces, search (about 6 minutes)
python3 bin/ttl.py           # the ways to expire data (about 2 minutes)
python3 bin/ttl.py rolling   # one day expiring hour by hour, sped up
bin/ttl_env.sh               # the TTL variable, on a second container of its own
bin/down.sh                  # container and data
```

`ttl.py` counts back from today, so how much of the half-expired day is deleted depends on the time of day (UTC).

Sources, read on 2026-12-30: the table definitions in the running container, the setting descriptions in `system.merge_tree_settings`.
Background: [Manage data with TTL](https://clickhouse.com/docs/guides/developer/ttl).

## 한국어

로그와 트레이스의 보존 기간에는 비용이 두 번 든다. 디스크에 쌓이는 용량이 하나고, 기한이 지난 데이터를 지우는 작업이 다른 하나다. 이 실습은 ClickStack이 직접
만든 테이블에서 둘을 모두 잰다. 한 번에 하나씩만 바꾸고, 비용은 `system.parts`와 `system.part_log`에서 읽는다.

> **2026-12-30 검증**: ClickStack/HyperDX 2.49.0 all-in-one(ClickHouse 26.10.3.7), macOS의 Docker Desktop, CPU 6개와 메모리 6 GB.
> 데이터: 서버가 쿼리 12만 건을 처리하는 동안 남긴 자신의 `text_log`와 `opentelemetry_span_log`. 메시지, ID, 소요 시간은 실제 값이고, Kubernetes 속성과 24시간에
> 걸친 시각은 만든 값이다. 로그 252만 행, 스팬 582,160개. 전체 출력은 [`results/2026-12-30-local.txt`](results/2026-12-30-local.txt)에 있다.
> 재지 않은 것: Managed ClickStack, 오브젝트 스토리지, 복제본. 같은 컴퓨터에서 다른 작업도 돌고 있었으므로 CPU 값은 소수점까지 비교하지 말고 대략의 크기로 본다.

### 결과

**코덱.** 같은 행을 파트 하나로 병합한 크기다. ClickStack은 큰 컬럼 모두에 `ZSTD(3)`을 쓴다. CPU는 세 번 잰 값의 중앙값이다.

| | 로그, MiB(컬럼 + 인덱스) | 기본 대비 | 삽입 / 병합 CPU 초 | 트레이스, MiB(컬럼 + 인덱스) | 기본 대비 |
|---|---|---|---|---|---|
| `LZ4` | 37.9 + 31.5 | +31 % | 3.8 / 1.6 | 37.1 + 8.9 | +51 % |
| `ZSTD(1)` | 23.9 + 31.5 | +5 % | 4.2 / 2.1 | 22.7 + 8.9 | +4 % |
| **`ZSTD(3)`, 기본** | 21.3 + 31.5 | | 3.3 / 2.2 | 21.5 + 8.9 | |
| `ZSTD(6)` | 16.5 + 31.5 | −9 % | 4.3 / 3.5 | 19.9 + 8.9 | −5 % |
| `ZSTD(9)` | 16.1 + 31.5 | −10 % | 5.4 / 4.3 | 20.3 + 8.9 | −4 % |
| `Timestamp`에 `DoubleDelta` | 22.6 + 31.5 | +3 % | 4.2 / 2.2 | 22.5 + 8.9 | +3 % |
| 인덱스에도 `ZSTD(3)` | 21.1 + 29.7 | −4 % | 3.9 / 2.2 | 21.5 + 7.0 | −6 % |
| 텍스트 인덱스 없음 | 21.0 + 0 | **−60 %** | 1.6 / 1.4 | 21.5 + 0 | −29 % |

**데이터 만료.** 7일치 로그, 하루에 파트 하나, 테이블마다 1,139,481행에 134 MiB다.

| 목적 | 방법 | 읽은 행 | 쓴 양(MiB) | CPU 초 | 결과 |
|---|---|---|---|---|---|
| 3일 보존 | 기본 설정 `ttl_only_drop_parts = 1` | 0 | 0 | 0.05 | 기한이 지난 날짜를 통째로 삭제 |
| | `ttl_only_drop_parts = 0` | 162,783 | 22 | 0.6 | 절반쯤 만료된 날짜 안의 행도 삭제 |
| 한 서비스만 1일, 나머지 30일 | `TTL … DELETE WHERE`, 기본 설정 | 0 | 0 | 0 | **아무것도 지워지지 않음** |
| | 같은 규칙, `ttl_only_drop_parts = 0` | 1,139,481 | **157** | 4.2 | 지워지지만 모든 날짜를 다시 씀 |
| | 그 서비스를 별도 파티션으로 분리 | 0 | 0.1 | 0.07 | 지워짐 |
| 30일에서 3일로 단축 | `ALTER … MODIFY TTL`, 기본 설정 | 1,139,481(컬럼 하나) | 0.3 | 0.2 | 지워짐 |
| | 같은 문장, `ttl_only_drop_parts = 0` | 1,259,085 | 75 | 3.8 | 지워지지만 남는 날짜까지 다시 씀 |
| 3일 뒤 `Body` 비우기 | 컬럼 TTL, 두 설정 모두 | 813,915 | 116 | 2.6~2.9 | 134 → 114 MiB |
| 3일 뒤 `ZSTD(9)` | `TTL … RECOMPRESS`, 기본 컬럼 | 651,132 | 66 | 1.7 | **컬럼은 그대로**, 인덱스만 줄어 134 → 124 MiB |
| | 같은 규칙, 큰 컬럼의 코덱을 뺀 경우 | 651,132 | 62 | 2.8 | 161 → 131 MiB |

### 확인한 것

1. **로그 테이블에서 가장 큰 것은 텍스트 인덱스다.** 로그 용량의 60 %, 트레이스 용량의 29 %를 차지하고 삽입 CPU도 절반쯤 쓴다. 컬럼 코덱을 바꿔도 줄지 않는다.
   대신 그만한 값을 한다. 하루치 로그에서 단어 하나를 찾는 데 3 ms(CPU 4 ms)가 걸렸고, 인덱스가 없으면 37 ms(CPU 122 ms)였다. 검색하지 않는 필드가 있다면 그 인덱스부터 없앤다.
2. **기본값 `ZSTD(3)`은 적절하다.** `LZ4`는 31~51 % 더 크다. `ZSTD(9)`는 로그를 10 % 줄이는 대신 병합 CPU가 두 배로 들고, 트레이스에서는 `ZSTD(6)`보다 나을 게 없다.
3. **인덱스는 테이블의 기본 코덱인 `LZ4`로 저장된다.** 테이블 설정에 `default_compression_codec = 'ZSTD(3)'`을 넣으면 각각 4 %, 6 % 줄고 검색 시간은 같았다. 설정한 뒤에 쓰는 파트부터 적용된다.
4. **파트를 통째로 지우는 것은 공짜지만 행을 지우는 것은 아니다.** `ttl_only_drop_parts = 0`이면 하루치가 만료되는 동안 같은 데이터를 계속 다시 쓴다. 960배 빠르게
   돌렸을 때(24시간을 90초로, 4시간인 병합 간격을 15초로) 하루치가 다 사라질 때까지 그 하루를 4.4번 읽고 107 MiB를 썼다. 기본 설정에서는 작업 한 번에 읽은 것이 없었다.
5. **기본 테이블에서는 서비스별 TTL이 경고 없이 무시된다.** `ttl_only_drop_parts = 1`이면 `TTL … DELETE WHERE`가 스스로 병합을 시작하지 않는다. 다른 이유로 파트가 병합될 때만
   적용된다. `OPTIMIZE … FINAL`을 실행하자 그 서비스의 행이 352,226개에서 37,733개로 줄었다. 이 동작에 기대면 안 된다.
6. **보존 기간이 짧은 데이터는 파티션을 나눈다.** 그러면 파트가 통째로 만료되고 다시 쓰는 것이 없다(아래). 테이블을 따로 두어도 된다.
7. **`RECOMPRESS`는 코덱을 직접 지정한 컬럼에는 적용되지 않는다.** ClickStack의 컬럼이 그렇다. 66 MiB를 쓰고도 `Body`와 `LogAttributes`의 크기는 그대로였다.
   코덱을 빼면 그 컬럼은 `LZ4`로 시작하므로 규칙이 실행되기 전까지 테이블이 더 크고, 끝난 뒤에도 기본 테이블보다 크다(131 대 124 MiB).
8. **`HYPERDX_OTEL_EXPORTER_TABLES_TTL`은 나중에 바꿔도 소용이 없다.** 테이블을 만들 때만 쓰는 값이다. 같은 데이터에서 `72h`를 `168h`로 바꿔 다시 시작해도 모든 테이블이 3일 그대로였다.
   `ALTER`를 쓴다. 롤업 테이블(`otel_logs_kv_rollup_15m`, `otel_traces_kv_rollup_15m`)과 메트릭 테이블의 TTL은 따로 있다는 점도 기억한다.

### 가져다 쓸 부분

보존 기간 단축. 기본 설정에서는 부담이 거의 없다.

```sql
ALTER TABLE otel_logs MODIFY TTL toDateTime(Timestamp) + toIntervalDay(7);
ALTER TABLE otel_logs_kv_rollup_15m MODIFY TTL Timestamp + toIntervalDay(7);
```

로그가 많은 서비스 하나만 1일, 나머지는 30일. 파티션 키는 `ALTER`로 바꿀 수 없으므로 테이블을 새로 만들어야 한다.

```sql
PARTITION BY (toDate(Timestamp), ServiceName = 'storage')
TTL toDateTime(Timestamp) + if(ServiceName = 'storage', toIntervalDay(1), toIntervalDay(30))
SETTINGS ttl_only_drop_parts = 1
```

파트마다 한 그룹의 데이터만 들어가므로 파트 수는 최대 두 배가 된다. 그룹은 몇 개로만 나눈다.

### 실행

Docker(메모리 최대 6 GB)와 Python 3이 필요하다. localhost의 29123 포트를 쓴다. 모두 12분쯤 걸린다.

```bash
cd labs/retention-cost
bin/up.sh                    # ClickStack, 쿼리 12만 건, 하루치 로그와 스팬
python3 bin/codecs.py        # 코덱과 인덱스: 로그, 트레이스, 검색(약 6분)
python3 bin/ttl.py           # 데이터를 만료시키는 방법들(약 2분)
python3 bin/ttl.py rolling   # 하루치가 시간 순서로 만료되는 과정을 빠르게 재현
bin/ttl_env.sh               # TTL 환경 변수 확인, 별도 컨테이너 사용
bin/down.sh                  # 컨테이너와 데이터 삭제
```

`ttl.py`는 오늘을 기준으로 날짜를 세므로, 절반쯤 만료된 날짜에서 지워지는 양은 실행한 시각(UTC)에 따라 다르다.

출처(2026-12-30 확인): 실행 중인 컨테이너의 테이블 정의, `system.merge_tree_settings`의 설정 설명.
참고: [Manage data with TTL](https://clickhouse.com/docs/guides/developer/ttl).
