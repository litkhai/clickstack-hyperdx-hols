# Trace sampling: head against tail, and getting the numbers back in ClickStack

[English](#english) | [한국어](#한국어)

## English

Keeping 10 % of the traces cuts storage by about 90 %. This lab measures what else it cuts. One generator sends the same
spans down five paths at once, each into its own ClickHouse database, so every difference comes from the sampling:

| Variant | Path |
|---|---|
| `all` | everything stored, the reference |
| `head` | `probabilistic_sampler`, 10 % by trace ID |
| `tail` | `tail_sampling` on two collectors behind `load_balancing` by trace ID: every trace with an error, every trace over 1 s, 10 % of the rest |
| `split` | the same policies, but the load balancer routes by `service` (a mistake) |
| `short` | the same policies, but `decision_wait` is 2 s while slow traces take 3–6 s (a mistake) |

> **Verified on 2026-12-30**: ClickStack/HyperDX 2.49.0 all-in-one (ClickHouse 26.10.3.7), OTel Collector contrib 0.167.0,
> Docker Desktop on macOS. Each run: 30,000 traces, about 279,000 spans in 60 s; about 1 % of the traces have an error, half of them
> handled so that the request succeeds; 0.5 % are slow; 14 partner services get 8 calls each. Tables below: seed 7. Seeds 8 and 9 gave
> the same picture; all output is in [`results/2026-12-30-local.txt`](results/2026-12-30-local.txt).
> Synthetic data, one ClickHouse node. Not measured: collector CPU and memory at production rates, Managed ClickStack.

### Results

**What is kept.** "Whole" means every span the generator sent is stored.

| | Spans | Compressed | Error traces, whole (of 302) | Slow traces, whole (of 150) | Traces with missing spans | Partner services on the map (of 14) |
|---|---|---|---|---|---|---|
| `all` | 278,936 | 11.24 MiB | 302 | 150 | 0 | 14 |
| `head` | 9.7 % | 1.03 MiB | **30** | **16** | 0 | 4 |
| `tail` | 11.3 % | 1.31 MiB | 302 | 150 | 0 | 9 |
| `split` | 11.2 % | 1.32 MiB | 273 | 150 | **29** | 9 |
| `short` | 10.8 % | 1.22 MiB | 300 | **14** | 0 | 8 |

**What the charts say** for requests on `web`, from stored rows and then weighted by the sampling rate:

| | Requests | weighted | Error rate | weighted | p99 | weighted |
|---|---|---|---|---|---|---|
| `all` | 30,000 | | 0.53 % | | 145 ms | |
| `head` | 2,912 | 29,120 | 0.48 % | 0.48 % | 152 ms | 152 ms |
| `tail` | 3,366 | 29,619 | **4.75 %** | 0.54 % | **5,359 ms** | 151 ms |

### What it shows

1. **Head sampling loses errors at the sampling rate.** It kept 30 of 302 error traces. Its ratios stay fair (0.48 % against 0.53 %),
   but from few samples: seed 8 gave 0.71 % against 0.48 %.
2. **Tail sampling keeps the traces you look for and distorts every chart.** Errors and slow traces are over-represented, so the
   raw error rate is 9 times too high and p99 is 5.4 s instead of 145 ms. Weight the rows or do not chart them.
3. **ClickStack can weight them.** Set *Sample Rate Expression* on the trace source (below). Through ClickStack's own chart API the tail
   source went from 3,366 requests and 4.75 % errors to 29,619 and 0.54 %.
4. **The rate has to be an integer.** ClickStack reads it as `greatest(toUInt64OrZero(toString(<expression>)), 1)`. The threshold for 10 %
   decodes to 9.9991; without `round()` it silently weighs 1 and nothing is corrected.
5. **The tail processor records its rate only behind an alpha feature gate.** Without `processor.tailsamplingprocessor.usetracestate`
   the same traces are kept but `TraceState` is empty, and there is nothing to weight by (control run).
6. **The service map is not weighted in 2.49.0.** Its query has no sample rate, so with the tail source `web` is coloured for 4.75 % errors although
   the source has the expression set. The *Sampling* slider on that page is a different thing: it reads fewer stored traces.
7. **No policy here protects rare edges.** Partners called 8 times disappear from the map with head (4 of 14 left) and tail (9 of 14). If they
   matter, give them a policy, or count calls before sampling (for example with the `span_metrics` connector; not run here).
8. **Routing by `service` breaks traces quietly.** `cart` was hashed to a different collector from the rest. When `payment` failed in a checkout, the
   collector that held only `cart`'s spans saw no error and dropped them, so 29 error traces are stored without `cart`. The span count looks normal.
9. **`decision_wait` must exceed your slowest trace.** At 2 s the slow span had not arrived, so slow traces were judged as normal: 14 of 150 kept,
   no better than head sampling.

| Source setting | Service map on `tail` (rate set): red | Service map on `all` |
|---|---|---|
| ![Sample Rate Expression set to SampleRate in the source settings](images/01-sample-rate-expression.webp) | ![Service map of the tail source, web and api in a darker red](images/02-service-map-tail.webp) | ![Service map of the full data, web and api in light pink, all partners present](images/03-service-map-all.webp) |

### The part to copy

Both samplers write the threshold they applied into the W3C `tracestate` (`ot=th:e666` for 10 %, `ot=th:0` for "always kept"), and the
ClickHouse exporter stores it in `TraceState`. Decode it into a column and name that column in the source settings:

```sql
ALTER TABLE otel_traces MODIFY COLUMN SampleRate UInt64 MATERIALIZED
    toUInt64(round(1 / (1 - reinterpretAsUInt64(reverse(unhex(
        rightPad(extract(TraceState, 'th:([0-9a-f]+)'), 14, '0')))) / pow(2, 56))));
```

Team settings → Sources → your trace source → **Sample Rate Expression**: `SampleRate`. Rows without a threshold count as 1.
The `otel_traces` table ClickStack 2.49.0 creates already has a `SampleRate` column, read from `SpanAttributes['SampleRate']`, so this is `MODIFY COLUMN`; it was run on a copy of that table,
and sets the value for new rows. On a table made by the ClickHouse exporter there is no such column: use `ADD COLUMN`, checked on a copy of the `tail` table, where it also covers rows already stored (29,619 again). For head sampling use `mode: proportional`, as in
[`collector/gateway.yaml`](collector/gateway.yaml); the tail policies are in [`collector/tail.yaml`](collector/tail.yaml).

### Run it

Needs Docker (about 2 GB of memory in use) and Python 3. Ports 28080, 28000, 28123 and 28318 on localhost.

```bash
cd labs/trace-sampling
bin/up.sh                        # ClickStack, three collectors, five tables
bin/run.sh --seed 7              # 60 s of traffic, then the tables above (about 80 s)
python3 bin/clickstack_check.py  # the same numbers through ClickStack; creates the lab's sources
bin/down.sh                      # containers, data and test user
```

The UI is at http://localhost:28080; the test user is in `.env`. After login the browser may land on port 8080: change it back to 28080.
For the control run, remove the `--feature-gates` argument from `docker-compose.yml` and repeat.

Sources, read on 2026-12-30: collector contrib v0.167.0 READMEs of
[tailsamplingprocessor](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/processor/tailsamplingprocessor/README.md),
[probabilisticsamplerprocessor](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/processor/probabilisticsamplerprocessor/README.md) and
[loadbalancingexporter](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/exporter/loadbalancingexporter/README.md);
HyperDX 2.49.0 `renderChartConfig.ts` and `useServiceMap.tsx`.

## 한국어

트레이스를 10 %만 남기면 저장량이 약 90 % 줄어든다. 이 실습은 그때 무엇이 함께 줄어드는지 잰다. 생성기 하나가 같은 스팬을 다섯 경로로 동시에
보내고, 경로마다 다른 ClickHouse 데이터베이스에 저장한다. 그래서 차이는 모두 샘플링에서 나온다.

| 구성 | 경로 |
|---|---|
| `all` | 전부 저장, 기준 |
| `head` | `probabilistic_sampler`, 트레이스 ID로 10 % |
| `tail` | `load_balancing`이 트레이스 ID로 나눠 보내는 Collector 두 대의 `tail_sampling`: 오류가 있는 트레이스 전부, 1초가 넘는 트레이스 전부, 나머지의 10 % |
| `split` | 정책은 같고, 로드밸런서가 `service`로 나눠 보냄(잘못된 설정) |
| `short` | 정책은 같고, 느린 트레이스가 3~6초인데 `decision_wait`이 2초(잘못된 설정) |

> **2026-12-30 검증**: ClickStack/HyperDX 2.49.0 all-in-one(ClickHouse 26.10.3.7), OTel Collector contrib 0.167.0, macOS의 Docker Desktop.
> 실행마다 60초 동안 트레이스 30,000개, 스팬 약 279,000개. 트레이스의 약 1 %에 오류가 있고 그 절반은 상위에서 처리되어 요청은 성공한다. 0.5 %는
> 느리고, 파트너 서비스 14개는 8번씩만 호출된다. 아래 표는 시드 7이다. 시드 8과 9도 같은 양상이었고, 전체 출력은
> [`results/2026-12-30-local.txt`](results/2026-12-30-local.txt)에 있다.
> 합성 데이터, ClickHouse 노드 한 대. 재지 않은 것: 운영 규모에서 Collector의 CPU와 메모리, Managed ClickStack.

### 결과

**무엇이 남는가.** "온전히"는 생성기가 보낸 스팬이 모두 저장됐다는 뜻이다.

| | 스팬 | 압축 크기 | 온전히 남은 오류 트레이스(302개 중) | 온전히 남은 느린 트레이스(150개 중) | 스팬이 빠진 트레이스 | 맵에 남은 파트너 서비스(14개 중) |
|---|---|---|---|---|---|---|
| `all` | 278,936 | 11.24 MiB | 302 | 150 | 0 | 14 |
| `head` | 9.7 % | 1.03 MiB | **30** | **16** | 0 | 4 |
| `tail` | 11.3 % | 1.31 MiB | 302 | 150 | 0 | 9 |
| `split` | 11.2 % | 1.32 MiB | 273 | 150 | **29** | 9 |
| `short` | 10.8 % | 1.22 MiB | 300 | **14** | 0 | 8 |

**차트에는 어떻게 보이는가.** `web`의 요청을 저장된 행 그대로 센 값과 샘플링 비율로 가중한 값이다.

| | 요청 수 | 가중 | 오류율 | 가중 | p99 | 가중 |
|---|---|---|---|---|---|---|
| `all` | 30,000 | | 0.53 % | | 145 ms | |
| `head` | 2,912 | 29,120 | 0.48 % | 0.48 % | 152 ms | 152 ms |
| `tail` | 3,366 | 29,619 | **4.75 %** | 0.54 % | **5,359 ms** | 151 ms |

### 확인한 것

1. **head 샘플링은 오류도 같은 비율로 잃는다.** 오류 트레이스 302개 중 30개만 남았다. 비율은 치우치지 않지만(0.48 % 대 0.53 %) 표본이 적어
   흔들린다. 시드 8에서는 0.48 %가 0.71 %로 나왔다.
2. **tail 샘플링은 찾아볼 트레이스를 남기는 대신 모든 차트를 왜곡한다.** 오류와 느린 트레이스의 비중이 커져서, 그대로 세면 오류율이 9배로 나오고
   p99는 145 ms가 아니라 5.4초가 된다. 가중치를 주거나, 차트로 쓰지 않아야 한다.
3. **ClickStack에서 가중할 수 있다.** 트레이스 소스에 *Sample Rate Expression*을 넣는다(아래). ClickStack 차트 API로 조회했을 때 tail 소스가 요청
   3,366건·오류율 4.75 %에서 29,619건·0.54 %로 바뀌었다.
4. **비율은 정수여야 한다.** ClickStack은 `greatest(toUInt64OrZero(toString(<식>)), 1)`로 읽는다. 10 %의 임계값을 풀면 9.9991이라, `round()`가 없으면
   아무 경고 없이 가중치가 1이 되고 보정되지 않는다.
5. **tail 프로세서는 alpha 기능 게이트를 켜야 비율을 기록한다.** `processor.tailsamplingprocessor.usetracestate` 없이 돌리면 같은 트레이스가 남지만
   `TraceState`가 비어 있어 가중할 근거가 없다(대조 실행).
6. **2.49.0의 서비스 맵은 가중하지 않는다.** 맵 쿼리에 샘플링 비율이 없어서, 소스에 식을 넣어도 tail 소스의 `web`은 오류율 4.75 %의 색으로 나온다.
   그 화면의 *Sampling* 슬라이더는 다른 기능이다. 저장된 트레이스 가운데 일부만 읽는다.
7. **여기 쓴 정책은 드문 호출 관계를 지켜 주지 않는다.** 8번만 호출된 파트너는 head(14개 중 4개)와 tail(14개 중 9개) 모두에서 맵에서 사라진다. 중요하면
   따로 정책을 두거나, 샘플링 전에 호출 수를 센다(예: `span_metrics` 커넥터. 여기서는 돌리지 않았다).
8. **`service`로 나눠 보내면 트레이스가 조용히 깨진다.** 해시 결과 `cart`만 다른 Collector로 갔다. 결제에서 `payment`가 실패하면, `cart`의 스팬만
   가진 Collector에는 오류가 보이지 않아 그 스팬을 버렸다. 그래서 오류 트레이스 29개가 `cart` 없이 저장됐다. 전체 스팬 수는 정상처럼 보인다.
9. **`decision_wait`은 가장 느린 트레이스보다 길어야 한다.** 2초에는 느린 스팬이 아직 오지 않아 느린 트레이스를 정상으로 판단했다. 150개 중 14개만
   남아 head 샘플링과 다를 게 없었다.

| 소스 설정 | `tail` 서비스 맵(비율 설정함): 붉은색 | `all` 서비스 맵 |
|---|---|---|
| ![소스 설정의 Sample Rate Expression에 SampleRate를 넣은 화면](images/01-sample-rate-expression.webp) | ![tail 소스의 서비스 맵, web과 api가 더 진한 붉은색](images/02-service-map-tail.webp) | ![전체 데이터의 서비스 맵, web과 api가 옅은 분홍색이고 파트너가 모두 보임](images/03-service-map-all.webp) |

### 가져다 쓸 부분

두 샘플러 모두 적용한 임계값을 W3C `tracestate`에 남기고(10 %는 `ot=th:e666`, 항상 남긴 것은 `ot=th:0`), ClickHouse exporter가 이를 `TraceState`에
저장한다. 이 값을 컬럼으로 풀고, 소스 설정에 그 컬럼 이름을 넣는다.

```sql
ALTER TABLE otel_traces MODIFY COLUMN SampleRate UInt64 MATERIALIZED
    toUInt64(round(1 / (1 - reinterpretAsUInt64(reverse(unhex(
        rightPad(extract(TraceState, 'th:([0-9a-f]+)'), 14, '0')))) / pow(2, 56))));
```

Team settings → Sources → 트레이스 소스 → **Sample Rate Expression**: `SampleRate`. 임계값이 없는 행은 1로 센다.
ClickStack 2.49.0이 만드는 `otel_traces`에는 `SpanAttributes['SampleRate']`를 읽는 `SampleRate` 컬럼이 이미 있어서 `MODIFY COLUMN`을 쓴다. 그 테이블의 복사본에서 실행했고, 새로 들어오는 행부터
적용된다. ClickHouse exporter가 만든 테이블에는 이 컬럼이 없으므로 `ADD COLUMN`을 쓴다. `tail` 테이블의 복사본에서 확인했고, 이미 저장된 행에도 적용된다(같은 29,619). head 샘플링은 [`collector/gateway.yaml`](collector/gateway.yaml)처럼
`mode: proportional`을 쓴다. tail 정책은 [`collector/tail.yaml`](collector/tail.yaml)에 있다.

### 실행

Docker(메모리 약 2 GB 사용)와 Python 3이 필요하다. localhost의 28080, 28000, 28123, 28318 포트를 쓴다.

```bash
cd labs/trace-sampling
bin/up.sh                        # ClickStack, Collector 세 대, 테이블 다섯 개
bin/run.sh --seed 7              # 60초 트래픽을 보낸 뒤 위 표를 출력(약 80초)
python3 bin/clickstack_check.py  # 같은 숫자를 ClickStack으로 확인, 실습용 소스 생성
bin/down.sh                      # 컨테이너, 데이터, 테스트 사용자 삭제
```

UI는 http://localhost:28080 이고 테스트 사용자는 `.env`에 있다. 로그인 뒤 브라우저가 8080 포트로 이동하면 28080으로 바꾼다.
대조 실행은 `docker-compose.yml`에서 `--feature-gates` 인자를 빼고 반복한다.

출처(2026-12-30 확인): Collector contrib v0.167.0의
[tailsamplingprocessor](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/processor/tailsamplingprocessor/README.md),
[probabilisticsamplerprocessor](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/processor/probabilisticsamplerprocessor/README.md),
[loadbalancingexporter](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/exporter/loadbalancingexporter/README.md) README와
HyperDX 2.49.0의 `renderChartConfig.ts`, `useServiceMap.tsx`.
