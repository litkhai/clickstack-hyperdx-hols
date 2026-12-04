-- Rows stored before the CH_DROP_HEADERS filter: remove the same headers in
-- place from Body and from every LogAttributes value, wherever the header sits
-- (headers, request.headers or deeper), keeping the JSON valid. Change the
-- Vector values first so no new rows arrive with them, then run this, then the
-- check below (expect 0). Keep the list in step with CH_DROP_HEADERS; add the
-- service's own credential header to all three lists.
ALTER TABLE logs.app_logs
UPDATE
  Body = replaceRegexpAll(replaceRegexpAll(Body,
    '"(?i:authorization|cookie|set-cookie|x-forwarded-for|x-api-key)"\\s*:\\s*"(?:[^"\\\\]|\\\\.)*"\\s*,?', ''), ',\\s*}', '}'),
  LogAttributes = mapApply((k, v) -> (k, replaceRegexpAll(replaceRegexpAll(v,
    '"(?i:authorization|cookie|set-cookie|x-forwarded-for|x-api-key)"\\s*:\\s*"(?:[^"\\\\]|\\\\.)*"\\s*,?', ''), ',\\s*}', '}')), LogAttributes)
WHERE match(Body, '"(?i:authorization|cookie|set-cookie|x-forwarded-for|x-api-key)"\\s*:')
   OR arrayExists(v -> match(v, '"(?i:authorization|cookie|set-cookie|x-forwarded-for|x-api-key)"\\s*:'), mapValues(LogAttributes))
SETTINGS mutations_sync = 2;

SELECT count()
FROM logs.app_logs
WHERE match(Body, '"(?i:authorization|cookie|set-cookie|x-forwarded-for|x-api-key)"\\s*:')
   OR arrayExists(v -> match(v, '"(?i:authorization|cookie|set-cookie|x-forwarded-for|x-api-key)"\\s*:'), mapValues(LogAttributes));
