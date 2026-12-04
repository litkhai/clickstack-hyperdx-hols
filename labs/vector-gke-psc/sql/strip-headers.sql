-- Rows stored before CH_DROP_HEADERS existed: remove the same headers from
-- LogAttributes['headers'] in place. Change the Vector values first so no new
-- rows arrive with them, then run this, then the check below (expect 0).
-- Keep the list in step with CH_DROP_HEADERS (lowercase).
ALTER TABLE logs.app_logs
UPDATE LogAttributes = mapUpdate(LogAttributes, map('headers', toJSONString(mapFilter(
    (k, v) -> lower(k) NOT IN ('authorization', 'cookie', 'set-cookie', 'x-forwarded-for', 'x-api-key'),
    JSONExtract(LogAttributes['headers'], 'Map(String, String)')))))
WHERE mapContains(LogAttributes, 'headers')
  AND multiSearchAnyCaseInsensitive(LogAttributes['headers'], ['"authorization"', '"cookie"', '"set-cookie"', '"x-forwarded-for"', '"x-api-key"'])
SETTINGS mutations_sync = 2;

SELECT count()
FROM logs.app_logs
WHERE multiSearchAnyCaseInsensitive(LogAttributes['headers'], ['"authorization"', '"cookie"', '"set-cookie"', '"x-forwarded-for"', '"x-api-key"']);
