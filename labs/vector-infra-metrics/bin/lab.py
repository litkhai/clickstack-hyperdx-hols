#!/usr/bin/env python3
"""Driver for labs/vector-infra-metrics (local k3d + ClickHouse Cloud).

  lab.py up                       cluster, api workload, RBAC, database, schema (via the collector exporter)
  lab.py path <spec>              logs-only | v1 | v2 | v3 | v4 | v5[@15s]; join with +, e.g. v4+v5@15s
  lab.py burst                    ~2 min CPU burst + error logs in the api pod; prints the UTC window
  lab.py counts <label>           per-MetricName counts for every table -> results/counts-<label>.txt
  lab.py interval <tag> <min>     TimeUnix spacing and points/min/node for collector.path=<tag>
  lab.py top <label> <minutes>    kubectl top every 30 s -> results/top-<label>.tsv, then the summary
  lab.py summary <label>          median/max CPU (m) and memory (MiB) per namespace from that file
  lab.py sql "<query>"            run a query on the service
  lab.py keep                     (default) leave everything running
  lab.py cleanup                  drop database vector_metrics_lab, delete the cluster

Needs docker, k3d, kubectl, helm, and CH_HOST / CH_USER / CH_PASSWORD in the
environment (HTTPS 8443 for this driver, native TLS 9440 for the collector).
Writes only into database vector_metrics_lab and this lab's results/.
"""
import base64
import datetime
import json
import os
import pathlib
import statistics
import subprocess
import sys
import time
import urllib.request

LAB = pathlib.Path(__file__).resolve().parent.parent
CLUSTER = "vmetrics-lab"
CTX = f"k3d-{CLUSTER}"
CHART = "0.40.0"
VECTOR_IMAGE = "timberio/vector:0.44.0-debian"
DB = "vector_metrics_lab"


def sh(*args, check=True, capture=False, stdin=None):
    r = subprocess.run(args, check=check, text=True, input=stdin,
                       stdout=subprocess.PIPE if capture else None,
                       stderr=subprocess.STDOUT if capture else None)
    return r.stdout if capture else r.returncode


def kubectl(*args, **kw):
    return sh("kubectl", "--context", CTX, *args, **kw)


def env(name):
    v = os.environ.get(name)
    if not v:
        sys.exit(f"{name} is not set (source the ClickHouse env file first)")
    return v


def ch(query, fmt="TSVWithNames"):
    auth = base64.b64encode(f"{env('CH_USER')}:{env('CH_PASSWORD')}".encode()).decode()
    req = urllib.request.Request(
        f"https://{env('CH_HOST')}:8443/?default_format={fmt}", data=query.encode(),
        headers={"Authorization": f"Basic {auth}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read().decode().rstrip()
    except urllib.error.HTTPError as e:
        sys.exit(f"ClickHouse error: {e.read().decode()[:400]}")


def ns_secret(ns, name, **kv):
    args = ["create", "secret", "generic", name, "-n", ns, "--dry-run=client", "-o", "yaml"]
    args += [f"--from-literal={k}={v}" for k, v in kv.items()]
    kubectl("apply", "-f", "-", stdin=kubectl(*args, capture=True), capture=True)


def kubelet_token():
    tok = kubectl("-n", "vector", "create", "token", "vector", "--duration=48h", capture=True).strip()
    ns_secret("vector", "kubelet-token", token=tok)  # lab only: 48 h token, not for production


def up():
    have = json.loads(sh("k3d", "cluster", "list", "-o", "json", capture=True))
    if CLUSTER not in [c["name"] for c in have]:
        sh("k3d", "cluster", "create", CLUSTER, "--servers", "1", "--agents", "1", "--wait")
    ch(f"CREATE DATABASE IF NOT EXISTS {DB}", fmt="TSV")
    kubectl("apply", "-f", str(LAB / "k8s/rbac.yaml"))
    kubectl("apply", "-f", str(LAB / "k8s/workloads.yaml"))
    for ns in ("vector", "otel"):
        ns_secret(ns, "ch", host=env("CH_HOST"), user=env("CH_USER"), password=env("CH_PASSWORD"))
    kubelet_token()
    # Schema: the collector exporter's create_schema builds every otel_* table.
    kubectl("apply", "-f", str(LAB / "otel/gateway.yaml"))
    kubectl("-n", "otel", "rollout", "status", "deploy/otel-gateway", "--timeout=180s")
    kubectl("-n", "api", "rollout", "status", "deploy/api", "--timeout=180s")
    print(ch(f"SELECT name FROM system.tables WHERE database='{DB}' ORDER BY name", "TSV"))
    path("logs-only")


def parse(spec):
    out = {}
    for part in spec.split("+"):
        name, _, iv = part.partition("@")
        out[name] = iv or None
    return out


def helm(files):
    sh("helm", "repo", "add", "vector", "https://helm.vector.dev", "--force-update", capture=True)
    args = ["helm", "--kube-context", CTX, "upgrade", "--install", "vector", "vector/vector",
            "--version", CHART, "-n", "vector", "-f", str(LAB / "vector/base.yaml")]
    for f in files:
        args += ["-f", str(LAB / f"vector/{f}.yaml")]
    sh(*args)
    kubectl("-n", "vector", "rollout", "status", "ds/vector", "--timeout=180s")


def validate(*files):
    """Render the chart with these overlays and run `vector validate` on the result (no cluster needed)."""
    cmd = ["helm", "template", "vector", "vector/vector", "--version", CHART, "-n", "vector",
           "-f", str(LAB / "vector/base.yaml")] + [a for f in files for a in ("-f", str(LAB / f"vector/{f}.yaml"))]
    out = sh(*cmd, capture=True)
    import re
    m = re.search(r"vector\.yaml: \|\n((?:    .*\n|\n)+)", out)
    cfg = "\n".join(l[4:] for l in m.group(1).splitlines())
    tmp = pathlib.Path(os.environ.get("TMPDIR", "/tmp")) / "vmetrics-validate.yaml"
    tmp.write_text(cfg)
    r = subprocess.run(["docker", "run", "--rm", "-v", f"{tmp}:/c.yaml:ro", "--tmpfs", "/vector-data-dir", "-e", "CH_HOST=h", "-e", "CH_USER=u",
                        "-e", "CH_PASSWORD=p", "-e", "NODE_IP=1.1.1.1", "-e", "KUBE_TOKEN=t", "-e", "VECTOR_SELF_NODE_NAME=n", VECTOR_IMAGE,
                        "validate", "--skip-healthchecks", "/c.yaml"], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    print(r.stdout)


def v1():
    cfg = LAB / "vector/v1-clickhouse-sink-metrics.yaml"
    r = subprocess.run(["docker", "run", "--rm", "-v", f"{cfg}:/c.yaml:ro", VECTOR_IMAGE,
                        "validate", "--no-environment", "/c.yaml"], text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = f"{VECTOR_IMAGE} vector validate --no-environment (exit {r.returncode})\n{r.stdout}"
    (LAB / "results/v1-validate.txt").write_text(out)
    print(out)


def v2():
    kubectl("apply", "-f", str(LAB / "otel/gateway.yaml"))
    kubectl("-n", "otel", "rollout", "status", "deploy/otel-gateway", "--timeout=180s")
    cfg = (LAB / "vector/v2-opentelemetry-sink-metrics.yaml").read_text()
    cm = kubectl("-n", "otel", "create", "configmap", "vector-v2", "--from-literal=vector.yaml=" + cfg,
                 "--dry-run=client", "-o", "yaml", capture=True)
    kubectl("apply", "-f", "-", stdin=cm, capture=True)
    kubectl("-n", "otel", "delete", "pod", "vector-v2", "--ignore-not-found")
    kubectl("-n", "otel", "run", "vector-v2", f"--image={VECTOR_IMAGE}", "--restart=Never",
            "--overrides=" + json.dumps({"spec": {"containers": [{
                "name": "vector-v2", "image": VECTOR_IMAGE, "args": ["--config", "/c/vector.yaml"],
                "volumeMounts": [{"name": "c", "mountPath": "/c"}]}],
                "volumes": [{"name": "c", "configMap": {"name": "vector-v2"}}]}}))
    print("vector-v2 pod started; read it with: kubectl -n otel logs vector-v2")


def path(spec):
    p = parse(spec)
    want_gw = bool({"v2", "v3"} & set(p))
    if "v1" in p:
        v1()
    vec = [f for f in ("v3", "v4") if f in p]
    helm(vec)
    if want_gw:
        kubectl("apply", "-f", str(LAB / "otel/gateway.yaml"))
    else:
        kubectl("-n", "otel", "delete", "deploy/otel-gateway", "--ignore-not-found")
    if "v2" in p:
        v2()
    else:
        kubectl("-n", "otel", "delete", "pod/vector-v2", "--ignore-not-found")
    if "v5" in p:
        iv = p["v5"]
        text = (LAB / "otel/agent.yaml").read_text()
        if iv:
            text = text.replace("__INTERVAL__", iv).replace("__PATH__", f"v5-otelcol-{iv}")
        else:
            text = "\n".join(l for l in text.splitlines() if "__INTERVAL__" not in l)
            text = text.replace("__PATH__", "v5-otelcol-default")
        kubectl("apply", "-f", "-", stdin=text, capture=True)
        kubectl("-n", "otel", "rollout", "restart", "ds/otel-agent", capture=True)
        kubectl("-n", "otel", "rollout", "status", "ds/otel-agent", "--timeout=180s")
    else:
        kubectl("-n", "otel", "delete", "ds/otel-agent", "--ignore-not-found")
    print("path:", spec)


def burst():
    start = datetime.datetime.now(datetime.timezone.utc)
    kubectl("-n", "api", "exec", "deploy/api", "--", "touch", "/tmp/burst")
    end = start + datetime.timedelta(seconds=120)
    msg = f"burst start {start:%Y-%m-%d %H:%M:%S}Z  end {end:%Y-%m-%d %H:%M:%S}Z (UTC)\n"
    with open(LAB / "results/burst.txt", "a") as f:
        f.write(msg)
    print(msg)


TABLES = ["otel_logs", "otel_metrics_gauge", "otel_metrics_sum", "otel_metrics_histogram"]


def counts(label):
    out = [f"-- {datetime.datetime.now(datetime.timezone.utc):%F %T}Z  ClickHouse " + ch("SELECT version()", "TSV")]
    out.append(ch(f"SELECT 'otel_logs' t, ResourceAttributes['k8s.namespace.name'] ns, ServiceName, count() n, "
                  f"uniq(ResourceAttributes['k8s.pod.name']) pods, min(Timestamp) tmin, max(Timestamp) tmax "
                  f"FROM {DB}.otel_logs GROUP BY ns, ServiceName ORDER BY n DESC LIMIT 15"))
    for t in TABLES[1:]:
        out.append(f"-- {t}")
        out.append(ch(
            f"SELECT ResourceAttributes['collector.path'] path, MetricName, count() n, "
            f"uniq(ResourceAttributes['k8s.pod.name']) pods, uniq(ResourceAttributes['k8s.node.name']) nodes, "
            f"min(TimeUnix) tmin, max(TimeUnix) tmax FROM {DB}.{t} GROUP BY path, MetricName ORDER BY path, MetricName"))
    text = "\n".join(out) + "\n"
    (LAB / f"results/counts-{label}.txt").write_text(text)
    print(text)


def interval(tag, minutes):
    """Spacing between consecutive points of each series (TimeUnix is DateTime, 1 s resolution in the
    exporter's schema) and points per minute per node, over the last <minutes> of that tag's data."""
    m = int(minutes)
    base = []
    for t in ("otel_metrics_gauge", "otel_metrics_sum"):
        base.append(f"SELECT MetricName, ResourceAttributes, Attributes, TimeUnix FROM {DB}.{t} "
                    f"WHERE ResourceAttributes['collector.path']='{tag}'")
    u = " UNION ALL ".join(base)
    win = f"TimeUnix > (SELECT max(TimeUnix) FROM ({u})) - INTERVAL {m} MINUTE"
    q = (f"SELECT MetricName, count() AS deltas, round(quantile(0.5)(d),2) AS median_s, min(d) AS min_s, max(d) AS max_s "
         f"FROM (SELECT MetricName, toUnixTimestamp(TimeUnix) - lagInFrame(toUnixTimestamp(TimeUnix)) OVER "
         f"(PARTITION BY MetricName, ResourceAttributes, Attributes ORDER BY TimeUnix) AS d FROM ({u}) WHERE {win}) "
         f"WHERE d > 0 AND d < 3600 GROUP BY MetricName ORDER BY deltas DESC LIMIT 10")
    q2 = (f"SELECT node, count() AS points, round(count()/{m},1) AS points_per_min FROM (SELECT "
          f"ResourceAttributes['k8s.node.name'] AS node, TimeUnix FROM ({u}) WHERE {win}) GROUP BY node ORDER BY node")
    out = (f"-- collector.path={tag}, last {m} min of its data\n-- spacing in seconds between consecutive points of a series\n"
           f"{q}\n{ch(q)}\n-- points per minute per node\n{q2}\n{ch(q2)}\n")
    (LAB / f"results/interval-{tag}.txt").write_text(out)
    print(out)


def top(label, minutes):
    f = LAB / f"results/top-{label}.tsv"
    n = int(float(minutes) * 2)
    with open(f, "w") as o:
        o.write("ts\tns\tpod\tcontainer\tcpu_m\tmem_mi\n")
        for i in range(n):
            ts = datetime.datetime.now(datetime.timezone.utc).strftime("%H:%M:%S")
            r = kubectl("top", "pod", "-A", "--containers", "--no-headers", capture=True, check=False)
            for line in r.splitlines():
                c = line.split()
                if len(c) >= 5:
                    o.write(f"{ts}\t{c[0]}\t{c[1]}\t{c[2]}\t{c[3].rstrip('m')}\t{c[4].rstrip('Mi')}\n")
            o.flush()
            if i < n - 1:
                time.sleep(30)
    summary(label)


def summary(label):
    rows = [l.split("\t") for l in (LAB / f"results/top-{label}.tsv").read_text().splitlines()[1:]]
    out = [f"-- {label}: per-sample sum over the namespace (kubectl top, 30 s samples)"]
    for ns in ("vector", "otel"):
        by_ts = {}
        pods = set()
        for ts, n, pod, ctr, cpu, mem in rows:
            if n == ns:
                a = by_ts.setdefault(ts, [0, 0])
                a[0] += int(cpu)
                a[1] += int(mem)
                pods.add(pod)
        if by_ts:
            cpu = [v[0] for v in by_ts.values()]
            mem = [v[1] for v in by_ts.values()]
            out.append(f"{ns}: pods={len(pods)} samples={len(cpu)} cpu_m median={statistics.median(cpu)} max={max(cpu)} "
                       f"mem_MiB median={statistics.median(mem)} max={max(mem)}")
    text = "\n".join(out) + "\n"
    with open(LAB / "results/top-summary.txt", "a") as f:
        f.write(text)
    print(text)


def cleanup():
    ch(f"DROP DATABASE IF EXISTS {DB}", "TSV")
    sh("k3d", "cluster", "delete", CLUSTER)


if __name__ == "__main__":
    a = sys.argv[1:]
    cmd = a[0] if a else "keep"
    if cmd == "up": up()
    elif cmd == "path": path(a[1])
    elif cmd == "validate": validate(*a[1:])
    elif cmd == "burst": burst()
    elif cmd == "counts": counts(a[1])
    elif cmd == "interval": interval(a[1], a[2])
    elif cmd == "top": top(a[1], a[2])
    elif cmd == "summary": summary(a[1])
    elif cmd == "sql": print(ch(a[1]))
    elif cmd == "cleanup": cleanup()
    elif cmd == "keep": print("leaving cluster and database running")
    else: sys.exit(__doc__)
