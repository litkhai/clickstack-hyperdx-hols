# NOTES-dev — vector-infra-metrics (Part B), run 2026-12-04

Implementer notes for the lead. Everything below was run on the stack that is still up. Raw outputs are the other files in this directory.

## Versions

| What | Version | How read |
|---|---|---|
| Vector | `timberio/vector:0.44.0-debian` (V1/V2 validate, V2 pod); chart default image `0.44.0-distroless-libc` (helm show chart vector/vector 0.40.0: appVersion) | `vector --version` not run; tag and chart metadata |
| Helm chart | vector/vector 0.40.0 | `helm search repo vector/vector --versions` |
| OTel Collector | `otel/opentelemetry-collector-contrib:0.166.0` (newest stable tag on Docker Hub on 2026-12-04; 0.165.0 was the previous one) | Docker Hub tags API; logs say `service.version 0.166.0` |
| k3s | v1.35.5+k3s1 (k3d v5.9.0, 1 server + 1 agent) | `kubectl get nodes` |
| ClickHouse | 26.8.1.969 (Cloud, Seoul) | `SELECT version()` |
| ClickStack/HyperDX | not deployed by this lab; source read at `hyperdxio/hyperdx` main, commit bf8b8cd (2026-12-03) | git clone |

## Paths

### V1 — `clickhouse` sink with a metric input: does not work
`results/v1-validate.txt` (exit 78):
```
Failed to load ["/c.yaml"]
x Data type mismatch between host (["Metric"]) and ch (["Log"])
```
Rejected at config load, before anything runs. The sink takes logs only.

### V2 — `opentelemetry` sink with host_metrics: validates, sends, nothing lands
`vector list` in 0.44.0 includes the `opentelemetry` sink. `validate` passes with a metric input (it wraps the http sink). At runtime the collector's OTLP receiver answers `400 Bad Request` to every batch (520 events per 15 s, "Events dropped"). Reproduced with curl: the sink posts a JSON array of Vector-native events; OTLP/JSON needs an object with `resourceMetrics` (`ReadObject: expect { or , or } or n, but found [`). 0 rows in `otel_metrics_*`. Details: `results/v2-opentelemetry-sink.txt`. Not tried: building OTLP `resourceMetrics` JSON in remap and sending it through this sink (would be a hand-written V4 variant via the collector).

### V3 — Vector + collector gateway: works only through exporter+scrape
- `prometheus_remote_write` sink -> collector `prometheusremotewrite` receiver: fails. Vector: healthcheck `405 Method Not Allowed`, requests `415 Unsupported Media Type`, events dropped. Collector: `message received with unsupported proto version, rejecting` (receiver.go:450). Reading: the receiver speaks Remote Write 2.0; Vector 0.44.0 sends 1.0 (my inference from those messages, not read in source). `results/v3-prw-failure.txt`, config kept as `vector/v3-prw.yaml`.
- Fallback that works: Vector `prometheus_exporter` sink (:9599, hostNetwork Vector pods) scraped by the gateway's `prometheus` receiver (`kubernetes_sd_configs`, role pod, ns vector), `collector.path=v3-vector-prom-scrape`.
- Kubelet source chosen: `prometheus_scrape` of `https://<node IP>:10250/metrics/resource` with a ServiceAccount bearer token (`kubectl create token`, 48 h, minted by lab.py into Secret `kubelet-token`) and `tls.verify_certificate: false`. Works in k3s. (cAdvisor `/metrics/cadvisor` works the same way; used in V4.)
- Metric names that arrive (`results/counts-v3.txt`): host `host_cpu_seconds_total`, `host_memory_*_bytes`, `host_load1/5/15`, `host_filesystem_*`, `host_network_*`, `host_disk_*`; kubelet `node_cpu_usage_seconds_total`, `node_memory_working_set_bytes`, `pod_cpu_usage_seconds_total`, `pod_memory_working_set_bytes`, `container_cpu_usage_seconds_total`, `container_memory_working_set_bytes`, plus `scrape_*`/`up`. Prometheus names, not OTel semconv names.
- Attributes (`results/v3-attributes.txt`): the receiver stamps resource attributes from the scrape target, i.e. the Vector pod: `k8s.pod.name=vector-xxxxx`, `k8s.pod.uid=<Vector pod uid>`, `k8s.node.name`, `k8s.daemonset.name`, `service.name=vector`. The monitored pod is only in datapoint `Attributes['pod']`, `['namespace']`. Consequence: `uniq(ResourceAttributes['k8s.pod.name'])` counts Vector pods (2), and any join on `k8s.pod.uid` would attach every pod's metrics to the Vector pod. A relabel/transform step (not done) would be needed.

### V4 — Vector straight into ClickHouse: works
Config `vector/v4.yaml` (helm overlay): `host_metrics` + `prometheus_scrape` (kubelet `/metrics/resource` filtered to `node_*`; `/metrics/cadvisor` filtered to pod-level cpu/memory) -> `metric_to_log` -> `lua` (cumulative CPU seconds -> cores gauge; Vector has no rate) -> `remap` (otel rows, sum with `AggregationTemporality=2`, `IsMonotonic=true`) -> `route` -> two `clickhouse` sinks (JSONEachRow, `skip_unknown_fields`, `date_time_best_effort`).
- ClickHouse accepted every batch. `results/v4-vector-counters.txt` (one Vector pod, ~25 min): `ch_gauge` sent 4557, `ch_sum` sent 7775 = `rows` output 12332; no `vector_component_discarded_events_total` and no `vector_component_errors_total` series for the `ch_*` sinks. The only discards are 325 events at `rows` with `intentional="true"`: samples whose value did not convert to float, skipped by `abort` (before adding that, the same samples were logged as `expected float, got string` errors; I did not identify which series they are).
- Names emitted: `system.cpu.time`, `system.network.io`, `system.cpu.load_average.{1m,5m,15m}`, `k8s.node.memory.usage`, `k8s.node.filesystem.available`, `k8s.node.cpu.usage`, `k8s.node.memory.working_set`, `k8s.pod.cpu.usage`, `k8s.pod.memory.usage`; everything else keeps its Vector name (`host_disk_*`, `host_memory_*`, ...).
- Resource attributes: `collector.path=v4-vector-direct`, `k8s.node.name`, `host.name` (from `NODE_NAME`); pod rows add `k8s.pod.name`, `k8s.namespace.name`, and `k8s.pod.uid` parsed from the cAdvisor `id` label (`.../pod<uid>`; underscores -> dashes for the systemd driver). Checked: the api pod's uid in `k8s.pod.memory.usage` equals the uid in `otel_logs` (`13dcfc5d-b722-4f60-9c2f-34e77a665a14`).
- Caveat, measured: during the burst V4's `k8s.pod.cpu.usage` for the api pod reads 0.25–0.33 cores while V5 reads ~0.5 (`results/burst-evidence.txt`). The cause is not isolated (hypothesis: cAdvisor cached samples vs the Lua `dt`); V4's CPU rate is not trustworthy as is.
- Not done: `k8s.pod.filesystem.available` (HyperDX's third Pod chart; the kubelet resource endpoint has no filesystem series), histograms (none produced; `otel_metrics_histogram` has 0 rows).

### V5 — OTel Collector DaemonSet: works
`otel/agent.yaml`: `hostmetrics` (cpu, memory, load, filesystem, network, disk; `root_path: /hostfs`, host `/` mounted read-only with HostToContainer propagation, runAsUser 0) + `kubeletstats` (node, pod, container; node IP, ServiceAccount token, `insecure_skip_verify`) -> `resource` (collector.path, `k8s.node.name` insert, `host.name`) -> `clickhouse` exporter (`create_schema: true`, native TLS 9440). `k8sattributes` and `resourcedetection` were not needed: kubeletstats already puts `k8s.pod.uid`, `k8s.pod.name`, `k8s.namespace.name` on pod metrics; the resource processor adds the node. Names (`results/counts-final.txt`): `k8s.pod.*`, `k8s.node.*`, `container.*` (cpu.time, cpu.usage, memory.usage/working_set/rss, filesystem.*, network.io/errors) and `system.*` (cpu.time, memory.usage, load_average, disk.*, network.*, filesystem).
Observation: in 0.166.0 kubeletstats emits `k8s.pod.cpu.usage` (cores gauge), `k8s.pod.cpu.time` (cumulative sum) — the new semconv names; `k8s.pod.cpu.utilization` is not emitted.

## Schema (where the DDL came from)
`create_schema: true` of the collector exporter 0.166.0 creates `otel_logs`, `otel_metrics_{gauge,sum,histogram,exponential_histogram,summary}` (`sql/schema-from-exporter.sql`, dumped with SHOW CREATE TABLE for logs/gauge/sum). The exporter only creates a table for a signal that has a pipeline, so the gateway config carries an empty `logs` pipeline just to get `otel_logs`. Differences from the spec text: this exporter version's `otel_logs` has **no `TimestampTime`** column (ClickStack's own DDL adds it); `TimeUnix`/`StartTimeUnix` are `DateTime` (1 s resolution), not DateTime64 — interval measurements are therefore at 1 s granularity. Vector's log rows fill `Timestamp`, `ServiceName` (app label, else container name), `SeverityText/Number`, `Body`, `ResourceAttributes` (the five `k8s.*` names, identical to the metric side), `LogAttributes` (route, status). Logs verified: 3251 rows, error lines 02:05:30–02:07:29Z (119) during the burst.

## Collection intervals (sources read, plus measured spacing)

| Collector | Setting | Default | Source |
|---|---|---|---|
| Vector `host_metrics` | `scrape_interval_secs` | 15 s | vectordotdev/vector v0.44.0 `src/sources/host_metrics/mod.rs:99-101,173-175` |
| Vector `prometheus_scrape` | `scrape_interval_secs` | 15 s | v0.44.0 `src/sources/prometheus/scrape.rs:54` -> `default_interval()` in `src/sources/util/http_client.rs:52-54` |
| OTel `hostmetrics` | `collection_interval` | 1 m | contrib v0.166.0 `receiver/hostmetricsreceiver/factory.go:86` uses `scraperhelper.NewDefaultControllerConfig()`; value in core v0.166.0 `scraper/scraperhelper/internal/controller/generated_config.go:41` (`1 * time.Minute`) |
| OTel `kubeletstats` | `collection_interval` | 10 s | contrib v0.166.0 `receiver/kubeletstatsreceiver/factory.go:45` |

Measured (`results/interval-*.txt`, SQL in each file; last 5 min of each tag's data, median [min, max] seconds between consecutive points of a series):
- V4 (set explicitly to 15 s = its default): 15 [15, 15].
- V3 (Vector 15 s, collector scrape 15 s): 15 [15, 15].
- V5 default: `system.*` (hostmetrics) 60 [60, 60]; kubeletstats metrics (`k8s.*`, `container.*`) 10 [10, 10]. (`results/interval-v5-hostmetrics.txt`; the 1198 max there is the gap between two V5 runs.)
- V5 `15s` (both receivers): 15 [14, 15].
Points per minute per node (all metric tables, last 5 min): V4 ~700; V3 ~2130 (nothing filtered on the Vector side except the kubelet endpoint choice); V5 default ~1040–1160; V5 15s ~1250–1270. V4 is lower mainly because cAdvisor is filtered to two metrics and node/pod series are renamed, not because of cadence. Per-node counts are dominated by filesystem/disk/network series (many mountpoints and devices in a k3d node container) and are not a general sizing number.

## Resources (kubectl top, 30 s samples x 10 per configuration, 5 min after ~100 s settle; raw: `results/top-*.tsv`, summary `results/top-summary.txt`)
Sum over the namespace per sample, then median / max. Memory is working set as `kubectl top` reports it (metrics-server).

| Configuration | Vector pods CPU m (med / max) | Vector MiB (med / max) | Extra pods | Extra CPU m (med / max) | Extra MiB (med / max) |
|---|---|---|---|---|---|
| Vector logs only (baseline, 2 pods) | 9 / 17 | 222 / 224 | – | – | – |
| V4: Vector logs + metrics | 26.5 / 38 | 443 / 461 | 0 | +17.5 / +21 (Vector) | +221 / +237 |
| V3: Vector logs + metrics (exporter) + gateway | 12 / 22 | 322 / 332 | 1 gateway: 5 / 13 m, 80 / 83 MiB | +8 med (Vector +3, gateway +5) | +180 med (Vector +100, gateway +80) |
| V5 default: Vector logs + collector DS | 10.5 / 22 | 218 / 222 | 2 collector pods: 4 / 9 m, 123.5 / 124 MiB | +5.5 med | +119.5 med |
| V5 15 s | 11 / 26 | 227.5 / 232 | 2 collector pods: 6 / 11 m, 123 / 124 MiB | +8 med | +128.5 med |

Deltas are medians of per-sample sums minus the baseline median; for V3/V5 the max column of the delta is not computed (max of sums at different times). Single 5-minute window per configuration, one run, 2 nodes, tiny workload: indicative only. The V3 and V4 Vector pods run hostNetwork (needed for host_metrics node identity), the baseline does not.

## ClickStack correlation facts (hyperdxio/hyperdx main, commit bf8b8cd, `packages/app/src/`)
- Infrastructure tab shows when the opened row's resource attributes have `k8s.pod.uid` or `k8s.node.name`: `components/infraCorrelations.ts:143-152` (`getActiveInfraCorrelations`), used for the gate at `components/DBRowDataPanel.tsx:402` and tab push at `components/DBRowSidePanel.tsx:913`.
- Groups (`infraCorrelations.ts:107-131`): Pod — detect and correlate on `k8s.pod.uid`, prefix `k8s.pod.`, plus a Kubernetes event timeline on `k8s.pod.uid`; Node — `k8s.node.name`, prefix `k8s.node.`; GPU (`hw.gpu.*`, gated on metric existence) also keyed on `k8s.node.name`.
- Charts (`infraCorrelations.ts:50-69`, same three for Pod and Node, all Gauge, `avg`): `cpu.utilization`, `memory.usage`, `filesystem.available` -> `k8s.pod.cpu.utilization`, `k8s.pod.memory.usage`, `k8s.pod.filesystem.available` (and `k8s.node.*`). `otelSemanticConventions.ts:10-25,37-47` makes the CPU query match both the old and new name: `MetricName IN ('k8s.pod.cpu.utilization','k8s.pod.cpu.usage')`; same for node and container.
- Query shape: `DBInfraPanel.tsx:47-95` builds `avg` over the metric from the metric source's gauge table; the filter is `` `${metricSource.resourceAttributesExpression}.${correlateAttribute}:"${value}"` `` (`DBInfraPanel.tsx:132-134`), i.e. `ResourceAttributes['k8s.pod.uid'] = <value from the log row's resource attributes>` (`DBInfraPanel.tsx:317`, value read at `:124`).
- Setting needed: the log source's **Correlated Metric Source** (`metricSourceId`, `common-utils/src/types.ts:2978,3033`) pointing at a Metric source whose gauge table is `otel_metrics_gauge` and whose `resourceAttributesExpression` is the ResourceAttributes column; without it the panel shows "No correlated metric source" (`DBInfraPanel.tsx:327-347`). Time window is +/-15 min around the log row (`:136-147`).

Match check (names and join attributes):
| Path | Pod charts (`k8s.pod.{cpu.usage|cpu.utilization, memory.usage, filesystem.available}`, uid) | Node charts (`k8s.node.*`, node name) |
|---|---|---|
| V5 | all three names present; `k8s.pod.uid` equals the log row's uid (checked for the api pod, `13dcfc5d-...`) | all three present with `k8s.node.name` |
| V4 | `k8s.pod.cpu.usage` and `k8s.pod.memory.usage` present with matching uid; `filesystem.available` missing; CPU value low (see caveat) | `k8s.node.cpu.usage`, `memory.usage`, `filesystem.available` present with `k8s.node.name` |
| V3 | names do not match (`pod_memory_working_set_bytes`, `host_memory_used_bytes`, ...); resource uid is the Vector pod's | names do not match; `k8s.node.name` is right |
V4's remap emits the matching names for the cases above (done, cheap except the CPU rate which needs the Lua step, and the uid which needs cAdvisor's `id`). Not emitted: pod filesystem, `k8s.node.cpu.utilization`.
Not done: opening the Infrastructure tab in the UI (lead takes screenshots); no HyperDX is deployed by this lab.

## Burst
`lab.py burst` was run once: **2026-12-04 02:05:30Z to 02:07:30Z (UTC)** (`results/burst.txt`; start is the touch, end is start + 120 s, the busy loop is `timeout 120`). Evidence (`results/burst-evidence.txt`): api pod CPU V5 ~0.5 cores (limit 500m) for 02:06–02:07:30, V4 0.25–0.33; 119 ERROR `upstream timeout` log rows in 02:05:30–02:07:29. Both V4 and V5 were writing at the time.

## Stack state left running
Cluster `k3d-vmetrics-lab` (kubectl context `k3d-vmetrics-lab`); Vector DaemonSet = base + V4 (logs + V4 metrics, `collector.path=v4-vector-direct`); collector DaemonSet at 15 s (`v5-otelcol-15s`); `api` deployment. Database `vector_metrics_lab` holds rows of all tags (v3-vector-prom-scrape, v4-vector-direct, v5-otelcol-default, v5-otelcol-15s) and logs: 3251 logs, ~57k gauge, ~79k sum rows at last count, 0 histogram. Gateway and `vector-v2` are removed. The kubelet token Secret expires 48 h after 2026-12-04 ~01:19Z (`lab.py up` mints a new one; restart Vector after).
Docker VM memory used: server node 1.3 GiB, agent 0.65 GiB.

## Not run / caveats
- V2 with hand-built OTLP JSON (see V2). V3 remote write 2.0 on the Vector side (not available in 0.44.0 as far as the failure shows; not checked in Vector's source). V3 relabeling to fix attribution.
- `vector --version` inside the image; the tag/chart metadata is what I record. The chart's default image is `0.44.0-distroless-libc`; the lab runs the chart default; V1/V2 validation used the `-debian` image of the same version.
- No gitleaks run, no commit (spec).
- V4 non-numeric samples not identified. V4 CPU undercount not root-caused. `lab.py cleanup` not run (stack is to stay up).
- Single-run, 2-node resource numbers. The `top` run for V4 occurred before the V3 one; the order was logs-only, V4, V3, V5, V5@15s.
- The `Exemplars.*` and other nested columns were not sent; the JSONEachRow rows insert fine without them (defaults).

## Lead addendum (2026-12-04 02:15–02:23Z)

The V4 CPU undercount is root-caused and fixed: the `cadv_pod` filter also kept the pod sandbox (pause) container, whose cAdvisor series has an empty `container` label too, so every pod had a second near-zero series with the same uid. The filter now matches the pod cgroup id (`/pod<uid>$`). Before/after SQL: `v4-pod-filter-fix.txt`. The resource numbers above were measured before the fix. Cleanup run: `cleanup.txt`.
