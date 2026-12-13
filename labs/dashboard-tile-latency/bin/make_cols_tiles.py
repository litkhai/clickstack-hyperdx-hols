#!/usr/bin/env python3
"""Write sql/04_cols_tiles/: every game-ops trace tile that reads span attributes, pointed at tile_lab.otel_traces_cols
with each attribute read from its MATERIALIZED column instead of the Map (sql/01_rollup_and_columns.sql)."""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LAB = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(os.path.dirname(LAB), "game-ops", "clickstack"))
import setup  # noqa: E402

COLS = {"SpanAttributes['db.system']": "`span.db.system`", "SpanAttributes['db.statement']": "`span.db.statement`",
        "SpanAttributes['db.sql.table']": "`span.db.sql.table`", "SpanAttributes['server.address']": "`span.server.address`",
        "SpanAttributes['http.request.method']": "`span.http.request.method`",
        "ResourceAttributes['k8s.pod.name']": "`res.k8s.pod.name`"}
out = os.path.join(LAB, "sql", "04_cols_tiles")
os.makedirs(out, exist_ok=True)
for dash, folder in setup.DASHBOARDS:
    for t in setup.tiles(folder):
        sql = t.get("sql") or ""
        if "game_ops.otel_traces" not in sql or not any(k in sql for k in COLS):
            continue
        new = re.sub(r"\bgame_ops\.otel_traces\b", "tile_lab.otel_traces_cols", sql)
        for k, v in COLS.items():
            new = new.replace(k, v)
        with open(os.path.join(out, t["file"]), "w") as f:
            f.write(f"-- columns version of {folder}/{t['file']}: {t['name']}\n{new}\n")
        print(t["file"], "left in Map:", sorted(set(re.findall(r"(?:Span|Resource)Attributes\['[^']+'\]", new))))
