#!/usr/bin/env python3
"""gen.py RUN DIR: kong.ndjson and pod.ndjson for one phase. Header values are dummies.

Kong: the five allowed upstreams on both gateways, in the existing grok
format: repeated keys, a key without a value, percent-encoded Korean, one call
without a query string, and run=<RUN> on the others. Pods: JSON lines with an
X-Service-Credential and an Authorization header under request.headers (no
msg) and under headers (with msg), an escaped quote in a header value, a line
without headers, a text line.
"""
import json, sys, pathlib
from datetime import datetime, timedelta, timezone
run, d = sys.argv[1], pathlib.Path(sys.argv[2])
KST = timezone(timedelta(hours=9))
now = datetime.now(KST).strftime("%d/%b/%Y:%H:%M:%S %z")

URIS = [
    ("catalog", "/v1/catalog/contents?page=2&size=20&tag=a&tag=b&flag&q=%ED%95%9C%EA%B8%80+x"),
    ("home", "/v1/home?section=top&lang=ko"),
    ("search", "/v1/search?keyword=%EB%93%9C%EB%9D%BC%EB%A7%88&sort=recent&page=1"),
    ("band", "/v1/band/list"),                       # no query string at all (no run= either)
    ("live", "/cf/live/recommend-channels?ch=7&ch=9&ch=12"),
]
with open(d / "kong.ndjson", "w") as f:
    for gw in ("kong-proxy-external", "kong-proxy-internal"):
        for i, (up, uri) in enumerate(URIS):
            if "?" in uri:
                uri += f"&run={run}"
            line = (f'10.0.0.{i+1} - - [{now}] "GET {uri} HTTP/1.1" 200 {500+i} "-" "lab-qp/{run}"\t'
                    f'"api.example.test"\t"10.0.0.{i+1}, 172.16.0.1"\t0.010\t0.020\t0.030\t0.040\t{up}\t-\tKR\tnone')
            f.write(json.dumps({"app": gw, "pod": gw + "-0", "line": line}) + "\n")

hdr = {"Host": "api.example.test", "X-Service-Credential": f"svc-cred-{run}-SECRET",
       "Authorization": f"Bearer tok-{run}-SECRET", "Via": "1.1 google"}
pod = [
    {"level": "info", "request": {"method": "GET", "url": "/v1/home", "headers": hdr}, "run": run},
    {"level": "info", "msg": f"GET /v1/home run={run}", "headers": hdr, "run": run},
    {"level": "warn", "msg": "quoted \"value\"", "request": {"headers": {"x-service-credential": f"a\\\"b-{run}-SECRET"}}, "run": run},
    {"level": "error", "msg": f"no headers run={run}", "path": "/v1/home"},
]
with open(d / "pod.ndjson", "w") as f:
    for r in pod:
        f.write(json.dumps({"app": "home", "pod": "home-0", "line": json.dumps(r, separators=(",", ":"))}) + "\n")
    f.write(json.dumps({"app": "home", "pod": "home-0",
                        "line": f"2026-12-06 10:00:00 ERROR c.e.home.Controller : text line run={run}"}) + "\n")
print("wrote", d)
