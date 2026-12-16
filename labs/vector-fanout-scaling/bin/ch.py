#!/usr/bin/env python3
"""Run SQL against ClickHouse over the HTTP interface (stdlib only), so the lab needs no clickhouse client.

  ch.py [--sub KEY=VAL]... [--setting k=v]... [--format F] [--section NAME] [--keep-going] (-q SQL | FILE)

Endpoint: CH_URL (http or https), else https://$CH_HOST:8443. Credentials: CH_USER, CH_PASSWORD from the
environment only. {KEY} in the SQL is replaced by VAL. FILE is split into statements on a ';' that ends a line;
--section NAME keeps only the text after a line '-- @NAME' up to the next '-- @' line.
"""
import argparse, base64, os, re, sys, urllib.error, urllib.parse, urllib.request


def endpoint():
    url = os.environ.get("CH_URL") or "https://%s:8443" % os.environ["CH_HOST"]
    return url.rstrip("/") + "/"


def run(sql, settings, fmt):
    q = dict(settings)
    if fmt:
        q["default_format"] = fmt
    req = urllib.request.Request(endpoint() + "?" + urllib.parse.urlencode(q), data=sql.encode())
    cred = "%s:%s" % (os.environ.get("CH_USER", "default"), os.environ.get("CH_PASSWORD", ""))
    req.add_header("Authorization", "Basic " + base64.b64encode(cred.encode()).decode())
    with urllib.request.urlopen(req, timeout=290) as r:
        return r.read().decode()


def statements(text):
    text = "\n".join(l for l in text.split("\n") if not l.lstrip().startswith("--"))
    return [s.strip() for s in re.split(r";[ \t]*(?:\n|$)", text) if s.strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file", nargs="?")
    ap.add_argument("-q")
    ap.add_argument("--sub", action="append", default=[])
    ap.add_argument("--setting", action="append", default=[])
    ap.add_argument("--format", default="PrettyCompactMonoBlock")
    ap.add_argument("--section")
    ap.add_argument("--keep-going", action="store_true")
    a = ap.parse_args()
    text = a.q if a.q is not None else open(a.file).read()
    if a.section:
        m = re.search(r"^-- @%s\b.*?\n(.*?)(?=^-- @|\Z)" % re.escape(a.section), text, re.S | re.M)
        if not m:
            sys.exit("section %s not found" % a.section)
        text = m.group(1)
    for kv in a.sub:
        k, v = kv.split("=", 1)
        text = text.replace("{%s}" % k, v)
    left = re.findall(r"\{[A-Z_]+\}", text)
    if left:
        sys.exit("unreplaced placeholders: %s" % sorted(set(left)))
    settings = [tuple(s.split("=", 1)) for s in a.setting]
    rc = 0
    for st in statements(text):
        try:
            out = run(st, settings, a.format)
            if out.strip():
                print(out, end="" if out.endswith("\n") else "\n")
        except urllib.error.HTTPError as e:
            print("ERROR %s: %s" % (e.code, e.read().decode()[:400].strip()), file=sys.stderr)
            rc = 1
            if not a.keep_going:
                sys.exit(1)
    sys.exit(rc)


main()
