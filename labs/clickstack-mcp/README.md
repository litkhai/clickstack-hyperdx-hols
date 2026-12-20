# The ClickStack MCP server on 2.49: keys, read-only SQL, and the new delete tools

[English](#english) | [한국어](#한국어)

## English

ClickStack serves an MCP server at `/mcp` on the HyperDX API port, so an agent (Claude Code, Cursor, any MCP
client) can search logs, read traces, run SQL and manage dashboards, alerts and saved searches. 2.48.0 added
organization API keys that can be limited to the MCP server or to the External API; 2.49.0 (2026-12-14) added
`clickstack_delete_alert` and `clickstack_delete_saved_search`, returns materialized columns and their comments from
`clickstack_describe_source`, and applies a top-level `where` to every select item of `clickstack_table`.

This lab drives the server with a scripted client (`bin/check.py`, stdlib only): every call is the JSON-RPC request an
MCP client would send, so no LLM or model key is needed. It answers the questions a team asks before it gives an agent
access: which key, what can the agent change, and can it reach data beyond the sources.

### Conditions

- 2026-12-20, `clickhouse/clickstack-all-in-one:2.49.0` (bundled ClickHouse 26.10.3.7, server reports
  `clickstack 2.49.0-beta`, MCP protocol `2025-06-18`), local Docker (16 GiB VM), ports 293xx.
- Data (`sql/01-data.sql`, relative to load time): 30,000 logs over 2 hours for `cart`, `checkout` and `payment`;
  `payment` logs 625 errors (status 502) in the last 30 minutes. It adds a materialized column `Region` with a comment
  to `default.otel_logs`, and a table `lab.billing_notes` that is not a HyperDX source.
- The key is the local test user's personal access key (Team Settings → API keys), stored in `.env` by
  `bin/explore.py`. The organization keys of check 2 are created and revoked by the script.

### Run

```bash
cd labs/clickstack-mcp
bin/up.sh                 # container, data, test user and its personal access key (.env)
python3 bin/check.py      # six checks, PASS/FAIL per expectation
python3 bin/allowlist.py  # a Claude Code permissions block from the tools' own annotations
bin/down.sh               # container + volume + .env
```

Log of the run: [results/2026-12-20-local.txt](results/2026-12-20-local.txt) (38 PASS, 0 FAIL).

### Results

| # | Check | Result |
|---|---|---|
| 1 | Transport and auth | `GET /mcp` → 405 (stateless, no SSE stream); no key or an unknown key → 401. `tools/list`: **34 tools, 23 `readOnlyHint`, 11 `destructiveHint`**; `save_webhook` and `save_alert` are also open-world (they make ClickStack call outside URLs). 3 prompts: `create_dashboard`, `dashboard_examples`, `query_guide`. PromQL tools are hidden while PromQL is off. |
| 2 | Organization API keys | A key limited to **MCP**: MCP 200, External API `GET /api/v2/sources` **403 "This API key is limited to MCP"**. Limited to the **External API**: MCP **403**, External API 200. Unrestricted: both 200. An empty list is refused (400). An org key cannot list or create keys (401: session only). A revoked key → 401. |
| 3 | `clickstack_sql` | Runs as the connection's ClickHouse user (`default`) with **`readonly = 2`**: `DROP`, `INSERT`, `ALTER … DELETE`, `CREATE` → "Cannot execute query in readonly mode"; `SETTINGS readonly = 0` → "Cannot modify 'readonly' setting". **It reads every table that user can read**: `lab.billing_notes` (not a source) and `system.users` came back. |
| 4 | `clickstack_describe_source` | Lists `Region` with `defaultKind: MATERIALIZED`, `defaultExpression: LogAttributes['region']` and its column comment; samples values (`lowCardinalityValues`) from the KV rollup table. |
| 5 | `clickstack_table` | Top-level `where: ServiceName:payment` (Lucene) with a select item whose own `where` is SQL: `all_rows = 10000`, `errors = 625`, equal to ClickHouse for `payment` only. No `warnings` array. |
| 6 | Delete tools | `save_webhook` → `save_saved_search` → `save_alert` → `delete_alert` (`{"deleted": true}`); `get_alert` and a second delete → "Alert not found". **`delete_saved_search` on a saved search with an alert returned `deletedAlertCount: 1`**: the alert went with it. `delete_webhook` → deleted. |

<img src="images/01-create-key-restrict.png" width="360" height="300" alt="Create API key dialog in Team Settings: description, expiry 30 days, 1 year or Never, and a Restrict where this key can be used checkbox with MCP server and External API options">

<img src="images/02-org-keys-access.png" width="770" height="210" alt="Organization API keys table with two keys: a CI pipeline key whose Access column says API and an agent key whose Access column says MCP">

### What this means for giving an agent access

- **Give the agent its own organization key limited to MCP.** It cannot be replayed against the External API, it can
  be revoked on its own, and Team Settings shows when it was last used. A personal access key acts as the user on
  every surface.
- **A key scopes the surface, not the tools.** An MCP key can call all 34 tools, including the 11 that change or
  delete dashboards, sources, alerts, webhooks and saved searches. To keep an agent read-only, restrict it in the
  client: `bin/allowlist.py` prints a Claude Code `permissions` block that allows the 23 `readOnlyHint` tools and denies
  the rest. The annotations are hints the server declares; the client is what enforces them.
- **Deleting a saved search deletes its alerts.** An agent told to "clean up saved searches" removes alerts too; the
  response says how many (`deletedAlertCount`).
- **SQL reach is the connection user's reach.** `readonly = 2` stops writes, but the SQL tool reads whatever the
  connection's ClickHouse user can read, sources or not. Give the HyperDX connection a ClickHouse user with grants
  on the telemetry databases only.

Adding the lab server to Claude Code (the key from `.env`; do not commit it):

```bash
claude mcp add --transport http clickstack http://localhost:29300/mcp --header "Authorization: Bearer <MCP-only org key>"
```

### Not covered

- An agent session with a model: the lab checks what the server allows, not how a model uses it.
- ClickStack in ClickHouse Cloud (managed MCP, Cloud roles), the rate limit (600 requests per minute), and
  PromQL tools (`ENABLE_PROMQL` off).
- Alerts that fire: the lab's alert has an unreachable threshold, so no webhook was called.

---

## 한국어

ClickStack은 HyperDX API 포트의 `/mcp`에서 MCP 서버를 제공한다. 그래서 에이전트(Claude Code, Cursor 등 MCP 클라이언트)가
로그를 검색하고, 트레이스를 읽고, SQL을 실행하고, 대시보드·알림·저장된 검색을 관리할 수 있다. 2.48.0에서는 MCP 서버나
External API 한쪽으로만 쓰도록 제한할 수 있는 조직 API 키가 생겼고, 2.49.0(2026-12-14)에서는 `clickstack_delete_alert`와
`clickstack_delete_saved_search`가 추가됐다. 또 `clickstack_describe_source`가 materialized 열과 그 주석을 돌려주고,
`clickstack_table`의 최상위 `where`가 모든 select 항목에 적용되도록 고쳐졌다.

이 실습은 스크립트 클라이언트(`bin/check.py`, 표준 라이브러리만 사용)로 서버를 직접 호출한다. 모든 호출이 MCP 클라이언트가
보낼 JSON-RPC 요청 그대로이므로 LLM이나 모델 키가 필요 없다. 에이전트에게 접근을 열어 주기 전에 팀이 묻는 질문, 즉 어떤
키를 줄지, 에이전트가 무엇을 바꿀 수 있는지, 소스 밖의 데이터까지 닿는지를 확인한다.

### 조건

- 2026-12-20, `clickhouse/clickstack-all-in-one:2.49.0`(내장 ClickHouse 26.10.3.7, 서버 응답 `clickstack 2.49.0-beta`,
  MCP 프로토콜 `2025-06-18`), 로컬 Docker(16 GiB VM), 포트 293xx.
- 데이터(`sql/01-data.sql`, 적재 시각 기준): `cart`, `checkout`, `payment`의 2시간치 로그 30,000건. `payment`는 최근
  30분에 오류 625건(상태 502)을 남긴다. `default.otel_logs`에 주석이 달린 materialized 열 `Region`을 추가하고, HyperDX
  소스가 아닌 테이블 `lab.billing_notes`를 만든다.
- 키는 로컬 테스트 사용자의 개인 액세스 키(Team Settings → API keys)이며 `bin/explore.py`가 `.env`에 저장한다. 확인 2의
  조직 키는 스크립트가 만들고 폐기한다.

### 실행

```bash
cd labs/clickstack-mcp
bin/up.sh                 # 컨테이너, 데이터, 테스트 사용자와 개인 액세스 키(.env)
python3 bin/check.py      # 확인 여섯 가지, 기대값마다 PASS/FAIL
python3 bin/allowlist.py  # 도구 자체 annotation으로 만든 Claude Code permissions 블록
bin/down.sh               # 컨테이너 + 볼륨 + .env
```

실행 기록: [results/2026-12-20-local.txt](results/2026-12-20-local.txt) (PASS 38, FAIL 0).

### 결과

| # | 확인 | 결과 |
|---|---|---|
| 1 | 전송과 인증 | `GET /mcp` → 405(stateless, SSE 스트림 없음). 키가 없거나 모르는 키 → 401. `tools/list`: **도구 34개, `readOnlyHint` 23개, `destructiveHint` 11개**. `save_webhook`과 `save_alert`는 open-world이기도 하다(ClickStack이 외부 URL을 호출하게 만든다). 프롬프트 3개: `create_dashboard`, `dashboard_examples`, `query_guide`. PromQL이 꺼져 있으면 PromQL 도구는 숨겨진다. |
| 2 | 조직 API 키 | **MCP**로 제한한 키: MCP 200, External API `GET /api/v2/sources` **403 "This API key is limited to MCP"**. **External API**로 제한한 키: MCP **403**, External API 200. 제한 없음: 둘 다 200. 빈 목록은 거부(400). 조직 키로는 키를 조회하거나 만들 수 없다(401, 세션 전용). 폐기한 키 → 401. |
| 3 | `clickstack_sql` | 연결의 ClickHouse 사용자(`default`)로 **`readonly = 2`** 상태에서 실행된다. `DROP`, `INSERT`, `ALTER … DELETE`, `CREATE` → "Cannot execute query in readonly mode", `SETTINGS readonly = 0` → "Cannot modify 'readonly' setting". **그 사용자가 읽을 수 있는 테이블은 모두 읽는다**: 소스가 아닌 `lab.billing_notes`와 `system.users`도 결과가 나왔다. |
| 4 | `clickstack_describe_source` | `Region`을 `defaultKind: MATERIALIZED`, `defaultExpression: LogAttributes['region']`, 열 주석과 함께 보여 준다. KV rollup 테이블에서 값 샘플(`lowCardinalityValues`)도 가져온다. |
| 5 | `clickstack_table` | 최상위 `where: ServiceName:payment`(Lucene)에 자체 `where`가 SQL인 select 항목을 함께 넣었더니 `all_rows = 10000`, `errors = 625`로, ClickHouse에서 `payment`만 센 값과 같았다. `warnings` 배열은 없다. |
| 6 | 삭제 도구 | `save_webhook` → `save_saved_search` → `save_alert` → `delete_alert`(`{"deleted": true}`). 이후 `get_alert`와 두 번째 삭제 → "Alert not found". **알림이 걸린 저장된 검색에 `delete_saved_search`를 부르자 `deletedAlertCount: 1`이 돌아왔다**: 알림도 함께 지워진다. `delete_webhook` → 삭제됨. |

<img src="images/01-create-key-restrict.png" width="360" height="300" alt="Team Settings의 Create API key 대화상자. 설명, 만료 30 days, 1 year, Never, 그리고 MCP server와 External API 선택지가 있는 Restrict where this key can be used 체크박스">

<img src="images/02-org-keys-access.png" width="770" height="210" alt="조직 API 키 표에 키 두 개가 있다. CI pipeline 키는 Access 열이 API이고, agent 키는 Access 열이 MCP다">

### 에이전트에게 접근을 줄 때

- **에이전트에게는 MCP로 제한한 전용 조직 키를 준다.** External API에 다시 쓸 수 없고, 따로 폐기할 수 있으며, Team
  Settings에 마지막 사용 시각이 나온다. 개인 액세스 키는 모든 경로에서 사용자 본인으로 동작한다.
- **키가 제한하는 것은 경로이지 도구가 아니다.** MCP 키로는 대시보드, 소스, 알림, 웹훅, 저장된 검색을 바꾸거나 지우는 11개를
  포함해 34개 도구를 모두 부를 수 있다. 에이전트를 읽기 전용으로 두려면 클라이언트에서 막는다. `bin/allowlist.py`는
  `readOnlyHint` 도구 23개만 허용하고 나머지는 거부하는 Claude Code `permissions` 블록을 출력한다. annotation은 서버가
  선언하는 힌트일 뿐이고, 실제로 막는 것은 클라이언트다.
- **저장된 검색을 지우면 그 알림도 지워진다.** "저장된 검색을 정리해"라는 지시를 받은 에이전트는 알림까지 지운다. 몇 개를
  지웠는지는 응답(`deletedAlertCount`)에 나온다.
- **SQL이 닿는 범위는 연결 사용자의 권한 범위다.** `readonly = 2`는 쓰기를 막지만, SQL 도구는 소스 여부와 관계없이 연결의
  ClickHouse 사용자가 읽을 수 있는 것을 모두 읽는다. HyperDX 연결에는 텔레메트리 데이터베이스에만 권한이 있는 ClickHouse
  사용자를 쓴다.

Claude Code에 실습 서버 추가하기(키는 `.env`에서 가져오고 커밋하지 않는다):

```bash
claude mcp add --transport http clickstack http://localhost:29300/mcp --header "Authorization: Bearer <MCP 전용 조직 키>"
```

### 다루지 않은 것

- 모델을 붙인 에이전트 세션: 이 실습은 서버가 무엇을 허용하는지를 보고, 모델이 그것을 어떻게 쓰는지는 보지 않는다.
- ClickHouse Cloud의 ClickStack(관리형 MCP, Cloud 역할), 속도 제한(분당 600회), PromQL 도구(`ENABLE_PROMQL` 꺼짐).
- 실제로 울리는 알림: 실습의 알림은 도달할 수 없는 임계값이라 웹훅이 호출되지 않았다.
