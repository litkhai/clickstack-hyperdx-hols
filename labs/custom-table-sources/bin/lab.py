#!/usr/bin/env python3
"""Sample rows for the two Vector sink tables, written over HTTPS to a ClickHouse Cloud service.

  lab.py schema            create vector_sources_lab.kong_access and .app_logs (sql/01-schema.sql)
  lab.py load [HOURS]      insert HOURS (default 3) of rows ending now
  lab.py counts            the checks the README quotes (SQL, not the UI)
  lab.py cleanup           drop the database (sql/99-cleanup.sql)

Credentials come from the env file named by LAB_ENV: CH_HOST, CH_USER, CH_PASSWORD
(an admin user; port 8443). Nothing is read from the repository.

The rows follow what the Vector remaps in labs/vector-gke-psc write: Kong access
logs for the allow-listed APIs (band, home, live, catalog, search) on two gateways,
and API pod logs (band, home, catalog as JSON; live, search as text). Two incidents
are planted so the searches in the README have something to find:

  I1  catalog on the internal gateway returns 5xx for 15 minutes (T-45 to T-30 min)
  I2  search is slow (1.2-4 s) for 20 minutes (T-80 to T-60 min), some 504
"""
import json
import os
import random
import sys
import urllib.request
import base64
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
DB = "vector_sources_lab"
SEED = 20261203

APIS = {
    # api: (paths, requests per minute per gateway at peak)
    "band": (["/v1/band/list", "/v1/band/{id}", "/v1/band/{id}/posts"], 18),
    "home": (["/v1/home", "/v1/home/banners", "/v1/home/rows"], 40),
    "live": (["/cf/live/recommend-channels", "/cf/live/channels/{id}", "/cf/live/epg"], 25),
    "catalog": (["/v1/catalog/contents", "/v1/catalog/contents/{id}", "/v1/catalog/genres"], 30),
    "search": (["/v1/search", "/v1/search/suggest", "/v1/search/popular"], 15),
}
GATEWAYS = {"external": ("api.example.test", 1.0), "internal": ("internal-api.example.test", 0.35)}
UAS = [
    "ott-android/7.12.0 (Android 15; SM-S928N)", "ott-ios/7.12.1 (iPhone16,2; iOS 18.6)",
    "ott-tv/5.4.0 (webOS 24)", "ott-tv/5.4.0 (Tizen 8.0)",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.6 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36",
]
INTERNAL_UAS = ["bff-gateway/2.3.1", "recommend-batch/1.8.0", "okhttp/4.12.0"]
COUNTRIES = ["KR"] * 46 + ["US", "JP", "VN", "-"]
NODES = [f"gke-lab-gke-pool-1-{h}" for h in ("7f3a", "9c21", "b4e0")]


def env():
    path = os.environ.get("LAB_ENV")
    if not path:
        sys.exit("LAB_ENV: path to an env file with CH_HOST, CH_USER, CH_PASSWORD")
    out = {}
    for line in Path(path).expanduser().read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.removeprefix("export ").split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def ch(sql, data=None, fmt=None):
    e = env()
    url = f"https://{e['CH_HOST']}:8443/?database={DB}" if data is not None else f"https://{e['CH_HOST']}:8443/"
    body = (sql + "\n").encode() + (data or b"")
    req = urllib.request.Request(url, data=body, method="POST")
    tok = base64.b64encode(f"{e['CH_USER']}:{e['CH_PASSWORD']}".encode()).decode()
    req.add_header("Authorization", "Basic " + tok)
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read().decode()


def run_file(name):
    for stmt in (HERE / "sql" / name).read_text().split(";"):
        lines = [l for l in stmt.splitlines() if not l.strip().startswith("--")]
        if "".join(lines).strip():
            ch("\n".join(lines))
    print(f"ran sql/{name}")


def load_factor(t):
    """Evening OTT traffic: rises towards 21:00 KST."""
    kst_hour = (t.hour + 9) % 24 + t.minute / 60
    return 0.55 + 0.45 * max(0.0, 1 - abs(kst_hour - 21) / 6)


def kong_rows(rnd, start, end, t_now):
    i1 = (t_now - timedelta(minutes=45), t_now - timedelta(minutes=30))
    i2 = (t_now - timedelta(minutes=80), t_now - timedelta(minutes=60))
    t = start
    while t < end:
        f = load_factor(t)
        for gw, (host, share) in GATEWAYS.items():
            for api, (paths, rpm) in APIS.items():
                for _ in range(rnd.randint(int(rpm * share * f * 0.8), int(rpm * share * f * 1.2) + 1)):
                    ts = t + timedelta(milliseconds=rnd.randint(0, 59999))
                    path = rnd.choice(paths).replace("{id}", str(rnd.randint(10000, 99999)))
                    method = "POST" if api == "search" and rnd.random() < 0.2 else "GET"
                    up = rnd.lognormvariate(-3.3, 0.6)          # ~40 ms median
                    status = 200 if rnd.random() > 0.03 else rnd.choice([304, 400, 401, 404])
                    if rnd.random() < 0.002:
                        status = rnd.choice([500, 502, 503])
                    if api == "catalog" and gw == "internal" and i1[0] <= ts < i1[1] and rnd.random() < 0.6:
                        status = rnd.choice([500, 502, 503, 503])
                        up = rnd.uniform(0.002, 0.03)
                    if api == "search" and i2[0] <= ts < i2[1] and rnd.random() < 0.7:
                        up = rnd.uniform(1.2, 4.0)
                        if rnd.random() < 0.08:
                            status = 504
                    no_upstream = status in (401, 502) and rnd.random() < 0.5
                    ct = None if no_upstream else round(rnd.uniform(0.0005, 0.004), 3)
                    ht = None if no_upstream else round(up * 0.9, 3)
                    rt = None if no_upstream else round(up, 3)
                    yield {
                        "Timestamp": ts.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
                        "Cluster": "lab-gke", "Gateway": gw, "Api": api, "Method": method, "Path": path,
                        "Status": status,
                        "BytesSent": 0 if status == 304 else rnd.randint(300, 48000),
                        "Host": host,
                        "UserAgent": rnd.choice(UAS if gw == "external" else INTERNAL_UAS),
                        "Country": rnd.choice(COUNTRIES) if gw == "external" else "-",
                        "UpstreamConnectTime": ct, "UpstreamHeaderTime": ht, "UpstreamResponseTime": rt,
                        "RequestTime": round((up if rt is not None else 0.001) + rnd.uniform(0.0005, 0.003), 3),
                        "Pod": f"kong-proxy-{gw}-6d9c8b7f5-{rnd.choice(['x2kqz', 'm8vtd'])}",
                        "Node": rnd.choice(NODES),
                    }
        t += timedelta(minutes=1)


JSON_APPS = {"band", "home", "catalog"}
MSGS = {
    "band": ["band list served", "band posts served", "band cache refreshed"],
    "home": ["home rows assembled", "banner set resolved", "home personalised rows served"],
    "catalog": ["contents page served", "content detail served", "genre list served"],
    "live": ["recommend channels computed", "epg window served", "channel detail served"],
    "search": ["query served", "suggest served", "popular keywords served"],
}


def app_rows(rnd, start, end, t_now):
    i1 = (t_now - timedelta(minutes=45), t_now - timedelta(minutes=30))
    i2 = (t_now - timedelta(minutes=80), t_now - timedelta(minutes=60))
    t = start
    while t < end:
        f = load_factor(t)
        for app in APIS:
            pods = [f"{app}-api-7c5d9f8b6-{s}" for s in ("h4k2p", "q9w3r")]
            for _ in range(rnd.randint(int(12 * f), int(18 * f) + 1)):
                ts = t + timedelta(microseconds=rnd.randint(0, 59_999_999))
                level, status, elapsed = "INFO", 200, int(rnd.lognormvariate(3.3, 0.6))
                msg = rnd.choice(MSGS[app])
                extra = {}
                if rnd.random() < 0.02:
                    level, msg = "WARN", "slow downstream response"
                if app == "catalog" and i1[0] <= ts < i1[1] and rnd.random() < 0.5:
                    level, status, msg = "ERROR", 503, "metadata store connection pool exhausted"
                    extra = {"error": "HikariPool-1 - Connection is not available, request timed out after 3000ms"}
                if app == "search" and i2[0] <= ts < i2[1] and rnd.random() < 0.6:
                    level, elapsed, msg = "WARN", rnd.randint(1200, 4000), "index shard response slow"
                trace = "%032x" % rnd.getrandbits(128)
                pod = rnd.choice(pods)
                ns = "api"
                if app in JSON_APPS:
                    rec = {"ts": ts.isoformat().replace("+00:00", "Z"), "level": level.lower(), "msg": msg,
                           "app": app, "trace_id": trace, "method": "GET", "status": status,
                           "elapsed_ms": elapsed, **extra}
                    attrs = {k: (v if isinstance(v, str) else json.dumps(v)) for k, v in rec.items()}
                    body = msg
                    fmt = "json"
                else:
                    thread = f"http-nio-8080-exec-{rnd.randint(1, 20)}"
                    kst = (ts + timedelta(hours=9)).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                    body = (f"{kst} {level:<5} 1 --- [{thread}] c.e.{app}.api.{app.capitalize()}Controller : "
                            f"{msg} status={status} elapsed_ms={elapsed} trace_id={trace}")
                    attrs, fmt = {}, "text"
                yield {
                    "Timestamp": ts.strftime("%Y-%m-%d %H:%M:%S.%f"),
                    "Cluster": "lab-gke", "Namespace": ns, "Pod": pod, "ServiceName": app,
                    "SeverityText": level, "Format": fmt, "Body": body, "LogAttributes": attrs,
                }
        t += timedelta(minutes=1)


def insert(table, rows):
    buf, n = [], 0
    for r in rows:
        buf.append(json.dumps(r, separators=(",", ":")))
        if len(buf) == 20000:
            ch(f"INSERT INTO {table} SETTINGS date_time_input_format='best_effort' FORMAT JSONEachRow", "\n".join(buf).encode())
            n += len(buf); buf = []
    if buf:
        ch(f"INSERT INTO {table} SETTINGS date_time_input_format='best_effort' FORMAT JSONEachRow", "\n".join(buf).encode())
        n += len(buf)
    print(f"{table}: {n} rows")


def load(hours):
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    start = now - timedelta(hours=hours)
    rnd = random.Random(SEED)
    insert("kong_access", kong_rows(rnd, start, now, now))
    insert("app_logs", app_rows(rnd, start, now, now))
    print(f"window {start:%Y-%m-%d %H:%M} – {now:%H:%M} UTC; I1 catalog 5xx {now - timedelta(minutes=45):%H:%M}–"
          f"{now - timedelta(minutes=30):%H:%M}, I2 search slow {now - timedelta(minutes=80):%H:%M}–{now - timedelta(minutes=60):%H:%M}")


COUNTS = [
    ("rows", f"SELECT 'kong_access', count() FROM {DB}.kong_access UNION ALL SELECT 'app_logs', count() FROM {DB}.app_logs"),
    ("kong per gateway, api", f"SELECT Gateway, Api, count() c, countIf(Status >= 500) e5xx, round(quantile(0.95)(RequestTime), 3) p95 FROM {DB}.kong_access GROUP BY ALL ORDER BY ALL"),
    ("app per service, format, level", f"SELECT ServiceName, Format, SeverityText, count() FROM {DB}.app_logs GROUP BY ALL ORDER BY ALL"),
    ("5xx on internal gateway per api", f"SELECT Api, count() FROM {DB}.kong_access WHERE Gateway = 'internal' AND Status >= 500 GROUP BY Api ORDER BY Api"),
    ("calls over 1 s per api", f"SELECT Api, count() FROM {DB}.kong_access WHERE RequestTime > 1 GROUP BY Api ORDER BY Api"),
    ("time range", f"SELECT min(Timestamp), max(Timestamp) FROM {DB}.kong_access"),
]


def counts():
    for title, sql in COUNTS:
        print(f"-- {title}\n{ch(sql + ' FORMAT PrettyCompactMonoBlock')}")


if __name__ == "__main__":
    a = sys.argv[1:] or ["help"]
    if a[0] == "schema":
        run_file("01-schema.sql")
    elif a[0] == "load":
        load(float(a[1]) if len(a) > 1 else 3)
    elif a[0] == "counts":
        counts()
    elif a[0] == "cleanup":
        run_file("99-cleanup.sql")
    elif a[0] == "sql":
        print(ch(" ".join(a[1:]) + " FORMAT PrettyCompactMonoBlock"))
    else:
        print(__doc__)
