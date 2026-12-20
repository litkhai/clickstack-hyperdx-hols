-- labs/wide-json-search — the attribute-filters generator, unchanged except the table: synthetic game logs, 10M rows over one day (2026-12-12 UTC).
-- Every row: 13 common keys + 8 event payload keys (payload.<event>.f1..f8) + 0..3 sparse keys (ext.gN.fM).
-- About 20 keys per row; about 2,250 distinct keys (13 + 30 x 8 + 2,000).
-- src is generated once; every layout is filled from it with the same rows (02b_copy.sql).

INSERT INTO wide_json_lab.src
SELECT
    toDateTime64('2026-12-12 00:00:00', 9, 'UTC') + toIntervalMicrosecond(number * 8640) AS Timestamp,
    ['game-server', 'matchmaking', 'payment', 'chat', 'gateway', 'inventory', 'guild', 'auth'][1 + bitShiftRight(h1, 8) % 8] AS ServiceName,
    if(res = 'ok', 'INFO', if(res = 'fail', 'ERROR', 'WARN')) AS SeverityText,
    concat(ev, ' ', res, ' user=', uid) AS Body,
    mapFromArrays(
        arrayConcat(
            ['event.name', 'event.category', 'user.id', 'session.id', 'region', 'platform', 'app.version',
             'os.version', 'server.id', 'game.title', 'result', 'http.status_code', 'trace.sampled'],
            arrayMap(i -> concat('payload.', ev, '.f', toString(i)), range(1, 9)),
            arrayMap(j -> concat('ext.g', toString(sipHash64(number, 20 + j) % 50), '.f', toString(sipHash64(number, 40 + j) % 40)),
                     range(nsparse))),
        arrayConcat(
            [ev,
             ['account', 'commerce', 'match', 'progress', 'social', 'system'][1 + e % 6],
             uid,
             concat('s', toString(h3 % 5000000)),
             ['kr', 'kr', 'kr', 'jp', 'tw', 'us', 'eu', 'sea'][1 + h4 % 8],
             ['ios', 'android', 'android', 'pc'][1 + bitShiftRight(h2, 20) % 4],
             concat('4.5.', toString(bitShiftRight(h3, 16) % 10)),
             toString(bitShiftRight(h4, 16) % 20),
             concat('gs-', toString(bitShiftRight(h1, 24) % 200)),
             concat('t', toString(bitShiftRight(h2, 40) % 20)),
             res,
             ['200', '200', '200', '200', '201', '400', '404', '500'][1 + bitShiftRight(h4, 32) % 8],
             if(bitShiftRight(h1, 40) % 2 = 0, 'true', 'false')],
            arrayMap(i -> multiIf(
                    i = 1, concat('item_', toString(sipHash64(number, 10 + i) % 5000)),
                    i = 2, toString(sipHash64(number, 10 + i) % 100),
                    i = 3, if(sipHash64(number, 10 + i) % 2 = 0, 'true', 'false'),
                    i = 4, toString(sipHash64(number, 10 + i) % 10000),
                    i = 5, ['gem', 'gold', 'krw', 'usd'][1 + sipHash64(number, 10 + i) % 4],
                    i = 6, toString(sipHash64(number, 10 + i) % 3),
                    i = 7, concat('stage_', toString(sipHash64(number, 10 + i) % 500)),
                    concat('reason_', toString(sipHash64(number, 10 + i) % 50))),
                range(1, 9)),
            arrayMap(j -> concat('v', toString(sipHash64(number, 60 + j) % 100000)), range(nsparse)))
    ) AS LogAttributes
FROM
(
    SELECT
        number,
        sipHash64(number, 1) AS h1,
        sipHash64(number, 2) AS h2,
        sipHash64(number, 3) AS h3,
        sipHash64(number, 4) AS h4,
        h1 % 30 AS e,
        ['login', 'logout', 'purchase', 'refund', 'match_start', 'match_end', 'stage_clear', 'stage_fail',
         'item_use', 'item_craft', 'gacha_pull', 'reward_claim', 'friend_add', 'guild_join', 'chat_send',
         'mail_open', 'quest_accept', 'quest_complete', 'pvp_start', 'pvp_end', 'shop_open', 'ad_view',
         'tutorial_step', 'level_up', 'energy_use', 'energy_buy', 'season_pass', 'coupon_use', 'crash_report',
         'sync'][1 + e] AS ev,
        concat('u', toString(h2 % 1000000)) AS uid,
        if(bitShiftRight(h3, 32) % 100 < 90, 'ok', if(bitShiftRight(h3, 32) % 100 < 98, 'fail', 'timeout')) AS res,
        bitShiftRight(h4, 48) % 4 AS nsparse
    FROM numbers(10000000)
);
