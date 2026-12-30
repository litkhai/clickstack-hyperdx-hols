"""Shared helpers: HTTP client, and copies of the tables ClickStack created with one thing changed."""
import os
import re
import statistics
import urllib.error
import urllib.request
import uuid

URL = f"http://127.0.0.1:{os.environ.get('RETENTION_CH_HTTP_PORT', '29123')}/"
AUTH = {"X-ClickHouse-User": "api", "X-ClickHouse-Key": "api"}   # local user shipped in the all-in-one image's users.xml


def ch(sql, **settings):
    """Run one statement, return rows as lists of strings."""
    q = "&".join(f"{k}={v}" for k, v in {"default_format": "TSV", "send_progress_in_http_headers": 0, "wait_end_of_query": 1,
                                         **settings}.items())
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{URL}?{q}", sql.encode(), AUTH), timeout=600) as r:
            return [line.split("\t") for line in r.read().decode().splitlines()]
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{e.read().decode()[:600]}\n-- {sql[:300]}")


CPU = "(ProfileEvents['UserTimeMicroseconds'] + ProfileEvents['SystemTimeMicroseconds']) / 1e6"


def query_id(sql, **settings):
    """Run a statement under its own ID and make sure query_log has it."""
    qid = f"lab-{uuid.uuid4()}"
    ch(sql, query_id=qid, **settings)
    ch("SYSTEM FLUSH LOGS query_log")
    return qid


def query_cpu(sql, **settings):
    """CPU seconds of one statement."""
    return float(ch(f"SELECT {CPU} FROM system.query_log WHERE query_id = '{query_id(sql, **settings)}' AND type = 'QueryFinish'")[0][0])


def clone(source, target, *subs):
    """CREATE target with the DDL ClickStack gave `source`, after regex substitutions. A substitution that matches nothing is an error."""
    ddl = ch(f"SELECT create_table_query FROM system.tables WHERE database = 'default' AND name = '{source}'", default_format="TSVRaw")[0]
    ddl = "\t".join(ddl).replace(f"default.{source}", target, 1)
    for pattern, new in subs:
        ddl, n = re.subn(pattern, new, ddl)
        assert n, f"{pattern!r} not found in {source}"
    ch(f"DROP TABLE IF EXISTS {target} SYNC")
    ch(ddl)


def columns(table):
    return ", ".join(f"`{r[0]}`" for r in ch(f"DESCRIBE {table}") if r[2] == "")


def show(header, rows):
    rows = [[str(c) for c in r] for r in [header, *rows]]
    widths = [max(len(r[i]) for r in rows) for i in range(len(header))]
    for r in rows:
        print("  ".join(c.ljust(w) if i == 0 else c.rjust(w) for i, (c, w) in enumerate(zip(r, widths))))
    print(flush=True)


median = statistics.median
