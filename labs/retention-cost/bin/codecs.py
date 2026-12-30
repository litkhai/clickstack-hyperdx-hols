#!/usr/bin/env python3
"""Same rows, same table, different codecs: size, and CPU to insert, merge and scan. Median of 3 interleaved rounds."""
import sys

from lab import CPU, ch, clone, columns, median, query_cpu, query_id, show

KEEP = (r"toIntervalDay\(30\)", "toIntervalDay(3650)")   # the data is dated 2026-01-01; it must not expire here
LEVEL = r"ZSTD\(3\)"
VARIANTS = {
    "LZ4": [(LEVEL, "LZ4")],
    "ZSTD(1)": [(LEVEL, "ZSTD(1)")],
    "ZSTD(3), shipped": [],
    "ZSTD(6)": [(LEVEL, "ZSTD(6)")],
    "ZSTD(9)": [(LEVEL, "ZSTD(9)")],
    "ZSTD(3), DoubleDelta time": [(r"Delta\(8\), ZSTD", "DoubleDelta, ZSTD")],
    "ZSTD(3), indexes too": [(r"SETTINGS ", "SETTINGS default_compression_codec = 'ZSTD(3)', ")],
    "ZSTD(3), no text index": [(r", INDEX \S+ (?:(?!, INDEX|\) ENGINE).)*TYPE text(?:(?!, INDEX|\) ENGINE).)*", "")],
}
SCAN = {"logs": "SELECT count() FROM {t} WHERE Body LIKE '%exception%' OR LogAttributes['thread.id'] = 'x'",
        "traces": "SELECT ServiceName, quantile(0.99)(Duration), countIf(SpanAttributes['clickhouse.exception_code'] != '0') FROM {t} GROUP BY 1"}
ROWS = {"logs": "Timestamp < '2026-01-01 08:00:00'", "traces": "1"}


def run(kind, rounds=3):
    cols = columns(f"lab.src_{kind}")
    source = f"SELECT {cols} FROM lab.src_{kind} WHERE {ROWS[kind]}"
    one = dict(max_threads=1, max_insert_threads=1, min_insert_block_size_rows=100000, max_block_size=50000)
    base, out = [], {v: {"insert": [], "merge": [], "scan": []} for v in VARIANTS}
    for _ in range(rounds):
        base.append(query_cpu(f"{source} FORMAT Null", **one))   # reading the source is not part of the insert cost
        for name, subs in VARIANTS.items():
            t, m = f"lab.codec_{kind}", out[name]
            clone(f"otel_{kind}", t, KEEP, *subs)
            ch(f"SYSTEM STOP MERGES {t}")
            m["insert"].append(query_cpu(f"INSERT INTO {t} ({cols}) {source}", **one))
            ch(f"SYSTEM START MERGES {t}")
            ch(f"OPTIMIZE TABLE {t} FINAL")
            ch("SYSTEM FLUSH LOGS part_log")
            m["merge"].append(float(ch(f"SELECT sum({CPU}) FROM system.part_log WHERE event_type = 'MergeParts' AND error = 0 AND table_uuid = "
                                       f"(SELECT uuid FROM system.tables WHERE database || '.' || name = '{t}')")[0][0]))
            m["scan"].append(min(query_cpu(SCAN[kind].format(t=t), use_skip_indexes=0, use_query_condition_cache=0, max_threads=1) for _ in range(2)))
            m["size"] = [int(x) for x in ch("SELECT sum(rows), sum(data_compressed_bytes), sum(secondary_indices_compressed_bytes), sum(bytes_on_disk), "
                                             f"count() FROM system.parts WHERE active AND database || '.' || table = '{t}'")[0]]
            assert m["size"][4] == 1, "expected one part after OPTIMIZE FINAL"
    ch(f"DROP TABLE lab.codec_{kind} SYNC")
    b, shipped = median(base), out["ZSTD(3), shipped"]["size"][3]

    def cpu(xs, minus=0.0):
        return f"{median(xs) - minus:.2f} ({min(xs) - minus:.2f}-{max(xs) - minus:.2f})"
    print(f"== {kind}: {shipped and out['LZ4']['size'][0]:,} rows, one part; CPU seconds, median (min-max) of {rounds}")
    show(["variant", "columns MiB", "indexes MiB", "on disk MiB", "vs shipped", "insert CPU", "merge CPU", "scan CPU"],
         [[n, *(f"{x / 2**20:.1f}" for x in m["size"][1:4]), f"{100 * m['size'][3] / shipped - 100:+.0f} %",
           cpu(m["insert"], b), cpu(m["merge"]), cpu(m["scan"])] for n, m in out.items()])


def search():
    """What the text indexes give back: the same two searches over the whole day, with and without them."""
    cols = columns("lab.src_logs")
    half = "FROM lab.src_logs WHERE Timestamp > '2026-01-01 12:00:00' AND"   # any one from the middle of the day
    token = ch(f"SELECT extract(Body, '^[0-9a-f]{{8}}') {half} match(Body, '^[0-9a-f]{{8}}-.*Creating query context') ORDER BY Timestamp LIMIT 1")[0][0]
    trace = ch(f"SELECT TraceId {half} TraceId != '' ORDER BY Timestamp LIMIT 1")[0][0]
    assert token and trace
    rows = []
    for name in ("ZSTD(3), shipped", "ZSTD(3), indexes too", "ZSTD(3), no text index"):
        clone("otel_logs", "lab.search", KEEP, *VARIANTS[name])
        ch(f"INSERT INTO lab.search ({cols}) SELECT {cols} FROM lab.src_logs")
        ch("OPTIMIZE TABLE lab.search FINAL")
        for what, where in (("a word in Body", f"hasToken(lower(Body), '{token}')"), ("a TraceId", f"TraceId = '{trace}'")):
            sql = f"SELECT count() FROM lab.search WHERE {where}"
            qids = [query_id(sql, max_threads=4, use_query_condition_cache=0) for _ in range(5)]
            r = ch(f"SELECT any(read_bytes), quantileExact(0.5)(query_duration_ms), quantileExact(0.5)({CPU} * 1000) FROM system.query_log "
                   f"WHERE type = 'QueryFinish' AND query_id IN ({', '.join(map(repr, qids))})")[0]
            rows.append([f"{name}: {what}", ch(sql)[0][0], f"{int(r[0]) / 2**20:.1f}", r[1], f"{float(r[2]):.0f}"])
    ch("DROP TABLE lab.search SYNC")
    print("== search over one day of logs, one part, median of 5")
    show(["table and search", "matches", "MiB read, uncompressed", "ms", "CPU ms"], rows)


for k in sys.argv[1:] or ["logs", "traces", "search"]:
    search() if k == "search" else run(k)
