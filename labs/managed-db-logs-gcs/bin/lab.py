#!/usr/bin/env python3
"""Driver for labs/managed-db-logs-gcs.

  lab.py schema                 create database dblog_lab, raw tables, db_logs, the MV
  lab.py selftest               insert one generated hour straight into raw_any (no ClickPipes), show the parse, truncate
  lab.py bucket                 S3 bucket, SQS queue + DLQ, IAM role for the ClickPipes service role (keyless)
  lab.py upload <dir>           copy generated files to the bucket (aws s3 sync)
  lab.py notify                 bucket → SQS event notification (s3:ObjectCreated:*)
  lab.py pipe-lexi              second ClickPipe, Lexicographical order, into raw_lexi (Cloud API)
  lab.py dashboard              ClickStack dashboard on the log source (Cloud API)
  lab.py counts                 rows per log file in raw_any / raw_lexi, rows per log type in db_logs
  lab.py sql "<query>"
  lab.py cleanup                delete the bucket, queues and role, drop database dblog_lab; delete the ClickPipes, ClickStack source and dashboard

Environment: CH_ENV (default: ../khai-workbench/secrets/clickhouse-seoul.env next to this repository) with
CH_HOST, CH_USER, CH_PASSWORD; AWS_PROFILE for the AWS calls; LAB_BUCKET (default dblog-lab-<suffix> from
.lab-state.json); CH_IAM_ROLE_ARN = the service's IAM role (Cloud console → Settings → Network security
information). Nothing is printed from the credential files.
"""
import base64
import json
import os
import pathlib
import subprocess
import sys
import urllib.parse
import urllib.request
import uuid

LAB = pathlib.Path(__file__).resolve().parent.parent
REPO = LAB.parent.parent
STATE = LAB / ".lab-state.json"
REGION = os.environ.get("AWS_REGION", "ap-northeast-2")
ROLE = "dblog-lab-clickpipes"
TAGS = [{"Key": "lab", "Value": "managed-db-logs-gcs"}]


def env():
    path = pathlib.Path(os.environ.get("CH_ENV", REPO.parent / "khai-workbench/secrets/clickhouse-seoul.env"))
    if not path.exists():  # running from a worktree: walk up to the folder that holds khai-workbench
        for p in LAB.parents:
            if (p / "khai-workbench/secrets/clickhouse-seoul.env").exists():
                path = p / "khai-workbench/secrets/clickhouse-seoul.env"
                break
    out = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def sql(query, data=None, fmt=None):
    e = env()
    params = {"query": query}
    req = urllib.request.Request(f"https://{e['CH_HOST']}:8443/?{urllib.parse.urlencode(params)}",
                                 data=data if data is not None else b"", method="POST")
    tok = base64.b64encode(f"{e['CH_USER']}:{e['CH_PASSWORD']}".encode()).decode()
    req.add_header("Authorization", f"Basic {tok}")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.read().decode()
    except urllib.error.HTTPError as err:
        raise SystemExit(f"ClickHouse error: {err.read().decode()[:600]}")


def run_script(text):
    for stmt in [s.strip() for s in text.split(";\n") if s.strip()]:
        body = "\n".join(l for l in stmt.splitlines() if not l.strip().startswith("--")).strip().rstrip(";")
        if body:
            sql(body)


def state():
    s = json.loads(STATE.read_text()) if STATE.exists() else {}
    if "bucket" not in s:
        s["bucket"] = os.environ.get("LAB_BUCKET") or f"dblog-lab-{uuid.uuid4().hex[:8]}"
        STATE.write_text(json.dumps(s, indent=1))
    return s


def save(s):
    STATE.write_text(json.dumps(s, indent=1))


def aws(*args, capture=True, check=True):
    r = subprocess.run(["aws", "--region", REGION, "--output", "json", *args], text=True,
                       capture_output=capture, check=False)
    if check and r.returncode:
        raise SystemExit(f"aws {' '.join(args[:2])} failed: {r.stderr.strip()[:400]}")
    return json.loads(r.stdout) if capture and r.stdout.strip() else {}


def account():
    return aws("sts", "get-caller-identity")["Account"]


def bucket():
    s = state()
    b, acct = s["bucket"], account()
    role_arn = os.environ.get("CH_IAM_ROLE_ARN") or s.get("ch_role")
    if not role_arn:
        raise SystemExit("set CH_IAM_ROLE_ARN (Cloud console → service → Settings → Network security information)")
    s["ch_role"] = role_arn
    aws("s3api", "create-bucket", "--bucket", b, "--create-bucket-configuration", f"LocationConstraint={REGION}")
    aws("s3api", "put-bucket-tagging", "--bucket", b, "--tagging", json.dumps({"TagSet": TAGS}), capture=False)
    aws("s3api", "put-public-access-block", "--bucket", b, "--public-access-block-configuration",
        "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true", capture=False)
    dlq = aws("sqs", "create-queue", "--queue-name", f"{b}-dlq", "--tags", "lab=managed-db-logs-gcs")["QueueUrl"]
    dlq_arn = aws("sqs", "get-queue-attributes", "--queue-url", dlq, "--attribute-names", "QueueArn")["Attributes"]["QueueArn"]
    q_arn = f"arn:aws:sqs:{REGION}:{acct}:{b}"
    policy = {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Service": "s3.amazonaws.com"}, "Action": "SQS:SendMessage",
        "Resource": q_arn, "Condition": {"ArnLike": {"aws:SourceArn": f"arn:aws:s3:::{b}"},
                                         "StringEquals": {"aws:SourceAccount": acct}}}]}
    attrs = {"Policy": json.dumps(policy),
             "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": "5"})}
    q = aws("sqs", "create-queue", "--queue-name", b, "--attributes", json.dumps(attrs),
            "--tags", "lab=managed-db-logs-gcs")["QueueUrl"]
    trust = {"Version": "2012-10-17", "Statement": [{"Sid": "AllowAssumeRole", "Effect": "Allow",
                                                     "Principal": {"AWS": role_arn}, "Action": "sts:AssumeRole"}]}
    r = aws("iam", "create-role", "--role-name", ROLE, "--assume-role-policy-document", json.dumps(trust),
            "--tags", json.dumps(TAGS))
    inline = {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": ["s3:GetBucketLocation", "s3:ListBucket"], "Resource": f"arn:aws:s3:::{b}"},
        {"Effect": "Allow", "Action": ["s3:Get*", "s3:List*"], "Resource": f"arn:aws:s3:::{b}/*"},
        {"Effect": "Allow", "Action": ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes",
                                       "sqs:ListQueues"], "Resource": q_arn}]}
    aws("iam", "put-role-policy", "--role-name", ROLE, "--policy-name", "read-bucket-and-queue",
        "--policy-document", json.dumps(inline), capture=False)
    s.update({"queue_url": q, "queue_arn": q_arn, "dlq_url": dlq, "role_arn": r["Role"]["Arn"]})
    save(s)
    print(f"bucket {b}, queue {q.rsplit('/', 1)[1]}, role {ROLE} (ARN in .lab-state.json)")


def notify():
    s = state()
    cfg = {"QueueConfigurations": [{"QueueArn": s["queue_arn"], "Events": ["s3:ObjectCreated:*"]}]}
    aws("s3api", "put-bucket-notification-configuration", "--bucket", s["bucket"],
        "--notification-configuration", json.dumps(cfg), capture=False)
    print("bucket → SQS notification set (s3:ObjectCreated:*)")


def upload(d):
    s = state()
    subprocess.run(["aws", "--region", REGION, "s3", "sync", d, f"s3://{s['bucket']}/", "--only-show-errors"],
                   check=True)
    print(f"synced {d} → s3://{s['bucket']}/")


def counts():
    for t in ("raw_any", "raw_lexi"):
        print(f"-- {t}")
        print(sql(f"SELECT _file, count() FROM dblog_lab.{t} GROUP BY _file ORDER BY _file FORMAT PrettyCompactMonoBlock"))
    print("-- db_logs")
    print(sql("SELECT LogType, SeverityText, count() FROM dblog_lab.db_logs GROUP BY ALL ORDER BY 1, 2 "
              "FORMAT PrettyCompactMonoBlock"))


def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        subprocess.run([sys.executable, str(LAB / "bin/gen_cloudsql_logs.py"), d, "--hours", "1"], check=True,
                       stdout=subprocess.DEVNULL)
        for f in sorted(pathlib.Path(d).rglob("*.json")):
            sql("INSERT INTO dblog_lab.raw_any (entry, _file) SELECT entry, "
                f"'{f.relative_to(d)}' FROM input('entry JSON') FORMAT JSONAsObject", data=f.read_bytes())
    print(sql("SELECT LogType, SeverityText, DbOperation, count() c, any(DbUser), any(DbTable), any(Body) "
              "FROM dblog_lab.db_logs GROUP BY ALL ORDER BY LogType, c DESC FORMAT PrettyCompactMonoBlock"))
    sql("TRUNCATE TABLE dblog_lab.raw_any")
    sql("TRUNCATE TABLE dblog_lab.db_logs")


API = "https://api.clickhouse.cloud/v1"
SOURCE = "Cloud SQL MySQL logs"
DASHBOARD = "Cloud SQL MySQL audit"


def cloud(method, path, body=None):
    """ClickHouse Cloud API. CHC_ENV (default ~/.config/khai-harness/secrets/chc-api.env): CHC_KEY, CHC_SECRET."""
    path_env = pathlib.Path(os.path.expanduser(os.environ.get("CHC_ENV", "~/.config/khai-harness/secrets/chc-api.env")))
    kv = {}
    for line in path_env.read_text().splitlines():
        line = line.strip().removeprefix("export ")
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip().strip('"').strip("'")
    tok = base64.b64encode(f"{kv['CHC_KEY']}:{kv['CHC_SECRET']}".encode()).decode()
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None,
                                 method=method, headers={"Authorization": f"Basic {tok}",
                                                         "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
    except urllib.error.HTTPError as err:
        raise SystemExit(f"{method} {path}: HTTP {err.code}: {err.read()[:600].decode(errors='replace')}")
    res = json.loads(raw).get("result", {}) if raw else {}
    return res.get("data", res) if isinstance(res, dict) and "data" in res and len(res) <= 2 else res


def clickstack_base():
    host = env()["CH_HOST"]
    org = cloud("GET", "/organizations")[0]["id"]
    svc = next(s for s in cloud("GET", f"/organizations/{org}/services")
               if any(e.get("host") == host for e in s.get("endpoints", [])))
    return f"/organizations/{org}/services/{svc['id']}/clickstack"


def tile(src, name, y, where, group_by, agg="count", value="", x=0, w=12):
    sel = {"aggFn": agg, "valueExpression": value, "where": where, "whereLanguage": "sql", "alias": name}
    return {"name": name, "x": x, "y": y, "w": w, "h": 4,
            "config": {"displayType": "line", "sourceId": src, "select": [sel], "groupBy": group_by}}


def dashboard():
    """The audit dashboard on the log source made in the UI (step 14 of the step log)."""
    base = clickstack_base()
    src = next(s for s in cloud("GET", base + "/sources") if s.get("name") == SOURCE)["id"]
    for d in cloud("GET", base + "/dashboards"):
        if d.get("name") == DASHBOARD:
            cloud("DELETE", f"{base}/dashboards/{d['id']}")
    d = cloud("POST", base + "/dashboards", {"name": DASHBOARD, "tags": ["managed-db-logs-gcs"], "tiles": [
        tile(src, "Statements per type (audit)", 0, "LogType = 'audit'", "DbOperation"),
        tile(src, "Errors and denied statements", 0, "SeverityText = 'ERROR'", "LogType", x=12),
        tile(src, "Slow queries per user", 4, "LogType = 'slow'", "DbUser"),
        tile(src, "Slowest query (s)", 4, "LogType = 'slow'", "DbUser", agg="max",
             value="toFloat64OrZero(LogAttributes['db.query.duration_s'])", x=12),
        tile(src, "Writes per user (INSERT/UPDATE/DELETE)", 8,
             "LogType = 'audit' AND DbOperation IN ('INSERT', 'UPDATE', 'DELETE')", "DbUser", w=24),
    ]})
    print(f"dashboard '{DASHBOARD}' with {len(d['tiles'])} tiles")


def pipes_base():
    return clickstack_base().rsplit("/clickstack", 1)[0] + "/clickpipes"


def pipe_lexi():
    """The second pipe of the negative check: same bucket, Lexicographical order (the default), table raw_lexi.
    The first pipe (Any order + SQS) is made in the console, step by step (results/ step log)."""
    s = state()
    body = {"name": "dblog-lexicographic",
            "source": {"objectStorage": {"type": "s3", "format": "JSONAsObject", "authentication": "IAM_ROLE",
                                         "iamRole": s["role_arn"], "isContinuous": True,
                                         "url": f"https://{s['bucket']}.s3.{REGION}.amazonaws.com/**/*.json"}},
            "destination": {"database": "dblog_lab", "table": "raw_lexi", "managedTable": False,
                            "columns": [{"name": "entry", "type": "JSON"}, {"name": "_file", "type": "String"}]},
            "fieldMappings": [{"sourceField": "json", "destinationField": "entry"},
                              {"sourceField": "_path", "destinationField": "_file"}]}
    r = cloud("POST", pipes_base(), body)
    print(f"pipe {r.get('name')}: {r.get('state')}, scaling {r.get('scaling')}")


def cleanup():
    s = state()
    try:
        for pipe in cloud("GET", pipes_base()):
            if pipe.get("name") in ("dblog-any-order", "dblog-lexicographic"):
                cloud("DELETE", f"{pipes_base()}/{pipe['id']}")
        base = clickstack_base()
        for d in cloud("GET", base + "/dashboards"):
            if d.get("name") == DASHBOARD:
                cloud("DELETE", f"{base}/dashboards/{d['id']}")
        for src in cloud("GET", base + "/sources"):
            if src.get("name") == SOURCE:
                cloud("DELETE", f"{base}/sources/{src['id']}")
    except SystemExit as err:
        print("ClickStack cleanup:", err)
    b = s["bucket"]
    subprocess.run(["aws", "--region", REGION, "s3", "rb", f"s3://{b}", "--force"], check=False)
    for k in ("queue_url", "dlq_url"):
        if s.get(k):
            aws("sqs", "delete-queue", "--queue-url", s[k], capture=False, check=False)
    aws("iam", "delete-role-policy", "--role-name", ROLE, "--policy-name", "read-bucket-and-queue",
        capture=False, check=False)
    aws("iam", "delete-role", "--role-name", ROLE, capture=False, check=False)
    sql("DROP DATABASE IF EXISTS dblog_lab")
    STATE.unlink(missing_ok=True)
    print("bucket, queues, role and database dblog_lab deleted")


def main():
    cmd, *rest = sys.argv[1:] or ["-h"]
    if cmd == "schema":
        sql("CREATE DATABASE IF NOT EXISTS dblog_lab")
        run_script((LAB / "sql/schema.sql").read_text())
        print(sql("SHOW TABLES FROM dblog_lab"))
    elif cmd == "selftest":
        selftest()
    elif cmd == "bucket":
        bucket()
    elif cmd == "notify":
        notify()
    elif cmd == "upload":
        upload(rest[0])
    elif cmd == "pipe-lexi":
        pipe_lexi()
    elif cmd == "dashboard":
        dashboard()
    elif cmd == "counts":
        counts()
    elif cmd == "sql":
        print(sql(rest[0]))
    elif cmd == "cleanup":
        cleanup()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
