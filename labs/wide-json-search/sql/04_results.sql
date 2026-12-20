-- labs/wide-json-search — results of one bin/run_queries.py run. Replace RUN_ID.
-- Use --format Markdown or TSV: the Pretty formats can leave rows out of a long result.
-- query_log is per replica on Cloud, so read all replicas.

-- 1. Latency and reads per query, layout and form (warm = best of warm2/warm3).
SELECT
    splitByChar(':', log_comment)[4] AS query,
    splitByChar(':', log_comment)[5] AS layout,
    splitByChar(':', log_comment)[6] AS form,
    maxIf(query_duration_ms, splitByChar(':', log_comment)[7] = 'cold')               AS cold_ms,
    minIf(query_duration_ms, splitByChar(':', log_comment)[7] IN ('warm2', 'warm3'))  AS warm_ms,
    maxIf(read_rows, splitByChar(':', log_comment)[7] = 'warm3')                      AS rows_read,
    formatReadableSize(maxIf(read_bytes, splitByChar(':', log_comment)[7] = 'warm3')) AS bytes_read,
    maxIf(ProfileEvents['SelectedMarks'], splitByChar(':', log_comment)[7] = 'warm3')  AS marks,
    maxIf(result_rows, splitByChar(':', log_comment)[7] = 'warm3')                    AS result_rows,
    formatReadableSize(maxIf(memory_usage, splitByChar(':', log_comment)[7] = 'cold')) AS cold_memory
FROM clusterAllReplicas(default, system.query_log)
WHERE type = 'QueryFinish' AND log_comment LIKE 'wjs:q:RUN_ID:%' AND event_date >= today() - 1
GROUP BY query, layout, form
ORDER BY query, layout, form;

-- Failed statements of the run (a layout/form that errors shows here, not in table 1).
SELECT splitByChar(':', log_comment)[4] AS query, splitByChar(':', log_comment)[5] AS layout,
       splitByChar(':', log_comment)[6] AS form, any(exception_code) AS code, substring(any(exception), 1, 160) AS error
FROM clusterAllReplicas(default, system.query_log)
WHERE type IN ('ExceptionBeforeStart', 'ExceptionWhileProcessing') AND log_comment LIKE 'wjs:q:RUN_ID:%'
  AND event_date >= today() - 1
GROUP BY query, layout, form ORDER BY query, layout, form;

-- 2. Storage per layout (active parts) and per index.
SELECT table, sum(rows) AS rows, formatReadableSize(sum(data_compressed_bytes)) AS data,
       formatReadableSize(sum(secondary_indices_compressed_bytes)) AS indexes, count() AS parts
FROM system.parts WHERE database = 'wide_json_lab' AND active AND table != 'src' GROUP BY table ORDER BY table;

SELECT table, name, type_full, formatReadableSize(data_compressed_bytes) AS size
FROM system.data_skipping_indices WHERE database = 'wide_json_lab' ORDER BY table, name;

-- 3. Where the JSON paths live: as their own subcolumns (typed or dynamic) or in shared data.
SELECT * FROM (
SELECT 'j_default' AS layout, uniqExact(p) AS dynamic_paths, (SELECT uniqExact(s) FROM wide_json_lab.j_default ARRAY JOIN JSONSharedDataPaths(LogAttributes) AS s) AS shared_paths FROM wide_json_lab.j_default ARRAY JOIN JSONDynamicPaths(LogAttributes) AS p
UNION ALL
SELECT 'j_typed', uniqExact(p), (SELECT uniqExact(s) FROM wide_json_lab.j_typed ARRAY JOIN JSONSharedDataPaths(LogAttributes) AS s) FROM wide_json_lab.j_typed ARRAY JOIN JSONDynamicPaths(LogAttributes) AS p
UNION ALL
SELECT 'j_map_shared', uniqExact(p), (SELECT uniqExact(s) FROM wide_json_lab.j_map_shared ARRAY JOIN JSONSharedDataPaths(LogAttributes) AS s) FROM wide_json_lab.j_map_shared ARRAY JOIN JSONDynamicPaths(LogAttributes) AS p
UNION ALL
SELECT 'j_index', uniqExact(p), (SELECT uniqExact(s) FROM wide_json_lab.j_index ARRAY JOIN JSONSharedDataPaths(LogAttributes) AS s) FROM wide_json_lab.j_index ARRAY JOIN JSONDynamicPaths(LogAttributes) AS p
) ORDER BY layout;

-- 4. Insert and merge cost per layout (same 10M rows copied from src).
SELECT splitByChar(':', log_comment)[2] AS step, splitByChar(':', log_comment)[3] AS layout,
       round(query_duration_ms / 1000, 1) AS seconds,
       round(ProfileEvents['UserTimeMicroseconds'] / 1e6, 1) AS cpu_user_s,
       formatReadableSize(memory_usage) AS memory
FROM clusterAllReplicas(default, system.query_log)
WHERE type = 'QueryFinish' AND (log_comment LIKE 'wjs:copy:%' OR log_comment LIKE 'wjs:merge:%') AND event_date >= today() - 1
ORDER BY step, layout;
