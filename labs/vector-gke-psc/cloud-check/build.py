#!/usr/bin/env python3
"""Standalone Vector config from the lab's two values files, for a laptop run.

  build.py old|new OUT.yaml      writes OUT.yaml and OUT.yaml.env

Transforms are taken verbatim from ../vector/values-existing.yaml (Kong labels,
grok, route; Pod labels) and ../vector/values-clickhouse.yaml (kong_ch_rows,
pod_ch_rows, both ClickHouse sinks). Only the kubernetes_logs sources are
replaced: file sources (/data/kong.ndjson, /data/pod.ndjson) and a stub that
sets the fields kubernetes_logs would set.

  old  pod_ch_rows as it was before the header filter: no CH_DROP_HEADERS
       block, Body falls back to the raw line. kong_ch_rows unchanged.
  new  pod_ch_rows as committed; CH_DROP_HEADERS gets the service's own
       credential header in front (x-service-credential here); kong_ch_rows
       gets the QueryParams block (every query parameter into a Map column).

Sinks write database qp_lab with a memory buffer; endpoint, user and password
come from CH_ENDPOINT, CH_USER, CH_PASSWORD.
"""
import pathlib
import sys

import yaml

here = pathlib.Path(__file__).resolve().parent
mode, out = sys.argv[1], sys.argv[2]
ex = yaml.safe_load((here.parent / "vector/values-existing.yaml").read_text())["customConfig"]
ch = yaml.safe_load((here.parent / "vector/values-clickhouse.yaml").read_text())
cc = ch["customConfig"]

T = {k: ex["transforms"][k] for k in
     ("pod_logs_add_labels", "kong_logs_add_labels", "kong_access_log_grok", "kong_access_log_route")}
T["kong_ch_rows"] = dict(cc["transforms"]["kong_ch_rows"])
T["pod_ch_rows"] = dict(cc["transforms"]["pod_ch_rows"])
env = {e["name"]: e["value"] for e in ch["env"]}

DROP_BLOCK = '''  drop = split(get_env_var("CH_DROP_HEADERS") ?? "", ",")
  if is_object(p.headers) {
    p.headers = filter(object!(p.headers)) -> |k, _v| { !includes(drop, downcase(k)) }
  }
  if is_object(p.request) && is_object(p.request.headers) {
    p.request.headers = filter(object!(p.request.headers)) -> |k, _v| { !includes(drop, downcase(k)) }
  }
'''
NEW_BODY = "row.Body = string(p.msg || p.message) ?? encode_json(p)"
OLD_BODY = "row.Body = string(p.msg || p.message) ?? .message"

QP = '''qp = {}
parts = split(string(.kong_request_uri_total) ?? "", "?", limit: 2)
if length(parts) == 2 {
  q = parse_query_string(parts[1]) ?? {}
  qp = map_values(q) -> |v| { if is_string(v) { string!(v) } else { join(array!(v), ",") ?? encode_json(v) } }
}
'''

pod = T["pod_ch_rows"]["source"]
kong = T["kong_ch_rows"]["source"]
if mode == "old":
    assert pod.count(DROP_BLOCK) == 1 and pod.count(NEW_BODY) == 1, "pod_ch_rows changed; update build.py"
    pod = pod.replace(DROP_BLOCK, "").replace(NEW_BODY, OLD_BODY)
    env.pop("CH_DROP_HEADERS", None)
elif mode == "new":
    assert kong.count(". = {") == 1, "kong_ch_rows changed; update build.py"
    kong = kong.replace(". = {", QP + '. = {\n  "QueryParams": qp,')
    env["CH_DROP_HEADERS"] = "x-service-credential," + env["CH_DROP_HEADERS"]
else:
    sys.exit("mode: old | new")
T["pod_ch_rows"]["source"] = pod
T["kong_ch_rows"]["source"] = kong

stub = '''p = parse_json!(.message)
.message = string!(p.line)
.timestamp = now()
.kubernetes = {"pod_labels": {"app": p.app}, "pod_name": p.pod, "pod_namespace": "lab",
               "pod_node_name": "node-1", "container_name": p.app}
'''
S = {n: {"type": "file", "include": [f"/data/{f}"], "read_from": "beginning"}
     for n, f in (("kong_file", "kong.ndjson"), ("pod_file", "pod.ndjson"))}
T["kong_stub"] = {"type": "remap", "inputs": ["kong_file"], "source": stub}
T["pod_stub"] = {"type": "remap", "inputs": ["pod_file"], "source": stub}
T["kong_logs_add_labels"]["inputs"] = ["kong_stub"]
T["pod_logs_add_labels"]["inputs"] = ["pod_stub"]

K = {}
for name, s in cc["sinks"].items():
    s = dict(s)
    s["database"] = "qp_lab"
    s["buffer"] = {"type": "memory", "max_events": 10000, "when_full": "block"}
    K[name] = s

cfg = {"data_dir": "/tmp/vdata", "sources": S, "transforms": T, "sinks": K}
pathlib.Path(out).write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True, width=10000))
pathlib.Path(out + ".env").write_text("".join(f"{k}={v}\n" for k, v in env.items()))
print(out, env)
