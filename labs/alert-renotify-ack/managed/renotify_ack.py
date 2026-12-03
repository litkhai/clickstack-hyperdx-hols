#!/usr/bin/env python3
"""Alert re-notify interval and Ack (silence) on Managed ClickStack (ClickHouse Cloud) — stdlib only.

Three copies of one threshold alert (memory used >= 0.9, grouped by host, 1-minute interval) on
the same chart, so the only difference between them is the setting under test:

  R0  no re-notify interval (the default)        -> a notification on every evaluation
  R5  renotifyIntervalMinutes = 5                 -> at most one every 5 minutes while firing
  S   no interval, silenced (Ack) for 30 minutes  -> nothing while silenced

S is silenced through the API (POST /alerts/{id}/silenced, the call the Ack menu makes) once it
has notified ACK_AFTER times, or by hand in the UI when --ack-by-hand is given.

Data: one host (game-a-01) sends `system.memory.utilization` every 20 s into a database of its
own, read by a ClickStack metric source of its own; game-a-02 stays at 0.50 as a control.
Phases (min): P0 normal for 2 · P1 game-a-01 at 0.95 for 13 · P2 normal for 3.

Evidence: each alert's state (and `silenced`) from the Cloud API every 30 s, and every webhook
POST at a local receiver (`--webhook-url` must forward to it, e.g. `ngrok http 9311`).

    renotify_ack.py --webhook-url https://<tunnel> [--port 9311] [--keep] [--ack-by-hand]
                    [--ch-env ~/.config/khai-harness/secrets/clickhouse-seoul.env]
                    [--api-env ~/.config/khai-harness/secrets/chc-api.env]
    renotify_ack.py --cleanup     delete what a --keep run left, drop the database
    renotify_ack.py --report <date>   rebuild the report from results/

    -> ../results/<date>-managed.md, <date>-managed-states.jsonl, <date>-webhook.jsonl, <date>-phases.json

CH env: CH_HOST, CH_USER, CH_PASSWORD. API env: CHC_KEY, CHC_SECRET. Values are never printed.
"""
import base64
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "..", "results")
DB = "renotify_ack_lab"
NAME = "renotify-ack lab"
API = "https://api.clickhouse.cloud/v1"
METRIC = "system.memory.utilization"
HOSTS = {"game-a-01": "game-a", "game-a-02": "game-a"}
BREACH = {"game-a-01": 0.95}
PHASES = [("P0 normal", {}, 2), ("P1 breach", BREACH, 13), ("P2 normal", {}, 3)]
HOST = "ResourceAttributes['host.name']"
USED = "Attributes['state'] = 'used'"
ACK_AFTER = 3          # S is silenced after this many notifications
SILENCE_MIN = 30
# (tile/alert title, renotifyIntervalMinutes, silenced)
ALERTS = [
    ("R0 no re-notify interval", None, False),
    ("R5 re-notify every 5 min", 5, False),
    ("S silenced (Ack) after 3", None, True),
]

SCHEMA = f"""CREATE TABLE IF NOT EXISTS {DB}.otel_metrics_gauge (
    ResourceAttributes Map(LowCardinality(String), String) CODEC(ZSTD(1)),
    ResourceSchemaUrl String CODEC(ZSTD(1)),
    ScopeName String CODEC(ZSTD(1)),
    ScopeVersion String CODEC(ZSTD(1)),
    ScopeAttributes Map(LowCardinality(String), String) CODEC(ZSTD(1)),
    ScopeDroppedAttrCount UInt32 CODEC(ZSTD(1)),
    ScopeSchemaUrl String CODEC(ZSTD(1)),
    ServiceName LowCardinality(String) CODEC(ZSTD(1)),
    MetricName String CODEC(ZSTD(1)),
    MetricDescription String CODEC(ZSTD(1)),
    MetricUnit String CODEC(ZSTD(1)),
    Attributes Map(LowCardinality(String), String) CODEC(ZSTD(1)),
    StartTimeUnix DateTime64(9) CODEC(Delta, ZSTD(1)),
    TimeUnix DateTime64(9) CODEC(Delta, ZSTD(1)),
    Value Float64 CODEC(ZSTD(1)),
    Flags UInt32 CODEC(ZSTD(1)),
    Exemplars Nested (FilteredAttributes Map(LowCardinality(String), String), TimeUnix DateTime64(9),
                      Value Float64, SpanId String, TraceId String) CODEC(ZSTD(1))
) ENGINE = MergeTree
PARTITION BY toDate(TimeUnix)
ORDER BY (ServiceName, MetricName, Attributes, toUnixTimestamp64Nano(TimeUnix))"""


def load_env(path):
    env = {}
    for line in open(os.path.expanduser(path)):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.removeprefix("export ").strip()] = v.strip().strip('"').strip("'")
    return env


def basic(u, p):
    return "Basic " + base64.b64encode(f"{u}:{p}".encode()).decode()


class CH:
    def __init__(self, env):
        self.host = env["CH_HOST"]
        self.auth = basic(env["CH_USER"], env["CH_PASSWORD"])

    def q(self, sql, **settings):
        url = f"https://{self.host}:8443/?" + urllib.parse.urlencode(settings)
        req = urllib.request.Request(url, data=sql.encode(), headers={"Authorization": self.auth})
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.read().decode()


class Cloud:
    def __init__(self, env, ch_host):
        self.auth = basic(env["CHC_KEY"], env["CHC_SECRET"])
        self.org = self.call("GET", "/organizations")[0]["id"]
        svc = next(s for s in self.call("GET", f"/organizations/{self.org}/services")
                   if any(e.get("host") == ch_host for e in s.get("endpoints", [])))
        self.base = f"/organizations/{self.org}/services/{svc['id']}/clickstack"

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(API + path, data=data, method=method,
                                     headers={"Authorization": self.auth, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            raise SystemExit(f"{method} {path}: HTTP {e.code}: {e.read()[:800].decode(errors='replace')}")
        d = json.loads(raw) if raw else {}
        res = d.get("result", d)
        return res.get("data", res) if isinstance(res, dict) and "data" in res and len(res) <= 2 else res

    def cs(self, method, path, body=None):
        return self.call(method, self.base + path, body)


def redact(obj):
    """Links carry the service and dashboard ids; the trailing hash is per alert. Neither is evidence."""
    if isinstance(obj, dict):
        return {k: redact(v) for k, v in obj.items() if k not in ("teamId",)}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        obj = re.sub(r"https://[^ |\n]+", "<link>", obj)
        return re.sub(r"\b[0-9a-f]{40}\b", "<hash>", obj)
    return obj


def receiver(port, token, path):
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("content-length") or 0)
            raw = self.rfile.read(n).decode(errors="replace")
            parts = self.path.split("?")[0].strip("/").split("/")
            if len(parts) != 2 or parts[0] != token:
                self.send_response(404)
                self.end_headers()
                return
            try:
                body = json.loads(raw)
            except ValueError:
                body = raw
            with open(path, "a") as f:
                f.write(json.dumps({"received_at": time.time(), "alert": parts[1], "body": redact(body)}) + "\n")
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def insert(ch, values):
    now = time.time()
    ts = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now)) + f".{int(now * 1000) % 1000:03d}"
    rows = []
    for host, group in HOSTS.items():
        used = values.get(host, 0.50)
        for state, v in (("used", used), ("free", round(1 - used, 4))):
            rows.append(json.dumps({
                "TimeUnix": ts, "StartTimeUnix": ts, "MetricName": METRIC, "MetricUnit": "1",
                "MetricDescription": "Percentage of memory bytes in use.", "Value": v,
                "ScopeName": "github.com/open-telemetry/opentelemetry-collector-contrib/receiver/hostmetricsreceiver/internal/scraper/memoryscraper",
                "Attributes": {"state": state},
                "ResourceAttributes": {"host.name": host, "svc.group": group, "os.type": "linux"}}))
    ch.q(f"INSERT INTO {DB}.otel_metrics_gauge FORMAT JSONEachRow\n" + "\n".join(rows),
         date_time_input_format="best_effort")


def cleanup(ch, cloud):
    dash = [d for d in cloud.cs("GET", "/dashboards") if d.get("name") == NAME]
    ids = {d["id"] for d in dash}
    for a in cloud.cs("GET", "/alerts"):
        if a.get("dashboardId") in ids:
            cloud.cs("DELETE", f"/alerts/{a['id']}")
    for d in dash:
        cloud.cs("DELETE", f"/dashboards/{d['id']}")
    hooks = [w for w in cloud.cs("GET", "/webhooks") if w.get("name", "").startswith(NAME)]
    for w in hooks:
        cloud.cs("DELETE", f"/webhooks/{w['id']}")
    for s in cloud.cs("GET", "/sources"):
        if s.get("name") == NAME:
            cloud.cs("DELETE", f"/sources/{s['id']}")
    ch.q(f"DROP DATABASE IF EXISTS {DB}")
    print(f"cleaned up: {len(dash)} dashboard(s) and their alerts, {len(hooks)} webhook(s), source, database {DB}")


def builder_tile(src_id):
    return {"displayType": "line", "sourceId": src_id,
            "select": [{"aggFn": "avg", "valueExpression": "Value", "metricType": "gauge", "metricName": METRIC,
                        "where": USED, "whereLanguage": "sql", "alias": "memory used"}],
            "groupBy": HOST}


def silence(cloud, alert_id):
    until = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() + SILENCE_MIN * 60))
    try:
        cloud.cs("POST", f"/alerts/{alert_id}/silenced", {"mutedUntil": until})
        return time.time()
    except SystemExit as e:
        print("silence through the API failed:", str(e)[:300], "- Ack it by hand in the UI", flush=True)
        return None


def main():
    args = sys.argv[1:]
    opt = lambda k, d: args[args.index(k) + 1] if k in args else d  # noqa: E731
    if "--report" in args:
        return rebuild(opt("--report", ""))
    ch = CH(load_env(opt("--ch-env", "~/.config/khai-harness/secrets/clickhouse-seoul.env")))
    cloud = Cloud(load_env(opt("--api-env", "~/.config/khai-harness/secrets/chc-api.env")), ch.host)
    if "--cleanup" in args:
        return cleanup(ch, cloud)
    base_url = opt("--webhook-url", "")
    if not base_url:
        raise SystemExit("--webhook-url is required: the evidence is the notifications themselves")
    day = time.strftime("%Y-%m-%d", time.gmtime())
    os.makedirs(RESULTS, exist_ok=True)
    states_path = os.path.join(RESULTS, f"{day}-managed-states.jsonl")
    hook_path = os.path.join(RESULTS, f"{day}-webhook.jsonl")
    phases_path = os.path.join(RESULTS, f"{day}-phases.json")
    open(states_path, "w").close()
    open(hook_path, "w").close()
    token = secrets.token_urlsafe(16)
    receiver(int(opt("--port", "9311")), token, hook_path)
    server = ch.q("SELECT version()").strip()
    print("server:", server)

    cleanup(ch, cloud)
    ch.q(f"CREATE DATABASE IF NOT EXISTS {DB}")
    ch.q(SCHEMA)
    insert(ch, {})
    conn = next(s for s in cloud.cs("GET", "/sources") if s.get("connection"))["connection"]
    src = cloud.cs("POST", "/sources", {
        "name": NAME, "kind": "metric", "connection": conn, "querySettings": [], "disabled": False,
        "from": {"databaseName": DB, "tableName": ""}, "timestampValueExpression": "TimeUnix",
        "resourceAttributesExpression": "ResourceAttributes", "metricTables": {"gauge": "otel_metrics_gauge"}})
    dash = cloud.cs("POST", "/dashboards", {"name": NAME, "tags": ["renotify-ack"], "tiles": [
        {"name": title, "x": 0, "y": i * 4, "w": 24, "h": 4, "config": builder_tile(src["id"])}
        for i, (title, _, _) in enumerate(ALERTS)]})
    tile_id = {t["name"]: t["id"] for t in dash["tiles"]}
    alerts, silenced_ids = {}, {}
    for title, renotify, silenced in ALERTS:
        key = title.split()[0]
        hook = cloud.cs("POST", "/webhooks", {"name": f"{NAME} {key}", "service": "generic",
                                              "url": f"{base_url.rstrip('/')}/{token}/{key}",
                                              "description": "labs/alert-renotify-ack (synthetic data)"})
        body = {"dashboardId": dash["id"], "tileId": tile_id[title], "source": "tile", "name": title,
                "thresholdType": "above", "threshold": 0.9, "interval": "1m",
                "channel": {"type": "webhook", "webhookId": hook["id"]},
                "message": f"labs/alert-renotify-ack {key} {{{{group}}}} = {{{{value}}}}"}
        if renotify:
            body["renotifyIntervalMinutes"] = renotify
        a = cloud.cs("POST", "/alerts", body)
        if renotify and a.get("renotifyIntervalMinutes") != renotify:
            print(f"warning: {key} came back with renotifyIntervalMinutes = {a.get('renotifyIntervalMinutes')!r}")
        alerts[a["id"]] = key
        if silenced:
            silenced_ids[a["id"]] = key
    print(f"created source, dashboard, {len(alerts)} alerts, one webhook each")

    phases = []
    try:
        for name, values, minutes in PHASES:
            t0 = time.time()
            phases.append({"phase": name, "values": values, "start": t0})
            json.dump(phases, open(phases_path, "w"))
            print(time.strftime("%H:%M:%S", time.gmtime()), name, values or "all 0.50", flush=True)
            last_poll = 0
            while time.time() - t0 < minutes * 60:
                insert(ch, values)
                if silenced_ids and "--ack-by-hand" not in args:
                    sent = [json.loads(l) for l in open(hook_path)]
                    for aid, key in list(silenced_ids.items()):
                        if sum(1 for r in sent if r["alert"] == key) >= ACK_AFTER:
                            at = silence(cloud, aid)
                            phases.append({"phase": f"{key} silenced {SILENCE_MIN} min", "values": {},
                                           "start": at or time.time(), "api": at is not None})
                            json.dump(phases, open(phases_path, "w"))
                            print(time.strftime("%H:%M:%S", time.gmtime()), f"{key} silenced", flush=True)
                            del silenced_ids[aid]
                if time.time() - last_poll >= 30:
                    last_poll = time.time()
                    st = [a for a in cloud.cs("GET", "/alerts") if a["id"] in alerts]
                    with open(states_path, "a") as f:
                        f.write(json.dumps({"t": last_poll, "phase": name, "alerts": redact(st)}) + "\n")
                    n = {}
                    for l in open(hook_path):
                        k = json.loads(l)["alert"]
                        n[k] = n.get(k, 0) + 1
                    print("   ", " · ".join(f"{alerts[a['id']]} {a.get('state')} sent={n.get(alerts[a['id']], 0)}"
                                           for a in st), flush=True)
                time.sleep(20)
        time.sleep(90)  # the last window's evaluation and its notifications
    finally:
        report(day, server, phases, states_path, hook_path, alerts)
        if "--keep" in args:
            print("--keep: sending P2 values until Ctrl-C (then run --cleanup)")
            try:
                while True:
                    insert(ch, {})
                    time.sleep(20)
            except KeyboardInterrupt:
                pass
        else:
            cleanup(ch, cloud)


def hms(t):
    return time.strftime("%H:%M:%S", time.gmtime(t))


def kind(body):
    text = json.dumps(body).lower()
    return "resolved" if "resolved" in text else "alert"


def report(day, server, phases, states_path, hook_path, alerts):
    hooks = [json.loads(l) for l in open(hook_path)] if os.path.exists(hook_path) else []
    states = [json.loads(l) for l in open(states_path)] if os.path.exists(states_path) else []
    p1 = next((p["start"] for p in phases if p["phase"].startswith("P1")), None)
    p2 = next((p["start"] for p in phases if p["phase"].startswith("P2")), None)
    sil = next((p for p in phases if "silenced" in p["phase"]), None)
    keys = list(alerts.values())
    rel = lambda t: f"{(t - p1) / 60:+.1f} min" if p1 else hms(t)  # noqa: E731
    lines = [f"# Re-notify interval and Ack on Managed ClickStack — run {day}", "",
             f"ClickHouse {server}. Alert interval 1 minute, threshold memory used >= 0.9, grouped by host.",
             "Times are UTC; offsets are from the start of P1 (game-a-01 at 0.95).", "",
             "## Phases", "", "| Phase | Start (UTC) | Offset |", "|---|---|---|"]
    for p in phases:
        extra = "" if p.get("api", True) else " (by hand)"
        lines.append(f"| {p['phase']}{extra} | {hms(p['start'])} | {rel(p['start'])} |")
    lines += ["", "## Notifications per alert", "",
              "| Alert | Firing notifications during P1 | After silence | Resolved notifications | Offsets |",
              "|---|---|---|---|---|"]
    for k in keys:
        mine = [h for h in hooks if h["alert"] == k]
        firing = [h for h in mine if kind(h["body"]) == "alert" and (p2 is None or h["received_at"] < p2 + 75)]
        after = [h for h in firing if sil and k == sil["phase"].split()[0] and h["received_at"] > sil["start"]]
        res = [h for h in mine if kind(h["body"]) == "resolved"]
        offs = ", ".join(rel(h["received_at"]) + (" R" if kind(h["body"]) == "resolved" else "") for h in mine)
        lines.append(f"| {k} | {len(firing)} | {len(after) if sil and k == sil['phase'].split()[0] else '-'} | {len(res)} | {offs} |")
    lines += ["", "## Alert states (Cloud API, every 30 s)", "",
              "| Time (UTC) | Phase | " + " | ".join(keys) + " |", "|---|---|" + "---|" * len(keys)]
    for r in states:
        st = {}
        for a in r["alerts"]:
            s = a.get("state", "-")
            if a.get("silenced"):
                s += " (silenced)"
            st[alerts.get(a["id"])] = s
        lines.append(f"| {hms(r['t'])} | {r['phase']} | " + " | ".join(st.get(k, "-") for k in keys) + " |")
    out = os.path.join(RESULTS, f"{day}-managed.md")
    open(out, "w").write("\n".join(lines) + "\n")
    print("report:", os.path.relpath(out))


def rebuild(day):
    states_path = os.path.join(RESULTS, f"{day}-managed-states.jsonl")
    first = json.loads(open(states_path).readline())
    alerts = {a["id"]: a["name"].split(" - ", 1)[-1].split()[0] for a in first["alerts"]}
    phases = json.load(open(os.path.join(RESULTS, f"{day}-phases.json")))
    server = open(os.path.join(RESULTS, f"{day}-managed.md")).read().split("ClickHouse ")[1].split(".")[0:4]
    report(day, ".".join(server), phases, states_path, os.path.join(RESULTS, f"{day}-webhook.jsonl"), alerts)


if __name__ == "__main__":
    main()
