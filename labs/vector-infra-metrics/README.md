# Infra metrics next to logs when Vector is the agent: Vector 0.44.0 or an OTel Collector DaemonSet

[English](#english) | [한국어](#한국어)

## English

Verified on 2026-12-04:
- **Cluster:** local k3d (k3s v1.35.5+k3s1, 2 nodes).
- **Agents:** Vector 0.44.0 (chart vector/vector 0.40.0) and `otel/opentelemetry-collector-contrib:0.166.0`.
- **Destination:** ClickHouse Cloud 26.8.1.969 with Managed ClickStack app 2.47.0.

The Infrastructure tab facts come from the HyperDX source (`hyperdxio/hyperdx` main, commit bf8b8cd, read 2026-12-04).

**The question.** A team already ships Kubernetes pod logs (Kong, APIs) with Vector 0.44.0 and keeps Loki. Can the same Vector also send host and pod metrics into the ClickStack metric tables? And does ClickStack then show them next to the logs? If not, what does an OTel Collector cost? At what interval does each collect?

### Answer

1. **Recommended: add an OTel Collector DaemonSet for metrics and leave Vector on logs.**
   - The collector runs `hostmetrics` + `kubeletstats` → `clickhouse` exporter.
   - It writes the metric names and attributes the ClickStack Infrastructure tab queries, with no mapping code.
   - Measured over the logs-only Vector baseline: **2 extra pods (one per node), +5.5 m CPU and +120 MiB memory (medians) at the default interval, +8 m and +128.5 MiB at 15 s.**
2. **Vector alone works only through a hand-written mapping (V4), not through a sink.**
   - The `clickhouse` sink refuses metric events at config load (V1).
   - The `opentelemetry` sink sends a JSON array that the collector's OTLP receiver rejects with 400 (V2).
   - Remote write to the collector's `prometheusremotewrite` receiver is rejected (V3).
   - What works: `metric_to_log` → Lua (CPU counter → rate) → remap into `otel_metrics_*` rows → `clickhouse` sink.
   - It costs +17.5 m CPU and +221 MiB in the Vector pods.
   - You own the mapping. A filter bug in it halved pod CPU and memory until it was fixed during this run (below).
3. **Interval.** Defaults, read in the source of the versions run:

   | Agent | Setting | Default |
   |---|---|---|
   | Vector `host_metrics`, `prometheus_scrape` | `scrape_interval_secs` | 15 s |
   | OTel `hostmetrics` | `collection_interval` | 1 m |
   | OTel `kubeletstats` | `collection_interval` | 10 s |

   - Setting both receivers to `15s` gave a measured 15 s spacing.
   - It raised the data points per node from about 1,040–1,160 to 1,250–1,270 a minute on this cluster.

### What ClickStack needs for the Infrastructure tab

Read in the HyperDX source (`packages/app/src/components/`):
- **When the tab shows.** The log row's resource attributes must have `k8s.pod.uid` (Pod group) or `k8s.node.name` (Node group) (`infraCorrelations.ts:143-152`).
- **What it charts.** `avg` of `k8s.pod.cpu.utilization` *or* `k8s.pod.cpu.usage`, `k8s.pod.memory.usage` and `k8s.pod.filesystem.available`, and the `k8s.node.*` equivalents (`infraCorrelations.ts:50-69`, `otelSemanticConventions.ts:10-47`).
- **How it filters.** The metric source's gauge table, filtered on `ResourceAttributes['k8s.pod.uid']` equal to the log row's value, within ±15 min of the row (`DBInfraPanel.tsx:124-147`).
- **Setting.** The log source needs a *Correlated Metric Source*. Setting it on the log source also filled the metric source's *Correlated Log Source* (step 15).

So the logs must carry the same `k8s.pod.uid`, `k8s.pod.name`, `k8s.namespace.name` and `k8s.node.name` as the metrics. Vector's `kubernetes_logs` source has them; the remap in `vector/base.yaml` copies them into `ResourceAttributes`.

| Path | Pod charts | Node charts | Pod uid on the row |
|---|---|---|---|
| V5 collector | all three names | all three | the monitored pod |
| V4 Vector direct | CPU and memory (no pod filesystem series on the kubelet endpoints) | all three | the monitored pod (parsed from cAdvisor's `id`) |
| V3 Vector → Prometheus → collector | none (Prometheus names: `pod_memory_working_set_bytes`, …) | none | **the Vector pod** (the scrape target), the monitored pod only in `Attributes['pod']` |

### Paths, measured

| Path | Config | Result | Exact message |
|---|---|---|---|
| V1 `host_metrics` → `clickhouse` sink | `vector/v1-clickhouse-sink-metrics.yaml` | rejected at load | `Data type mismatch between host (["Metric"]) and ch (["Log"])` |
| V2 `host_metrics` → `opentelemetry` sink → collector | `vector/v2-opentelemetry-sink-metrics.yaml` | validates, 0 rows | `Http status: 400 Bad Request`; collector: `ReadObject: expect { or , or } or n, but found [` |
| V3 `prometheus_remote_write` → collector | `vector/v3-prw.yaml` | 0 rows | `Healthcheck failed … 405 Method Not Allowed`, `415 Unsupported Media Type`; collector: `message received with unsupported proto version, rejecting` |
| V3 fallback: `prometheus_exporter` → collector `prometheus` receiver | `vector/v3.yaml`, `otel/gateway.yaml` | rows, Prometheus names, wrong pod identity | — |
| V4 Vector → remap → `clickhouse` sink | `vector/v4.yaml` | rows, ClickHouse accepted every batch | — |
| V5 collector DaemonSet | `otel/agent.yaml` | rows, names match | — |

On V3's remote-write failure: Vector sent Remote Write 1.0 and the receiver refused it. "The receiver accepts only 2.0" is an inference from these messages, not read in the receiver's source.

**V4's bug, found and fixed in this run.**
- **Symptom.** The pod CPU chart (step 19) showed V4 dropping to 0 between points of 0.5.
- **Cause.** cAdvisor reports the pod's sandbox (pause) container with an empty `container` label, the same as the pod cgroup. The first filter kept both series, and both carried the same pod uid, so every average was about half.
- **Fix.** Keep only the series whose `id` ends in `/pod<uid>` (`vector/v4.yaml`, `cadv_pod`).
- **Check** (`results/v4-pod-filter-fix.txt`):

  | api pod | Before | After |
  |---|---|---|
  | Near-zero CPU points during a burst | 4 of 10 | 0 of 5 |
  | Memory, V4 / V5 | 0.95 / 1.82 MiB | 2.01 / 2.01 MiB |

  CPU agrees with V5 at 0.50 cores after the fix.

### Resources (kubectl top, 10 samples × 30 s per configuration, one run)

| Configuration | Extra pods | Extra CPU (median) | Extra memory (median) |
|---|---|---|---|
| Vector logs only (baseline: 2 pods, 9 m, 222 MiB) | — | — | — |
| V4: Vector logs + metrics | 0 | +17.5 m | +221 MiB |
| V3: Vector + exporter + 1 gateway collector | 1 | +8 m | +180 MiB |
| V5: collector DaemonSet, default interval | 2 | +5.5 m | +120 MiB |
| V5: collector DaemonSet, 15 s | 2 | +8 m | +128.5 MiB |

Read these as an order of magnitude, not a sizing:
- Two small nodes and one busy pod.
- V4 was measured before its filter fix.
- The V3 and V4 Vector pods run on the host network, and the baseline does not.

Raw samples: `results/top-*.tsv`.

### Steps (screens)

Full step log with UTC times and the exact messages: [`results/2026-12-04-steps.md`](results/2026-12-04-steps.md).

| # | Screen | |
|---|---|---|
| 1–2 | Metric source on `vector_metrics_lab`: the tables are auto-detected, saved | [`01`](images/01-metric-source-tables.webp) · [`02`](images/02-metric-source-created.webp) |
| 3–5 | Log source on `otel_logs`: inferred fields, *Correlated Metric Source* = the metric source, saved | [`03`](images/03-log-source-inferred.webp) · [`04`](images/04-correlated-metric-source.webp) · [`05`](images/05-log-source-created.webp) |
| 6 | The metric source now shows *Correlated Log Source* | [`06`](images/06-metric-source-correlated-log.webp) |
| 7 | `SeverityText:ERROR ServiceName:api`: 119 errors during the burst | [`07`](images/07-search-error-burst.webp) |
| 8–9 | One error → Infrastructure tab: Pod CPU near 0.5 cores at the event, Node CPU up | [`08`](images/08-infra-tab-pod.webp) · [`09`](images/09-infra-tab-node.webp) |
| 10–11 | Chart explorer, `k8s.pod.cpu.usage` by `collector.path`: V4 before and after the filter fix, V5 | [`10`](images/10-pod-cpu-v4-v5-before-fix.webp) · [`11`](images/11-pod-cpu-v4-v5-after-fix.webp) |
| 12 | After cleanup: both lab sources deleted | [`12`](images/12-sources-after-cleanup.webp) |

### Schema

The collector's exporter created every table (`create_schema: true`, DDL in [`sql/schema-from-exporter.sql`](sql/schema-from-exporter.sql)). It creates a signal's table only when there is a pipeline for that signal, so the gateway configuration has an empty logs pipeline to create `otel_logs`.

In exporter 0.166.0, `otel_logs` has no `TimestampTime` column, and `TimeUnix` in the metric tables is `DateTime` (1 s). ClickStack still inferred the log source from it.

### Files

- [`bin/lab.py`](bin/lab.py): `up`, `path <logs-only|v1|v2|v3|v4|v5[@15s]>` (join with `+`), `burst`, `counts`, `interval`, `top`, `summary`, `sql`, `keep`, `cleanup`.
- `vector/`: `base.yaml` (logs → `otel_logs`), and one overlay per metric path.
- `otel/`: `agent.yaml` (V5 DaemonSet) and `gateway.yaml` (V2/V3).
- `k8s/`: the `api` workload and RBAC.
- `results/`: the step log, every check's output and the implementer notes (`NOTES-dev.md`, with file:line for every default and HyperDX fact).

### Run

```bash
set -a; . <your ClickHouse env file with CH_HOST, CH_USER, CH_PASSWORD>; set +a
bin/lab.py up
bin/lab.py path v4+v5@15s
bin/lab.py burst
bin/lab.py counts final
# ClickStack: add the metric source and the log source with Correlated Metric Source (steps 10–15)
```

**Keep** (default): the cluster and database stay, and the collector and Vector keep writing. **Clean up**: `bin/lab.py cleanup` drops database `vector_metrics_lab` and deletes the cluster. Delete the two ClickStack sources in Team settings. Both were done on 2026-12-04 at 02:20–02:23 UTC and checked ([`results/cleanup.txt`](results/cleanup.txt)).

### Not run

- V2 with OTLP JSON built by hand in remap.
- V3 with relabeling to fix the pod identity.
- A pod filesystem series in V4.
- Vector's `vector --version` inside the image: the image tag and the chart's `appVersion` are recorded instead.
- GKE: this ran on k3d. The kubelet endpoints and attributes are the same API, but GKE was not tested.

---

## 한국어

2026-12-04에 확인했습니다.
- **클러스터:** 로컬 k3d(k3s v1.35.5+k3s1, 노드 2개)
- **에이전트:** Vector 0.44.0(차트 vector/vector 0.40.0), `otel/opentelemetry-collector-contrib:0.166.0`
- **대상:** ClickHouse Cloud 26.8.1.969, Managed ClickStack 앱 2.47.0

Infrastructure 탭 내용은 HyperDX 소스(`hyperdxio/hyperdx` main, 커밋 bf8b8cd, 2026-12-04 읽음)에서 확인했습니다.

**질문.** 한 팀이 Vector 0.44.0으로 Kubernetes Pod 로그(Kong, API)를 보내고 있고, Loki도 그대로 둡니다. 같은 Vector로 호스트·Pod 지표도 ClickStack 지표 테이블에 넣을 수 있나요? 그러면 ClickStack이 로그 옆에 보여 주나요? 안 된다면 OTel Collector는 얼마나 드나요? 수집 간격은 각각 얼마인가요?

### 답

1. **권장: 지표용으로 OTel Collector DaemonSet을 추가하고, Vector는 로그만 맡깁니다.**
   - 수집기는 `hostmetrics` + `kubeletstats` → `clickhouse` exporter로 돕니다.
   - ClickStack Infrastructure 탭이 조회하는 지표 이름과 속성을 매핑 코드 없이 씁니다.
   - 로그만 보내는 Vector 대비 실측: **Pod 2개 추가(노드마다 1개), 기본 간격에서 CPU +5.5 m, 메모리 +120 MiB(중앙값), 15초에서 +8 m, +128.5 MiB.**
2. **Vector만으로는 sink가 아니라 손으로 쓴 매핑(V4)으로만 됩니다.**
   - `clickhouse` sink는 설정을 읽을 때 지표 이벤트를 거부합니다(V1).
   - `opentelemetry` sink는 JSON 배열을 보내고, 수집기의 OTLP 수신기는 이를 400으로 거부합니다(V2).
   - 수집기 `prometheusremotewrite` 수신기로 보내는 remote write도 거부됩니다(V3).
   - 되는 방법은 `metric_to_log` → Lua(CPU 카운터 → 비율) → remap으로 `otel_metrics_*` 행 만들기 → `clickhouse` sink입니다.
   - Vector Pod에서 CPU +17.5 m, 메모리 +221 MiB가 듭니다.
   - 매핑은 직접 관리해야 합니다. 그 안의 필터 버그 하나가 Pod CPU와 메모리를 절반으로 보이게 했고, 이번 실행 중에 고쳤습니다(아래).
3. **간격.** 실행한 버전의 소스에서 읽은 기본값입니다.

   | 에이전트 | 설정 | 기본값 |
   |---|---|---|
   | Vector `host_metrics`, `prometheus_scrape` | `scrape_interval_secs` | 15초 |
   | OTel `hostmetrics` | `collection_interval` | 1분 |
   | OTel `kubeletstats` | `collection_interval` | 10초 |

   - 두 수신기를 `15s`로 두면 실측 간격도 15초였습니다.
   - 이 클러스터에서 노드당 분당 데이터 포인트는 약 1,040–1,160에서 1,250–1,270으로 늘었습니다.

### ClickStack Infrastructure 탭에 필요한 것

HyperDX 소스(`packages/app/src/components/`)에서 읽었습니다.
- **탭이 뜨는 조건.** 로그 행의 리소스 속성에 `k8s.pod.uid`(Pod 그룹)나 `k8s.node.name`(Node 그룹)이 있어야 합니다(`infraCorrelations.ts:143-152`).
- **그리는 것.** `k8s.pod.cpu.utilization` *또는* `k8s.pod.cpu.usage`, `k8s.pod.memory.usage`, `k8s.pod.filesystem.available`의 `avg`와, 같은 `k8s.node.*` 지표입니다(`infraCorrelations.ts:50-69`, `otelSemanticConventions.ts:10-47`).
- **거르는 방식.** 지표 소스의 gauge 테이블에서 `ResourceAttributes['k8s.pod.uid']`가 로그 행의 값과 같은 것만, 행 시각 ±15분 범위로 봅니다(`DBInfraPanel.tsx:124-147`).
- **설정.** 로그 소스에 *Correlated Metric Source*가 있어야 합니다. 로그 소스에서 설정하면 지표 소스의 *Correlated Log Source*도 채워졌습니다(15단계).

그래서 로그에도 지표와 같은 `k8s.pod.uid`, `k8s.pod.name`, `k8s.namespace.name`, `k8s.node.name`이 있어야 합니다. Vector `kubernetes_logs` 소스에 이 값이 있고, `vector/base.yaml`의 remap이 `ResourceAttributes`로 옮깁니다.

| 경로 | Pod 차트 | Node 차트 | 행의 Pod uid |
|---|---|---|---|
| V5 수집기 | 세 이름 모두 | 세 개 모두 | 관측 대상 Pod |
| V4 Vector 직접 | CPU, 메모리(kubelet 엔드포인트에 Pod 파일시스템 시계열이 없음) | 세 개 모두 | 관측 대상 Pod(cAdvisor `id`에서 파싱) |
| V3 Vector → Prometheus → 수집기 | 없음(Prometheus 이름: `pod_memory_working_set_bytes` 등) | 없음 | **Vector Pod**(스크레이프 대상). 관측 대상 Pod는 `Attributes['pod']`에만 있음 |

### 경로별 실측

| 경로 | 설정 | 결과 | 메시지 원문 |
|---|---|---|---|
| V1 `host_metrics` → `clickhouse` sink | `vector/v1-clickhouse-sink-metrics.yaml` | 설정 로드 때 거부 | `Data type mismatch between host (["Metric"]) and ch (["Log"])` |
| V2 `host_metrics` → `opentelemetry` sink → 수집기 | `vector/v2-opentelemetry-sink-metrics.yaml` | 검증 통과, 0행 | `Http status: 400 Bad Request`; 수집기: `ReadObject: expect { or , or } or n, but found [` |
| V3 `prometheus_remote_write` → 수집기 | `vector/v3-prw.yaml` | 0행 | `Healthcheck failed … 405 Method Not Allowed`, `415 Unsupported Media Type`; 수집기: `message received with unsupported proto version, rejecting` |
| V3 대안: `prometheus_exporter` → 수집기 `prometheus` 수신기 | `vector/v3.yaml`, `otel/gateway.yaml` | 행은 들어오지만 Prometheus 이름이고 Pod 신원이 틀림 | — |
| V4 Vector → remap → `clickhouse` sink | `vector/v4.yaml` | 행이 들어오고, ClickHouse가 모든 배치를 받음 | — |
| V5 수집기 DaemonSet | `otel/agent.yaml` | 행이 들어오고, 이름이 맞음 | — |

V3 remote write 실패: Vector가 Remote Write 1.0을 보냈고 수신기가 거부했습니다. "수신기는 2.0만 받는다"는 이 메시지에서 추론한 것이고, 수신기 소스로 확인하지는 않았습니다.

**V4 버그. 이번 실행에서 찾아 고쳤습니다.**
- **증상.** Pod CPU 차트(19단계)에서 V4가 0.5인 점 사이사이 0으로 떨어졌습니다.
- **원인.** cAdvisor는 Pod의 sandbox(pause) 컨테이너도 `container` 라벨을 비운 채 보고합니다. Pod cgroup과 같은 모양입니다. 처음 필터는 두 시계열을 모두 남겼고, 둘 다 같은 Pod uid를 달아서 평균이 매번 절반쯤이 됐습니다.
- **수정.** `id`가 `/pod<uid>`로 끝나는 시계열만 남깁니다(`vector/v4.yaml`, `cadv_pod`).
- **확인**(`results/v4-pod-filter-fix.txt`):

  | api Pod | 수정 전 | 수정 후 |
  |---|---|---|
  | burst 중 0에 가까운 CPU 점 | 10개 중 4개 | 5개 중 0개 |
  | 메모리, V4 / V5 | 0.95 / 1.82 MiB | 2.01 / 2.01 MiB |

  수정 뒤 CPU는 V5와 같은 0.50 코어였습니다.

### 자원(kubectl top, 구성마다 30초 × 10회, 1회 실행)

| 구성 | 추가 Pod | 추가 CPU(중앙값) | 추가 메모리(중앙값) |
|---|---|---|---|
| Vector 로그만(기준: Pod 2개, 9 m, 222 MiB) | — | — | — |
| V4: Vector 로그 + 지표 | 0 | +17.5 m | +221 MiB |
| V3: Vector + exporter + gateway 수집기 1개 | 1 | +8 m | +180 MiB |
| V5: 수집기 DaemonSet, 기본 간격 | 2 | +5.5 m | +120 MiB |
| V5: 수집기 DaemonSet, 15초 | 2 | +8 m | +128.5 MiB |

규모를 가늠하는 값으로만 보세요. 용량 산정용 값이 아닙니다.
- 작은 노드 두 개와 바쁜 Pod 하나에서 쟀습니다.
- V4는 필터 수정 전에 쟀습니다.
- V3·V4의 Vector Pod는 호스트 네트워크로 돌고, 기준 구성은 그렇지 않습니다.

원본 샘플은 `results/top-*.tsv`에 있습니다.

### 단계(화면)

UTC 시각과 메시지 원문이 있는 전체 단계 기록은 [`results/2026-12-04-steps.md`](results/2026-12-04-steps.md)에 있습니다.

| # | 화면 | |
|---|---|---|
| 1–2 | `vector_metrics_lab` 지표 소스: 테이블 자동 감지, 저장 | [`01`](images/01-metric-source-tables.webp) · [`02`](images/02-metric-source-created.webp) |
| 3–5 | `otel_logs` 로그 소스: 추론된 필드, *Correlated Metric Source* = 지표 소스, 저장 | [`03`](images/03-log-source-inferred.webp) · [`04`](images/04-correlated-metric-source.webp) · [`05`](images/05-log-source-created.webp) |
| 6 | 지표 소스에 *Correlated Log Source*가 보임 | [`06`](images/06-metric-source-correlated-log.webp) |
| 7 | `SeverityText:ERROR ServiceName:api`: burst 중 오류 119건 | [`07`](images/07-search-error-burst.webp) |
| 8–9 | 오류 한 건 → Infrastructure 탭: 이벤트 시점에 Pod CPU 0.5 코어 근처, Node CPU 상승 | [`08`](images/08-infra-tab-pod.webp) · [`09`](images/09-infra-tab-node.webp) |
| 10–11 | Chart explorer, `collector.path`별 `k8s.pod.cpu.usage`: 필터 수정 전후의 V4와 V5 | [`10`](images/10-pod-cpu-v4-v5-before-fix.webp) · [`11`](images/11-pod-cpu-v4-v5-after-fix.webp) |
| 12 | 정리 뒤: 실습 소스 두 개 삭제 | [`12`](images/12-sources-after-cleanup.webp) |

### 스키마

테이블은 모두 수집기 exporter가 만들었습니다(`create_schema: true`, DDL은 [`sql/schema-from-exporter.sql`](sql/schema-from-exporter.sql)). exporter는 그 신호의 파이프라인이 있을 때만 테이블을 만들기 때문에, `otel_logs`를 만들려고 gateway 설정에 빈 logs 파이프라인을 두었습니다.

exporter 0.166.0의 `otel_logs`에는 `TimestampTime` 컬럼이 없고, 지표 테이블의 `TimeUnix`는 `DateTime`(1초)입니다. 그래도 ClickStack은 로그 소스를 추론했습니다.

### 파일

- [`bin/lab.py`](bin/lab.py): `up`, `path <logs-only|v1|v2|v3|v4|v5[@15s]>`(`+`로 연결), `burst`, `counts`, `interval`, `top`, `summary`, `sql`, `keep`, `cleanup`.
- `vector/`: `base.yaml`(로그 → `otel_logs`)과 지표 경로마다 overlay 하나.
- `otel/`: `agent.yaml`(V5 DaemonSet), `gateway.yaml`(V2/V3).
- `k8s/`: `api` 워크로드와 RBAC.
- `results/`: 단계 기록, 모든 확인의 출력, 구현자 노트(`NOTES-dev.md`, 기본값과 HyperDX 내용마다 file:line).

### 실행

```bash
set -a; . <CH_HOST, CH_USER, CH_PASSWORD가 든 ClickHouse env 파일>; set +a
bin/lab.py up
bin/lab.py path v4+v5@15s
bin/lab.py burst
bin/lab.py counts final
# ClickStack: 지표 소스, Correlated Metric Source를 지정한 로그 소스 추가(10–15단계)
```

**유지**(기본값): 클러스터와 데이터베이스가 남고, 수집기와 Vector가 계속 씁니다. **정리**: `bin/lab.py cleanup`이 데이터베이스 `vector_metrics_lab`를 지우고 클러스터를 삭제합니다. ClickStack 소스 두 개는 Team settings에서 지웁니다. 2026-12-04 02:20–02:23 UTC에 둘 다 하고 확인했습니다([`results/cleanup.txt`](results/cleanup.txt)).

### 실행하지 않은 것

- remap에서 OTLP JSON을 손으로 만들어 보내는 V2.
- Pod 신원을 고치는 relabel을 넣은 V3.
- V4의 Pod 파일시스템 시계열.
- 이미지 안의 `vector --version`. 대신 이미지 태그와 차트 `appVersion`을 기록했습니다.
- GKE. 이번 실행은 k3d였습니다. kubelet 엔드포인트와 속성은 같은 API이지만, GKE에서는 시험하지 않았습니다.
