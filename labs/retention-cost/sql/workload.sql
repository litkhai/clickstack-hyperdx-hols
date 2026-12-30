SELECT count() FROM system.columns WHERE database = 'system' AND name LIKE '%time%'
SELECT table, sum(rows) FROM system.parts GROUP BY table ORDER BY 2 DESC LIMIT 5
SELECT name, value FROM system.settings WHERE changed
SELECT toStartOfMinute(event_time) m, avg(value) FROM system.asynchronous_metric_log GROUP BY m ORDER BY m DESC LIMIT 3
SELECT x FROM (SELECT number x FROM numbers(100000)) WHERE x % 7 = 0 ORDER BY x DESC LIMIT 3
SELECT nosuch FROM system.one
SELECT a.name FROM system.tables a JOIN system.columns b ON a.name = b.table WHERE b.name = 'event_date' LIMIT 5
