#!/usr/bin/env python3
"""Create the lab's HyperDX objects through the app's own API (session login, test user from .env):
  - a "Logs (staging)" source on lab.otel_logs_staging (a copy of the stack's Logs source settings)
  - dashboard "Service detail" (link target): a service variable and a log table
  - dashboard "Service overview": a static list with "All", a SQL-query filter with "All", a data source
    variable, raw SQL and builder tiles that use them, two latency histograms (exemplars on; one grouped),
    and a table whose row click opens "Service detail" with the service and the time range.
Re-running deletes and recreates the two dashboards (looked up by name). Prints the dashboard ids."""
import json, sys
import hdx

env = hdx.load_env(); api = f"http://localhost:{env['DASHVARS_API_PORT']}"; c = hdx.Http()
if hdx.login(c, env) != 200: sys.exit("login failed (run bin/explore.py first)")
def call(m, p, d=None):
    st, b = c.call(m, f"{api}{p}", data=d)
    if st >= 300: sys.exit(f"{m} {p}: HTTP {st} {b[:1500]}")
    return json.loads(b) if b else None

src = {s["name"]: s for s in call("GET", "/sources")}
conn = next(x for x in call("GET", "/connections") if x["name"] == "Local ClickHouse")["id"]
if "Logs (staging)" not in src:
    keep = {k: v for k, v in src["Logs"].items() if k not in ("_id", "id", "__v", "team", "createdAt", "updatedAt",
                                                              "metricSourceId", "traceSourceId", "metadataMaterializedViews")}
    keep.update(name="Logs (staging)", **{"from": {"databaseName": "lab", "tableName": "otel_logs_staging"}})
    src["Logs (staging)"] = call("POST", "/sources", keep)
LOGS, TRACES, METRICS = src["Logs"]["id"], src["Traces"]["id"], src["Metrics"]["id"]

for d in call("GET", "/dashboards"):
    if d["name"] in ("Service overview", "Service detail"): call("DELETE", f"/dashboards/{d['id']}")

oid = iter(f"6b1e{n:020x}" for n in range(1, 1000))
def tile(x, y, w, h, config): return {"id": next(oid), "x": x, "y": y, "w": w, "h": h, "config": config}
def count_cfg(name, source, display, group_by="", where=""):
    return {"name": name, "source": source, "displayType": display, "granularity": "auto", "where": where,
            "whereLanguage": "lucene", "groupBy": group_by,
            "select": [{"aggFn": "count", "aggCondition": "", "aggConditionLanguage": "lucene", "valueExpression": ""}]}
def p95_cfg(name, group_by=""):
    return {"name": name, "source": METRICS, "displayType": "line", "granularity": "auto", "where": "",
            "whereLanguage": "lucene", "groupBy": group_by, "enableExemplars": True, "exemplarTraceSourceId": TRACES,
            "select": [{"aggFn": "quantile", "level": 0.95, "metricName": "http.server.request.duration",
                        "metricType": "histogram", "valueExpression": "Value", "aggCondition": "",
                        "aggConditionLanguage": "lucene"}]}

svc_var = lambda fid: {"id": fid, "type": "STATIC_LIST", "name": "Service", "variableName": "svc",
                       "options": ["cart", "checkout", "search", "payment"], "allowAll": True,
                       "isBroadcastEnabled": False, "isVariableEnabled": True}
detail = call("POST", "/dashboards", {
    "name": "Service detail", "tags": ["dashvars-lab"],
    "filters": [svc_var(next(oid))],
    "tiles": [tile(0, 0, 24, 8, {"name": "Logs of the selected services", "configType": "sql", "connection": conn,
                                 "source": LOGS, "displayType": "table",
                                 "sqlTemplate": "SELECT Timestamp, ServiceName, SeverityText, Body FROM $__sourceTable\n"
                                                "WHERE $__timeFilter(Timestamp) AND $__filter(ServiceName, $svc)\n"
                                                "ORDER BY Timestamp DESC LIMIT 200"})]})

overview = call("POST", "/dashboards", {
    "name": "Service overview", "tags": ["dashvars-lab"],
    "filters": [
        svc_var(next(oid)),
        {"id": next(oid), "type": "SQL_QUERY", "name": "Route", "variableName": "route", "connection": conn,
         "sqlTemplate": "SELECT DISTINCT SpanAttributes['http.route'] FROM default.otel_traces WHERE $__timeFilter(Timestamp) ORDER BY 1",
         "allowAll": True, "isBroadcastEnabled": False, "isVariableEnabled": True},
        {"id": next(oid), "type": "DATA_SOURCE", "name": "Log source", "variableName": "logs",
         "allowedSourceKinds": ["log"], "minSelections": 1, "maxSelections": 1,
         "isBroadcastEnabled": False, "isVariableEnabled": True},
    ],
    "savedFilterValues": [{"type": "variable", "name": "logs", "values": [LOGS]}],
    "tiles": [
        tile(0, 0, 12, 6, {"name": "Requests by service (raw SQL, $svc + $route)", "configType": "sql", "connection": conn,
                           "displayType": "table",
                           "sqlTemplate": "SELECT ServiceName, SpanAttributes['http.route'] AS route, count() AS requests,\n"
                                          "  round(quantile(0.95)(Duration) / 1e6, 1) AS p95_ms\n"
                                          "FROM default.otel_traces\n"
                                          "WHERE $__timeFilter(Timestamp) AND $__filter(ServiceName, $svc)\n"
                                          "  AND $__conditionalAll(SpanAttributes['http.route'] LIKE concat($route:sqlstring, '%'), $route)\n"
                                          "GROUP BY ServiceName, route ORDER BY requests DESC",
                           "onClick": {"type": "dashboard", "target": {"mode": "id", "id": detail["id"]},
                                       "whereLanguage": "lucene", "includeCurrentFilters": False,
                                       "filters": [{"kind": "variableTemplate", "variableName": "svc", "template": "{{ServiceName}}"}]}}),
        tile(12, 0, 12, 6, {"name": "Log lines per service in ${logs.name}", "configType": "sql", "connection": conn,
                            "displayType": "line",
                            "sqlTemplate": "SELECT $__timeInterval(Timestamp) AS ts, ServiceName, count() AS lines\n"
                                           "FROM $logs WHERE $__timeFilter(Timestamp) AND $__filter(ServiceName, $svc)\n"
                                           "GROUP BY ts, ServiceName ORDER BY ts"}),
        tile(0, 6, 12, 6, count_cfg("Log lines, builder tile on $logs", "$logs", "line", group_by="ServiceName")),
        tile(12, 6, 12, 6, {"name": "Open the window in another tool (external link)", "configType": "sql", "connection": conn,
                            "displayType": "table",
                            "sqlTemplate": "SELECT ServiceName, count() AS errors FROM default.otel_traces\n"
                                           "WHERE $__timeFilter(Timestamp) AND StatusCode = 'STATUS_CODE_ERROR' GROUP BY ServiceName",
                            "onClick": {"type": "external",
                                        "urlTemplate": "https://example.com/incidents?service={{ServiceName}}&from={{formatDate __from 'iso'}}&to={{formatDate __to 'iso'}}&tz={{__timezone}}"}}),
        tile(0, 12, 12, 6, p95_cfg("p95 latency, one series (exemplars on)")),
        tile(12, 12, 12, 6, p95_cfg("p95 latency by service (exemplars on, Group By)", group_by="ServiceName")),
        tile(0, 18, 12, 5, {"name": "Variable fields in SQL text: ${logs.name} / $logs", "configType": "sql", "connection": conn,
                            "displayType": "table",
                            "sqlTemplate": "SELECT ${logs.name} AS source_name, ${logs.database:sqlstring} AS db, ${logs.table:sqlstring} AS tbl, count() AS lines\n"
                                           "FROM $logs WHERE $__timeFilter(Timestamp)"}),
        tile(12, 18, 12, 5, {"name": "Requests: \"All\" through $__conditionalAll (keeps unlisted services)", "configType": "sql",
                             "connection": conn, "displayType": "table",
                             "sqlTemplate": "SELECT ServiceName, count() AS requests FROM default.otel_traces\n"
                                            "WHERE $__timeFilter(Timestamp) AND $__conditionalAll(ServiceName IN ($svc), $svc)\n"
                                            "GROUP BY ServiceName ORDER BY ServiceName"}),
    ]})
print(json.dumps({"overview": overview["id"], "detail": detail["id"], "staging_source": src["Logs (staging)"]["id"]}))
