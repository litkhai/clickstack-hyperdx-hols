#!/usr/bin/env python3
"""labs/dashboard-tile-latency — run every tile of the game-ops dashboards ("Game ops", "Game ops · backend") the way
the ClickStack dashboard does: same SQL, same {startDateMilliseconds}/{endDateMilliseconds}/{intervalSeconds}
parameters, and a log_comment JSON like ClickStack's ({"v":1,"surface":"dashboard","dashboard":...,"tile":...}),
over several time ranges. sql/02_results.sql groups query_log by that tag, which is the same grouping any service's
query_log allows.

Usage: CH_HOST=... CH_USER=... CH_PASSWORD=... bin/run_tiles.py --run-id R [--ranges 1h,24h,7d,30d] [--only a1,b2]
       [--variant raw] [--sql-dir DIR]   (DIR: tiles rewritten for the rollup, see sql/03_rollup_tiles/)
Each tile runs cold (filesystem, uncompressed and query-condition caches off) and then warm.
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LAB = os.path.dirname(HERE)
GAME_OPS = os.path.join(os.path.dirname(LAB), "game-ops", "clickstack")
sys.path.insert(0, GAME_OPS)
import setup  # noqa: E402  (game-ops: tiles() reads the tile files, header and SQL)

RANGES = {"1h": (3600, 60), "24h": (86400, 900), "7d": (7 * 86400, 3600), "30d": (30 * 86400, 21600)}
COLD = ["--enable_filesystem_cache=0", "--use_uncompressed_cache=0", "--use_query_condition_cache=0",
        "--use_query_cache=0"]


def run(sql, params, comment, extra):
    cmd = ["clickhouse", "client", "--host", os.environ["CH_HOST"], "--secure", "--user", os.environ["CH_USER"],
           "--password", os.environ["CH_PASSWORD"], "--log_comment", comment, *extra]
    cmd += [f"--param_{k}={v}" for k, v in params.items()]
    t0 = time.time()
    p = subprocess.run(cmd + ["-q", sql + "\nFORMAT Null"], capture_output=True, text=True)
    err = "\n".join(l for l in p.stderr.splitlines() if "azure" not in l.lower()).strip()
    return time.time() - t0, err


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--ranges", default="1h,24h,7d,30d")
    ap.add_argument("--only", default="")
    ap.add_argument("--variant", default="raw")
    ap.add_argument("--sql-dir", default="")
    a = ap.parse_args()
    only = [x for x in a.only.split(",") if x]
    tiles = []
    for dash, folder in setup.DASHBOARDS:
        for t in setup.tiles(folder):
            if t["display"] != "markdown" and t.get("sql"):
                tiles.append((dash, t))
    if a.sql_dir:  # replacement SQL for some tiles, same file name
        repl = {os.path.basename(p): open(p).read() for p in glob.glob(os.path.join(a.sql_dir, "*.sql"))}
        tiles = [(d, {**t, "sql": "\n".join(l for l in repl[t["file"]].splitlines() if not l.startswith("-- "))})
                 for d, t in tiles if t["file"] in repl]
    if only:
        tiles = [(d, t) for d, t in tiles if any(t["file"].startswith(o) for o in only)]
    end = int(time.time() * 1000)
    for rng in a.ranges.split(","):
        span, interval = RANGES[rng]
        params = {"startDateMilliseconds": end - span * 1000, "endDateMilliseconds": end, "intervalSeconds": interval}
        for dash, t in tiles:
            for phase, extra in (("cold", COLD), ("warm", ["--use_query_cache=0"])):
                comment = json.dumps({"v": 1, "surface": "dashboard", "dashboard": dash, "tile": t["name"],
                                      "source": "lab", "lab": f"tile:{a.run_id}:{a.variant}:{rng}:{phase}:{t['file']}"})
                secs, err = run(t["sql"], params, comment, extra)
                print(f"{a.variant} {rng} {phase} {t['file']}: {secs:.1f}s {('ERR ' + err[:160]) if err else ''}", flush=True)
    print(f"run_id={a.run_id}")


if __name__ == "__main__":
    main()
