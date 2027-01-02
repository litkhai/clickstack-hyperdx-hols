# ClickStack & HyperDX Hands-on Labs

[English](#english) | [한국어](#한국어)

## English

Observability on ClickHouse: OpenTelemetry ingestion, the ClickStack/HyperDX UI, and ClickHouse watching itself. The labs are grouped by topic below.

**[Browse the labs →](https://litkhai.github.io/clickstack-hyperdx-hols/)**

> This repository was split out of [litkhai/clickhouse-hols](https://github.com/litkhai/clickhouse-hols) on the `pre-split-2026-10` tag, with history. The last version of these labs in the original repository: https://github.com/litkhai/clickhouse-hols/tree/pre-split-2026-10

### 🔭 Labs (`labs/`)

#### Start here and migrate

| Lab | What it covers |
|-----|----------------|
| [labs/ch2otel](labs/ch2otel/) | ClickHouse system metrics to OpenTelemetry, viewed in HyperDX |
| [labs/apm-workflows](labs/apm-workflows/) | The workflows an APM team relies on, on Managed ClickStack: slow transaction → the SQL behind it, with an in-database telemetry generator |
| [labs/game-ops](labs/game-ops/) | A game backend and a game server fleet generated inside a Cloud service: a patch-day incident followed through ClickStack search, traces, dashboards and alerts |
| [labs/elastic-migration](labs/elastic-migration/) | Migrating from Elastic: ingest, data, dashboards |
| [labs/sentry-migration](labs/sentry-migration/) | Game launcher, client and mobile app keep their Sentry SDK and change only the DSN: a small bridge writes errors, release-health sessions and minidump receipts to ClickStack as logs and tees every request to the existing Sentry; crash-free sessions by release, error groups and a crash-spike alert; what does not carry over (issue workflow, symbolication) (verified on local Docker, ClickStack 2.39.1, Sentry SDK Python 3.0.0 / Node 11.17.0, 2026-11-25) |

#### Ingest

| Lab | What it covers |
|-----|----------------|
| [labs/vector-ingest-sizing](labs/vector-ingest-sizing/) | Vector at ~5 MB/s raw into the managed ClickStack log schema: insert and merge CPU, compression and text-index size measured, then a monthly cost table over replicas and memory next to the Managed Observability per-GB price (2026-12-13) |
| [labs/vector-fanout-scaling](labs/vector-fanout-scaling/) | 10x the log rows and 10x the senders: ingest CPU, parts and merges with and without `async_insert`, then 1-30 day reads alone and with 1-40 concurrent analysts (2026-12-16) |
| [labs/vector-route-dual-write](labs/vector-route-dual-write/) | Vector already ships every Kubernetes log to Loki: route two Kong gateways and one API into their own ClickHouse tables from the same Vector, leave Loki as it is, and see what each sink buffer does to Loki while ClickHouse is down (`block` stalls the whole source, `drop_newest` drops ClickHouse rows, a disk buffer keeps both); one bad row drops a whole batch (verified on local k3d, Vector 0.61.0, ClickStack 2.44.0, 2026-11-13) |
| [labs/vector-gke-psc](labs/vector-gke-psc/) | Vector 0.44 on GKE (private nodes, Cloud NAT) adds a ClickHouse branch next to an existing grok + Loki pipeline: only an API allow list from two Kong gateways (nginx-style text) and from JSON/text API pods, no client IPs or query strings, sent to ClickHouse Cloud on GCP over Private Service Connect with global access (Seoul GKE, us-central1 service), public path closed, Cloud NAT not used; PSC steps with screenshots (verified on GKE 1.36.4, ClickHouse Cloud 26.6, 2026-11-18) |
| [labs/custom-table-sources](labs/custom-table-sources/) | The two Vector sink tables (`kong_access`, `app_logs`) registered as log sources in Managed ClickStack, one screenshot per step: hand mapping for Kong columns (service `Api`, level `if(Status >= 500, 'error', 'info')`), the detected-column hints for OTel-like names, Lucene searches over a time range checked against SQL, a saved search and a three-tile dashboard (verified on Managed ClickStack v2.47.0, ClickHouse Cloud 26.8.1.969, 2026-12-04) |
| [labs/managed-db-logs-gcs](labs/managed-db-logs-gcs/) | Managed MySQL logs exported to a bucket (Cloud SQL → Cloud Logging sink layout) into ClickStack: an object-storage ClickPipe in *Any order*, a materialized view into an OTel log table, searches by statement type, user and table and an audit dashboard; why the default *Lexicographical order* skips 5 of 6 late files; PostgreSQL, SQL Server, Cassandra, MongoDB and the AWS path (CloudWatch Logs, CloudTrail) documented (files generated from Google's docs, run on S3 standing in for GCS, Managed ClickStack 2.47.0, 2026-12-04) |
| [labs/privatelink-gateway](labs/privatelink-gateway/) | Validation plan, Terraform and checks, run end to end on 2026-10-14 (V1–V9, K1–K6), K1–K4 again on 2026-11-29, V4, V8 with its overload control and K6 on 2026-11-30: OTel from many VPCs across accounts through one gateway collector and one PrivateLink endpoint to a Cloud service closed to the internet, with an optional Kafka buffer |
| [labs/common-fields](labs/common-fields/) | Adoption guide for the common fields (service taxonomy, host, environment): where apps and hosts set them, a gateway rename from EC2 tags, and ClickStack tables with them as columns in the sort key; schema tested in clickhouse local, rename in otelcol-contrib 0.155.0, demo on Managed ClickStack (2026-11-06) |
| [labs/trace-sampling](labs/trace-sampling/) | Head against tail sampling on the same spans: error and slow traces kept, how far error rate and p99 drift, ClickStack's *Sample Rate Expression* to weight them back, and two tail-sampling mistakes (routing by service, a short `decision_wait`), on a local ClickStack 2.49.0 (2026-12-30) |

#### Search

| Lab | What it covers |
|-----|----------------|
| [labs/korean-log-search](labs/korean-log-search/) | Korean log search in ClickStack: why `결제` finds nothing on the default body index, the two settings that fix it (an `ngrams(2)` index and Use Text Index → Force enable) and their measured cost, run on Managed ClickStack on 2026-11-02 (K1–K9) |
| [labs/log-pattern-exclusion](labs/log-pattern-exclusion/) | Kibana's *Filter out pattern* in ClickStack: what Lucene exclusions become in SQL, why stacked phrases also remove patterns you meant to keep, and one regex per Event Patterns template, kept in a noise list (verified on 2.39.1, 2026-11-02) |
| [labs/attribute-filters](labs/attribute-filters/) | 20-condition ad hoc filters on Map log attributes: seven index layouts (none, bloom, key/value text, key=value items, top-N columns, Map buckets, JSON) × unquoted and quoted ClickStack search, cold and warm, 10M rows on ClickHouse Cloud 26.8 (2026-12-13) |
| [labs/wide-json-search](labs/wide-json-search/) | The same 20-condition search on `JSON` log attributes with 2,253 paths: default, type hints, `map` shared data and a token index, next to the two best Map layouts, cold and warm at `max_threads` 4, 10M rows on ClickHouse Cloud 26.8 (2026-12-20) |

#### Dashboards and metrics

| Lab | What it covers |
|-----|----------------|
| [labs/dashboard-tile-latency](labs/dashboard-tile-latency/) | Slow dashboard tiles: group query_log by the ClickStack `log_comment` tile tag, then measure time range, cold vs warm, a per-minute rollup, MATERIALIZED columns and materialized CTEs on the game-ops tiles (2026-12-13) |
| [labs/dashboard-variables-links](labs/dashboard-variables-links/) | ClickStack 2.48 dashboards on a local all-in-one: "All" on static-list and SQL-query filters (`$__filter` vs `$__conditionalAll`), data source variables, row-click links with `{{__from}}` / `{{__to}}`, exemplars on a histogram chart (2026-12-13) |
| [labs/promql](labs/promql/) | PromQL in HyperDX on a local ClickStack 2.42.0: turn on ClickHouse's `TimeSeries` engine and Prometheus HTTP API, fill the table from a refreshable MV, register a PromQL source, check rate and `histogram_quantile` with SQL and HTTP |
| [labs/grafana-otel-metrics](labs/grafana-otel-metrics/) | Grafana on the ClickStack OTel metric tables: a read-only ClickHouse user, the ClickHouse data source over native TLS and a per-host CPU, memory, filesystem and load dashboard, values checked against SQL (Grafana 13.0.14, plugin 4.24.0, 2026-12-03) |
| [labs/vector-infra-metrics](labs/vector-infra-metrics/) | Host and pod metrics next to Vector-shipped logs in ClickStack: five paths from Vector 0.44.0 (the `clickhouse` sink refuses metrics, the `opentelemetry` sink and remote write are rejected, a hand-written remap works) against an OTel Collector DaemonSet that fills the Infrastructure tab as is; measured extra pods, CPU and memory, and the 15 s interval against the defaults (verified on local k3d, Vector 0.44.0, otelcol-contrib 0.166.0, Managed ClickStack 2.47.0, 2026-12-04) |
| [labs/hostmetrics-volume](labs/hostmetrics-volume/) | Linux and Windows EC2: data points and wire bytes per host at 1-minute hostmetrics, four ways to watch a Windows game-server process stop (process scraper, perfcounters, `windows_service`, a check script) and one gateway behind an endpoint service (verified 2026-11-06) |
| [labs/llm-serving-observability](labs/llm-serving-observability/) | Self-hosted LLM serving (vLLM behind LiteLLM) observed with ClickStack, runnable without a GPU: the OTel Collector configuration, an `nvidia-smi` → OTLP pusher, LiteLLM gateway-metric cardinality with and without the attribute allowlist, and the 32-tile HyperDX dashboard imported onto hand-made sources |

#### Alerts

| Lab | What it covers |
|-----|----------------|
| [labs/threshold-alerts](labs/threshold-alerts/) | Host-metric threshold alerts in the chart builder: one rule for every host (a notification per host) and one for a server group only, plus consecutive windows; step-by-step with screens, verified on Managed ClickStack (2026-11-11) |
| [labs/process-down-alerts](labs/process-down-alerts/) | Does a ClickStack alert fire when one host's process series stops? Five tile alerts on local 2.42.0: a group-by alert stays silent, a SQL tile against an expected host list fires in 76 s (verified 2026-11-06) |
| [labs/alert-renotify-ack](labs/alert-renotify-ack/) | Fewer repeat notifications from a firing ClickStack alert: the re-notify interval (Advanced Settings → Re-notify every N minutes) against the default and an Ack (silence for 30 min–24 h), counted at a webhook receiver on Managed ClickStack (2026-12-03) |
| [labs/alert-slack-routing](labs/alert-slack-routing/) | One incident per game, re-notify, resolve and a Slack channel per alert: Max grouped by a game attribute against per host and Average, what Ack and Resume send, `… AS game` and `{{{group}}}` for readable messages; 32 messages read back from three real Slack channels on Managed ClickStack (2026-12-15) |

#### Access, audit and retention

| Lab | What it covers |
|-----|----------------|
| [labs/managed-rbac](labs/managed-rbac/) | How finely Managed ClickStack splits access per game, user and column: ClickStack roles (resource, name/tag/ID, the API's beta row conditions), the per-user JWT identity search uses and the one shared identity alerts use, row and masking policies on each — and where alerts and Map keys leak (verified on Managed ClickStack with an Admin and a test user, 2026-11-07) |
| [labs/sso-role-sync](labs/sso-role-sync/) | SAML SSO users straight into Managed ClickStack without an admin editing each account: what each system role grants (only Service Reader gives read-only SQL console, on every service), Member + a scheduled Cloud API job that adds a custom role scoped to one service, and a ClickStack role as the team default (roles and dry run on ClickHouse Cloud 26.8, 2026-11-24; member update and SAML login not run) |
| [labs/clickstack-mcp](labs/clickstack-mcp/) | The ClickStack 2.49 MCP server driven by a scripted client: keys limited to MCP or the External API, `clickstack_sql` under `readonly = 2` (and what it can still read), the new delete tools (deleting a saved search deletes its alerts), a read-only tool allowlist from the annotations (2026-12-20) |
| [labs/vault-audit](labs/vault-audit/) | HashiCorp Vault OSS audit trail and HA metrics in ClickStack: a three-node Raft cluster's audit files (written by whichever node is active) through `file_log` and OTTL into OTel logs — TraceId per request, issuance joined to later use on HMAC'd accessors, no secret in clear — plus per-node metrics with `unauthenticated_metrics_access`; failover checked (verified locally and on Managed ClickStack, 2026-11-06) |
| [labs/retention-cost](labs/retention-cost/) | What keeping OTel data costs, on the tables ClickStack creates: size and CPU per codec, the share taken by text indexes, and what twelve ways of expiring data read and write (dropping parts, deleting rows, retention per service, `ALTER`, column TTL, `RECOMPRESS`), on a local ClickStack 2.49.0 (2026-12-30) |

### 🎓 Workshops (`workshops/`)

| Lab | What it covers |
|-----|----------------|
| [workshops/o11y-vector-ai](workshops/o11y-vector-ai/) | Service map, slow checkout and two faults in a small shop, traced on the local ClickStack |
| [workshops/observability-waf](workshops/observability-waf/) | Simulated WAFs on three clouds: blocked attacks, misses, floods and dependencies |

### 🧩 OTel profiles (`otel-profiles/`)

Composable collector configuration, one fragment per class of machine — what to collect from a GPU node, a bare-metal server with a BMC, a KVM hypervisor or a vSphere cluster. Merged into ClickStack's own config, or run in a sidecar when ClickStack's collector build lacks the receiver.

| | |
|---|---|
| [otel-profiles](otel-profiles/) | `linux-host` · `windows-host` · `gpu-nvidia` · `baremetal-node` · `virt-kvm` · `virt-vsphere` · `mysql` · `aws-rds-mysql` |

### 🧰 ClickStack config (`clickstack-config/`)

Sources, dashboards and alerts as one Terraform configuration, switched between
self-hosted and Cloud by environment alone.

| | |
|---|---|
| [clickstack-config](clickstack-config/) | log/trace/metric sources, a dashboard, an alert and a webhook |

The local stack and the Cloud target every lab above runs against, with a readiness check and an end-to-end telemetry check, are in [`_base/`](_base/).

### 🔗 Related repositories

| Repository | What it is |
|---|---|
| [litkhai/clickhouse-hols](https://github.com/litkhai/clickhouse-hols) | Core ClickHouse labs: per-release features, Cloud, use cases, workloads |
| [litkhai/clickhouse-cloud-aws-hols](https://github.com/litkhai/clickhouse-cloud-aws-hols) | ClickHouse Cloud on AWS: Kafka, lakes, S3, Postgres and MySQL CDC, serving, network |
| [litkhai/clickhouse-managed-postgres-hols](https://github.com/litkhai/clickhouse-managed-postgres-hols) | ClickHouse Managed Postgres and the `pg_clickhouse` extension |
| [litkhai/langfuse-hols](https://github.com/litkhai/langfuse-hols) | Self-hosting and operating Langfuse on ClickHouse |
| [litkhai/runreveal-hols](https://github.com/litkhai/runreveal-hols) | ClickHouse Security (RunReveal) seen from the ClickHouse side |
| [litkhai/xata-hols](https://github.com/litkhai/xata-hols) | Open-source Xata: Postgres branching on a local kind cluster |

### ✅ Repository checks

Current state and what still needs a re-run: [STATUS.md](STATUS.md).

```bash
git config core.hooksPath .githooks
python3 .github/scripts/check_links.py
./.github/scripts/check_syntax.sh
pip install --quiet markdown && python3 .github/scripts/build_site.py && git diff --exit-code -- docs/labs.json
```

`docs/labs.json` is the one committed file under `docs/`: the labs whose `lab.yaml` sets
`web: true`, for the notes site, which fetches it from `main`. Keys and categories:
[`tools/lab.schema.md`](tools/lab.schema.md). The last command fails if the committed file is
out of date — commit what it wrote.

### 📝 License

[MIT](LICENSE). Labs install ClickHouse and other software at run time under their own licences.

---

## 한국어

ClickHouse 기반 관측성 실습입니다. OpenTelemetry 수집, ClickStack/HyperDX UI, 그리고 ClickHouse가 스스로를 관측하는 방법을 다룹니다. 실습은 아래에 주제별로 묶었습니다.

**[실습 둘러보기 →](https://litkhai.github.io/clickstack-hyperdx-hols/)**

> 이 저장소는 [litkhai/clickhouse-hols](https://github.com/litkhai/clickhouse-hols)의 `pre-split-2026-10` 태그 시점에서 히스토리와 함께 분리했습니다. 원래 저장소에 있던 마지막 버전: https://github.com/litkhai/clickhouse-hols/tree/pre-split-2026-10

### 🔭 실습 (`labs/`)

#### 시작과 이전

| 실습 | 내용 |
|-----|----------------|
| [labs/ch2otel](labs/ch2otel/) | ClickHouse 시스템 지표를 OpenTelemetry로 변환해 HyperDX에서 조회 |
| [labs/apm-workflows](labs/apm-workflows/) | APM 팀이 매일 쓰는 업무 흐름을 Managed ClickStack에서: 느린 트랜잭션 → 그 뒤의 SQL, DB 안에서 도는 텔레메트리 생성기 |
| [labs/game-ops](labs/game-ops/) | Cloud 서비스 안에서 만드는 게임 백엔드와 게임 서버: 패치 날 장애를 ClickStack 검색·trace·대시보드·알림으로 따라가기 |
| [labs/elastic-migration](labs/elastic-migration/) | Elastic에서 이전: 입수, 데이터, 대시보드 |
| [labs/sentry-migration](labs/sentry-migration/) | 게임 런처·클라이언트·모바일 앱은 Sentry SDK를 그대로 두고 DSN만 바꿈: 작은 bridge가 오류·릴리스 상태 세션·미니덤프 영수증을 ClickStack 로그로 쓰고, 모든 요청을 기존 Sentry에도 그대로 보냄. 릴리스별 크래시 없는 세션, 오류 그룹, 크래시 급증 알림, 넘어오지 않는 것(이슈 워크플로, 심볼리케이션) (로컬 Docker, ClickStack 2.39.1, Sentry SDK Python 3.0.0 / Node 11.17.0에서 검증, 2026-11-25) |

#### 수집

| 실습 | 내용 |
|-----|----------------|
| [labs/vector-ingest-sizing](labs/vector-ingest-sizing/) | Vector로 원본 약 5 MB/s를 managed ClickStack 로그 스키마에 적재: INSERT·merge CPU, 압축, text 인덱스 크기를 재고 레플리카·메모리별 월 비용 표를 Managed Observability GB당 가격과 비교(2026-12-13) |
| [labs/vector-fanout-scaling](labs/vector-fanout-scaling/) | 로그 행 10배, 송신자 10배: `async_insert` 유무에 따른 적재 CPU·part·merge, 이어서 1–30일 조회를 단독·분석가 1–40명 동시로 측정(2026-12-16) |
| [labs/vector-route-dual-write](labs/vector-route-dual-write/) | 이미 모든 Kubernetes 로그를 Loki로 보내는 Vector에서 Kong gateway 둘과 API 하나만 ClickHouse 전용 테이블로 분기하고, Loki는 그대로 두며, ClickHouse가 내려가 있을 때 sink 버퍼별로 Loki가 어떻게 되는지 확인(`block`은 source 전체를 멈추고, `drop_newest`는 ClickHouse 행을 버리고, 디스크 버퍼는 둘 다 지킴). 잘못된 행 하나가 배치 전체를 버리게 함 (로컬 k3d, Vector 0.61.0, ClickStack 2.44.0에서 검증, 2026-11-13) |
| [labs/vector-gke-psc](labs/vector-gke-psc/) | GKE(private nodes, Cloud NAT)의 Vector 0.44에서 기존 grok + Loki 파이프라인 옆에 ClickHouse 분기를 추가: Kong gateway 둘(nginx 형식 텍스트)과 JSON·텍스트 API Pod에서 허용 목록의 API만, 클라이언트 IP·쿼리스트링 없이 GCP의 ClickHouse Cloud로 Private Service Connect + global access(서울 GKE, us-central1 서비스) 경유 적재, 공용 경로는 닫고 Cloud NAT는 안 씀. PSC 설정 순서와 화면 (GKE 1.36.4, ClickHouse Cloud 26.6에서 검증, 2026-11-18) |
| [labs/custom-table-sources](labs/custom-table-sources/) | Vector sink 테이블 둘(`kong_access`, `app_logs`)을 Managed ClickStack 로그 소스로 등록, 단계마다 화면: Kong 컬럼은 직접 매핑(service `Api`, level `if(Status >= 500, 'error', 'info')`), OTel 비슷한 이름은 감지 힌트 적용, 시간 범위 Lucene 검색과 SQL 대조, 저장 검색, 타일 세 개 대시보드 (Managed ClickStack v2.47.0, ClickHouse Cloud 26.8.1.969에서 검증, 2026-12-04) |
| [labs/managed-db-logs-gcs](labs/managed-db-logs-gcs/) | 버킷으로 내보낸 관리형 MySQL 로그(Cloud SQL → Cloud Logging 싱크 경로)를 ClickStack으로: *Any order* 오브젝트 스토리지 ClickPipe, OTel 로그 테이블로 가는 구체화 뷰, 문장 유형·사용자·테이블별 검색과 감사 대시보드. 기본값 *Lexicographical order*가 늦은 파일 6개 중 5개를 건너뛰는 이유. PostgreSQL, SQL Server, Cassandra, MongoDB와 AWS 경로(CloudWatch Logs, CloudTrail)는 문서로 정리 (Google 문서대로 생성한 파일, GCS 대신 S3에서 실행, Managed ClickStack 2.47.0, 2026-12-04) |
| [labs/privatelink-gateway](labs/privatelink-gateway/) | 검증 계획, Terraform, 검증 스크립트. 2026-10-14에 처음부터 끝까지 실행(V1–V9, K1–K6), 2026-11-29에 K1–K4 재실행, 2026-11-30에 V4, V8(과부하 대조 포함), K6 재실행: 여러 계정의 여러 VPC에서 보낸 OTel을 gateway Collector 하나와 PrivateLink endpoint 하나로, 인터넷에 닫힌 Cloud 서비스에 보냄, Kafka 버퍼 선택지 포함 |
| [labs/common-fields](labs/common-fields/) | 공통 필드(서비스 분류, 호스트, 환경) 적용 가이드: 앱과 호스트가 넣는 곳, EC2 태그를 gateway에서 표준 이름으로, 그 필드를 컬럼으로 정렬 키에 둔 ClickStack 테이블. 스키마는 clickhouse local, 이름 바꾸기는 otelcol-contrib 0.155.0, 데모는 Managed ClickStack에서 확인 (2026-11-06) |
| [labs/trace-sampling](labs/trace-sampling/) | 같은 스팬으로 비교한 head와 tail 샘플링: 남는 오류·느린 트레이스, 오류율과 p99가 어긋나는 정도, ClickStack의 *Sample Rate Expression*으로 되돌리기, tail 샘플링의 흔한 실수 두 가지(서비스로 라우팅, 짧은 `decision_wait`). 로컬 ClickStack 2.49.0에서 확인(2026-12-30) |

#### 검색

| 실습 | 내용 |
|-----|----------------|
| [labs/korean-log-search](labs/korean-log-search/) | ClickStack 한국어 로그 검색: 기본 Body 색인에서 `결제`가 0건인 이유, 고치는 설정 두 가지(`ngrams(2)` 색인, Use Text Index → Force enable)와 측정한 대가. 2026-11-02 Managed ClickStack에서 실행(K1–K9) |
| [labs/log-pattern-exclusion](labs/log-pattern-exclusion/) | ClickStack에서 Kibana의 *Filter out pattern* 대신: Lucene 제외가 어떤 SQL이 되는지, 문구를 겹치면 남겨야 할 패턴까지 왜 지워지는지, Event Patterns 템플릿마다 정규식 하나와 노이즈 목록 테이블 (2.39.1에서 검증, 2026-11-02) |
| [labs/attribute-filters](labs/attribute-filters/) | Map 로그 속성에 조건 20개를 거는 ad hoc 필터: 색인 구성 7가지(없음, bloom, key/value text, key=value items, 상위 N개 컬럼, Map buckets, JSON) × ClickStack 따옴표 없음/따옴표 검색, cold와 warm, ClickHouse Cloud 26.8에서 1,000만 행 (2026-12-13) |
| [labs/wide-json-search](labs/wide-json-search/) | 경로가 2,253개인 `JSON` 로그 속성에 같은 조건 20개 검색: 기본값, 타입 힌트, `map` shared data, 토큰 색인을 가장 좋은 Map 구성 2가지와 비교, `max_threads` 4에서 cold와 warm, ClickHouse Cloud 26.8에서 1,000만 행 (2026-12-20) |

#### 대시보드와 지표

| 실습 | 내용 |
|-----|----------------|
| [labs/dashboard-tile-latency](labs/dashboard-tile-latency/) | 느린 대시보드 타일: query_log를 ClickStack `log_comment` 타일 태그로 묶고, game-ops 타일에서 시간 범위 · cold/warm · 1분 rollup · MATERIALIZED 컬럼 · materialized CTE를 측정(2026-12-13) |
| [labs/dashboard-variables-links](labs/dashboard-variables-links/) | 로컬 all-in-one에서 ClickStack 2.48 대시보드: 정적 목록·SQL 쿼리 필터의 "All"(`$__filter`와 `$__conditionalAll`), 데이터 소스 변수, `{{__from}}` / `{{__to}}` 행 클릭 링크, 히스토그램 차트의 exemplar(2026-12-13) |
| [labs/promql](labs/promql/) | 로컬 ClickStack 2.42.0에서 HyperDX로 PromQL: ClickHouse `TimeSeries` 엔진과 Prometheus HTTP API를 켜고, 리프레시 MV로 테이블을 채우고, PromQL 소스를 등록해 rate와 `histogram_quantile`을 SQL과 HTTP로 확인 |
| [labs/grafana-otel-metrics](labs/grafana-otel-metrics/) | ClickStack OTel 메트릭 테이블을 Grafana로: 읽기 전용 ClickHouse 사용자, native TLS로 붙는 ClickHouse data source, 호스트별 CPU·메모리·파일시스템·load 대시보드, 값은 SQL로 대조 (Grafana 13.0.14, 플러그인 4.24.0, 2026-12-03) |
| [labs/vector-infra-metrics](labs/vector-infra-metrics/) | Vector가 보내는 로그 옆에 호스트·Pod 지표를 ClickStack으로: Vector 0.44.0의 다섯 경로(`clickhouse` sink는 지표를 거부, `opentelemetry` sink와 remote write는 거부됨, 손으로 쓴 remap은 동작)와 Infrastructure 탭을 그대로 채우는 OTel Collector DaemonSet 비교, 추가 Pod·CPU·메모리 실측, 기본값 대비 15초 간격 (로컬 k3d, Vector 0.44.0, otelcol-contrib 0.166.0, Managed ClickStack 2.47.0에서 검증, 2026-12-04) |
| [labs/hostmetrics-volume](labs/hostmetrics-volume/) | Linux·Windows EC2: 1분 hostmetrics의 호스트당 data point와 전송 바이트, Windows 게임 서버 프로세스 중지를 보는 네 방법(process scraper, perfcounters, `windows_service`, 확인 스크립트), endpoint service 뒤의 gateway 하나 (2026-11-06 검증) |
| [labs/llm-serving-observability](labs/llm-serving-observability/) | LiteLLM 뒤의 vLLM을 ClickStack으로 관측, GPU 없이 실행: OTel Collector 설정, `nvidia-smi` → OTLP 푸셔, 속성 허용 목록 유무에 따른 LiteLLM 게이트웨이 메트릭 카디널리티, 손으로 만든 소스에 가져온 HyperDX 대시보드(타일 32개) |

#### 알림

| 실습 | 내용 |
|-----|----------------|
| [labs/threshold-alerts](labs/threshold-alerts/) | 차트 빌더로 만드는 호스트 메트릭 임계치 알림: 규칙 하나로 전체 호스트(호스트마다 알림), 특정 서버군만, 연속 구간까지. 화면과 함께 단계별로, Managed ClickStack에서 확인 (2026-11-11) |
| [labs/process-down-alerts](labs/process-down-alerts/) | 호스트 하나의 프로세스 시계열이 끊기면 ClickStack 알림이 울리는가: 로컬 2.42.0에서 타일 알림 다섯 가지 — group by 알림은 울리지 않고, 기대 호스트 목록 대비 SQL 타일은 76초 뒤 울림 (2026-11-06 검증) |
| [labs/alert-renotify-ack](labs/alert-renotify-ack/) | 울리고 있는 ClickStack 알림의 반복 알림 줄이기: 재발송 간격(Advanced Settings → Re-notify every N minutes)을 기본값, Ack(30분–24시간 silence)와 나란히 webhook 수신기에서 셈, Managed ClickStack (2026-12-03) |
| [labs/alert-slack-routing](labs/alert-slack-routing/) | 게임마다 장애 하나, 재발송, 해소, 알림마다 Slack 채널: 게임 속성으로 group by 한 Max를 호스트별·Average와 비교, Ack와 Resume이 보내는 것, 읽기 쉬운 메시지를 위한 `… AS game`과 `{{{group}}}`. 실제 Slack 채널 세 곳에서 메시지 32건을 다시 읽음, Managed ClickStack (2026-12-15) |

#### 권한·감사·보관

| 실습 | 내용 |
|-----|----------------|
| [labs/managed-rbac](labs/managed-rbac/) | Managed ClickStack 접근 권한을 게임·사용자·열 단위로 어디까지 나눌 수 있나: ClickStack 역할(리소스, 이름·태그·ID, API의 beta 행 조건), 검색이 쓰는 사용자별 JWT 신원과 알림이 쓰는 공용 신원 하나, 각각에 대한 row·masking policy, 그리고 알림과 Map 키로 새는 지점 (Admin과 시험 사용자로 Managed ClickStack에서 검증, 2026-11-07) |
| [labs/sso-role-sync](labs/sso-role-sync/) | 관리자가 계정마다 손대지 않고 SAML SSO 사용자를 Managed ClickStack으로: system 역할별 권한(read-only SQL console은 Service Reader뿐, 모든 서비스에), Member + 서비스 하나로 범위를 정한 custom 역할을 붙이는 주기 실행 Cloud API job, 팀 기본값으로 둘 ClickStack 역할 (ClickHouse Cloud 26.8에서 역할 생성과 dry run, 2026-11-24; member 변경과 SAML 로그인은 미실행) |
| [labs/clickstack-mcp](labs/clickstack-mcp/) | 스크립트 클라이언트로 호출한 ClickStack 2.49 MCP 서버: MCP나 External API로 제한한 키, `readonly = 2`에서의 `clickstack_sql`(과 그래도 읽히는 범위), 새 삭제 도구(저장된 검색을 지우면 알림도 지워짐), annotation으로 만든 읽기 전용 도구 허용 목록(2026-12-20) |
| [labs/vault-audit](labs/vault-audit/) | HashiCorp Vault OSS 감사 기록과 HA 메트릭을 ClickStack에서: Raft 3노드 클러스터의 감사 파일(그때 active인 노드가 씀)을 `file_log`와 OTTL로 OTel 로그로 — 요청마다 TraceId, HMAC 처리된 accessor로 발급과 이후 사용 연결, 평문 시크릿 없음 — 그리고 `unauthenticated_metrics_access`로 노드별 메트릭, 장애 전환 검사(2026-11-06 로컬과 Managed ClickStack에서 검증) |
| [labs/retention-cost](labs/retention-cost/) | OTel 테이블의 보존 비용: ClickStack이 만든 테이블에서 코덱별 용량과 CPU, 텍스트 인덱스가 차지하는 몫, 데이터를 만료시키는 열두 가지 방법이 읽고 쓰는 양(파트 삭제, 행 삭제, 서비스별 보존, `ALTER`, 컬럼 TTL, `RECOMPRESS`). 로컬 ClickStack 2.49.0에서 확인(2026-12-30) |

### 🎓 워크숍 (`workshops/`)

| 실습 | 내용 |
|-----|----------------|
| [workshops/o11y-vector-ai](workshops/o11y-vector-ai/) | 작은 쇼핑몰의 서비스 맵, 느린 결제, 장애 두 가지를 로컬 ClickStack에서 추적 |
| [workshops/observability-waf](workshops/observability-waf/) | 세 클라우드의 WAF를 모사해 차단된 공격, 놓친 공격, 대량 요청, 의존성을 확인 |

### 🧩 OTel 프로파일 (`otel-profiles/`)

장비군별로 나눈 조합 가능한 컬렉터 설정입니다. GPU 노드, BMC 달린 베어메탈, KVM 하이퍼바이저, vSphere 클러스터에서 각각 무엇을 수집할지 정의합니다. ClickStack 설정에 병합하거나, ClickStack 컬렉터 빌드에 해당 리시버가 없으면 사이드카로 실행합니다.

| | |
|---|---|
| [otel-profiles](otel-profiles/) | `linux-host` · `windows-host` · `gpu-nvidia` · `baremetal-node` · `virt-kvm` · `virt-vsphere` · `mysql` · `aws-rds-mysql` |

### 🧰 ClickStack 설정 (`clickstack-config/`)

source·대시보드·알림을 하나의 Terraform 설정으로 관리하며, self-hosted와 Cloud를
환경변수만으로 전환합니다.

| | |
|---|---|
| [clickstack-config](clickstack-config/) | log/trace/metric source, 대시보드, 알림, 웹훅 |

위 실습이 모두 실행되는 로컬 스택과 Cloud 대상, 준비 상태 확인과 텔레메트리 end-to-end 확인은 [`_base/`](_base/)에 있습니다.

### 🔗 관련 저장소

| 저장소 | 설명 |
|---|---|
| [litkhai/clickhouse-hols](https://github.com/litkhai/clickhouse-hols) | ClickHouse 핵심 실습: 릴리스별 기능, Cloud, 활용 사례, 워크로드 |
| [litkhai/clickhouse-cloud-aws-hols](https://github.com/litkhai/clickhouse-cloud-aws-hols) | AWS 위의 ClickHouse Cloud: Kafka, 레이크, S3, Postgres·MySQL CDC, 서빙, 네트워크 |
| [litkhai/clickhouse-managed-postgres-hols](https://github.com/litkhai/clickhouse-managed-postgres-hols) | ClickHouse Managed Postgres와 `pg_clickhouse` 확장 |
| [litkhai/langfuse-hols](https://github.com/litkhai/langfuse-hols) | ClickHouse 기반 Langfuse 자체 호스팅과 운영 |
| [litkhai/runreveal-hols](https://github.com/litkhai/runreveal-hols) | ClickHouse 쪽에서 본 ClickHouse Security(RunReveal) |
| [litkhai/xata-hols](https://github.com/litkhai/xata-hols) | 오픈소스 Xata: 로컬 kind 클러스터의 Postgres 브랜칭 |

### ✅ 저장소 검사

현재 상태와 재실행이 필요한 항목: [STATUS.md](STATUS.md).

```bash
git config core.hooksPath .githooks
python3 .github/scripts/check_links.py
./.github/scripts/check_syntax.sh
pip install --quiet markdown && python3 .github/scripts/build_site.py && git diff --exit-code -- docs/labs.json
```

`docs/labs.json`은 `docs/`에서 유일하게 커밋하는 파일입니다. `lab.yaml`에 `web: true`가 있는
실습만 담기며, 노트 사이트가 `main`에서 가져갑니다. 키와 분류는
[`tools/lab.schema.md`](tools/lab.schema.md). 마지막 명령은 커밋된 파일이 낡았으면 실패합니다 —
새로 쓴 파일을 커밋하세요.

### 📝 라이선스

[MIT](LICENSE). 실습이 실행 시점에 설치하는 소프트웨어는 각자의 라이선스를 따릅니다.
