#!/usr/bin/env python3
"""labs/wide-json-search — run the labs/attribute-filters queries (Q1-Q4, 20 terms each) on every JSON layout
and the two Map controls, in the SQL forms HyperDX renders (lucene = unquoted field:term, quoted = field:"term").

Needs CH_HOST, CH_USER, CH_PASSWORD in the environment and `clickhouse` on PATH.
Each (query, layout, form) runs in ONE client session (one replica, so one cache):
  cold  - filesystem, uncompressed, query-condition and text-index caches off
  warm1 - normal settings (the warm-up)
  warm2, warm3 - normal settings, query-condition cache off
Every statement runs with max_threads = 4.
Every statement carries log_comment 'wjs:q:<run_id>:<query>:<layout>:<form>:<phase>' for sql/04_results.sql.

Usage: bin/run_queries.py [--run-id ID] [--only Q1,Q3] [--layouts j_default,b_kv] [--forms quoted] [--print]
"""
import argparse, json, os, subprocess, sys, time

DB = "wide_json_lab"
LAYOUTS = ["b_kv", "b_items", "j_default", "j_typed", "j_map_shared", "j_index"]
FORMS = ["lucene", "quoted"]
TYPED = {  # j_typed: paths with a type hint
    "event.name", "result", "platform", "region", "app.version", "game.title",
    "server.id", "http.status_code", "user.id", "session.id",
}
TIME = "Timestamp >= '2026-12-12 00:00:00' AND Timestamp < '2026-12-13 00:00:00'"
COLD = ("enable_filesystem_cache = 0, use_uncompressed_cache = 0, use_query_condition_cache = 0, "
        "use_text_index_tokens_cache = 0, use_text_index_header_cache = 0, use_text_index_postings_cache = 0")
WARM = "use_query_condition_cache = 0"
THREADS = "max_threads = 4"  # every statement: a fixed thread count, so timings do not follow the replica size


def ch(sql, fmt="TSV"):
    cmd = ["clickhouse", "client", "--host", os.environ["CH_HOST"], "--secure",
           "--user", os.environ["CH_USER"], "--password", os.environ["CH_PASSWORD"],
           "--format", fmt, "--multiquery"]
    p = subprocess.run(cmd, input=sql, capture_output=True, text=True)
    err = "\n".join(l for l in p.stderr.splitlines() if "azure_validate_etag_on_read" not in l)
    if p.returncode != 0:
        raise RuntimeError(err[:2000])
    return p.stdout


def q(s):
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def like(s):
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ---- one term: (key, value) or (key, '*') for existence --------------------------------------------
def json_path(key):
    return "LogAttributes." + ".".join(f"`{p}`" for p in key.split("."))


def term_sql(layout, form, key, value):
    if layout.startswith("j_"):
        path = json_path(key)
        typed = layout == "j_typed" and key in TYPED
        if value == "*":
            if layout == "j_index":
                return f"(has(JSONAllPaths(LogAttributes), {q(key)}))"
            return f"({path} IS NOT NULL)"
        val = path if typed else f"{path}::String"
        if form == "lucene":
            t = f"({val} ILIKE {q('%' + like(value) + '%')})"
        else:
            t = f"({val} = {q(value)})"
        if layout == "j_index" and form == "quoted":
            # every token of the value must appear somewhere in the document (prunes granules), then the exact path check
            t = f"({val} = {q(value)} AND indexHint(hasAllTokens(toJSONString(LogAttributes), {q(value)})))"
        return t
    hint = f"indexHint(mapContains(LogAttributes, {q(key)}))"
    col = f"LogAttributes[{q(key)}]"
    if value == "*":
        return f"(notEmpty({col}) = 1 AND {hint})"
    if form == "lucene":
        return f"({col} ILIKE {q('%' + like(value) + '%')} AND {hint})"
    if layout == "b_items":
        return f"(has(LogAttributeItems, concat({q(key)}, '=', {q(value)})))"
    return f"({col} = {q(value)} AND {hint})"


def where_sql(layout, form, groups):
    """groups: list of OR-groups, each a list of (key, value); groups are ANDed."""
    parts = []
    for g in groups:
        terms = [term_sql(layout, form, k, v) for k, v in g]
        parts.append(terms[0] if len(terms) == 1 else "(" + " OR ".join(terms) + ")")
    return " AND ".join(parts)


def n_terms(groups):
    return sum(len(g) for g in groups)


# ---- the four queries ----------------------------------------------------------------------------
def build_queries():
    Q = {}
    # Q1: every value is common; only the combination is selective.
    Q["Q1"] = [
        [("event.name", "purchase")],
        [("result", "fail"), ("result", "timeout")],
        [("platform", "ios"), ("platform", "android")],
        [("region", "kr"), ("region", "jp")],
        [("app.version", "4.5.3"), ("app.version", "4.5.4")],
        [("http.status_code", "400"), ("http.status_code", "500")],
        [("payload.purchase.f5", "gem"), ("payload.purchase.f5", "gold")],
        [("payload.purchase.f3", "true")],
        [("payload.purchase.f6", "0"), ("payload.purchase.f6", "1")],
        [("trace.sampled", "true")],
        [("event.category", "match")],
        [("payload.purchase.f1", "*")],
        [("payload.purchase.f4", "*")],
    ]
    # Q2: one rare value (a user id) + 19 terms taken from that user's row.
    row = ch(f"SELECT LogAttributes FROM {DB}.src WHERE LogAttributes['result'] = 'fail' "
             f"ORDER BY cityHash64(Timestamp) LIMIT 1 FORMAT JSONEachRow", fmt="JSONEachRow")
    a = json.loads(row)["LogAttributes"]
    ev = a["event.name"]
    other = {"platform": "pc", "region": "sea", "http.status_code": "201"}
    Q["Q2"] = [
        [("user.id", a["user.id"])],
        [("event.name", ev)],
        [("result", "fail"), ("result", "timeout")],
        [("platform", a["platform"]), ("platform", other["platform"] if a["platform"] != "pc" else "ios")],
        [("region", a["region"]), ("region", other["region"] if a["region"] != "sea" else "kr")],
        [("app.version", a["app.version"])],
        [("http.status_code", a["http.status_code"]),
         ("http.status_code", other["http.status_code"] if a["http.status_code"] != "201" else "200")],
        [("game.title", a["game.title"])],
        [("server.id", a["server.id"])],
        [(f"payload.{ev}.f5", a[f"payload.{ev}.f5"])],
        [(f"payload.{ev}.f3", a[f"payload.{ev}.f3"])],
        [(f"payload.{ev}.f6", a[f"payload.{ev}.f6"])],
        [(f"payload.{ev}.f2", a[f"payload.{ev}.f2"])],
        [(f"payload.{ev}.f1", "*")],
        [("trace.sampled", a["trace.sampled"])],
        [("os.version", a["os.version"])],
    ]
    # Q3: OR-heavy; one medium-rare value (an item id) across five event payloads.
    evs = ["purchase", "refund", "gacha_pull", "item_use", "item_craft"]
    Q["Q3"] = [
        [("event.name", e) for e in evs],
        [(f"payload.{e}.f1", "item_42") for e in evs],
        [("result", "ok"), ("result", "fail"), ("result", "timeout")],
        [("platform", "ios"), ("platform", "android"), ("platform", "pc")],
        [("region", "kr"), ("region", "jp"), ("region", "tw"), ("region", "us")],
    ]
    # Q4: sparse keys — 10 existence terms OR'ed, AND 10 key=value pairs OR'ed (pairs taken from the data).
    rows = ch(f"SELECT k, v FROM (SELECT arrayJoin(arrayFilter(x -> startsWith(x.1, 'ext.'), "
              f"LogAttributes::Array(Tuple(String, String)))) AS kv, kv.1 AS k, kv.2 AS v "
              f"FROM {DB}.src WHERE length(LogAttributes) > 22 ORDER BY cityHash64(Timestamp) LIMIT 10)")
    pairs = [tuple(l.split("\t")) for l in rows.strip().splitlines()]
    Q["Q4"] = [
        [(k, "*") for k, _ in pairs],
        [(k, v) for k, v in pairs],
    ]
    for name, g in Q.items():
        assert n_terms(g) == 20, (name, n_terms(g))
    return Q


def statement(layout, form, groups, tag, settings):
    return (f"SELECT Timestamp, ServiceName, SeverityText, Body, LogAttributes FROM {DB}.{layout}\n"
            f"WHERE {TIME} AND {where_sql(layout, form, groups)}\n"
            f"ORDER BY Timestamp DESC LIMIT 200\n"
            f"SETTINGS log_comment = {q(tag)}, {THREADS}{', ' + settings if settings else ''}\nFORMAT Null;\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=time.strftime("%Y%m%dT%H%M%S"))
    ap.add_argument("--only", default="")
    ap.add_argument("--layouts", default=",".join(LAYOUTS))
    ap.add_argument("--forms", default=",".join(FORMS))
    ap.add_argument("--print", action="store_true", help="print the SQL and exit")
    args = ap.parse_args()
    Q = build_queries()
    names = [n for n in Q if not args.only or n in args.only.split(",")]
    layouts = args.layouts.split(",")
    forms = args.forms.split(",")
    for name in names:
        for layout in layouts:
            for form in forms:
                base = f"wjs:q:{args.run_id}:{name}:{layout}:{form}"
                sql = (statement(layout, form, Q[name], base + ":cold", COLD)
                       + statement(layout, form, Q[name], base + ":warm1", "")
                       + statement(layout, form, Q[name], base + ":warm2", WARM)
                       + statement(layout, form, Q[name], base + ":warm3", WARM))
                if args.print:
                    print(f"-- {base}\n" + statement(layout, form, Q[name], base, ""))
                    continue
                t = time.time()
                try:
                    ch(sql)
                    print(f"{base} ok {time.time() - t:.1f}s", flush=True)
                except RuntimeError as e:
                    print(f"{base} ERROR {str(e).splitlines()[0][:300]}", flush=True)
    print(f"run_id={args.run_id}")


if __name__ == "__main__":
    main()
