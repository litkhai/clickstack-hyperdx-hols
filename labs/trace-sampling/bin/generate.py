#!/usr/bin/env python3
"""Send a small shop's traces to the gateway in real time: a span leaves when it ends, the root last.
The content is fixed by --seed, so the counts it prints are the ground truth for sql/02-results.sql.

  web -> api -> auth, catalog, cart, payment (each with a database call), and 14 rarely called partners

About 1 % of the traces have an error in `payment`, `catalog` or `cart`. In half of them `api` handles it (a
fallback), so only the call and the callee are marked and the request itself succeeds. About 0.5 % take 3-6 s. Standard library only."""
import argparse, collections, http.client, json, random, threading, time, queue, sys

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=28318)
ap.add_argument("--seconds", type=int, default=60)
ap.add_argument("--rate", type=int, default=500, help="traces per second")
ap.add_argument("--seed", type=int, default=7)
a = ap.parse_args()
rng = random.Random(a.seed)
SERVER, CLIENT = 2, 3
PARTNERS = [f"partner-{i:02d}" for i in range(1, 15)]


def trace(start, partner):
    """Spans of one trace as (end, service, otlp span). Times in seconds."""
    tid, out = f"{rng.getrandbits(128):032x}", []
    slow, fail = rng.random() < 0.005, rng.random() < 0.01
    route = rng.choices(["GET /products", "GET /cart", "POST /checkout"], [70, 20, 10])[0]
    leaves = {"GET /products": ["auth", "catalog"], "GET /cart": ["auth", "cart"],
              "POST /checkout": ["auth", "cart", "payment"]}[route] + ([partner] if partner else [])
    bad = "payment" if route == "POST /checkout" else leaves[1]
    handled = rng.random() < 0.5

    def span(svc, name, kind, t0, t1, parent, err=False):
        sid = f"{rng.getrandbits(64):016x}"
        out.append((t1, svc, {"traceId": tid, "spanId": sid, "parentSpanId": parent, "name": name, "kind": kind,
                              "startTimeUnixNano": str(int(t0 * 1e9)), "endTimeUnixNano": str(int(t1 * 1e9)),
                              "attributes": [{"key": "http.route", "value": {"stringValue": route}},
                                             {"key": "user.id", "value": {"stringValue": f"u{rng.randrange(100000)}"}}],
                              "status": {"code": 2, "message": "upstream error"} if err else {}}))
        return sid

    t, calls, failed = start + 0.004, [], fail and not handled
    for leaf in leaves:
        d = rng.lognormvariate(-4.0, 0.6)                    # median 18 ms
        if slow and leaf == leaves[1]: d = rng.uniform(3, 6)
        calls.append((leaf, t, t + d)); t += d + 0.001
    end = t + 0.003
    root = span("web", route, SERVER, start, end + 0.004, "", failed)
    c = span("web", "HTTP api", CLIENT, start + 0.001, end + 0.002, root, failed)
    s = span("api", route, SERVER, start + 0.002, end, c, failed)
    for leaf, t0, t1 in calls:
        e = fail and leaf == bad
        cc = span("api", f"HTTP {leaf}", CLIENT, t0, t1, s, e)
        ss = span(leaf, f"{leaf} handler", SERVER, t0 + 0.0005, t1 - 0.0005, cc, e)
        if not leaf.startswith("partner"):
            span(leaf, "SELECT", CLIENT, t0 + 0.001, t1 - 0.001, ss)
    n = {"key": "lab.trace_spans", "value": {"intValue": str(len(out))}}
    for _, _, sp in out: sp["attributes"].append(n)
    return out, fail, fail and handled, end + 0.004 - start > 1


# Plan the whole run first, so that sending is only I/O.
t0, total = time.time() + 3 + a.rate * a.seconds / 12000, a.rate * a.seconds
rare = dict(zip(rng.sample(range(total), len(PARTNERS) * 8), PARTNERS * 8))    # 8 traces per partner
slices, stats = collections.defaultdict(lambda: collections.defaultdict(list)), collections.Counter()
for i in range(total):
    spans, failed, handled, slow = trace(t0 + i / a.rate, rare.get(i))
    stats.update(traces=1, spans=len(spans), error_traces=failed, handled_errors=handled, slow_traces=slow)
    for end, svc, sp in spans: slices[int((end - t0) / 0.2) + 1][svc].append(sp)
bodies = [(k, json.dumps({"resourceSpans": [
    {"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": svc}}]},
     "scopeSpans": [{"scope": {"name": "lab"}, "spans": sps}]} for svc, sps in by.items()]}).encode())
    for k, by in sorted(slices.items())]

q, late, errors = queue.Queue(), [0.0], []
def send():
    conn = http.client.HTTPConnection("127.0.0.1", a.port, timeout=30)
    while (b := q.get()) is not None:
        conn.request("POST", "/v1/traces", b, {"Content-Type": "application/json"})
        r = conn.getresponse(); text = r.read()
        if r.status != 200 or b"rejected" in text: errors.append((r.status, text[:200]))
ths = [threading.Thread(target=send) for _ in range(4)]
if time.time() > t0: sys.exit("planning took longer than the lead time; lower --rate")
for t in ths: t.start()
for k, b in bodies:
    wait = t0 + k * 0.2 - time.time()
    if wait > 0: time.sleep(wait)
    late[0] = max(late[0], -wait); q.put(b)
for _ in ths: q.put(None)
for t in ths: t.join()
if errors: sys.exit(f"{len(errors)} requests failed, first: {errors[0]}")
print(json.dumps({**stats, "partners": len(PARTNERS), "max_send_delay_s": round(late[0], 2)}))
