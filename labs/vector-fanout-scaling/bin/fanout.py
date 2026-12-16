#!/usr/bin/env python3
"""Many small senders into ClickHouse: each sender is a thread that, every --flush-s, POSTs its share of rows to
both tables as INSERT ... FORMAT JSONEachRow (gzip). Python 3 standard library only. Sample data, invented.

Endpoint: CH_URL (http allowed, for local), else https://$CH_HOST:8443. Credentials: CH_USER, CH_PASSWORD (env only).
Each flush sends at least one row per table, so inserts/s stays senders*2/flush-s even at tiny rates; the achieved
rows/s printed at the end shows what that did to the rate.
"""
import argparse, base64, gzip, http.client, json, os, random, sys, threading, time, urllib.parse
from datetime import datetime, timezone

SERVICES = ["api", "auth", "orders", "checkout", "search", "billing", "profile", "inventory"]
APIS = ["api", "auth", "orders", "checkout", "search", "billing", "profile", "inventory", "upload", "notify"]
METHODS = ["GET"] * 8 + ["POST"] * 3 + ["PUT", "DELETE"]
AGENTS = ["Mozilla/5.0 (Linux; Android 14) Mobile", "Mozilla/5.0 (iPhone; CPU iOS 17) Mobile", "Mozilla/5.0 (Windows NT 10.0) Desktop",
          "Mozilla/5.0 (Macintosh) Desktop", "okhttp/4.12", "sample-client/2.3", "sample-client/2.4", "curl/8.5"]
COUNTRIES = ["KR", "US", "JP", "DE", "BR", "IN", "GB", "FR", "ID", "MX"]
WORDS = ("cache miss retry upstream session token refresh queue depth limit exceeded handler started finished "
         "connection pool timeout slow query fallback route resolved payload decoded index shard lookup").split()
RARE = "quokka"  # one app row in 50,000 carries this word, for the token-search query


def now_str(ns):
    t = time.time()
    s = datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    return s + (".%09d" % int((t % 1) * 1e9) if ns else ".%03d" % int((t % 1) * 1e3))


def hexs(r, n):
    return "%0*x" % (n, r.getrandbits(4 * n))


def access_row(r):
    api = r.choice(APIS)
    st = r.choices([200, 201, 204, 301, 304, 400, 401, 404, 429, 500, 502, 503], [70, 3, 4, 2, 6, 3, 2, 4, 1, 3, 1, 1])[0]
    rt = round(r.lognormvariate(-3.5, 0.9), 3)
    return {"Timestamp": now_str(False), "Cluster": "cluster-a", "Gateway": r.choice(["external", "internal"]),
            "Api": api, "Method": r.choice(METHODS), "Path": "/v1/%s/%d" % (api, r.randrange(1000)),
            "Status": st, "BytesSent": int(r.lognormvariate(6.5, 1.2)), "Host": "gw.example.test",
            "UserAgent": r.choice(AGENTS), "Country": r.choice(COUNTRIES),
            "UpstreamConnectTime": round(rt * 0.02, 3), "UpstreamHeaderTime": round(rt * 0.8, 3),
            "UpstreamResponseTime": round(rt * 0.9, 3), "RequestTime": rt,
            "Pod": "gw-%d" % r.randrange(20), "Node": "node-%d" % r.randrange(8)}


def app_row(r, body_words):
    svc = r.choice(SERVICES)
    sev = r.choices(["INFO", "WARN", "ERROR", "DEBUG"], [70, 15, 5, 10])[0]
    words = " ".join(r.choice(WORDS) for _ in range(6))
    if r.randrange(50000) == 0:
        words += " " + RARE
    body = json.dumps({"level": sev.lower(), "msg": words, "trace_id": hexs(r, 32), "span_id": hexs(r, 16),
                       "user": hexs(r, 24), "detail": " ".join(hexs(r, r.randrange(4, 9)) for _ in range(body_words))})
    return {"Timestamp": now_str(True), "Cluster": "cluster-a", "Namespace": "prod", "Pod": "%s-%d" % (svc, r.randrange(30)),
            "ServiceName": svc, "SeverityText": sev, "Format": "json", "Body": body,
            "LogAttributes": {"tenant": "tenant-%03d" % r.randrange(500), "region": r.choice(["a", "b", "c"]),
                              "request_id": hexs(r, 16)}}


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.rows = 0
        self.inserts = 0
        self.errors = {}

    def ok(self, n):
        with self.lock:
            self.rows += n
            self.inserts += 1

    def err(self, msg):
        with self.lock:
            self.errors[msg] = self.errors.get(msg, 0) + 1


def sender(i, a, conn_args, auth, stats, stop_at):
    r = random.Random(a.seed * 1000 + i)
    scheme, host, port = conn_args
    mk = (lambda: http.client.HTTPSConnection(host, port, timeout=60)) if scheme == "https" else \
         (lambda: http.client.HTTPConnection(host, port, timeout=60))
    conn = mk()
    per_flush = a.rows_per_s * a.flush_s / a.senders
    carry = {"access_logs": 0.0, "app_logs": 0.0}
    share = {"access_logs": 1 - a.app_share, "app_logs": a.app_share}
    nxt = time.time() + r.random() * a.flush_s  # spread the senders over the flush interval
    while nxt < stop_at:
        time.sleep(max(0, nxt - time.time()))
        nxt += a.flush_s
        for table in ("access_logs", "app_logs"):
            carry[table] += per_flush * share[table]
            n = max(1, int(carry[table]))
            carry[table] -= n
            rows = [access_row(r) if table == "access_logs" else app_row(r, a.body_words) for _ in range(n)]
            body = gzip.compress("\n".join(json.dumps(x) for x in rows).encode(), 1)
            q = {"query": "INSERT INTO %s.%s FORMAT JSONEachRow" % (a.db, table), "async_insert": a.async_,
                 "wait_for_async_insert": 1, "log_comment": "fanout:" + a.run_id}
            try:
                conn.request("POST", "/?" + urllib.parse.urlencode(q), body,
                             {"Content-Encoding": "gzip", "Authorization": auth})
                resp = conn.getresponse()
                data = resp.read()
                if resp.status == 200:
                    stats.ok(n)
                else:
                    stats.err("HTTP %d %s" % (resp.status, data[:120].decode(errors="replace").strip()))
            except Exception as e:  # reconnect and carry on; the error is counted
                stats.err(type(e).__name__ + " " + str(e)[:80])
                conn.close()
                conn = mk()


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--rows-per-s", type=float, default=1100)
    p.add_argument("--senders", type=int, default=17)
    p.add_argument("--flush-s", type=float, default=2)
    p.add_argument("--seconds", type=float, default=60)
    p.add_argument("--app-share", type=float, default=0.06)
    p.add_argument("--async", dest="async_", type=int, choices=[0, 1], default=1)
    p.add_argument("--db", default="fanout")
    p.add_argument("--run-id", default=time.strftime("%Y%m%dT%H%M%S", time.gmtime()))
    p.add_argument("--body-words", type=int, default=170, help="random hex words in an app body (sets its compressed size)")
    p.add_argument("--seed", type=int, default=1)
    a = p.parse_args()
    url = urllib.parse.urlparse(os.environ.get("CH_URL") or "https://%s:8443" % os.environ["CH_HOST"])
    conn_args = (url.scheme, url.hostname, url.port or (443 if url.scheme == "https" else 80))
    cred = "%s:%s" % (os.environ.get("CH_USER", "default"), os.environ.get("CH_PASSWORD", ""))
    auth = "Basic " + base64.b64encode(cred.encode()).decode()
    stats = Stats()
    t0 = time.time()
    stop_at = t0 + a.seconds
    ts = [threading.Thread(target=sender, args=(i, a, conn_args, auth, stats, stop_at)) for i in range(a.senders)]
    print("run %s: %g rows/s target, %d senders every %g s, app share %g, async_insert=%d, %g s" %
          (a.run_id, a.rows_per_s, a.senders, a.flush_s, a.app_share, a.async_, a.seconds), flush=True)
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    el = time.time() - t0
    print("achieved %.0f rows/s, %.2f inserts/s (%d inserts, %d rows in %.1f s); target inserts/s %.2f" %
          (stats.rows / el, stats.inserts / el, stats.inserts, stats.rows, el, a.senders * 2 / a.flush_s))
    n_err = sum(stats.errors.values())
    print("HTTP/connection errors: %d" % n_err)
    for m, c in sorted(stats.errors.items(), key=lambda x: -x[1])[:5]:
        print("  %d x %s" % (c, m))
    sys.exit(1 if n_err else 0)


main()
