-- labs/wide-json-search — fill every layout from src with the same rows, then merge each to one part.
-- Each INSERT carries a log_comment so 04_results.sql can read its duration, CPU and memory from query_log.
-- A Map can hold the same key twice (the generator repeats an ext.* key now and then); a JSON object cannot,
-- so the JSON inserts skip the duplicate (type_json_skip_duplicated_paths), as in labs/attribute-filters.

INSERT INTO wide_json_lab.b_kv    SELECT * FROM wide_json_lab.src SETTINGS log_comment = 'wjs:copy:b_kv';
INSERT INTO wide_json_lab.b_items SELECT * FROM wide_json_lab.src SETTINGS log_comment = 'wjs:copy:b_items';

INSERT INTO wide_json_lab.j_default
    SELECT Timestamp, ServiceName, SeverityText, Body, toJSONString(LogAttributes)::JSON FROM wide_json_lab.src
    SETTINGS log_comment = 'wjs:copy:j_default', type_json_skip_duplicated_paths = 1;
INSERT INTO wide_json_lab.j_typed
    SELECT Timestamp, ServiceName, SeverityText, Body, toJSONString(LogAttributes) FROM wide_json_lab.src
    SETTINGS log_comment = 'wjs:copy:j_typed', type_json_skip_duplicated_paths = 1;
INSERT INTO wide_json_lab.j_map_shared
    SELECT Timestamp, ServiceName, SeverityText, Body, toJSONString(LogAttributes)::JSON FROM wide_json_lab.src
    SETTINGS log_comment = 'wjs:copy:j_map_shared', type_json_skip_duplicated_paths = 1;
INSERT INTO wide_json_lab.j_index
    SELECT Timestamp, ServiceName, SeverityText, Body, toJSONString(LogAttributes)::JSON FROM wide_json_lab.src
    SETTINGS log_comment = 'wjs:copy:j_index', type_json_skip_duplicated_paths = 1;

OPTIMIZE TABLE wide_json_lab.b_kv         FINAL SETTINGS log_comment = 'wjs:merge:b_kv';
OPTIMIZE TABLE wide_json_lab.b_items      FINAL SETTINGS log_comment = 'wjs:merge:b_items';
OPTIMIZE TABLE wide_json_lab.j_default    FINAL SETTINGS log_comment = 'wjs:merge:j_default';
OPTIMIZE TABLE wide_json_lab.j_typed      FINAL SETTINGS log_comment = 'wjs:merge:j_typed';
OPTIMIZE TABLE wide_json_lab.j_map_shared FINAL SETTINGS log_comment = 'wjs:merge:j_map_shared';
OPTIMIZE TABLE wide_json_lab.j_index      FINAL SETTINGS log_comment = 'wjs:merge:j_index';

-- Check before running queries: one active part per table.
SELECT table, count() AS parts, sum(rows) AS rows
FROM system.parts WHERE database = 'wide_json_lab' AND active GROUP BY table ORDER BY table;
