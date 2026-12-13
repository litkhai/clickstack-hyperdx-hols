-- labs/attribute-filters — results of one bin/run_queries.py run. Replace RUN_ID.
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
    formatReadableSize(maxIf(memory_usage, splitByChar(':', log_comment)[7] = 'warm3')) AS memory
FROM clusterAllReplicas(default, system.query_log)
WHERE type = 'QueryFinish' AND log_comment LIKE 'afl:q:RUN_ID:%' AND event_date >= today() - 1
GROUP BY query, layout, form
ORDER BY query, layout, form;

-- 2. Storage per layout (active parts) and per index.
SELECT table, sum(rows) AS rows, formatReadableSize(sum(data_compressed_bytes)) AS data,
       formatReadableSize(sum(secondary_indices_compressed_bytes)) AS indexes, count() AS parts
FROM system.parts WHERE database = 'attr_filter_lab' AND active GROUP BY table ORDER BY table;

SELECT table, name, type_full, formatReadableSize(data_compressed_bytes) AS size
FROM system.data_skipping_indices WHERE database = 'attr_filter_lab' ORDER BY table, name;

-- 3. Insert cost per layout (same 10M rows copied from a_none).
SELECT splitByChar(':', log_comment)[3] AS layout, round(query_duration_ms / 1000, 1) AS seconds,
       round(ProfileEvents['UserTimeMicroseconds'] / 1e6, 1) AS cpu_user_s,
       formatReadableSize(memory_usage) AS memory
FROM clusterAllReplicas(default, system.query_log)
WHERE type = 'QueryFinish' AND log_comment LIKE 'afl:copy:%' AND event_date >= today() - 1
ORDER BY layout;
