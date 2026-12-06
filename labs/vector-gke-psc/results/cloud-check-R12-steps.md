# R12 UI steps: `kong_access` with QueryParams as a Managed ClickStack source, 2026-12-06

Service: ClickHouse Cloud, AWS Seoul (ap-northeast-2), ClickHouse 26.8.1.969. Managed ClickStack
opened from the Cloud console (service → product switcher → Observability), the same screens as
[`../../custom-table-sources`](../../custom-table-sources/) (v2.47.0 on 2026-12-04; the version was
not read again in this run). Browser: Chrome, window 1512 × 732. Account: the organization's admin
user. No other user was used.

Data: the scratch run of the same steps as [`../cloud-check/check.sh`](../cloud-check/check.sh),
01:32–01:34 UTC, kept (`KEEP=1` equivalent) while the screens below were taken. Run A at 01:33:02
UTC (old config, before `ADD COLUMN`), run B at 01:33:36 UTC (new config): 20 `kong_access` rows,
10 per run. In this earlier run the `band` call also carried `run=B`, so no B row had an empty map;
the committed script drops that parameter for `band` ([`cloud-check-R12.txt`](cloud-check-R12.txt)
shows `{}` for it). The same SQL checks as in R12 ran against these rows before the screens:
3 of 3 run-A rows with the header before the cleanup, 0 after, 0 rows with `SECRET` left.

Time is UTC, when the screenshot was taken (to the second). "UI message" is the text as shown.

| # | UTC | Action | UI message / what is on screen | Image |
|---|---|---|---|---|
| 07 | 01:36:05 | Team settings → Sources → Add source. Name `Kong access QP`, Database `qp_lab`, Table `kong_access`; Default Select `Timestamp, Gateway, Api, Method, Path, Status, QueryParams` | Toast "Automatically inferred source configuration from table schema.", Timestamp Column `Timestamp` | [07](../images/07-qp-default-select.webp) |
| 08 | 01:36:31 | Configure Optional Fields: Service Name `Api`, Log Level `if(Status >= 500, 'error', 'info')`, Body `concat(Method, ' ', Path, ' ', toString(Status))` | "Expression is valid." under each | [08](../images/08-qp-optional-fields.webp) |
| 09 | 01:36:38 | Log Attributes Expression shows "Detected `QueryParams` — apply"; apply | Log Attributes Expression `QueryParams`. Resource Attributes also offers `QueryParams`: left empty | [09](../images/09-qp-log-attributes.webp) |
| 10 | 01:36:47 | Save New Source | "Review source configuration": "Body Expression is set but Implicit Column Expression is empty. Bare-text Lucene search will fall back to Body Expression." | [10](../images/10-qp-review-dialog.webp) |
| 11 | 01:36:55 | Use this value | "Source created" | [11](../images/11-qp-source-created.webp) |
| 12 | 01:37:32 | Search, source `Kong access QP`, last 15 minutes | "20 results"; QueryParams is one column showing the map as JSON (`{"flag":"","page":"2","q"…`, `{"keyword":"드라마",…`), cut at the window edge; run-A rows `{}` | [12](../images/12-qp-search-column.webp) |
| 13 | 01:37:40 | Filters → QueryParams | "QueryParams {10}": one entry per key (`ch`, `keyword`, `lang`, `page` (2), `q`, `run`, `section`, `size`, `sort`, `tag`) | [13](../images/13-qp-keys-facet.webp) |
| 14 | 01:37:57 | Lucene `QueryParams.tag:"a,b"`, Run | "2 results": catalog on both gateways | [14](../images/14-qp-lucene-tag.webp) |
| 15 | 01:38:04 | Open the first row | Header `GET /v1/catalog/contents 200`, Service `catalog`; Log Attributes → QueryParams "6 keys": flag `""`, page `"2"`, q `"한글 x"`, run `"B"`, size `"20"`, tag `"a,b"` | [15](../images/15-qp-row-detail.webp) |
| 16 | 01:38:20 | Lucene cleared; SELECT `Timestamp, Api, Path, QueryParams['page'] AS page, QueryParams['keyword'] AS keyword, QueryParams['tag'] AS tag`, Run | "20 results"; one column per key: page `2` / `1`, keyword `드라마`, tag `a,b`, empty where the key is absent | [16](../images/16-qp-per-key-columns.webp) |
| 17 | 01:39:23 | Cleanup: Team settings → Sources → Kong access QP → Delete → Confirm Delete | Kong access QP no longer listed; the other sources unchanged | [17](../images/17-qp-source-deleted.webp) |

After step 17: `DROP DATABASE qp_lab SYNC` at 01:39:31 UTC (`system.databases` count 0). The
committed script ran afterwards (01:41–01:42 UTC) and dropped its own `qp_lab` at the end.

SQL on the same rows (scratch run, before the screens), for steps 12–16:

```
UserAgent  Gateway  Api      QueryParams
lab-qp/A   *        *        {}                                    -- 10 rows, before ADD COLUMN
lab-qp/B   *        catalog  {'flag':'','page':'2','q':'한글 x','run':'B','size':'20','tag':'a,b'}
lab-qp/B   *        home     {'lang':'ko','run':'B','section':'top'}
lab-qp/B   *        live     {'ch':'7,9,12','run':'B'}
lab-qp/B   *        search   {'keyword':'드라마','page':'1','run':'B','sort':'recent'}
lab-qp/B   *        band     {'run':'B'}
```
