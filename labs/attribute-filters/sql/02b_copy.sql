-- labs/attribute-filters — fill every layout from a_none with the same rows.
-- Each INSERT carries a log_comment so 04_results.sql can read its CPU, memory and duration from query_log.

INSERT INTO attr_filter_lab.a_bloom   SELECT * FROM attr_filter_lab.a_none SETTINGS log_comment = 'afl:copy:a_bloom';
INSERT INTO attr_filter_lab.b_kv      SELECT * FROM attr_filter_lab.a_none SETTINGS log_comment = 'afl:copy:b_kv';
INSERT INTO attr_filter_lab.b_items   SELECT * FROM attr_filter_lab.a_none SETTINGS log_comment = 'afl:copy:b_items';
INSERT INTO attr_filter_lab.c_cols    SELECT * FROM attr_filter_lab.a_none SETTINGS log_comment = 'afl:copy:c_cols';
INSERT INTO attr_filter_lab.e_buckets SELECT * FROM attr_filter_lab.a_none SETTINGS log_comment = 'afl:copy:e_buckets';
INSERT INTO attr_filter_lab.d_json
    SELECT Timestamp, ServiceName, SeverityText, Body, toJSONString(LogAttributes)::JSON
    FROM attr_filter_lab.a_none
    -- A Map can hold the same key twice (the generator repeats an ext.* key now and then); a JSON object cannot.
    SETTINGS log_comment = 'afl:copy:d_json', type_json_skip_duplicated_paths = 1;

-- Merge each layout to the same shape (one part per partition) so reads compare layouts, not part counts.
OPTIMIZE TABLE attr_filter_lab.a_none    FINAL;
OPTIMIZE TABLE attr_filter_lab.a_bloom   FINAL;
OPTIMIZE TABLE attr_filter_lab.b_kv      FINAL;
OPTIMIZE TABLE attr_filter_lab.b_items   FINAL;
OPTIMIZE TABLE attr_filter_lab.c_cols    FINAL;
OPTIMIZE TABLE attr_filter_lab.e_buckets FINAL;
OPTIMIZE TABLE attr_filter_lab.d_json    FINAL;
