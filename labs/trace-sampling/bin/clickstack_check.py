#!/usr/bin/env python3
"""Ask ClickStack itself, not only SQL: register the local test user (credentials to .env, never printed), create
one trace source per case, then query the external chart API for requests, errors and p99 on `web`.

  tail, float rate   the same decoding without round(): 9.9991 is read as 0, then weighs 1"""
import json, secrets, subprocess, sys, time
import hdx

env = hdx.load_env(); api = f"http://localhost:{env['SAMPLING_API_PORT']}"; c = hdx.Http()
if "HYPERDX_PASSWORD" not in env:
    email, pw = "sampling-lab@example.com", secrets.token_urlsafe(18) + "!A1"
    st, body = c.call("POST", f"{api}/register/password", form={"email": email, "password": pw, "confirmPassword": pw})
    if st not in (200, 302, 303): sys.exit(f"register failed {st} {body[:200]}")
    hdx.append_env("HYPERDX_EMAIL", email); hdx.append_env("HYPERDX_PASSWORD", pw); env = hdx.load_env()
if hdx.login(c, env) != 200: sys.exit("login failed")

def call(m, p, d=None, headers=None):
    st, b = c.call(m, f"{api}{p}", data=d, headers=headers)
    if st >= 300: sys.exit(f"{m} {p}: HTTP {st} {b[:800]}")
    return json.loads(b) if b else None

def ch(q):
    return subprocess.run(["docker", "exec", "-i", "sampling-clickstack", "clickhouse-client", "-q", q],
                          check=True, capture_output=True, text=True).stdout.strip()

FLOAT = ("1 / (1 - reinterpretAsUInt64(reverse(unhex(rightPad(extract(TraceState, 'th:([0-9a-f]+)'), 14, '0')))) / pow(2, 56))")
CASES = [("all", "s_all", ""), ("head, no rate", "s_head", ""), ("head, SampleRate", "s_head", "SampleRate"),
         ("tail, no rate", "s_tail", ""), ("tail, float rate", "s_tail", FLOAT), ("tail, SampleRate", "s_tail", "SampleRate")]
src = {s["name"]: s for s in call("GET", "/sources")}
drop = ("_id", "id", "__v", "team", "createdAt", "updatedAt", "logSourceId", "metricSourceId", "sessionSourceId",
        "metadataMaterializedViews", "materializedViews")
for name, db, rate in CASES:
    name = f"lab: {name}"
    if name in src: call("DELETE", f"/sources/{src[name]['id']}")
    body = {k: v for k, v in src["Traces"].items() if k not in drop}
    body.update(name=name, sampleRateExpression=rate, **{"from": {"databaseName": db, "tableName": "otel_traces"}})
    src[name] = call("POST", "/sources", body)

lo, hi = (int(x) for x in ch("SELECT toUnixTimestamp(min(Timestamp)), toUnixTimestamp(max(Timestamp)) + 1 FROM s_all.otel_traces").split("\t"))
auth = {"Authorization": f"Bearer {call('GET', '/me')['accessKey']}"}
web = "ServiceName = 'web' AND SpanKind IN ('Server', 'SPAN_KIND_SERVER')"
err = web + " AND StatusCode IN ('Error', 'STATUS_CODE_ERROR')"
print(f"{'source':<20}{'requests':>10}{'errors':>8}{'error %':>9}{'p99 ms':>9}")
for name, _, _ in CASES:
    s = {"sourceId": src[f"lab: {name}"]["id"], "whereLanguage": "sql", "groupBy": []}
    r = call("POST", "/api/v2/charts/series", {"startTime": lo * 1000, "endTime": hi * 1000, "seriesReturnType": "column", "granularity": "1d",
             "series": [{**s, "aggFn": "count", "where": web}, {**s, "aggFn": "count", "where": err},
                        {**s, "aggFn": "quantile", "level": 0.99, "field": "Duration", "where": web}]}, auth)["data"]
    # One row per series and day; a percentile cannot be added up, so a run across midnight UTC is refused.
    vals = [[float(x[f"series_{i}"]) for x in r if f"series_{i}" in x] for i in range(3)]
    if any(len(v) != 1 for v in vals): sys.exit(f"{name}: expected one value per series, got {json.dumps(r)[:400]}")
    n, e, p = (v[0] for v in vals)
    print(f"{name:<20}{n:>10.0f}{e:>8.0f}{100 * e / n:>9.2f}{p / 1e6:>9.0f}")
time.sleep(1); ch("SYSTEM FLUSH LOGS query_log")
print("\nSQL ClickStack sent for requests on `tail, SampleRate`:")
print(ch("SELECT query FROM system.query_log WHERE type = 'QueryFinish' AND query LIKE '%s\\_tail%' AND query LIKE '%sumIf(greatest(toUInt64OrZero(toString(SampleRate))%' "
         "AND query NOT LIKE '%query_log%' ORDER BY event_time_microseconds DESC LIMIT 1 FORMAT TSVRaw"))
