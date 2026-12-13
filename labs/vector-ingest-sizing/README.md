# Sizing a ClickStack service for a Vector log stream

[English](#english) | [한국어](#한국어)

## English

How much compute does a steady log stream need, and what does a month cost? This lab sends logs from Vector at a fixed
rate (~5 MB/s raw, about 430 GB a day) into a ClickHouse Cloud service with the managed ClickStack log schema, measures
what ingest takes (rows/s, raw MB/s, compression, insert and merge CPU and memory), and turns that into a monthly cost
table over replicas, minimum memory and a read/write split, next to the Managed Observability per-GB price.

### Conditions

- 2026-12-13, 01:55–02:11 UTC (900 s of sending). ClickHouse Cloud 26.8.1.969, AWS ap-northeast-2, 2 replicas ×
  16 GiB / 4 vCPU for the whole run (autoscaling range 8–120 GiB; checked with `CGroupMemoryTotal`). Shared service:
  another generator was inserting at the same time. CPU below is counted from these inserts' and merges' own
  `ProfileEvents`, so other work does not enter it.
- Vector 0.61.0 in Docker (`--cpus 4 --memory 2g`), `demo_logs` (`apache_common`) → `throttle` → `remap` into the
  ClickStack log shape (Body, ServiceName, severity, trace ids, `k8s.*` resource attributes, `http.*` and request
  attributes) → `clickhouse` sink, gzip, batches of 10 MB or 1 s.
- Table (`sql/01_schema.sql`): the DDL managed ClickStack creates for `otel_logs` (text indexes on trace id, map keys
  and values, and `lower(Body)`), `PARTITION BY toDate(Timestamp)`, TTL 30 days.
- Raw bytes = the length of body, ids and every attribute key and value, which is close to what a per-GB price counts.

### Results (2026-12-13, conditions above)

| Measure | Value |
|---|---|
| Rows | 9,008,155 in 900 s = 9,834 rows/s |
| Raw | 4.76 GiB = 5.58 MB/s (482 GB/day at this rate), body 159 B on average |
| On disk | 0.93 GiB data + 1.06 GiB text indexes = 1.97 GiB; raw / disk 2.42, column data alone 4.2× |
| Inserts | 2,265 (one per Vector batch, ~4,000 rows each), p50 168 ms, p95 200 ms, max 51 MiB, 0 failed |
| Insert CPU | 0.18 vCPU on average |
| Merges | 455 merges, 0.34 vCPU on average, max 623 MiB; 5 active parts at the end |
| Ingest total | ~0.52 vCPU on average, about 13% of the smallest service (2 × 8 GiB = 4 vCPU) |

Monthly cost, 430 GB/day kept 30 days, GCP us-central1, from `bin/cost.py --gb-day 430 --ratio 2.42` (estimate, not
a quote; prices read from clickhouse.com/pricing on 2026-12-13; 730 h; storage 5.33 TB = $117 included in each row;
egress, ClickPipes and extra backups left out):

| Layout | Scale $/month | Enterprise $/month |
|---|---|---|
| One service, 2 × 8 GiB always on | 483 | 595 |
| One service, 2 × 16 GiB | 848 | 1,073 |
| One service, 2 × 32 GiB | 1,579 | 2,029 |
| One service, 3 × 8 GiB | 665 | 834 |
| One service, 3 × 16 GiB | 1,213 | 1,551 |
| One service, 3 × 32 GiB | 2,310 | 2,984 |
| Write 2 × 8 GiB always on + read 2 × 16 GiB idle half the month | 848 | 1,073 |
| Write 2 × 16 GiB always on + read 2 × 32 GiB idle half the month | 1,579 | 2,029 |
| Managed Observability (beta), $0.10 / $0.13 per GB, nothing to size | 1,290 | 1,677 |

Managed Observability after the beta (list price, twice the beta rate): Scale 2,580, Enterprise 3,354 $/month.
For AWS ap-northeast-2 run `bin/cost.py --region aws-ap-northeast-2`.

### Findings

1. **Ingest at this rate is small.** 5.6 MB/s raw took about half a vCPU on average, insert and merge together, with
   inserts under 52 MiB and merges under 623 MiB. The smallest self-managed size (2 × 8 GiB) carries it with room to
   spare. What sets the size is the searches and dashboards on top, not the stream.
2. **Batching matters more than size.** Vector's 10 MB / 1 s batches gave ~2.5 inserts per second at ~4,000 rows,
   which merges keep up with (5 active parts at the end). Smaller batches multiply parts and merge work.
3. **The text indexes are as big as the data.** On this synthetic log content the text indexes the managed schema
   creates took 1.06 GiB beside 0.93 GiB of columns. Real logs repeat more than `demo_logs` and usually compress
   better, so 2.42 is a conservative ratio (not measured on real logs).
4. **Self-managed is cheaper on compute, Managed Observability needs no sizing.** At 430 GB/day, 2 × 8 GiB Scale is
   about $480/month against $1,290 for Managed Observability at the beta price ($2,580 at list). A read/write split
   only pays off when reads can idle; with dashboards open all day it costs the same as one bigger service.

### What this does not show

- 15 minutes of sending. Over 30 days, parts grow and single merges get bigger; TTL drops of whole days were not seen.
- Run on AWS Seoul; the cost table uses GCP us-central1 prices for the same sizes.
- No search or dashboard load: the compute needed for reads is not measured here.

### Run

```bash
set -a; . <your service env: CH_HOST, CH_USER, CH_PASSWORD>; set +a
bin/run.sh 10000 900      # events per second, seconds; prints the tables above
bin/cost.py --gb-day 430 --ratio 2.42
clickhouse client --host "$CH_HOST" --secure --user "$CH_USER" --password "$CH_PASSWORD" -q "DROP DATABASE vector_sizing"
```

## 한국어

일정한 로그 스트림에 컴퓨트가 얼마나 필요하고 한 달에 얼마인가? 이 실습은 Vector로 로그를 일정한 속도(원본 약 5 MB/s,
하루 약 430 GB)로 managed ClickStack 로그 스키마의 ClickHouse Cloud 서비스에 보내고, 적재에 드는 것(rows/s, 원본 MB/s,
압축, INSERT·merge CPU와 메모리)을 잰 뒤, 레플리카 수·최소 메모리·읽기/쓰기 분리에 따른 월 비용 표를 Managed Observability
GB당 가격과 나란히 만듭니다.

### 조건

- 2026-12-13, 01:55–02:11 UTC(900초 전송). ClickHouse Cloud 26.8.1.969, AWS ap-northeast-2, 실행 내내 레플리카 2개 ×
  16 GiB / vCPU 4(자동 확장 범위 8–120 GiB, `CGroupMemoryTotal`로 확인). 공유 서비스라 다른 생성기도 동시에 적재했습니다.
  아래 CPU는 이 INSERT와 merge의 `ProfileEvents`에서만 세므로 다른 작업은 들어가지 않습니다.
- Docker의 Vector 0.61.0(`--cpus 4 --memory 2g`): `demo_logs`(`apache_common`) → `throttle` → `remap`으로 ClickStack 로그
  형태(Body, ServiceName, severity, trace id, `k8s.*` 리소스 속성, `http.*`·요청 속성) → `clickhouse` sink, gzip, 10 MB 또는
  1초 배치.
- 테이블(`sql/01_schema.sql`): managed ClickStack이 만드는 `otel_logs` DDL(trace id·map 키와 값·`lower(Body)`의 text 인덱스),
  `PARTITION BY toDate(Timestamp)`, TTL 30일.
- 원본 바이트 = body, id, 모든 속성 키와 값의 길이. GB당 가격이 세는 양과 가깝습니다.

### 결과 (2026-12-13, 위 조건)

수치는 위 English 표와 같습니다. 요약:

- 900초에 9,008,155행 = 9,834 rows/s, 원본 4.76 GiB = 5.58 MB/s(이 속도면 하루 482 GB).
- 디스크: 데이터 0.93 GiB + text 인덱스 1.06 GiB = 1.97 GiB, 원본 대비 2.42배(컬럼 데이터만은 4.2배).
- INSERT 2,265번(배치당 약 4,000행), p95 200 ms, 최대 51 MiB, 실패 0. INSERT CPU 평균 0.18 vCPU, merge 0.34 vCPU(최대
  623 MiB). 적재 전체 약 0.52 vCPU로 가장 작은 서비스(2 × 8 GiB = vCPU 4)의 약 13%.
- 월 비용(추정, GCP us-central1, 30일 보관, 저장 5.33 TB = $117 포함): 2 × 8 GiB Scale $483 · Enterprise $595,
  2 × 16 GiB $848 · $1,073, 3 × 16 GiB $1,213 · $1,551. Managed Observability 베타 $1,290 · $1,677(정가 $2,580 · $3,354).

### 발견

1. **이 속도의 적재는 작습니다.** 원본 5.6 MB/s에 INSERT와 merge를 합쳐 평균 반 vCPU 정도였고, INSERT는 52 MiB, merge는
   623 MiB 아래였습니다. 가장 작은 self-managed 크기(2 × 8 GiB)로 여유 있게 받습니다. 크기를 정하는 것은 스트림이 아니라 그
   위의 검색과 대시보드입니다.
2. **크기보다 배치가 중요합니다.** Vector의 10 MB / 1초 배치로 초당 약 2.5번, 약 4,000행씩 들어갔고 merge가 따라잡았습니다
   (끝에 active part 5개). 배치가 작으면 part와 merge 작업이 늘어납니다.
3. **text 인덱스가 데이터만큼 큽니다.** 이 합성 로그에서 managed 스키마의 text 인덱스가 컬럼 0.93 GiB 옆에 1.06 GiB를
   차지했습니다. 실제 로그는 `demo_logs`보다 반복이 많아 보통 더 잘 압축되므로 2.42는 보수적인 비율입니다(실제 로그로 재지 않음).
4. **컴퓨트는 self-managed가 싸고, Managed Observability는 크기를 정할 필요가 없습니다.** 하루 430 GB에서 2 × 8 GiB Scale은
   월 약 $480, Managed Observability는 베타 가격으로 $1,290(정가 $2,580)입니다. 읽기/쓰기 분리는 읽기 쪽이 쉴 수 있을 때만
   이득이고, 대시보드가 종일 열려 있으면 더 큰 서비스 하나와 비용이 같습니다.

### 보여주지 않는 것

- 15분 전송입니다. 30일 동안에는 part가 커지고 merge 한 번도 커집니다. 하루 단위 TTL 삭제는 보지 못했습니다.
- AWS 서울에서 실행했고, 비용 표는 같은 크기의 GCP us-central1 가격입니다.
- 검색·대시보드 부하는 없습니다. 읽기에 필요한 컴퓨트는 여기서 재지 않았습니다.

### 실행

위 English 절의 명령과 같습니다.
