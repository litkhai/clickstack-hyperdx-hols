#!/usr/bin/env python3
"""Write Cloud SQL for MySQL log files the way a Cloud Logging sink to Cloud Storage lays them out.

  gen_cloudsql_logs.py <out_dir> --hours 3 [--end 2026-12-03T18:00:00Z] [--seed 7]
  gen_cloudsql_logs.py <out_dir> --hour 2026-12-03T18:00:00Z            one more hour (S0 shards)
  gen_cloudsql_logs.py <out_dir> --addendum 2026-12-03T16:00:00Z        a late _A0 shard for an earlier hour

Shapes come from Google's documentation, not from a live instance (see README, "Where the shapes
come from"). Layout: <LOG_ID>/YYYY/MM/DD/HH:00:00_HH:59:59_S0.json, one LogEntry per line.

Four logs:
  cloudaudit.googleapis.com/data_access       database audit (cloudsql_mysql_audit), protoPayload
  cloudsql.googleapis.com/mysql-general.log   general log, textPayload
  cloudsql.googleapis.com/mysql-slow.log      slow query log, one entry per slow query (textPayload)
  cloudsql.googleapis.com/mysql.err           error log, textPayload
"""
import argparse
import datetime as dt
import json
import pathlib
import random
import uuid

PROJECT = "demo-project"
REGION = "us-east1"
INSTANCE = "shop-mysql"
DATABASE_ID = f"{PROJECT}:{INSTANCE}"

USERS = {  # user: (client ip, weight)
    "app": ("10.20.0.11", 70),
    "batch": ("10.20.0.31", 10),
    "analyst": ("10.20.1.7", 8),
    "support": ("10.20.2.4", 8),
    "admin": ("10.20.9.2", 4),
}
TABLES = ["orders", "order_items", "payments", "users", "products", "coupons"]


def resource():
    return {"type": "cloudsql_database",
            "labels": {"database_id": DATABASE_ID, "project_id": PROJECT, "region": REGION}}


def log_name(log_id):
    return f"projects/{PROJECT}/logs/{log_id.replace('/', '%2F')}"


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


def entry(log_id, t, severity, **payload):
    e = {"insertId": uuid.uuid4().hex[:16], "logName": log_name(log_id), "resource": resource(),
         "timestamp": iso(t), "receiveTimestamp": iso(t + dt.timedelta(milliseconds=random.randint(80, 900))),
         "severity": severity}
    e.update(payload)
    return e


def statement(user, rnd):
    """(cmd, sql, table). cmd is the audit plugin's lower-case command name."""
    if user == "app":
        op = rnd.choices(["select", "insert", "update", "delete"], [60, 22, 15, 3])[0]
    elif user == "batch":
        op = rnd.choices(["update", "insert", "delete"], [60, 30, 10])[0]
    elif user == "analyst":
        op = "select"
    elif user == "support":
        op = rnd.choices(["select", "update", "delete"], [70, 25, 5])[0]
    else:
        op = rnd.choices(["select", "alter_table", "grant", "drop_table"], [70, 15, 10, 5])[0]
    tb = rnd.choice(TABLES)
    i = rnd.randint(1, 900000)
    sql = {
        "select": f"SELECT * FROM {tb} WHERE id = {i}",
        "insert": f"INSERT INTO {tb} (id, created_at) VALUES ({i}, NOW())",
        "update": f"UPDATE {tb} SET updated_at = NOW() WHERE id = {i}",
        "delete": f"DELETE FROM {tb} WHERE id = {i}",
        "alter_table": f"ALTER TABLE {tb} ADD INDEX idx_created_at (created_at)",
        "grant": "GRANT SELECT ON shop.* TO 'analyst'@'%'",
        "drop_table": "DROP TABLE tmp_report_2026",
    }[op]
    if op == "drop_table":
        tb = "tmp_report_2026"
    if user == "analyst":
        sql = f"SELECT status, COUNT(*) FROM {tb} GROUP BY status"
    if op == "grant":
        tb = ""
    return op, sql, tb


def hour_entries(h0, rnd, per_hour=600):
    """All entries of one hour, by log id."""
    out = {k: [] for k in ("cloudaudit.googleapis.com/data_access", "cloudsql.googleapis.com/mysql-general.log",
                           "cloudsql.googleapis.com/mysql-slow.log", "cloudsql.googleapis.com/mysql.err")}
    names, weights = zip(*[(u, w) for u, (_, w) in USERS.items()])
    for _ in range(per_hour):
        t = h0 + dt.timedelta(seconds=rnd.uniform(0, 3599.9))
        user = rnd.choices(names, weights)[0]
        ip = USERS[user][0]
        thread = rnd.randint(40, 400)
        cmd, sql, tb = statement(user, rnd)
        denied = user == "support" and cmd in ("update", "delete") and rnd.random() < 0.5
        err = "1142" if denied else "0"
        # database audit entry (field names: see README; only request.query and request.ip are in Google's docs)
        out["cloudaudit.googleapis.com/data_access"].append(entry(
            "cloudaudit.googleapis.com/data_access", t, "INFO",
            protoPayload={
                "@type": "type.googleapis.com/google.cloud.audit.AuditLog",
                "serviceName": "cloudsql.googleapis.com",
                "methodName": "cloudsql.instances.query",
                "resourceName": f"instances/{INSTANCE}",
                "request": {"@type": "type.googleapis.com/google.cloud.sql.audit.v1.MysqlAuditEntry",
                            "msgType": "activity", "status": "unsuccessful" if denied else "successful",
                            "date": iso(t), "threadId": str(thread), "queryId": str(rnd.randint(1, 10**7)),
                            "user": f"{user}[{user}] @  [{ip}]", "privUser": user, "ip": ip, "host": "",
                            "errCode": err, "cmd": cmd, "db": "shop", "query": sql}}))
        # general log: "Time Id Command Argument" (MySQL general query log, log_output=FILE)
        out["cloudsql.googleapis.com/mysql-general.log"].append(entry(
            "cloudsql.googleapis.com/mysql-general.log", t, "INFO",
            textPayload=f"{iso(t)}\t{thread:>6} Query\t{sql}"))
        if rnd.random() < 0.04:
            out["cloudsql.googleapis.com/mysql-general.log"].append(entry(
                "cloudsql.googleapis.com/mysql-general.log", t - dt.timedelta(milliseconds=3), "INFO",
                textPayload=f"{iso(t)}\t{thread:>6} Connect\t{user}@{ip} on shop using SSL/TLS"))
        if denied:
            out["cloudsql.googleapis.com/mysql.err"].append(entry(
                "cloudsql.googleapis.com/mysql.err", t, "WARNING",
                textPayload=(f"{iso(t)} {thread} [Note] [MY-010926] [Server] Access denied for user "
                             f"'{user}'@'{ip}' to table '{tb}'")))
        # slow log: analyst aggregates and some batch updates
        slow = (user == "analyst" and rnd.random() < 0.6) or (user == "batch" and rnd.random() < 0.2)
        if slow:
            qt = round(rnd.uniform(1.2, 14.0), 6)
            rows = rnd.randint(200000, 4000000)
            out["cloudsql.googleapis.com/mysql-slow.log"].append(entry(
                "cloudsql.googleapis.com/mysql-slow.log", t, "INFO",
                textPayload=(f"# Time: {iso(t)}\n# User@Host: {user}[{user}] @  [{ip}]  Id: {thread:>6}\n"
                             f"# Query_time: {qt:.6f}  Lock_time: 0.000012 Rows_sent: {rnd.randint(1, 50)}  "
                             f"Rows_examined: {rows}\nSET timestamp={int(t.timestamp())};\n{sql};")))
    # a few server errors per hour
    for _ in range(rnd.randint(2, 5)):
        t = h0 + dt.timedelta(seconds=rnd.uniform(0, 3599.9))
        msg = rnd.choice([
            "[Warning] [MY-010055] [Server] IP address '10.20.7.15' could not be resolved: Name or service not known",
            "[Note] [MY-012468] [InnoDB] Transactions deadlock detected, dumping detailed information.",
            "[Warning] [MY-010914] [Server] Aborted connection 233 to db: 'shop' user: 'app' host: '10.20.0.11' "
            "(Got an error reading communication packets).",
            "[ERROR] [MY-013183] [InnoDB] Assertion failure: dict0dict.cc:1886 thread 140236125062912",
        ])
        sev = "ERROR" if "[ERROR]" in msg else "WARNING"
        out["cloudsql.googleapis.com/mysql.err"].append(entry(
            "cloudsql.googleapis.com/mysql.err", t, sev, textPayload=f"{iso(t)} 0 {msg}"))
    for v in out.values():
        v.sort(key=lambda e: e["timestamp"])
    return out


def write_hour(root, h0, rnd, shard="S0", only=None):
    h1 = h0 + dt.timedelta(minutes=59, seconds=59)
    written = []
    for log_id, rows in hour_entries(h0, rnd).items():
        if only and log_id not in only:
            continue
        if not rows:
            continue
        d = root / log_id / h0.strftime("%Y/%m/%d")
        d.mkdir(parents=True, exist_ok=True)
        name = f"{h0:%H:%M:%S}_{h1:%H:%M:%S}_{shard}.json"
        p = d / name
        p.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))
        written.append((str(p.relative_to(root)), len(rows)))
    return written


def parse_hour(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).replace(minute=0, second=0, microsecond=0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--hours", type=int)
    ap.add_argument("--end", help="end of the last full hour, UTC (default: this hour)")
    ap.add_argument("--hour", help="write one hour of S0 shards")
    ap.add_argument("--addendum", help="write an _A0 shard (audit + general) for this earlier hour")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    root = pathlib.Path(a.out)
    rnd = random.Random(a.seed)
    random.seed(a.seed)
    files = []
    if a.hours:
        end = parse_hour(a.end) if a.end else dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)
        for k in range(a.hours, 0, -1):
            files += write_hour(root, end - dt.timedelta(hours=k), rnd)
    if a.hour:
        files += write_hour(root, parse_hour(a.hour), rnd)
    if a.addendum:
        ts = int(dt.datetime.now(dt.timezone.utc).timestamp())
        files += write_hour(root, parse_hour(a.addendum), rnd, shard=f"A0:{ts}",
                            only={"cloudaudit.googleapis.com/data_access", "cloudsql.googleapis.com/mysql-general.log"})
    for f, n in files:
        print(f"{n:6d}  {f}")


if __name__ == "__main__":
    main()
