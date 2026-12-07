# Vector on GKE → ClickHouse Cloud over Private Service Connect, API allow list

[English](#english) | [한국어](#한국어)

## English

Verified on GKE 1.36.4 in asia-northeast3-a (private nodes, egress through Cloud NAT), ClickHouse Cloud on GCP us-central1 (ClickHouse 26.6), Vector 0.44.0 (Helm chart 0.40.0) and Loki 3.7.9, 2026-11-18.

**The question.** A GKE team already runs Vector 0.44 as an Agent: Kong gateway logs (nginx-style text) are parsed with grok and sent to Loki, every other pod log goes to Loki as is. They want to send *some* APIs (`band`, `home`, `live`, `catalog`, `search`) to ClickHouse Cloud as well, from both Kong gateways and from the API pods, which log JSON or text depending on the pod. The nodes reach the internet through Cloud NAT, which would work, but they want the traffic on Private Service Connect (PSC) instead. Does the added branch leave Loki as it is, keep the other APIs out, and actually avoid Cloud NAT?

Follows [`../vector-route-dual-write`](../vector-route-dual-write) (local k3d, buffer modes during a ClickHouse outage).

### Layout

```
 GKE asia-northeast3 (psc-lab-vpc / 10.10.0.0/20)                    GCP us-central1
 ┌─────────────────────────────────────────────────────┐
 │ kong-proxy-external/internal ─┐                     │
 │ apps/<app> (json | text)  ────┤ Vector 0.44 (Agent) │
 │                               │  existing: → Loki   │      psc-lab-vpc / 10.20.0.0/24
 │                               │  added: allow list  │   ┌───────────────────────────┐
 │                               └──── HTTPS 8443 ─────┼──▶│ PSC endpoint 10.20.0.2    │──▶ ClickHouse Cloud
 │ Cloud DNS (private): *.<region>.p.gcp.clickhouse.cloud → 10.20.0.2 (global access) │    service attachment
 │ Cloud NAT: other internet egress — not used for ClickHouse                            │
 └───────────────────────────────────────────────────────────────────────────────────────┘
```

- [`vector/values-existing.yaml`](vector/values-existing.yaml): the existing config as the team runs it. Only the Kong app labels, the Loki endpoint, `cluster_name` and `podPriorityClassName` differ.
- [`vector/values-clickhouse.yaml`](vector/values-clickhouse.yaml): everything added. Helm merges it over the existing file, so nothing in the existing pipeline is edited: two remaps read the outputs the Loki sinks already read, two ClickHouse sinks write `logs.kong_access` and `logs.app_logs`. The allow lists are two env vars (`CH_KONG_APIS`, `CH_POD_APPS`), so adding an API is a values change.
- [`sql/schema.sql`](sql/schema.sql): the two tables, 90-day TTL. Not stored: client IP, X-Forwarded-For, the Azure client IP, the query string and the last Kong field; in Pod JSON lines, the request headers listed in `CH_DROP_HEADERS` (`authorization`, `cookie`, `set-cookie`, `x-forwarded-for`, `x-api-key`; add the service's own credential header), under `headers` or `request.headers`. A JSON line without `msg`/`message` stores the filtered object in `Body`, not the raw line.
- [`sql/strip-headers.sql`](sql/strip-headers.sql): removes the same headers from `Body` and every `LogAttributes` value of rows stored before the filter existed, wherever they sit, then counts what is left (expect 0). Run it after the values change. Checked on Vector 0.44.0 and clickhouse local 26.9 on 2026-12-04 ([`results/header-filter-R11.txt`](results/header-filter-R11.txt); R10 covered top-level headers only) and on a ClickHouse Cloud service (26.8, AWS Seoul) fed by Vector 0.44.0 on 2026-12-06 ([`results/cloud-check-R12.txt`](results/cloud-check-R12.txt)); not re-run on GKE.
- [`k8s/gen.py`](k8s/gen.py): log lines in the existing grok's format. Kong: 7 upstreams (5 allowed + `member`, `payment`) and one nginx error line per run. Apps: `band`, `home`, `catalog` JSON; `live`, `search` text; `member` (JSON with an e-mail and phone number) and `payment` not allowed.
- [`bin/lab.py`](bin/lab.py): `up`, `secrets`, `schema`, `ch`, `path`, `run <RUN> <N>`, `counts <RUN>`, `sql`, `metrics`, `down`. Credentials come from a local env file and go straight into Kubernetes Secrets.
- [`cloud-check/`](cloud-check/): the same transforms in Vector 0.44.0 on a laptop (Docker), writing to any ClickHouse Cloud service: the header cleanup on rows stored by the old config, and the optional `QueryParams` map below. `LAB_ENV=<env file with CH_HOST, CH_USER, CH_PASSWORD> cloud-check/check.sh`.

### Private Service Connect, step by step

ClickHouse Cloud gives two values per service: the **service attachment** of its region and the **private DNS name** (`<id>.<region>.p.gcp.clickhouse.cloud`). Both are under the service's Settings → Private endpoints → *Set up private endpoint*, or from the API (`GET /v1/organizations/{org}/services/{id}/privateEndpointConfig`).

1. **Subnet in the service's region.** A PSC endpoint has to be in the region of the service attachment. The GKE subnet is in Seoul, so the VPC gets a second subnet in us-central1 (`10.20.0.0/24`) just for the endpoint. The console only offers subnets in that region.
2. **Endpoint.** Network services → Private Service Connect → *Connect endpoint*: target *Published service*, the service attachment, a name, the VPC, the us-central1 subnet, a new reserved internal IP, and **Enable global access**. Global access is what lets pods in Seoul use an endpoint in us-central1.

   ![Connect endpoint form with Published service, the ClickHouse service attachment, psc-lab-vpc, the us-central1 subnet, a reserved IP and global access ticked](images/01-psc-endpoint-form.webp)

   The connection shows *Accepted* within seconds. Its **PSC connection ID** (`gcloud compute forwarding-rules describe <name> --region us-central1 --format='value(pscConnectionId)'`) is what ClickHouse Cloud asks for.

   ![Connected endpoints list: psc-lab-clickhouse, Accepted, us-central1, global access Enabled, 10.20.0.2](images/02-psc-endpoint-accepted.webp)

3. **Private DNS.** Cloud DNS → *Create a DNS zone*: Private, DNS name `us-central1.p.gcp.clickhouse.cloud`, visible to the VPC. Add an A record `*.us-central1.p.gcp.clickhouse.cloud` → the endpoint IP. One wildcard record covers every service in that region. <!-- gitleaks:allow -->

   ![Private zone attached to psc-lab-vpc](images/03-dns-private-zone.webp)

   ![Zone records: the wildcard A record to 10.20.0.2 next to SOA and NS](images/04-dns-wildcard-record.webp)

4. **ClickHouse Cloud.** Service → Settings → *Set up private endpoint*: paste the PSC connection ID as the Endpoint ID.

   ![Set up private endpoint panel: service name, DNS name and the PSC connection ID as Endpoint ID](images/05-clickhouse-endpoint-id.webp)

5. **Close the public path.** Remove every entry from the service's IP access list. The service then answers only through the private endpoint.

   ![IP access list: You can connect to this service from nowhere, 1 private endpoint](images/06-clickhouse-ip-access-nowhere.webp)

6. **Vector.** `endpoint: https://<id>.us-central1.p.gcp.clickhouse.cloud:8443` (the private name, not the public one) and a user with INSERT on the two tables only. <!-- gitleaks:allow -->

### Run

```bash
export LAB_ENV=~/.config/khai-harness/secrets/psc-lab.env   # CH_PRIVATE_HOST, CH_PUBLIC_HOST, CH_ADMIN_USER, CH_ADMIN_PASSWORD
bin/lab.py up          # Loki, emitters, toolbox, Vector with the existing config only
bin/lab.py secrets     # clickhouse-admin (toolbox), clickhouse-ingest (vector)
bin/lab.py schema      # tables + vector_ingest
bin/lab.py ch          # Vector with values-existing.yaml + values-clickhouse.yaml
bin/lab.py path        # DNS and HTTPS from a pod: private and public names
bin/lab.py run R9 100 && sleep 30 && bin/lab.py counts R9
bin/lab.py down
```

### Results (2026-11-18)

**Path** ([`results/path-psc.txt`](results/path-psc.txt)). From a pod in Seoul the private name resolves to `10.20.0.2` and answers. With the IP access list empty, the public name (via Cloud NAT) fails at TLS. Cloud NAT's log has no connection to the service's public IP other than the toolbox checks; none from Vector. A new HTTPS connection over PSC takes 175 ms to connect and 355 ms to finish TLS (Seoul to Iowa); `SELECT 1` completes in 530 ms. Vector keeps its connections open, so this is paid once per connection, not per batch.

**Routing** ([`results/routing-R9.txt`](results/routing-R9.txt)). One run = 100 lines per upstream per Kong pod (701 lines with the error line) and 100 lines per app pod.

| | ClickHouse | Loki |
|---|---|---|
| kong-proxy-external | 500: band, catalog, home, live, search × 100 | 701 |
| kong-proxy-internal | 500, same split | 701 |
| `member`, `payment` upstreams, nginx error line | 0 | included above |
| app pods on the list (3 JSON, 2 text) | 500: 100 each, `Format` json / text | 100 each |
| `member`, `payment` pods | 0 | 100 each |

Runs R2–R9: 1,000 Kong rows and 500 app rows every time (R4 was N = 10: 100 / 50). Over all 8,100 Kong rows and 4,050 app rows: no query string, no `member` or `payment`, no e-mail address. Upstream times logged as `-` are `NULL`.

**A disk buffer held 300 events** ([`results/disk-buffer-stall-R1.txt`](results/disk-buffer-stall-R1.txt)). On the first run after the ClickHouse branch was added, one Vector pod kept 300 app rows (about 100 KB) in the `ch_app` disk buffer: `vector_buffer_events` stayed at 300 for more than two minutes while the same pod's `ch_kong` sink sent everything. They arrived when the pods were restarted. Not seen in the eight runs after that. The same happened once with Vector 0.44.0 in Docker on a laptop. Watch `vector_buffer_events` for the ClickHouse sinks: a value that stays above zero while no new rows arrive is this case.

Other things seen on the way:

- Vector 0.61.0 does not start with this config: `api.playground` is no longer a known field. With it removed, 0.61.0 still refused `endpoint: "${CH_ENDPOINT}"` (`invalid uri character`). An upgrade needs both looked at; 0.61 was not run further here.
- ClickHouse Cloud rejects a password without 12 characters, a digit, an upper-case letter and a special character (`CREATE USER` fails with `BAD_ARGUMENTS`).
- The emitter's Kong timestamps first used the pod clock (UTC) with a `+0900` suffix, which put them 9 hours in the past: Vector parses `time_local` into the event time, so Loki filed them outside a 6-hour query. Real gateways write their own offset; `gen.py` now uses KST.
- Cloud NAT logged no connection for the image pulls (Docker Hub images: Python, curl, Loki, Vector). GKE's own Docker Hub mirror is the likely reason; not checked further.

### Optional: every query parameter in a map (2026-12-06)

The tables above leave the query string out on purpose. A team that needs the parameters and does
not know the keys in advance (each API has its own) can store all of them in one
`Map(LowCardinality(String), String)` column. Check first that no parameter carries a user
identifier or a token; the map stores whatever the caller sent.

1. Add the column before Vector sends the field: the sinks use `skip_unknown_fields: true`, so a
   field without a column is dropped silently.

   ```sql
   ALTER TABLE logs.kong_access ADD COLUMN IF NOT EXISTS QueryParams Map(LowCardinality(String), String) CODEC(ZSTD(1));
   ```

2. In `kong_ch_rows`, put this right before `. = {` and add `"QueryParams": qp,` inside the object.
   `.kong_request_uri_total` is the grok field with the query string; the existing config keeps
   only the part before `?` in `.kong_request_uri`.

   ```
   qp = {}
   parts = split(string(.kong_request_uri_total) ?? "", "?", limit: 2)
   if length(parts) == 2 {
     q = parse_query_string(parts[1]) ?? {}
     qp = map_values(q) -> |v| { if is_string(v) { string!(v) } else { join(array!(v), ",") ?? encode_json(v) } }
   }
   ```

Measured with [`cloud-check/check.sh`](cloud-check/check.sh) on ClickHouse Cloud 26.8 (AWS Seoul),
Vector 0.44.0, 2026-12-06 ([`results/cloud-check-R12.txt`](results/cloud-check-R12.txt)):
`/v1/catalog/contents?page=2&size=20&tag=a&tag=b&flag&q=%ED%95%9C%EA%B8%80+x` is stored as
`{'flag':'','page':'2','q':'한글 x','size':'20','tag':'a,b'}`. A repeated key is joined with commas,
a key without a value is an empty string, values are decoded, a call without a query string is
`{}`, and rows stored before `ADD COLUMN` read as `{}`.

In Managed ClickStack (Team settings → Sources, [`results/cloud-check-R12-steps.md`](results/cloud-check-R12-steps.md)),
add `QueryParams` to **Default Select** and apply the hint "Detected `QueryParams` — apply" on
**Log Attributes Expression**:

![Source form for kong_access: Default Select ending in QueryParams](images/07-qp-default-select.webp)

- The list shows the map as one JSON column, cut at the window edge.

  ![Search results with a QueryParams column showing JSON such as {"keyword":"드라마",...}](images/12-qp-search-column.webp)

- With Log Attributes set to `QueryParams`, each key is a filter on the left, Lucene
  `QueryParams.tag:"a,b"` works, and the row detail lists the keys one per line.

  ![Row detail: Log Attributes, QueryParams 6 keys, q "한글 x", tag "a,b"](images/15-qp-row-detail.webp)

- For the keys a team reads every day, put them in Default Select as their own columns:
  `QueryParams['page'] AS page, QueryParams['keyword'] AS keyword`.

  ![Search results with page, keyword and tag columns from QueryParams](images/16-qp-per-key-columns.webp)

- Keep Float columns out of Default Select as they are, or wrap them: `toString(RequestTime) AS RequestTime`.
  This table has no persisted block columns, so ClickStack finds the row you open by matching
  every selected column, and `RequestTime = 0.004` matches no `Float32` row. The detail then
  comes up empty ("No body for this event.", nothing under Overview), with or without a Lucene
  condition. The same holds for the `Upstream*Time` columns. Checked 2026-12-07 on ClickHouse Cloud 26.8
  (AWS Seoul), [`results/rowdetail-float-R13-steps.md`](results/rowdetail-float-R13-steps.md).

  ![Row detail with RequestTime in Default Select: "No body for this event." and an empty Overview](images/19-rd-float-empty-detail.webp)

  ![Row detail with toString(RequestTime) AS RequestTime: time and QueryParams 3 keys](images/21-rd-tostring-detail.webp)

### Data transfer

On the NAT path, Cloud NAT bills data processing per GiB in both directions on top of internet egress. On the PSC path there is no NAT and no internet egress: the endpoint has an hourly charge and PSC consumer data processing. When GKE and the service are in different regions (here Seoul and us-central1), GCP inter-region transfer applies on the PSC path too. Rates: [Cloud NAT pricing](https://cloud.google.com/nat/pricing), [VPC pricing: Private Service Connect](https://cloud.google.com/vpc/pricing), [network pricing](https://cloud.google.com/vpc/network-pricing).

### Not covered

Real Kong pods (the emitter writes the same text format), Shared VPC (the endpoint is in the same project as the VPC), ClickHouse outages on GKE (see the k3d lab), several GKE clusters sharing one endpoint, and Vector versions after 0.44.

## 한국어

2026-11-18 GKE 1.36.4 asia-northeast3-a(private nodes, Cloud NAT로 외부 송신), ClickHouse Cloud GCP us-central1(ClickHouse 26.6), Vector 0.44.0(Helm chart 0.40.0), Loki 3.7.9로 검증했습니다.

**질문.** GKE에서 Vector 0.44를 Agent로 이미 운영 중입니다. Kong gateway 로그(nginx 형식 텍스트)는 grok으로 파싱해 Loki로, 나머지 Pod 로그는 그대로 Loki로 보냅니다. 여기에 *일부* API(`band`, `home`, `live`, `catalog`, `search`)만 두 Kong gateway와 API Pod(Pod마다 JSON 또는 텍스트)에서 ClickHouse Cloud로도 보내려 합니다. 노드는 Cloud NAT로 인터넷에 나가므로 그대로도 되지만, 이 트래픽은 Private Service Connect(PSC)로 보내고 싶습니다. 추가한 분기가 Loki를 그대로 두는지, 다른 API는 빠지는지, 실제로 Cloud NAT를 안 타는지 확인합니다.

[`../vector-route-dual-write`](../vector-route-dual-write)(로컬 k3d, ClickHouse 장애 시 버퍼 동작)에 이어지는 실습입니다.

### 구성

- [`vector/values-existing.yaml`](vector/values-existing.yaml): 운영 중인 기존 설정. Kong app 라벨, Loki 주소, `cluster_name`, `podPriorityClassName`만 다릅니다.
- [`vector/values-clickhouse.yaml`](vector/values-clickhouse.yaml): 추가분 전체. Helm이 기존 파일 위에 합치므로 기존 파이프라인은 한 줄도 고치지 않습니다. remap 둘이 Loki sink가 이미 읽는 출력을 같이 읽고, ClickHouse sink 둘이 `logs.kong_access`·`logs.app_logs`에 씁니다. 허용 목록은 환경 변수 둘(`CH_KONG_APIS`, `CH_POD_APPS`)이라 API 추가는 values 변경입니다.
- [`sql/schema.sql`](sql/schema.sql): 테이블 둘, 90일 TTL. 클라이언트 IP, X-Forwarded-For, Azure 클라이언트 IP, 쿼리스트링, Kong 마지막 필드는 저장하지 않습니다. Pod JSON 줄에서는 `CH_DROP_HEADERS`에 적은 요청 헤더(`authorization`, `cookie`, `set-cookie`, `x-forwarded-for`, `x-api-key`, 서비스 자체 credential 헤더는 추가)를 `headers`와 `request.headers`에서 지웁니다. `msg`/`message`가 없는 JSON 줄은 원문이 아니라 헤더를 지운 객체가 `Body`에 들어갑니다.
- [`sql/strip-headers.sql`](sql/strip-headers.sql): 필터 전에 저장된 행의 `Body`와 모든 `LogAttributes` 값에서 같은 헤더를 위치와 관계없이 지우고 남은 건수를 셉니다(0이어야 함). values를 바꾼 뒤 실행합니다. 2026-12-04 Vector 0.44.0과 clickhouse local 26.9에서([`results/header-filter-R11.txt`](results/header-filter-R11.txt), R10은 최상위 headers만 확인), 2026-12-06 Vector 0.44.0이 적재한 ClickHouse Cloud 서비스(26.8, AWS 서울)에서 확인했습니다([`results/cloud-check-R12.txt`](results/cloud-check-R12.txt)). GKE에서 다시 돌리지는 않았습니다.
- [`k8s/gen.py`](k8s/gen.py): 기존 grok 형식의 로그. Kong은 upstream 7개(허용 5개 + `member`, `payment`)와 실행마다 nginx 에러 한 줄. 앱은 `band`, `home`, `catalog` JSON, `live`, `search` 텍스트, 허용 목록 밖의 `member`(이메일·전화번호가 든 JSON)와 `payment`.
- [`bin/lab.py`](bin/lab.py): `up`, `secrets`, `schema`, `ch`, `path`, `run <RUN> <N>`, `counts <RUN>`, `sql`, `metrics`, `down`. 자격 증명은 로컬 env 파일에서 Kubernetes Secret으로 바로 들어갑니다.
- [`cloud-check/`](cloud-check/): 같은 transform을 노트북 Docker의 Vector 0.44.0으로 돌려 ClickHouse Cloud 서비스에 씁니다. 이전 설정으로 저장된 행의 헤더 정리와 아래의 선택 사항 `QueryParams` Map을 확인합니다. `LAB_ENV=<CH_HOST, CH_USER, CH_PASSWORD가 든 env 파일> cloud-check/check.sh`.

### Private Service Connect 설정 순서

ClickHouse Cloud는 서비스마다 두 값을 줍니다. 리전의 **service attachment**와 **사설 DNS 이름**(`<id>.<region>.p.gcp.clickhouse.cloud`)입니다. 서비스 Settings → Private endpoints → *Set up private endpoint* 화면이나 API(`GET /v1/organizations/{org}/services/{id}/privateEndpointConfig`)에서 볼 수 있습니다.

1. **서비스 리전에 서브넷.** PSC 엔드포인트는 service attachment와 같은 리전에 있어야 합니다. GKE 서브넷은 서울이라 VPC에 엔드포인트 전용 us-central1 서브넷(`10.20.0.0/24`)을 하나 더 둡니다. 콘솔도 그 리전 서브넷만 보여 줍니다.
2. **엔드포인트.** Network services → Private Service Connect → *Connect endpoint*: 대상 *Published service*, service attachment, 이름, VPC, us-central1 서브넷, 새로 예약한 내부 IP, 그리고 **Enable global access**. global access가 있어야 서울 Pod가 us-central1 엔드포인트를 씁니다. 몇 초 안에 *Accepted*가 되고, ClickHouse Cloud에 넣을 값은 **PSC connection ID**(`gcloud compute forwarding-rules describe <name> --region us-central1 --format='value(pscConnectionId)'`)입니다.
3. **사설 DNS.** Cloud DNS → *Create a DNS zone*: Private, DNS 이름 `us-central1.p.gcp.clickhouse.cloud`, 대상 VPC. A 레코드 `*.us-central1.p.gcp.clickhouse.cloud` → 엔드포인트 IP. 와일드카드 하나로 그 리전의 서비스 전부를 덮습니다. <!-- gitleaks:allow -->
4. **ClickHouse Cloud.** 서비스 → Settings → *Set up private endpoint*에 PSC connection ID를 Endpoint ID로 넣습니다.
5. **공용 경로 닫기.** 서비스 IP access list를 비웁니다. 그러면 사설 엔드포인트로만 응답합니다.
6. **Vector.** `endpoint: https://<id>.us-central1.p.gcp.clickhouse.cloud:8443`(공용 이름이 아니라 사설 이름), 두 테이블에 INSERT만 있는 사용자. <!-- gitleaks:allow -->

화면은 위 English 절의 그림과 같습니다.

### 결과 (2026-11-18)

**경로** ([`results/path-psc.txt`](results/path-psc.txt)). 서울 Pod에서 사설 이름은 `10.20.0.2`로 풀리고 응답합니다. IP access list를 비우면 공용 이름(Cloud NAT 경유)은 TLS 단계에서 실패합니다. Cloud NAT 로그에는 toolbox 확인 외에 서비스 공용 IP로 간 연결이 없고, Vector가 만든 연결은 하나도 없습니다. PSC로 새 HTTPS 연결은 TCP 175 ms, TLS까지 355 ms(서울–아이오와), `SELECT 1`은 530 ms입니다. Vector는 연결을 유지하므로 배치마다가 아니라 연결마다 한 번 드는 시간입니다.

**분기** ([`results/routing-R9.txt`](results/routing-R9.txt)). 한 번 실행 = Kong Pod마다 upstream별 100줄(에러 줄 포함 701줄), 앱 Pod마다 100줄.

| | ClickHouse | Loki |
|---|---|---|
| kong-proxy-external | 500: band, catalog, home, live, search × 100 | 701 |
| kong-proxy-internal | 500, 같은 구성 | 701 |
| `member`, `payment` upstream, nginx 에러 줄 | 0 | 위에 포함 |
| 허용 목록의 앱 Pod(JSON 3, 텍스트 2) | 500: 각 100, `Format` json / text | 각 100 |
| `member`, `payment` Pod | 0 | 각 100 |

R2–R9 실행마다 Kong 1,000행, 앱 500행(R4는 N = 10: 100 / 50). Kong 8,100행·앱 4,050행 전체에 쿼리스트링, `member`·`payment`, 이메일 주소가 없습니다. `-`로 찍힌 upstream 시간은 `NULL`입니다.

**디스크 버퍼에 300건이 남음** ([`results/disk-buffer-stall-R1.txt`](results/disk-buffer-stall-R1.txt)). ClickHouse 분기를 추가한 뒤 첫 실행에서 Vector Pod 하나가 앱 로그 300건(약 100 KB)을 `ch_app` 디스크 버퍼에 들고 있었습니다. 같은 Pod의 `ch_kong`은 전부 보냈는데 `vector_buffer_events`는 2분 넘게 300에 머물렀고, Pod를 재시작하자 들어왔습니다. 이후 여덟 번 실행에서는 다시 나오지 않았습니다. 노트북 Docker의 Vector 0.44.0에서도 한 번 있었습니다. ClickHouse sink의 `vector_buffer_events`가 새 행이 없는데 0보다 큰 채로 머물면 이 경우입니다.

그 밖에 본 것:

- Vector 0.61.0은 이 설정으로 뜨지 않습니다. `api.playground`가 더 이상 없는 항목이고, 이를 빼도 `endpoint: "${CH_ENDPOINT}"`를 `invalid uri character`로 거부했습니다. 올릴 때 두 가지를 봐야 합니다. 0.61은 더 돌리지 않았습니다.
- ClickHouse Cloud는 12자 이상, 숫자, 대문자, 특수문자가 없는 비밀번호를 거부합니다(`CREATE USER`가 `BAD_ARGUMENTS`).
- 생성기의 Kong 시각이 처음에는 Pod 시계(UTC)에 `+0900`을 붙여 9시간 과거였습니다. Vector가 `time_local`을 이벤트 시각으로 쓰므로 Loki 6시간 조회에서 빠졌습니다. 실제 gateway는 자기 오프셋을 쓰며, `gen.py`는 이제 KST를 씁니다.
- 이미지 pull(Docker Hub의 Python, curl, Loki, Vector)은 Cloud NAT 로그에 없었습니다. GKE 자체 Docker Hub 미러 때문으로 보이며 더 확인하지 않았습니다.

### 선택 사항: 쿼리 파라미터 전부를 Map으로 (2026-12-06)

위 테이블은 쿼리스트링을 일부러 저장하지 않습니다. 파라미터가 필요한데 키를 미리 알 수 없다면(API마다 다름)
`Map(LowCardinality(String), String)` 컬럼 하나에 모두 담을 수 있습니다. 호출한 쪽이 보낸 값을 그대로 담으므로,
사용자 식별값이나 토큰이 담기는 파라미터가 없는지 먼저 확인합니다.

1. Vector가 필드를 보내기 전에 컬럼부터 추가합니다. sink가 `skip_unknown_fields: true`라 컬럼이 없는 필드는 소리 없이 버려집니다.

   ```sql
   ALTER TABLE logs.kong_access ADD COLUMN IF NOT EXISTS QueryParams Map(LowCardinality(String), String) CODEC(ZSTD(1));
   ```

2. `kong_ch_rows`에서 `. = {` 바로 앞에 아래를 넣고, 객체 안에 `"QueryParams": qp,`를 추가합니다.
   `.kong_request_uri_total`은 쿼리스트링이 붙은 grok 필드이고, 기존 설정은 `?` 앞부분만 `.kong_request_uri`에 둡니다.

   ```
   qp = {}
   parts = split(string(.kong_request_uri_total) ?? "", "?", limit: 2)
   if length(parts) == 2 {
     q = parse_query_string(parts[1]) ?? {}
     qp = map_values(q) -> |v| { if is_string(v) { string!(v) } else { join(array!(v), ",") ?? encode_json(v) } }
   }
   ```

2026-12-06 ClickHouse Cloud 26.8(AWS 서울), Vector 0.44.0에서 [`cloud-check/check.sh`](cloud-check/check.sh)로 확인했습니다
([`results/cloud-check-R12.txt`](results/cloud-check-R12.txt)). `/v1/catalog/contents?page=2&size=20&tag=a&tag=b&flag&q=%ED%95%9C%EA%B8%80+x`는
`{'flag':'','page':'2','q':'한글 x','size':'20','tag':'a,b'}`로 저장됩니다. 반복된 키는 쉼표로 이어 붙고, 값 없는 키는 빈 문자열,
값은 디코딩되며, 쿼리스트링 없는 호출과 `ADD COLUMN` 전에 저장된 행은 `{}`입니다.

Managed ClickStack(Team settings → Sources, [`results/cloud-check-R12-steps.md`](results/cloud-check-R12-steps.md))에서는
**Default Select**에 `QueryParams`를 넣고, **Log Attributes Expression**에 뜨는 "Detected `QueryParams` — apply"를 적용합니다.

![kong_access 소스 설정: Default Select 끝에 QueryParams](images/07-qp-default-select.webp)

- 목록에는 Map이 JSON 한 칸으로 보이고, 창 끝에서 잘립니다.

  ![검색 결과의 QueryParams 컬럼: {"keyword":"드라마",...} 같은 JSON](images/12-qp-search-column.webp)

- Log Attributes를 `QueryParams`로 두면 키마다 왼쪽 필터가 생기고, Lucene `QueryParams.tag:"a,b"`가 되며,
  행 상세에 키가 한 줄씩 나옵니다.

  ![행 상세: Log Attributes, QueryParams 6 keys, q "한글 x", tag "a,b"](images/15-qp-row-detail.webp)

- 매일 보는 키는 Default Select에 따로 컬럼으로 넣습니다: `QueryParams['page'] AS page, QueryParams['keyword'] AS keyword`.

  ![QueryParams에서 꺼낸 page, keyword, tag 컬럼이 있는 검색 결과](images/16-qp-per-key-columns.webp)

- Float 컬럼은 Default Select에 그대로 넣지 말고 `toString(RequestTime) AS RequestTime`처럼 감쌉니다.
  이 테이블에는 저장된 block 컬럼이 없어서 ClickStack은 연 행을 선택한 컬럼 값 전부로 다시 찾는데,
  `RequestTime = 0.004`는 `Float32` 행과 맞지 않습니다. 그러면 Lucene 조건과 상관없이 상세가 비어 보입니다
  ("No body for this event.", Overview 비어 있음). `Upstream*Time` 컬럼도 같습니다. 2026-12-07 ClickHouse Cloud 26.8(AWS 서울)에서 확인했습니다
  ([`results/rowdetail-float-R13-steps.md`](results/rowdetail-float-R13-steps.md)).

  ![Default Select에 RequestTime이 있을 때의 행 상세: "No body for this event."와 빈 Overview](images/19-rd-float-empty-detail.webp)

  ![toString(RequestTime) AS RequestTime일 때의 행 상세: 시각과 QueryParams 3 keys](images/21-rd-tostring-detail.webp)

### 데이터 전송

NAT 경로에서는 인터넷 송신에 더해 Cloud NAT가 양방향 처리량(GiB)에 과금합니다. PSC 경로에는 NAT도 인터넷 송신도 없고, 엔드포인트 시간당 요금과 PSC 소비자 데이터 처리 요금이 붙습니다. GKE와 서비스 리전이 다르면(여기서는 서울과 us-central1) PSC 경로에도 GCP 리전 간 전송 요금이 붙습니다. 단가: [Cloud NAT pricing](https://cloud.google.com/nat/pricing), [VPC pricing: Private Service Connect](https://cloud.google.com/vpc/pricing), [network pricing](https://cloud.google.com/vpc/network-pricing).

### 다루지 않은 것

실제 Kong Pod(생성기가 같은 텍스트 형식을 씀), Shared VPC(엔드포인트가 VPC와 같은 프로젝트), GKE에서의 ClickHouse 장애(k3d 실습 참고), 여러 GKE 클러스터가 엔드포인트 하나를 공유하는 구성, 0.44 이후 Vector 버전.
