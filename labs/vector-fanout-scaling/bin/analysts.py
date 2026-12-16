#!/usr/bin/env python3
"""labs/vector-fanout-scaling — many analysts at once: N threads each run the read queries of sql/04_queries.sql in
a random order over the given windows for a fixed time, with a pause between queries. Stdlib only.

  analysts.py --run NAME --users N --secs S [--windows 7d,30d] [--think 2]

Each query carries log_comment 'conc:<run>:<query>:<window>' and use_query_cache=0, so query_log can tell the runs
apart. Prints the client-side latency per window (p50, p95, max), queries per second and errors. Endpoint and
credentials as bin/ch.py: CH_URL or CH_HOST, CH_USER, CH_PASSWORD from the environment only.
"""
import argparse, base64, os, random, re, threading, time, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WINDOWS = {"1h": ("1 HOUR", 3600), "24h": ("24 HOUR", 86400), "7d": ("7 DAY", 604800), "30d": ("30 DAY", 2592000)}


def endpoint():
    url = os.environ.get("CH_URL") or "https://%s:8443" % os.environ["CH_HOST"]
    return url.rstrip("/") + "/"


def run(sql, settings):
    req = urllib.request.Request(endpoint() + "?" + urllib.parse.urlencode(settings), data=sql.encode())
    cred = "%s:%s" % (os.environ.get("CH_USER", "default"), os.environ.get("CH_PASSWORD", ""))
    req.add_header("Authorization", "Basic " + base64.b64encode(cred.encode()).decode())
    with urllib.request.urlopen(req, timeout=290) as r:
        r.read()


def sections(path):
    text = open(path).read()
    out = {}
    for name in ("q1", "q2", "q3", "q4", "q5"):
        m = re.search(r"^-- @%s\b.*?\n(.*?)(?=^-- @|\Z)" % name, text, re.S | re.M)
        body = "\n".join(l for l in m.group(1).split("\n") if not l.lstrip().startswith("--"))
        out[name] = body.strip().rstrip(";")
    return out


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))] if xs else float("nan")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--users", type=int, required=True)
    ap.add_argument("--secs", type=int, required=True)
    ap.add_argument("--windows", default="7d,30d")
    ap.add_argument("--think", type=float, default=2.0, help="seconds each analyst waits between queries")
    a = ap.parse_args()
    queries = sections(os.path.join(HERE, "sql", "04_queries.sql"))
    wins = a.windows.split(",")
    lat = {w: [] for w in wins}
    errors = []
    lock = threading.Lock()
    deadline = time.time() + a.secs

    def analyst(i):
        rnd = random.Random(i)
        time.sleep(rnd.uniform(0, a.think))  # stagger the start
        while time.time() < deadline:
            name, w = rnd.choice(sorted(queries)), rnd.choice(wins)
            interval, secs = WINDOWS[w]
            sql = queries[name].replace("{WINDOW}", interval).replace("{BUCKET}", str(secs // 60)) + " FORMAT Null"
            t0 = time.time()
            try:
                run(sql, {"use_query_cache": 0, "log_comment": "conc:%s:%s:%s" % (a.run, name, w)})
                with lock:
                    lat[w].append(time.time() - t0)
            except (urllib.error.URLError, OSError) as e:
                with lock:
                    errors.append("%s %s: %s" % (name, w, str(e)[:120]))
            time.sleep(a.think)

    t_start = time.time()
    print("run %s: %d analysts, %d s, windows %s, think %.1f s, start %s UTC" % (
        a.run, a.users, a.secs, a.windows, a.think, time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(t_start))))
    threads = [threading.Thread(target=analyst, args=(i,)) for i in range(a.users)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    took = time.time() - t_start
    done = sum(len(v) for v in lat.values())
    print("end %s UTC, %d queries in %.0f s = %.2f queries/s, errors %d" % (
        time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), done, took, done / took, len(errors)))
    print("| window | queries | p50 s | p95 s | max s |")
    print("|---|---|---|---|---|")
    for w in wins:
        xs = lat[w]
        print("| %s | %d | %.2f | %.2f | %.2f |" % (w, len(xs), pct(xs, 50), pct(xs, 95), max(xs) if xs else float("nan")))
    for e in errors[:5]:
        print("error:", e)


if __name__ == "__main__":
    main()
