-- labs/vector-fanout-scaling — server-side fill of fanout_hist, one slice (one day of data) per section.
-- bin/backfill.sh replaces {ANCHOR} (unix seconds, fixed per fill), {DAY} (0 = the day ending at the anchor),
-- {ACCESS_ROWS} and {APP_ROWS} (rows in that slice, per table; 1x is 95,000,000 a day at 6% app) and {FROM}/{TO}
-- (the slice, unix seconds). Timestamps are spread evenly over the slice. Sample data, invented.
-- Sections: schema (once), count (rows already in a slice), clear (drop a partial slice), access, app.

-- @schema
CREATE DATABASE IF NOT EXISTS fanout_hist;
CREATE TABLE IF NOT EXISTS fanout_hist.access_logs AS fanout.access_logs;
CREATE TABLE IF NOT EXISTS fanout_hist.app_logs AS fanout.app_logs;

-- @count
SELECT
    (SELECT count() FROM fanout_hist.access_logs WHERE Timestamp >= toDateTime64({FROM}, 3) AND Timestamp < toDateTime64({TO}, 3)) AS access_rows,
    (SELECT count() FROM fanout_hist.app_logs WHERE Timestamp >= toDateTime64({FROM}, 9) AND Timestamp < toDateTime64({TO}, 9)) AS app_rows;

-- @clear
ALTER TABLE fanout_hist.access_logs DELETE WHERE Timestamp >= toDateTime64({FROM}, 3) AND Timestamp < toDateTime64({TO}, 3) SETTINGS mutations_sync = 2;
ALTER TABLE fanout_hist.app_logs DELETE WHERE Timestamp >= toDateTime64({FROM}, 9) AND Timestamp < toDateTime64({TO}, 9) SETTINGS mutations_sync = 2;

-- @access
INSERT INTO fanout_hist.access_logs
SELECT
    fromUnixTimestamp64Milli(toInt64({FROM}) * 1000 + intDiv(number * 86400000, {ACCESS_ROWS})) AS Timestamp,
    'cluster-a',
    ['external', 'internal'][1 + h % 2],
    api AS Api,
    ['GET', 'GET', 'GET', 'GET', 'GET', 'GET', 'GET', 'GET', 'POST', 'POST', 'POST', 'PUT', 'DELETE'][1 + intDiv(h, 7) % 13],
    concat('/v1/', api, '/', toString(intDiv(h, 101) % 1000)),
    [200, 200, 200, 200, 200, 200, 200, 201, 204, 301, 304, 304, 400, 400, 401, 404, 404, 404, 429, 500, 500, 500, 502, 503][1 + intDiv(h, 13) % 24],
    toUInt64(exp(5 + (intDiv(h, 29) % 4000) / 1000)),
    'gw.example.test',
    ['Mozilla/5.0 (Linux; Android 14) Mobile', 'Mozilla/5.0 (iPhone; CPU iOS 17) Mobile', 'Mozilla/5.0 (Windows NT 10.0) Desktop',
     'Mozilla/5.0 (Macintosh) Desktop', 'okhttp/4.12', 'sample-client/2.3', 'sample-client/2.4', 'curl/8.5'][1 + intDiv(h, 17) % 8],
    ['KR', 'US', 'JP', 'DE', 'BR', 'IN', 'GB', 'FR', 'ID', 'MX'][1 + intDiv(h, 19) % 10],
    toFloat32(rt * 0.02), toFloat32(rt * 0.8), toFloat32(rt * 0.9), toFloat32(rt),
    concat('gw-', toString(intDiv(h, 23) % 20)),
    concat('node-', toString(intDiv(h, 31) % 8))
FROM
(
    SELECT number,
        sipHash64(number, {DAY}) AS h,
        ['api', 'auth', 'orders', 'checkout', 'search', 'billing', 'profile', 'inventory', 'upload', 'notify'][1 + intDiv(sipHash64(number, 7, {DAY}), 3) % 10] AS api,
        round(exp(-3.5 + ((sipHash64(number, 9, {DAY}) % 3000) - 1500) / 1000.), 3) AS rt
    FROM numbers({ACCESS_ROWS})
)
SETTINGS max_insert_threads = 4, max_block_size = 1000000, min_insert_block_size_rows = 1000000;

-- @app
INSERT INTO fanout_hist.app_logs
SELECT
    fromUnixTimestamp64Nano(toInt64({FROM}) * 1000000000 + intDiv(number * 86400000000, {APP_ROWS}) * 1000) AS Timestamp,
    'cluster-a', 'prod', concat(svc, '-', toString(intDiv(h, 7) % 30)), svc, sev, 'json',
    concat('{"level":"', lower(sev), '","msg":"', msg, if(number % 50000 = 0, ' quokka', ''), '","trace_id":"',
        lower(hex(sipHash128(number, 1, {DAY}))), '","span_id":"', lower(hex(sipHash64(number, 2, {DAY}))),
        '","user":"', substring(lower(hex(sipHash128(number, 3, {DAY}))), 1, 24), '","detail":"',
        arrayStringConcat(arrayMap(i -> substring(lower(hex(sipHash64(number, i, {DAY}))), 1, 4 + i % 5), range(10, 180)), ' '), '"}'),
    map('tenant', concat('tenant-', leftPad(toString(intDiv(h, 11) % 500), 3, '0')), 'region', ['a', 'b', 'c'][1 + intDiv(h, 5) % 3],
        'request_id', lower(hex(sipHash64(number, 4, {DAY}))))
FROM
(
    SELECT number, sipHash64(number, {DAY}) AS h,
        ['api', 'auth', 'orders', 'checkout', 'search', 'billing', 'profile', 'inventory'][1 + intDiv(sipHash64(number, 5, {DAY}), 3) % 8] AS svc,
        ['INFO', 'INFO', 'INFO', 'INFO', 'INFO', 'INFO', 'INFO', 'WARN', 'WARN', 'ERROR'][1 + intDiv(sipHash64(number, 6, {DAY}), 3) % 10] AS sev,
        arrayStringConcat(arrayMap(i -> ['cache', 'miss', 'retry', 'upstream', 'session', 'token', 'refresh', 'queue', 'depth', 'limit', 'handler',
            'started', 'finished', 'connection', 'pool', 'timeout', 'slow', 'query', 'fallback', 'route'][1 + sipHash64(number, 20 + i) % 20], range(6)), ' ') AS msg
    FROM numbers({APP_ROWS})
)
SETTINGS max_insert_threads = 4, max_block_size = 100000, min_insert_block_size_rows = 100000;
