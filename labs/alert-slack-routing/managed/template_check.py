#!/usr/bin/env python3
"""Follow-up to slack_routing.py: what the group label looks like in Slack, and how to make it readable.

Three alerts on one host breach (game-a-01 at 0.95 for 3 minutes), all to #ops-alert-tests:

  T1  Group By ResourceAttributes['svc.group'], message uses {{{group}}} (triple braces, not escaped)
  T2  Group By ResourceAttributes['svc.group'] AS game, message uses {{{group}}}
  T3  as T1, and the title (alert name) uses {{{group}}} too

The main run used {{group}} in the message: Slack showed the quote as &#x27;.

    template_check.py [--keep]     -> ../results/<date>-template-phases.json; read #ops-alert-tests back
    template_check.py --cleanup
"""
import json
import os
import sys
import time

import slack_routing as m

m.DB = "slack_template_lab"
m.NAME = "slack-template lab"
ALERTS = [
    ("T1", "T1 · {{{group}}} in the message", m.GAME, "T1 · {{{group}}} in the message"),
    ("T2", "T2 · Group By … AS game", f"{m.GAME} AS game", "T2 · Group By … AS game"),
    ("T3", "T3 · title template", m.GAME, "T3 · {{{group}}} memory at {{value}}"),
]
PHASES = [("P0 normal", [], 1), ("P1 a-01", ["game-a-01"], 3), ("P2 normal", [], 3)]


def main():
    args = sys.argv[1:]
    opt = lambda k, d: args[args.index(k) + 1] if k in args else d  # noqa: E731
    ch = m.CH(m.load_env(opt("--ch-env", "~/.config/khai-harness/secrets/clickhouse-seoul.env")))
    cloud = m.Cloud(m.load_env(opt("--api-env", "~/.config/khai-harness/secrets/chc-api.env")), ch.host)
    if "--cleanup" in args:
        return m.cleanup(ch, cloud)
    url = m.load_env(opt("--slack-env", "~/.config/khai-harness/secrets/slack-alert-lab.env"))["SLACK_WEBHOOK_C"]
    day = time.strftime("%Y-%m-%d", time.gmtime())
    server = ch.q("SELECT version()").strip()
    print("server:", server)
    m.cleanup(ch, cloud)
    ch.q(f"CREATE DATABASE IF NOT EXISTS {m.DB}")
    ch.q(m.SCHEMA.replace("slack_routing_lab", m.DB))
    m.insert(ch, [])
    conn = next(s for s in cloud.cs("GET", "/sources") if s.get("connection"))["connection"]
    src = cloud.cs("POST", "/sources", {
        "name": m.NAME, "kind": "metric", "connection": conn, "querySettings": [], "disabled": False,
        "from": {"databaseName": m.DB, "tableName": ""}, "timestampValueExpression": "TimeUnix",
        "resourceAttributesExpression": "ResourceAttributes", "metricTables": {"gauge": "otel_metrics_gauge"}})
    dash = cloud.cs("POST", "/dashboards", {"name": m.NAME, "tags": ["slack-routing"], "tiles": [
        {"name": tile_name, "x": 0, "y": i * 4, "w": 24, "h": 4, "config": m.tile(src["id"], "max", group)}
        for i, (_, tile_name, group, _) in enumerate(ALERTS)]})
    tile_id = {t["name"]: t["id"] for t in dash["tiles"]}
    hook = cloud.cs("POST", "/webhooks", {"name": f"{m.NAME} #ops-alert-tests", "service": "slack", "url": url,
                                          "description": "labs/alert-slack-routing template check (synthetic data)"})
    for key, tile_name, _, title in ALERTS:
        cloud.cs("POST", "/alerts", {
            "dashboardId": dash["id"], "tileId": tile_id[tile_name], "source": "tile", "name": title,
            "thresholdType": "above", "threshold": 0.9, "interval": "1m", "renotifyIntervalMinutes": m.RENOTIFY,
            "channel": {"type": "webhook", "webhookId": hook["id"]},
            "message": f"{key} · group {{{{{{group}}}}}} · value {{{{value}}}}"})
    print("created source, dashboard, 3 alerts, 1 Slack webhook (#ops-alert-tests)", flush=True)
    phases = []
    try:
        for name, high, minutes in PHASES:
            t0 = time.time()
            phases.append({"phase": name, "high": high, "start": t0})
            print(time.strftime("%H:%M:%S", time.gmtime()), name, high or "all 0.50", flush=True)
            while time.time() - t0 < minutes * 60:
                m.insert(ch, high)
                time.sleep(20)
        phases.append({"phase": "end", "high": [], "start": time.time()})
        json.dump({"server": server, "alerts": ALERTS, "phases": phases},
                  open(os.path.join(m.RESULTS, f"{day}-template-phases.json"), "w"), indent=1)
        print("run done", flush=True)
    finally:
        if "--keep" not in args:
            m.cleanup(ch, cloud)


if __name__ == "__main__":
    main()
