# R13 UI steps: empty row detail with a Float32 column in Default Select, 2026-12-07

Service: ClickHouse Cloud, AWS Seoul (ap-northeast-2), ClickHouse 26.8.1.969. Managed ClickStack
opened from the Cloud console (service → product switcher → Observability). Browser: Chrome,
window 1512 × 732. Account: the organization's admin user.

Why: a customer source on `kong_access` showed `QueryParams` in the list and the key filters, but
the row detail was empty ("No body for this event.", nothing under Overview), with or without a
Lucene condition. Their Default Select had `RequestTime` in it; R12's did not.

Data: scratch table `rowdetail_lab.kong_access` with the lab's column types for the columns the
customer selects (`RequestTime Nullable(Float32)`, `QueryParams Map(LowCardinality(String), String)`,
same `ORDER BY`, no block-number or block-offset columns). 12 rows inserted with `now64(3) - number`,
`RequestTime` cycling 0.004 / 0.053 / 0.12, `QueryParams` with keys `age_rating`, `agent`, `page`.

SQL first (same service, temporary table, the `WHERE` shape HyperDX builds for a row):

```
-- RequestTime shown as 0.004 and 0.053
... WHERE Api='catalog' AND Status=200 AND RequestTime=0.004              -> 0 rows
... WHERE Api='catalog' AND QueryParams=JSONExtract('{"age_rating":"19"}',
          'Map(LowCardinality(String), String)')                          -> 1 row
... WHERE toString(RequestTime)='0.004'                                   -> 1 row
```

HyperDX (`packages/app/src/hooks/useRowWhere.tsx`, main on 2026-12-07) resolves a row from the
primary key plus `_block_number`/`_block_offset` only when the table persists both; otherwise every
selected column goes into the `WHERE`, numbers as `col = <value>`. A Float32 value read back as
0.004 is not equal to the Float64 literal 0.004.

Time is UTC, when the screenshot was taken (to the second).

| # | UTC | Action | UI message / what is on screen | Image |
|---|---|---|---|---|
| 18 | 02:56:09 | Team settings → Sources → Add source. Name `Row detail lab`, `rowdetail_lab.kong_access`, Timestamp `Timestamp`, Default Select `Timestamp, Cluster, Gateway, Api, Method, Path, Status, RequestTime, Pod, QueryParams`; Configure Optional Fields: Log Attributes Expression "Detected `QueryParams` — apply"; Body Expression left empty | Log Attributes Expression `QueryParams`; then "Source created" | [18](../images/18-rd-log-attributes.webp) |
| 19 | 02:57:43 | Search, source `Row detail lab`, 10:46–11:57 KST; 12 results; open the first row | Header "Log", "No body for this event.", Overview empty: no time, no attributes (the customer's screen) | [19](../images/19-rd-float-empty-detail.webp) |
| 20 | 02:58:07 | Close; SELECT without `RequestTime`; Run; open the first row | Time "Dec 7 11:56:51 AM", Log Attributes → QueryParams "3 keys": age_rating `"15"`, agent `"lab"`, page `"0"` | [20](../images/20-rd-without-float-detail.webp) |
| 21 | 02:58:28 | Close; SELECT with `toString(RequestTime) AS RequestTime` in its place; Run; open the first row | Same detail as 20 | [21](../images/21-rd-tostring-detail.webp) |
| 22 | 02:58:35 | Close; scroll the list right | RequestTime column shows 0.004, 0.053, 0.12 | [22](../images/22-rd-tostring-list.webp) |

Cleanup: Team settings → Sources → Row detail lab → Delete → Confirm Delete (the source list no
longer shows it); `DROP DATABASE rowdetail_lab SYNC` (`system.databases` count 0).

Not run: the source's Default Select saved with `toString(...)` (steps 20–21 change the search
page's SELECT, which builds the same row lookup); other Float32 columns
(`UpstreamConnectTime`, `UpstreamHeaderTime`, `UpstreamResponseTime`), which take the same path.
