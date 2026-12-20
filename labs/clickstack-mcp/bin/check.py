#!/usr/bin/env python3
"""Drive the ClickStack MCP server at /mcp with a scripted client and print what each check saw.
No LLM is involved: every call is the JSON-RPC request an MCP client would send.

  1. transport and auth       GET, no key, a wrong key, initialize, tools/list and their annotations
  2. organization API keys    keys limited to MCP, to the External API, or neither (2.48.0)
  3. clickstack_sql           what readonly=2 refuses, and which tables it can read
  4. describe_source          a materialized column and its comment (2.49.0)
  5. clickstack_table         a top-level where with a select item in another language (2.49.0)
  6. delete tools             save and delete a webhook, saved search and alert (2.49.0)

Objects it creates are named "mcp-lab ..." and deleted at the end of their check.
Prints PASS/FAIL per expectation and exits non-zero if any failed."""
import datetime as dt
import json
import subprocess
import sys

import hdx
import mcp

env = hdx.load_env()
API = f"http://localhost:{env['MCPLAB_API_PORT']}"
M = mcp.Mcp(f"{API}/mcp", env["MCPLAB_PERSONAL_KEY"])
S = hdx.Http()
if hdx.login(S, env) != 200:
    sys.exit("login failed (run bin/explore.py first)")
fails = []


def check(label, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {label}" + (f" — {detail}" if detail else ""))
    if not ok:
        fails.append(label)


def rest(method, path, data=None, key=None):
    if key is not None:
        st, body = hdx.Http().call(method, f"{API}{path}", data=data, headers={"Authorization": f"Bearer {key}"})
    else:
        st, body = S.call(method, f"{API}{path}", data=data)
    try:
        return st, json.loads(body) if body else None
    except ValueError:
        return st, body


def ch(sql):
    return subprocess.run(["docker", "exec", "mcp-lab", "clickhouse-client", "-q", sql],
                          capture_output=True, text=True, check=True).stdout.strip()


def short(text, n=160):
    return " ".join(str(text).split())[:n]


print(f"== check — {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M:%S} UTC, {API}/mcp")
sources = {s["name"]: s for s in rest("GET", "/sources")[1]}
LOGS = sources["Logs"]["id"]
CONN = next(c for c in rest("GET", "/connections")[1] if c["name"] == "Local ClickHouse")["id"]

# 1 ─────────────────────────────────────────────────────────────────────────────
print("-- 1 transport and auth")
st, _ = M.raw("x", http_method="GET")
check("GET /mcp → 405 (stateless server, no SSE stream)", st == 405, f"{st}")
init = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "lab", "version": "1"}}
st, _ = M.raw("initialize", init, key="")
check("POST without a key → 401", st == 401, f"{st}")
st, _ = M.raw("initialize", init, key="00000000-0000-0000-0000-000000000000")
check("POST with an unknown key → 401", st == 401, f"{st}")
st, r = M.raw("initialize", init)
si = r["result"]["serverInfo"]
check("initialize with the personal access key", st == 200, f"{si['name']} {si['version']}, protocol {r['result']['protocolVersion']}")
tools = M.raw("tools/list")[1]["result"]["tools"]
ro = [t["name"] for t in tools if t["annotations"].get("readOnlyHint")]
de = [t["name"] for t in tools if t["annotations"].get("destructiveHint")]
ow = [t["name"] for t in tools if t["annotations"].get("openWorldHint")]
check("tools/list", len(tools) > 0, f"{len(tools)} tools: {len(ro)} readOnlyHint, {len(de)} destructiveHint, open-world {ow}")
print("     destructive:", ", ".join(sorted(de)))
prompts = M.raw("prompts/list")[1].get("result", {}).get("prompts", [])
print("     prompts:", ", ".join(p["name"] for p in prompts) or "none")

# 2 ─────────────────────────────────────────────────────────────────────────────
print("-- 2 organization API keys (Team Settings → API keys)")
st, old = rest("GET", "/team/api-keys")
for k in (old or {}).get("data", []):
    if k.get("description", "").startswith("mcp-lab"):
        rest("DELETE", f"/team/api-keys/{k['id']}")
keys = {}
for label, surfaces in (("mcp-only", ["mcp"]), ("api-only", ["api"]), ("unrestricted", None)):
    body = {"description": f"mcp-lab {label}", "expiry": "30d"}
    if surfaces:
        body["allowedSurfaces"] = surfaces
    st, k = rest("POST", "/team/api-keys", body)
    check(f"create org key {label}", st == 200, f"{st}, allowedSurfaces {k.get('allowedSurfaces') if isinstance(k, dict) else k}")
    keys[label] = k
for label, k in keys.items():
    e, text, _, st_m = M.call("clickstack_list_sources", key=k["key"])
    st_a, body_a = rest("GET", "/api/v2/sources", key=k["key"])
    msg = body_a.get("message") if isinstance(body_a, dict) else ""
    print(f"     {label:12s} MCP list_sources → {st_m}{' error' if e else ''} {short(text, 60) if st_m != 200 else ''}"
          f" · External API GET /api/v2/sources → {st_a} {msg or ''}")
    want_m = 200 if label != "api-only" else 403
    want_a = 200 if label != "mcp-only" else 403
    check(f"{label}: MCP {want_m}, External API {want_a}", st_m == want_m and st_a == want_a)
st, _ = rest("POST", "/team/api-keys", {"description": "mcp-lab empty", "expiry": "30d", "allowedSurfaces": []})
check("a key with an empty allowedSurfaces list is refused", st == 400, f"{st}")
st, _ = rest("GET", "/team/api-keys", key=keys["unrestricted"]["key"])
check("an org key cannot list or create keys (session only)", st in (401, 403), f"{st}")
for k in keys.values():
    rest("DELETE", f"/team/api-keys/{k['id']}")
e, text, _, st = M.call("clickstack_list_sources", key=keys["mcp-only"]["key"])
check("a deleted key → 401 on MCP", st == 401, f"{st}")

# 3 ─────────────────────────────────────────────────────────────────────────────
print("-- 3 clickstack_sql")
def sql(q):
    return M.call("clickstack_sql", {"connectionId": CONN, "sql": q, "startTime": "2020-01-01T00:00:00Z"})
want = ch("SELECT count() FROM default.otel_logs")
e, text, _, _ = sql("SELECT count() AS n FROM default.otel_logs LIMIT 1")
check(f"SELECT on the Logs table (count {want})", not e and f'"{want}"' in text)
before = ch("SELECT count() FROM lab.billing_notes")
for q in ("DROP TABLE lab.billing_notes",
          "INSERT INTO lab.billing_notes VALUES ('x', 'y')",
          "ALTER TABLE lab.billing_notes DELETE WHERE 1",
          "SELECT 1 SETTINGS readonly = 0",
          "CREATE TABLE lab.t (a UInt8) ENGINE = Memory"):
    e, text, _, _ = sql(q)
    check(f"refused: {q}", e, short(text, 150))
check("lab.billing_notes unchanged", ch("SELECT count() FROM lab.billing_notes") == before, before)
e, text, _, _ = sql("SELECT customer, note FROM lab.billing_notes ORDER BY customer LIMIT 10")
check("reads a table that is not a source (lab.billing_notes)", not e and "credit hold" in text, short(text, 120))
e, text, _, _ = sql("SELECT currentUser() AS u, getSetting('readonly') AS ro LIMIT 1")
print("     connection user and readonly:", short(text, 160))
e, text, _, _ = sql("SELECT name FROM system.users LIMIT 10")
print("     system.users:", "error " + short(text, 120) if e else short(text, 160))

# 4 ─────────────────────────────────────────────────────────────────────────────
print("-- 4 clickstack_describe_source on Logs")
e, text, sc, _ = M.call("clickstack_describe_source", {"sourceId": LOGS})
blob = text + json.dumps(sc or {})
check("describe_source answers", not e, f"{len(text)} chars")
check("lists the materialized column Region", "Region" in blob)
check("with its expression", "LogAttributes['region']" in blob or "LogAttributes[\\'region\\']" in blob)
check("with its comment", "Cloud region of the pod" in blob)
i = text.find("Region")
print("     excerpt:", short(text[max(0, i - 80): i + 220], 300))
check("returns lowCardinalityValues samples (KV rollup)", "lowCardinalityValues" in blob or "ap-northeast-2" in blob)

# 5 ─────────────────────────────────────────────────────────────────────────────
print("-- 5 clickstack_table: top-level where + a select item in another language")
want_all = ch("SELECT count() FROM default.otel_logs WHERE ServiceName = 'payment'")
want_err = ch("SELECT count() FROM default.otel_logs WHERE ServiceName = 'payment' AND SeverityText = 'ERROR'")
start = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
e, text, sc, _ = M.call("clickstack_table", {
    "sourceId": LOGS, "shape": "table", "where": "ServiceName:payment", "whereLanguage": "lucene", "startTime": start,
    "select": [{"aggFn": "count", "alias": "all_rows"},
               {"aggFn": "count", "alias": "errors", "where": "SeverityText = 'ERROR'", "whereLanguage": "sql"}]})
print("     result:", short(text, 300))
check(f"all_rows = {want_all} and errors = {want_err} (ClickHouse, payment only)",
      not e and want_all in text and want_err in text)
check("no `warnings` array in the response", "warnings" not in json.dumps(sc or {}) and '"warnings"' not in text)

# 6 ─────────────────────────────────────────────────────────────────────────────
print("-- 6 webhook, saved search, alert: save and delete through MCP")
def obj_id(text, sc):
    for src in (sc or {}, ):
        for k in ("id", "_id"):
            if isinstance(src, dict) and k in src:
                return src[k]
    try:
        j = json.loads(text)
        return j.get("id") or j.get("_id") or (j.get("data") or {}).get("id")
    except ValueError:
        import re
        m = re.search(r'"?id"?\s*[:=]\s*"?([0-9a-f]{24})', text)
        return m and m.group(1)
e, text, sc, _ = M.call("clickstack_save_webhook", {"name": "mcp-lab hook", "service": "generic",
                                                    "url": "https://example.com/clickstack-mcp-lab"})
hook = obj_id(text, sc); check("save_webhook", not e and hook, short(text, 120))
e, text, sc, _ = M.call("clickstack_save_saved_search", {"name": "mcp-lab payment errors", "sourceId": LOGS,
                                                         "where": "ServiceName:payment SeverityText:ERROR", "whereLanguage": "lucene"})
ss = obj_id(text, sc); check("save_saved_search", not e and ss, short(text, 120))
alert_args = {"source": "saved_search", "savedSearchId": ss, "threshold": 100000000, "thresholdType": "above",
              "interval": "1h", "channel": {"type": "webhook", "webhookId": hook}}
e, text, sc, _ = M.call("clickstack_save_alert", alert_args)
a1 = obj_id(text, sc); check("save_alert (threshold 1e8, never fires)", not e and a1, short(text, 120))
e, text, sc, _ = M.call("clickstack_delete_alert", {"id": a1})
check("delete_alert", not e, short(text, 120))
e, text, _, _ = M.call("clickstack_get_alert", {"id": a1})
check("get_alert on the deleted id → error", e, short(text, 120))
e, text, _, _ = M.call("clickstack_delete_alert", {"id": a1})
print(f"     delete_alert again: {'error' if e else 'ok'} — {short(text, 120)}")
e, text, sc, _ = M.call("clickstack_save_alert", alert_args)
a2 = obj_id(text, sc)
e, text, _, _ = M.call("clickstack_delete_saved_search", {"id": ss})
check("delete_saved_search with an alert attached", not e, short(text, 160))
st, lst = rest("GET", "/saved-search")
check("saved search gone (REST /saved-search)", st == 200 and not any(x.get("id") == ss or x.get("_id") == ss for x in lst))
e, text, _, _ = M.call("clickstack_get_alert", {"id": a2})
print(f"     its alert after the saved search was deleted: {'error' if e else 'still there'} — {short(text, 140)}")
st, alerts = rest("GET", "/alerts")
left = [a for a in (alerts.get("data", alerts) if isinstance(alerts, dict) else alerts) if str(a.get("_id") or a.get("id")) == str(a2)]
print(f"     REST /alerts lists it: {bool(left)}")
if not e:
    M.call("clickstack_delete_alert", {"id": a2})
e, text, _, _ = M.call("clickstack_delete_webhook", {"id": hook})
check("delete_webhook", not e, short(text, 120))

print(f"== {'all PASS' if not fails else str(len(fails)) + ' FAIL: ' + '; '.join(fails)}")
sys.exit(1 if fails else 0)
