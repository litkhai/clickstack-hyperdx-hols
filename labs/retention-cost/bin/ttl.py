#!/usr/bin/env python3
"""What each way of expiring log data costs, read from system.part_log.

Every case starts from the same thing: the seven days before today, one merged part per day, TTL work paused.
Then the TTL work is allowed (or the table is altered), and the lab adds up what the server read and wrote
until nothing is left to do.
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from lab import CPU, ch, clone, columns, show

ROWS, DAYS = 200_000, 7
TTL = r"TTL toDateTime\(Timestamp\) \+ toIntervalDay\(30\)"
T = "TTL toDateTime(Timestamp) + "
ROW_DELETE = (r"ttl_only_drop_parts = 1", "ttl_only_drop_parts = 0")
NOISY = "ServiceName = 'storage'"
SHORT = "ALTER TABLE {t} MODIFY TTL toDateTime(Timestamp) + toIntervalDay(3)"
BIG = r"(`(?:Body|LogAttributes|ResourceAttributes)` (?:String|Map\(LowCardinality\(String\), String\))) CODEC\(ZSTD\(3\)\)"

# name: (DDL substitutions, statements that start the work)
CASES = {
    "drop": ("3 days, whole parts (shipped setting)", [(TTL, T + "toIntervalDay(3)")], []),
    "rows": ("3 days, ttl_only_drop_parts = 0", [(TTL, T + "toIntervalDay(3)"), ROW_DELETE], []),
    "svc_shipped": ("one service 1 day, TTL ... WHERE, shipped setting",
                    [(TTL, f"{T}toIntervalDay(30), toDateTime(Timestamp) + toIntervalDay(1) DELETE WHERE {NOISY}")], []),
    "svc_rows": ("one service 1 day, TTL ... WHERE, ttl_only_drop_parts = 0",
                 [(TTL, f"{T}toIntervalDay(30), toDateTime(Timestamp) + toIntervalDay(1) DELETE WHERE {NOISY}"), ROW_DELETE], []),
    "svc_part": ("one service 1 day, in its own partitions",
                 [(TTL, f"{T}if({NOISY}, toIntervalDay(1), toIntervalDay(30))"),
                  (r"PARTITION BY toDate\(Timestamp\)", f"PARTITION BY (toDate(Timestamp), {NOISY})")], []),
    "alter": ("ALTER 30 to 3 days, shipped setting", [], [SHORT]),
    "alter_rows": ("ALTER 30 to 3 days, ttl_only_drop_parts = 0", [ROW_DELETE], [SHORT]),
    "alter_meta": ("ALTER 30 to 3 days, no materialize, then DROP PARTITION", [],
                   [SHORT + " SETTINGS materialize_ttl_after_modify = 0", *(f"ALTER TABLE {{t}} DROP PARTITION '{{day{d}}}'" for d in range(4, DAYS + 1))]),
    "body": ("Body emptied after 3 days, shipped setting", [(r"`Body` String CODEC\(ZSTD\(3\)\)", "`Body` String CODEC(ZSTD(3)) TTL toDateTime(Timestamp) + toIntervalDay(3)")], []),
    "body_rows": ("Body emptied after 3 days, ttl_only_drop_parts = 0",
                  [(r"`Body` String CODEC\(ZSTD\(3\)\)", "`Body` String CODEC(ZSTD(3)) TTL toDateTime(Timestamp) + toIntervalDay(3)"), ROW_DELETE], []),
    "recomp": ("RECOMPRESS ZSTD(9) after 3 days, shipped columns",
               [(TTL, f"{T}toIntervalDay(30), toDateTime(Timestamp) + toIntervalDay(3) RECOMPRESS CODEC(ZSTD(9))")], []),
    "recomp_def": ("RECOMPRESS ZSTD(9) after 3 days, big columns without a codec",
                   [(TTL, f"{T}toIntervalDay(30), toDateTime(Timestamp) + toIntervalDay(3) RECOMPRESS CODEC(ZSTD(9))"), (BIG, r"\1")], []),
}
COLS = columns("lab.src_logs").replace("`Timestamp`, ", "")
DAY = [r[0] for r in ch(f"SELECT toString(today() - number) FROM numbers({DAYS + 1})")]


def fill(t, day):
    """One insert of about 194,000 rows is one part. No OPTIMIZE: a merge already applies whatever has expired."""
    ch(f"INSERT INTO {t} (Timestamp, {COLS}) SELECT Timestamp + toIntervalDay(dateDiff('day', toDate('2026-01-01'), toDate('{day}'))), {COLS} "
       f"FROM lab.src_logs WHERE cityHash64(TraceId, SpanId, Body) % 15 = 0 LIMIT {ROWS} SETTINGS max_insert_threads = 1, max_threads = 1, "
       "min_insert_block_size_rows = 1000000, min_insert_block_size_bytes = 0")


def prepare(key):
    t = f"lab.ttl_{key}"
    clone("otel_logs", t, *CASES[key][1])
    ch(f"SYSTEM STOP TTL MERGES {t}")
    for d in range(1, DAYS + 1):
        fill(t, DAY[d])
    assert state(t)[2] == state(t)[3], "expected one part per partition"


def state(t):
    return [int(x) for x in ch("SELECT sum(rows), sum(bytes_on_disk), count(), uniqExact(partition) FROM system.parts "
                               f"WHERE active AND database || '.' || table = '{t}'")[0]]


def busy(tables):
    names = ", ".join(f"'{t}'" for t in tables)
    return ch(f"SELECT (SELECT count() FROM system.mutations WHERE NOT is_done AND database || '.' || table IN ({names})) + "
              f"(SELECT count() FROM system.merges WHERE database || '.' || table IN ({names})), "
              f"(SELECT arrayStringConcat(arraySort(groupArray(table || name)), ' ') FROM system.parts WHERE active AND database || '.' || table IN ({names}))")[0]


def jobs(t, start):
    """Merges and mutations of a table: count, rows read, bytes really read and written, CPU, kinds, rows read by each job."""
    return ch(f"SELECT count(), sum(read_rows), sum(ProfileEvents['ReadBufferFromFileDescriptorReadBytes']), "
              f"sum(ProfileEvents['WriteBufferFromFileDescriptorWriteBytes']), sum({CPU}), "
              f"arrayStringConcat(arraySort(groupUniqArray(if(event_type = 'MutatePart', 'Mutation', toString(merge_reason)))), '+'), "
              f"arrayStringConcat(arrayMap(x -> toString(x), groupArray(read_rows)), ' ') "
              f"FROM (SELECT * FROM system.part_log WHERE table_uuid = (SELECT uuid FROM system.tables WHERE database || '.' || name = '{t}') "
              f"AND event_time_microseconds >= '{start}' AND event_type IN ('MergeParts', 'MutatePart') AND error = 0 ORDER BY event_time_microseconds)")[0]


def mib(x):
    return f"{int(x) / 2**20:.1f}"


def cases(keys):
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(prepare, keys))
    tables = {k: f"lab.ttl_{k}" for k in keys}
    before = {k: state(t) for k, t in tables.items()}
    start = ch("SELECT now64(6)")[0][0]
    for k, t in tables.items():
        ch(f"SYSTEM START TTL MERGES {t}")
        for sql in CASES[k][2]:
            ch(sql.format(t=t, **{f"day{d}": DAY[d] for d in range(DAYS + 1)}))
    last, since, deadline = None, time.time(), time.time() + 240
    while time.time() - since < 20 or last[0] != "0":   # done: no merge, no mutation and no new part for 20 s
        now = busy(tables.values())
        if now != last:
            last, since = now, time.time()
        assert time.time() < deadline, "the tables did not settle"
        time.sleep(1)
    ch("SYSTEM FLUSH LOGS part_log")
    rows = []
    for k, t in tables.items():
        a, b, w = before[k], state(t), jobs(t, start)
        rows.append([CASES[k][0], f"{b[0]:,}", mib(a[1]), mib(b[1]), w[0], f"{int(w[1]):,}", mib(w[2]), mib(w[3]), f"{float(w[4]):.2f}", w[5] or "-"])
    print(f"== {DAYS} days x {before[keys[0]][0] // DAYS:,} log rows = {before[keys[0]][0]:,}, one part per day; now {start} UTC")
    show(["case", "rows left", "MiB before", "after", "jobs", "rows read", "MiB read", "written", "CPU s", "kind of work"], rows)

    if "svc_shipped" in keys:   # the rule is not dead: it waits for a merge that happens for another reason
        t, count = tables["svc_shipped"], f"SELECT countIf({NOISY}) FROM {tables['svc_shipped']}"
        a = int(ch(count)[0][0])
        ch(f"OPTIMIZE TABLE {t} FINAL")
        print(f"TTL ... WHERE, shipped setting: {a:,} rows of the service; after OPTIMIZE ... FINAL {int(ch(count)[0][0]):,}\n")
    if "recomp" in keys:
        names = ["Body", "LogAttributes", "ResourceAttributes", "TraceId"]
        cols = ", ".join(f"round(sumIf(column_data_compressed_bytes, column = '{c}') / 1048576, 2)" for c in names)
        print("RECOMPRESS: one day, MiB, not yet due and recompressed")
        show(["table", "day", *names, "indexes"],
             [r for k in ("recomp", "recomp_def") for r in ch(
                 f"SELECT table, partition, {cols}, round(any(idx) / 1048576, 2) FROM system.parts_columns "
                 "INNER JOIN (SELECT table, name, secondary_indices_compressed_bytes AS idx FROM system.parts WHERE active) AS p USING (table, name) "
                 f"WHERE active AND table = 'ttl_{k}' AND partition IN ('{DAY[1]}', '{DAY[7]}') GROUP BY table, partition ORDER BY partition DESC")])


def rolling():
    """A day that expires hour by hour, 960 times faster: 24 h become 90 s, merge_with_ttl_timeout 4 h becomes 15 s."""
    base, start = ch("SELECT toString(now() + 12), now64(6)")[0]
    ttl = f"TTL toDateTime('{base}') + toIntervalSecond(intDiv(toUnixTimestamp(toDateTime(Timestamp)) % 86400, 960))"
    fast = (r"SETTINGS ", "SETTINGS merge_with_ttl_timeout = 15, ")
    tables = {"lab.roll_drop": ("whole parts (shipped setting)", []), "lab.roll_rows": ("ttl_only_drop_parts = 0", [ROW_DELETE])}
    for t, (_, subs) in tables.items():
        clone("otel_logs", t, (TTL, ttl), fast, *subs)
        fill(t, DAY[1])
    n, end = {t: state(t)[0] for t in tables}, time.time() + 200
    while any(state(t)[0] for t in tables) and time.time() < end:
        time.sleep(1)
    ch("SYSTEM FLUSH LOGS part_log")
    rows = []
    for t, (name, _) in tables.items():
        w = jobs(t, start)
        rows.append([name, f"{n[t]:,}", state(t)[0], w[0], f"{int(w[1]) / n[t]:.2f}", mib(w[3]), f"{float(w[4]):.2f}", w[6]])
    print("== one day of logs expiring through the day, 960 times faster")
    show(["case", "rows", "left", "jobs", "times the day was read", "MiB written", "CPU s", "rows read by each job"], rows)


if __name__ == "__main__":
    if sys.argv[1:] == ["rolling"]:
        rolling()
    else:
        cases(sys.argv[1:] or list(CASES))
