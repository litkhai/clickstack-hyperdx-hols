-- labs/vector-fanout-scaling — five ClickStack-shaped queries on fanout_hist. bin/run_queries.sh replaces
-- {WINDOW} (e.g. 7 DAY) and {BUCKET} (seconds, window / 60 so every window draws about 60 points), and runs each
-- section with log_comment 'q:<name>:<window>:<pass>' and use_query_cache=0. Results are discarded (FORMAT Null);
-- what counts is what the server read, from query_log.

-- @q1 count by time bucket and status (the histogram over a search)
SELECT toStartOfInterval(Timestamp, INTERVAL {BUCKET} SECOND) AS t, Status, count() AS c
FROM fanout_hist.access_logs
WHERE Timestamp >= now() - INTERVAL {WINDOW}
GROUP BY t, Status ORDER BY t;

-- @q2 latest 100 server errors of one API
SELECT * FROM fanout_hist.access_logs
WHERE Timestamp >= now() - INTERVAL {WINDOW} AND Api = 'catalog' AND Status >= 500
ORDER BY Timestamp DESC LIMIT 100;

-- @q3 p95 request time by API
SELECT Api, quantile(0.95)(RequestTime) AS p95, count() AS c
FROM fanout_hist.access_logs
WHERE Timestamp >= now() - INTERVAL {WINDOW}
GROUP BY Api ORDER BY p95 DESC;

-- @q4 one rare word in the app log body (tokenbf index)
SELECT Timestamp, ServiceName, Body FROM fanout_hist.app_logs
WHERE Timestamp >= now() - INTERVAL {WINDOW} AND hasToken(Body, 'quokka')
ORDER BY Timestamp DESC LIMIT 100;

-- @q5 one attribute key = value
SELECT Timestamp, ServiceName, Body FROM fanout_hist.app_logs
WHERE Timestamp >= now() - INTERVAL {WINDOW} AND LogAttributes['tenant'] = 'tenant-042'
ORDER BY Timestamp DESC LIMIT 100;

-- @report from query_log: what each run read and used
SELECT splitByChar(':', log_comment)[2] AS name, splitByChar(':', log_comment)[3] AS win,
    toUInt8(splitByChar(':', log_comment)[4]) AS pass,
    query_duration_ms AS ms, read_rows, formatReadableSize(read_bytes) AS read_bytes,
    round((ProfileEvents['UserTimeMicroseconds'] + ProfileEvents['SystemTimeMicroseconds']) / 1e6, 3) AS cpu_s,
    formatReadableSize(memory_usage) AS peak_memory
FROM {QUERY_LOG}
WHERE event_time >= '{START}' AND type = 'QueryFinish' AND startsWith(log_comment, 'q:')
ORDER BY name, multiIf(win = '1h', 1, win = '24h', 2, win = '7d', 3, 4), pass;
