#!/usr/bin/env python3
"""Incident grouping, re-notify interval, resolve and per-alert Slack channels on Managed ClickStack — stdlib only.

Four hosts in two games send `system.memory.utilization` every 20 s; hosts breach (0.95) and recover
at staggered times. Five threshold alerts (memory used >= 0.9, 1-minute interval) on one dashboard
send to three real Slack channels through three Slack incoming webhooks (one per channel):

  A #ops-game-incidents  G  Max, grouped by game (svc.group), re-notify 5 min  -> one incident per game
  B #ops-infra-hosts     H  Max, grouped by host, re-notify 5 min              -> one incident per host
  C #ops-alert-tests     V  Average, grouped by game, re-notify 5 min          -> what Average does to a game
  C #ops-alert-tests     K  as G, Ack'd 30 min at +1.5, Resume at +9           -> what Resume sends
  C #ops-alert-tests     S  as G, Ack'd 30 min at +1.5, never resumed          -> whether a resolve still comes

Phases (min): P0 normal 2 · P1 a-01 3 · P2 a-01 a-02 3 · P3 a-01 a-02 b-01 6 · P4 a-02 b-01 3 ·
P5 b-01 3 · P6 normal 4. Offsets in the report are from the start of P1.

Evidence: the Slack messages themselves, read back from all three channels after the run (message ts,
text) into results/<date>-slack.jsonl (see README, "Read Slack back"); each alert's state from the
Cloud API every 30 s.

    slack_routing.py [--keep] [--ch-env ...] [--api-env ...] [--slack-env ~/.config/khai-harness/secrets/slack-alert-lab.env]
    slack_routing.py --cleanup        delete what a --keep run left, drop the database
    slack_routing.py --report <date>  build the report from results/ (after the Slack read-back)

CH env: CH_HOST, CH_USER, CH_PASSWORD. API env: CHC_KEY, CHC_SECRET. Slack env: SLACK_WEBHOOK_A,
SLACK_WEBHOOK_B, SLACK_WEBHOOK_C. Values are never printed or written to results/.
"""
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "..", "results")
DB = "slack_routing_lab"
NAME = "slack-routing lab"
API = "https://api.clickhouse.cloud/v1"
METRIC = "system.memory.utilization"
HOSTS = {"game-a-01": "game-a", "game-a-02": "game-a", "game-b-01": "game-b", "game-b-02": "game-b"}
HI = 0.95
PHASES = [
    ("P0 normal", [], 2),
    ("P1 a-01", ["game-a-01"], 3),
    ("P2 a-01 a-02", ["game-a-01", "game-a-02"], 3),
    ("P3 a-01 a-02 b-01", ["game-a-01", "game-a-02", "game-b-01"], 6),
    ("P4 a-02 b-01", ["game-a-02", "game-b-01"], 3),
    ("P5 b-01", ["game-b-01"], 3),
    ("P6 normal", [], 4),
]
GAME = "ResourceAttributes['svc.group']"
HOST = "ResourceAttributes['host.name']"
USED = "Attributes['state'] = 'used'"
RENOTIFY = 5
SILENCE_MIN = 30
ACK_AT = 1.5      # minutes after P1 starts: K and S are silenced
RESUME_AT = 9.0   # minutes after P1 starts: K is resumed (P3, both games firing)
# key, title, aggFn, group by, channel
ALERTS = [
    ("G", "G · memory per game (max)", "max", GAME, "A"),
    ("H", "H · memory per host (max)", "max", HOST, "B"),
    ("V", "V · memory per game (average)", "avg", GAME, "C"),
    ("K", "K · per game, Ack then Resume", "max", GAME, "C"),
    ("S", "S · per game, Ack only", "max", GAME, "C"),
]
CHANNELS = {"A": "#ops-game-incidents", "B": "#ops-infra-hosts", "C": "#ops-alert-tests"}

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
            # the body may echo a webhook URL back: keep only the first line, links removed
            msg = re.sub(r"https://\S+", "<link>", e.read()[:800].decode(errors="replace"))
            raise SystemExit(f"{method} {path}: HTTP {e.code}: {msg}")
        d = json.loads(raw) if raw else {}
        res = d.get("result", d)
        return res.get("data", res) if isinstance(res, dict) and "data" in res and len(res) <= 2 else res

    def cs(self, method, path, body=None):
        return self.call(method, self.base + path, body)


def redact(obj):
    """Links carry service, dashboard and webhook ids; the trailing hash is per alert. Neither is evidence."""
    if isinstance(obj, dict):
        return {k: redact(v) for k, v in obj.items() if k not in ("teamId", "url")}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        obj = re.sub(r"https://[^ |\n>]+", "<link>", obj)
        return re.sub(r"\b[0-9a-f]{40}\b", "<hash>", obj)
    return obj


def insert(ch, high):
    now = time.time()
    ts = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now)) + f".{int(now * 1000) % 1000:03d}"
    rows = []
    for host, game in HOSTS.items():
        used = HI if host in high else 0.50
        for state, v in (("used", used), ("free", round(1 - used, 4))):
            rows.append(json.dumps({
                "TimeUnix": ts, "StartTimeUnix": ts, "MetricName": METRIC, "MetricUnit": "1",
                "MetricDescription": "Percentage of memory bytes in use.", "Value": v,
                "ScopeName": "github.com/open-telemetry/opentelemetry-collector-contrib/receiver/hostmetricsreceiver/internal/scraper/memoryscraper",
                "Attributes": {"state": state},
                "ResourceAttributes": {"host.name": host, "svc.group": game, "os.type": "linux"}}))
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


def tile(src_id, agg, group):
    return {"displayType": "line", "sourceId": src_id,
            "select": [{"aggFn": agg, "valueExpression": "Value", "metricType": "gauge", "metricName": METRIC,
                        "where": USED, "whereLanguage": "sql", "alias": "memory used"}],
            "groupBy": group}


def silence(cloud, alert_id):
    until = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() + SILENCE_MIN * 60))
    cloud.cs("POST", f"/alerts/{alert_id}/silenced", {"mutedUntil": until})
    return time.time()


def main():
    args = sys.argv[1:]
    opt = lambda k, d: args[args.index(k) + 1] if k in args else d  # noqa: E731
    if "--report" in args:
        return report(opt("--report", ""))
    ch = CH(load_env(opt("--ch-env", "~/.config/khai-harness/secrets/clickhouse-seoul.env")))
    cloud = Cloud(load_env(opt("--api-env", "~/.config/khai-harness/secrets/chc-api.env")), ch.host)
    if "--cleanup" in args:
        return cleanup(ch, cloud)
    slack = load_env(opt("--slack-env", "~/.config/khai-harness/secrets/slack-alert-lab.env"))
    urls = {c: slack.get(f"SLACK_WEBHOOK_{c}") for c in CHANNELS}
    if not all(urls.values()) or len(set(urls.values())) != len(urls):
        raise SystemExit("need SLACK_WEBHOOK_A, _B and _C, three different channels")
    day = time.strftime("%Y-%m-%d", time.gmtime())
    os.makedirs(RESULTS, exist_ok=True)
    states_path = os.path.join(RESULTS, f"{day}-managed-states.jsonl")
    phases_path = os.path.join(RESULTS, f"{day}-phases.json")
    open(states_path, "w").close()
    server = ch.q("SELECT version()").strip()
    print("server:", server)

    cleanup(ch, cloud)
    ch.q(f"CREATE DATABASE IF NOT EXISTS {DB}")
    ch.q(SCHEMA)
    insert(ch, [])
    conn = next(s for s in cloud.cs("GET", "/sources") if s.get("connection"))["connection"]
    src = cloud.cs("POST", "/sources", {
        "name": NAME, "kind": "metric", "connection": conn, "querySettings": [], "disabled": False,
        "from": {"databaseName": DB, "tableName": ""}, "timestampValueExpression": "TimeUnix",
        "resourceAttributesExpression": "ResourceAttributes", "metricTables": {"gauge": "otel_metrics_gauge"}})
    dash = cloud.cs("POST", "/dashboards", {"name": NAME, "tags": ["slack-routing"], "tiles": [
        {"name": title, "x": 0, "y": i * 4, "w": 24, "h": 4, "config": tile(src["id"], agg, group)}
        for i, (_, title, agg, group, _) in enumerate(ALERTS)]})
    tile_id = {t["name"]: t["id"] for t in dash["tiles"]}
    hook_id = {}
    for ch_key, ch_name in CHANNELS.items():
        hook_id[ch_key] = cloud.cs("POST", "/webhooks", {
            "name": f"{NAME} {ch_name}", "service": "slack", "url": urls[ch_key],
            "description": "labs/alert-slack-routing (synthetic data)"})["id"]
    alerts, by_key = {}, {}
    for key, title, _, _, ch_key in ALERTS:
        a = cloud.cs("POST", "/alerts", {
            "dashboardId": dash["id"], "tileId": tile_id[title], "source": "tile", "name": title,
            "thresholdType": "above", "threshold": 0.9, "interval": "1m",
            "renotifyIntervalMinutes": RENOTIFY,
            "channel": {"type": "webhook", "webhookId": hook_id[ch_key]},
            "message": f"labs/alert-slack-routing {key} · group {{{{group}}}} · value {{{{value}}}}"})
        if a.get("renotifyIntervalMinutes") != RENOTIFY:
            print(f"warning: {key} came back with renotifyIntervalMinutes = {a.get('renotifyIntervalMinutes')!r}")
        alerts[a["id"]] = key
        by_key[key] = a["id"]
    print(f"created source, dashboard, {len(alerts)} alerts, 3 Slack webhooks (A: G · B: H · C: V K S)", flush=True)

    phases, p1, acked, resumed = [], None, False, False
    try:
        for name, high, minutes in PHASES:
            t0 = time.time()
            if name.startswith("P1"):
                p1 = t0
            phases.append({"phase": name, "high": high, "start": t0})
            json.dump(phases, open(phases_path, "w"))
            print(time.strftime("%H:%M:%S", time.gmtime()), name, high or "all 0.50", flush=True)
            last_poll = 0
            while time.time() - t0 < minutes * 60:
                insert(ch, high)
                now = time.time()
                if p1 and not acked and now - p1 >= ACK_AT * 60:
                    for k in ("K", "S"):
                        at = silence(cloud, by_key[k])
                        phases.append({"phase": f"{k} Ack'd {SILENCE_MIN} min", "high": [], "start": at})
                    acked = True
                    print(time.strftime("%H:%M:%S", time.gmtime()), "K and S Ack'd", flush=True)
                if p1 and not resumed and now - p1 >= RESUME_AT * 60:
                    cloud.cs("DELETE", f"/alerts/{by_key['K']}/silenced")
                    phases.append({"phase": "K resumed", "high": [], "start": time.time()})
                    resumed = True
                    print(time.strftime("%H:%M:%S", time.gmtime()), "K resumed", flush=True)
                json.dump(phases, open(phases_path, "w"))
                if now - last_poll >= 30:
                    last_poll = now
                    st = [a for a in cloud.cs("GET", "/alerts") if a["id"] in alerts]
                    with open(states_path, "a") as f:
                        f.write(json.dumps({"t": now, "phase": name, "alerts": redact(st)}) + "\n")
                    print("   ", " · ".join(f"{alerts[a['id']]} {a.get('state')}{' (silenced)' if a.get('silenced') else ''}"
                                           for a in st), flush=True)
                time.sleep(20)
        end = time.time()
        while time.time() - end < 120:  # the last windows' evaluations and their notifications
            insert(ch, [])
            time.sleep(20)
        phases.append({"phase": "end", "high": [], "start": time.time()})
        json.dump(phases, open(phases_path, "w"))
        meta = {"server": server, "alerts": {k: {"title": t, "agg": a, "group": g, "channel": c}
                                             for k, t, a, g, c in ALERTS},
                "renotify": RENOTIFY, "ack_at": ACK_AT, "resume_at": RESUME_AT}
        json.dump(meta, open(os.path.join(RESULTS, f"{day}-meta.json"), "w"), indent=1)
        print("run done; read the three Slack channels back into", os.path.relpath(os.path.join(RESULTS, f"{day}-slack.jsonl")),
              "then run --report", day)
    finally:
        if "--keep" in args:
            print("--keep: sending P6 values until Ctrl-C (then run --cleanup)")
            try:
                while True:
                    insert(ch, [])
                    time.sleep(20)
            except KeyboardInterrupt:
                pass
        else:
            cleanup(ch, cloud)


# ---------- report: Slack messages joined with the phases ----------

def hms(t):
    return time.strftime("%H:%M:%S", time.gmtime(t))


def parse(msg):
    """-> (alert key, group, kind) from one read-back row (see README, "Read Slack back")."""
    return msg["alert"], msg["group"], msg["kind"]


def report(day):
    phases = json.load(open(os.path.join(RESULTS, f"{day}-phases.json")))
    meta = json.load(open(os.path.join(RESULTS, f"{day}-meta.json")))
    slack = [json.loads(l) for l in open(os.path.join(RESULTS, f"{day}-slack.jsonl"))]
    states = [json.loads(l) for l in open(os.path.join(RESULTS, f"{day}-managed-states.jsonl"))]
    p1 = next(p["start"] for p in phases if p["phase"].startswith("P1"))
    rel = lambda t: f"{(t - p1) / 60:+.1f}"  # noqa: E731
    keys = list(meta["alerts"])
    lines = [f"# Incident grouping, re-notify, resolve and Slack channels on Managed ClickStack — run {day}", "",
             f"ClickHouse {meta['server']}. Alerts: memory used >= 0.9, every 1 minute, re-notify every "
             f"{meta['renotify']} minutes. Times are UTC; offsets are minutes from the start of P1.", "",
             "## Phases", "", "| Phase | Hosts at 0.95 | Start (UTC) | Offset |", "|---|---|---|---|"]
    for p in phases:
        lines.append(f"| {p['phase']} | {', '.join(p['high']) or '-'} | {hms(p['start'])} | {rel(p['start'])} |")
    lines += ["", "## Slack messages per channel", "",
              "| Channel | Alert | Messages | From other alerts |", "|---|---|---|---|"]
    for c in CHANNELS:
        mine = [m for m in slack if m["channel"] == c]
        for k in keys:
            if meta["alerts"][k]["channel"] != c:
                continue
            n = sum(1 for m in mine if parse(m)[0] == k)
            other = sum(1 for m in mine if parse(m)[0] and meta["alerts"][parse(m)[0]]["channel"] != c)
            lines.append(f"| {c} {CHANNELS[c]} | {meta['alerts'][k]['title']} | {n} | {other} |")
    lines += ["", "## Notifications per alert and group (Slack message time)", "",
              "| Alert | Group | Alert notifications (offset) | Resolved (offset) |", "|---|---|---|---|"]
    for k in keys:
        groups = sorted({parse(m)[1] for m in slack if parse(m)[0] == k and parse(m)[1]})
        if not groups:
            lines.append(f"| {k} | - | none | none |")
        for g in groups:
            ms = sorted((m for m in slack if parse(m)[0] == k and parse(m)[1] == g), key=lambda m: m["ts"])
            fire = ", ".join(rel(m["ts"]) for m in ms if parse(m)[2] == "alert") or "none"
            res = ", ".join(rel(m["ts"]) for m in ms if parse(m)[2] == "resolved") or "none"
            lines.append(f"| {k} | {g} | {fire} | {res} |")
    esc = sum(1 for m in slack if m.get("message_quote_escaped"))
    lines += ["", f"Messages whose custom text showed `{{{{group}}}}` with the quote as `&#x27;`: {esc} of {len(slack)}."]
    lines += ["", "## Alert states (Cloud API, every 30 s)", "",
              "| Time (UTC) | Offset | Phase | " + " | ".join(keys) + " |", "|---|---|---|" + "---|" * len(keys)]
    for r in states:
        st = {}
        for a in r["alerts"]:
            title = a.get("name", "")
            k = title.split()[0] if title else "?"
            st[k] = a.get("state", "-") + (" (silenced)" if a.get("silenced") else "")
        lines.append(f"| {hms(r['t'])} | {rel(r['t'])} | {r['phase']} | " + " | ".join(st.get(k, "-") for k in keys) + " |")
    out = os.path.join(RESULTS, f"{day}-managed.md")
    open(out, "w").write("\n".join(lines) + "\n")
    print("report:", os.path.relpath(out))


if __name__ == "__main__":
    main()
