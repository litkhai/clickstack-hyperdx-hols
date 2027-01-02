# STATUS.md

**As of 2026-12-30 (run)** — `labs/retention-cost/` added and run from an empty state on the local all-in-one 2.49.0 (ClickHouse 26.10.3.7): eight codec variants, twelve ways to expire data and a day that expires hour by hour, from `system.part_log`; #2 has nothing left. **As of 2026-12-30 (run)** — `labs/trace-sampling/` added and run on the local all-in-one 2.49.0 (ClickHouse 26.10.3.7) with otelcol-contrib 0.167.0: three seeds of 30,000 traces and one control without the `usetracestate` feature gate; the weighted counts also read through ClickStack's chart API (part of #2). **As of 2026-11-30 (run, K6 backlog)** — `labs/privatelink-gateway/` K6 now samples the Kafka backlog during the burst (an upper bound, ClickHouse counted before the ingest counter) and times the drain from the generator's exit (#191). Re-run on a third stack (07:00–07:47Z, ≈ $1.14), verified on ClickHouse Cloud 26.6.1.2455 and otelcol-contrib 0.155.0: backlog at most 19,950 traces during the burst, the full count at most 37 s after the last send (2026-10-14: 129,471, 92 s; the cause of the difference was not investigated); the gateway 261,718 of 261,718. Destroy 95 of 95. **As of 2026-11-30 (run, K6)** — `labs/privatelink-gateway/` K6 re-run on a second stack with `enable_kafka = true` after #188 rewrote `burst()` (06:06–06:46Z, ≈ $0.99 at list rates), verified on ClickHouse Cloud 26.6.1.2455 and otelcol-contrib 0.155.0: Kafka path 253,229 traces drained before the first check after the burst, the gateway 260,934 of 260,934 with peak queue 6,900 and nothing refused. The drain time is not comparable with 2026-10-14's (the new sampling loop sees the burst end later). Destroy 95 of 95 (#189). **As of 2026-11-30 (run)** — `labs/privatelink-gateway/` re-run in `ap-northeast-2` from an empty Terraform state (03:35–04:43Z, ≈ $1.73 at list rates), verified on ClickHouse Cloud 26.6.1.2455 and otelcol-contrib 0.155.0 for V4 and V8. #107 fixed: the outage and V4 scripts block a security group rule in place (`modify-security-group-rules`, source `192.0.2.0/32`), so it keeps its ID and `terraform plan` exits 0 afterwards; reproduced first with the old scripts (plan wants to create the rule, apply fails on `InvalidPermission.Duplicate`). #108: an optional `c7g.2xlarge` generator (`load_generator_type`) with 32 telemetrygen containers reached V8's overload control. One `t4g.small` gateway accepted about 125,000 spans/s at 192 % CPU of 2 vCPU, did not queue or refuse beyond that, and the senders dropped the rest; V8's negative now passes on that case and counts span rows. Also fixed: the ingest password needs a digit. Everything destroyed (72 of 72). **As of 2026-11-29 (run)** — `labs/privatelink-gateway/` K1–K4 re-run in `ap-northeast-2` from an empty Terraform state with `enable_kafka = true` (09:16–10:22Z, ≈ $1.63 at list rates), verified on ClickHouse Cloud 26.6.1.2455 and otelcol-contrib 0.155.0: K1 passed on the first run with the topics auto-created after the consumers joined (`earliest`), K2's gw-default delivered 4905 of 5000 counted after its queue drained (2026-10-14: 4910), K3 and K4 passed; everything destroyed (#106). **As of 2026-11-06 (run)** — `labs/hostmetrics-volume/` ran on EC2 in `ap-northeast-2`, one account (apply 04:43Z → destroy 05:27Z, otelcol-contrib 0.155.0, Linux `t4g.small` AL2023 arm64 and Windows Server 2022 `t3.medium`): 30.22-minute volume window (Linux 130 points/scrape and 3,856 B/min, Windows 68 and 2,912 B/min), a stop/start test of four Windows process-down methods (A process scraper, B perfcounters, C `windows_service`, D check script) and source VPC → endpoint service → gateway reachability (#127). `labs/process-down-alerts/` ran on the local all-in-one 2.42.0: a group-by alert does not fire for a series that stopped; a SQL tile against an expected list does, in 76 s (#128). `otel-profiles/profiles/windows-host` added (Tier B) from those runs: pieces verified, the assembled profile and `install.ps1` not run as a whole. **As of 2026-10-14 (run)** — `labs/privatelink-gateway/` ran end to end in `ap-northeast-2`, one AWS account (apply → setup → checks → destroy, 06:34–09:37Z, ≈ $4.39 at list rates): verified on ClickHouse Cloud 26.6.1.2326, Managed ClickStack (version not recorded) and otelcol-contrib 0.155.0 for V1–V7, V8 positive, V9 and K1–K6. `ip_access = []` means deny all, and the console's SQL console and Managed ClickStack still query the service. Fixed during the run and re-run: the ingest password (Cloud requires a special character), V6's staleness markers, the Kafka consumers' `latest` start, K2's overflow control. Open: security group rule drift after the outage scripts ([#107](https://github.com/litkhai/clickstack-hyperdx-hols/issues/107)), V8's overload control not reached with one generator ([#108](https://github.com/litkhai/clickstack-hyperdx-hols/issues/108)); K7 not run. Earlier on 2026-10-14 — `labs/privatelink-gateway/` added as a plan only: the vendor-documented facts with read dates, nine checks with positive and negative controls plus seven (K1–K7) for an optional Kafka buffer, the test environment and the cost line items; then Terraform, collector configs (otelcol-contrib 0.155.0) and check scripts, validated locally but not applied, so no `Verified on …` line (#104). As of 2026-10-08 — nine labs published to the notes site as cards, each with topic tags: `clickstack-config`, `labs/apm-workflows`, `labs/ch2otel`, `labs/elastic-migration`, `otel-profiles`, `otel-profiles/profiles/aws-rds-mysql`, `otel-profiles/profiles/mysql` and both workshops (`docs/labs.json`, the only committed file under `docs/`, #99). Their READMEs link the notes articles that cite them (#97). `labs/ch2otel/` README lists the metric RMVs the template creates; traces and sessions are table-only (#100). No lab re-run, so no `Verified on …` line changed. As of 2026-10-07 — `labs/elastic-migration/dashboards/`: the HyperDX tile output, checked through MCP (#58). `labs/elastic-migration/ingest/`: Filebeat processors and Logstash filters convert through the same step list and are checked against Filebeat 8.17.0 and Logstash 8.17.0 (#59). As of 2026-10-06 — `labs/elastic-migration/ingest/`: `network_direction` converted, `on_failure` emulated for grok and dissect, ClickStack's JSON re-parse shown by a fixture and flagged; `community_id`, `redact`, `fingerprint` stay unsupported with checked reasons (#64). `labs/elastic-migration/`: the manifest records each field's Elasticsearch type and alias target, and `dashboards/lucene_sql.py` reads them (a `wildcard` field is a keyword, a range type unsupported); no column made `Nullable` (#62). `labs/elastic-migration/data/idmap/` on Cloud 26.6.1.2292: `SSD_CACHE` with its `PATH` works; `SYSTEM RELOAD DICTIONARY` reloads one replica only, so reload `ON CLUSTER` and check every replica; memory ceiling read, not measured; the `s3()` load not run, by decision (#41). `labs/elastic-migration/data/load.sh` reads float columns as text and casts them, since ClickHouse's input formats do not round floats correctly: 0 of 300,000 rows off, from 989 (#61). `clickstack-config/`: the Error count tile's filter moved onto its select item, since the API dropped it from the tile and the tile counted every log (#60). `labs/apm-workflows/` closed as it stands (#66): S1 verified, S2 alerts and S3 comparison built but not verified, S4–S7 documentation only. As of 2026-10-03: `labs/apm-workflows/` built. As of 2026-10-02: split out of [litkhai/clickhouse-hols](https://github.com/litkhai/clickhouse-hols/tree/pre-split-2026-10) with history.

## CI

`checks` on pull requests: one job, `guard` — gitleaks and the three hygiene checks
(tracked files shadowed by an ignore rule, Terraform state or archives, `/Users/` paths).
`links`, `syntax`, `otel-profiles` and `terraform` run only by hand
(`gh workflow run checks.yml --ref <branch>`), or locally with the same scripts (#67).
`pages` (on push to `main`): builds the site with `.github/scripts/build_site.py` and deploys
it to https://litkhai.github.io/clickstack-hyperdx-hols/. Each page sits at its own
repository path — `/labs/elastic-migration/`, `/otel-profiles/` — so a URL mirrors the tree.
GitHub secret scanning and push protection are on.

## Inventory

38 pages across four areas of the README tables (2027-01-02): 34 in `labs/`, two in `workshops/`, plus
`otel-profiles/` and `clickstack-config/`. Both workshops are bilingual and run on the local `_base/` (#3): verified on
2026-12-25 with ClickHouse 26.8.7.19 and ClickStack/HyperDX 2.39.1, `bin/check.sh` 11/11 (`o11y-vector-ai`) and 9/9
(`observability-waf`); their Cloud sections were not run.

8 OTel profiles in `otel-profiles/` — `linux-host`, `windows-host`, `gpu-nvidia`, `baremetal-node`, `virt-kvm`,
`virt-vsphere`, `mysql`, `aws-rds-mysql`.
**Two verified, in Docker only**: `linux-host` (Docker Desktop's VM as the host, syslog from
Ubuntu 24.04 and 22.04 rsyslog fixtures) and `mysql` (MySQL 8.4.11 container, both tiers), via
`_base/docker-compose.otel-verify.yml`. Neither has run on a physical or cloud Linux host. The
other five each need their own class of hardware (or, for `aws-rds-mysql`, a real RDS instance),
so they carry no `Verified on …` line.

`labs/log-pattern-exclusion/` ran end to end on 2026-11-02 against the local all-in-one 2.39.1
(ClickHouse 26.8.7.19): `bin/check.sh` 11/11, cost in `results/`. The HyperDX UI was not driven;
its behaviour is read from the 2.39.1 source (#110).

`_base/` has the local OSS stack and the Cloud target shape, plus `bin/check.sh` (readiness)
and `bin/verify.sh` (telemetry through to search). `verify.sh` is verified end to end on
ClickStack 2.39.1 (ClickHouse 26.8.7.19), with a negative control showing the OTLP receiver
refuses a wrong key. Its first run found the search layer passing on an error response; that
is fixed.

Four services sit behind compose profiles (and one more override, `docker-compose.ingest-verify.yml`, for `ingest/check.py`), for `labs/elastic-migration/` only, so a plain
`docker compose up -d` is unaffected:

| Service | Port | Profile | What it is |
|---|---|---|---|
| `elasticsearch` | 9200 | `elastic` | the source cluster, security off — the quick path |
| `elasticsearch-secure` | 9201 | `elastic-secure` | the same version with security **on**, which is the 8.x default; this is what the authenticated path is verified against |
| `clickhouse-target` | 8124 / 9001 | `elastic`, `migration` | the migration destination, pinned separately from the ClickStack bundle |
| `grafana` | 3000 | `grafana` | Grafana with `elasticsearch` and `clickhouse-target` provisioned as data sources, for `dashboards/` |

Version pins, and why they differ from each other:

| Pin | Version | Why |
|---|---|---|
| `clickstack` | 2.39.1 (bundles ClickHouse 26.8.7.19) | the version `otel-profiles/` was written against |
| `elasticsearch`, `elasticsearch-secure` | 8.17.0 | the version the migration these labs were built for runs |
| `clickhouse-target` (`migration` profile) | 26.6.8.7 | newest public patch of the 26.6 line ClickHouse Cloud's regular release channel runs (a live Cloud service reports `26.6.1.2191`) |
| `grafana` | 13.2.3, plugins `elasticsearch` 12.9.1 and `grafana-clickhouse-datasource` 4.22.0 | latest stable on 2026-10-02. Since Grafana 13 the Elasticsearch data source is a separate plugin installed at startup, so it is pinned too |

`labs/elastic-migration/` verifies against the last two, not the ClickStack bundle: a
migration must not be verified against a newer ClickHouse than its destination.

`clickstack-config/` applies and destroys cleanly against the local OSS stack. **Not verified
against Cloud** — that needs org credentials, so no `Verified on …` line.

`labs/elastic-migration/data/` is written and verified end to end on Elasticsearch 8.17.0
into ClickHouse 26.6.8.7. Each tool carries its own `Verified on …` line:

| Tool | What it does |
|---|---|
| `plan.py` | sizes the move and cuts it into row-equal chunks; refuses a pattern whose indices disagree about a field's type |
| `mapping_to_ddl.py` | `_mapping` to DDL, every field classified, and the sort key measured and marked `NEEDS REVIEW` rather than defaulted silently |
| `export.py` | PIT + `search_after` per slice, checkpointed and resumable |
| `load.sh` | NDJSON into ClickHouse, resumable per part |
| `run.py` | one run state for the whole migration: `pending → exported → loaded → verified`, and with `--translate` `→ translated → reconciled` (ID translation per chunk, quarantine counts, `--retranslate`); retries, `--status` |
| `parity_checks.py` | query pairs, one per system; `--plan` checks slice coverage across every chunk of a plan |
| `es_client.py` | Elasticsearch auth and TLS for all of the above |
| `idmap/` | ID translation in ClickHouse, with the case matrix as 70 executable assertions and the dictionary layouts measured |

`labs/elastic-migration/dashboards/` is written and verified end to end on Grafana 13.2.3
(Elasticsearch data source 12.9.1, ClickHouse data source 4.22.0), Elasticsearch 8.17.0 and
ClickHouse 26.6.8.7. `convert.py` rewrites a Grafana dashboard's Elasticsearch targets as SQL
on the ClickHouse data source, classifying each one and emptying what it cannot convert
(`[NOT CONVERTED]`). `check.py` runs both through Grafana's `/api/ds/query` and compares: on
the 50-target fixture, 32 PASS, 4 PASS~ (inside a stated tolerance), 14 EMPTIED, 0 MISMATCH.
The same panels also become HyperDX tiles (`to_hyperdx.py`, #58), checked by running every saved
tile through HyperDX's MCP tool against Elasticsearch: of 50 targets, 16 converted all PASS (one
inside the Float32 tolerance), 15 needs review with 2 MISMATCH from the terms ranking, 19 unsupported.

`labs/elastic-migration/ingest/` is written and verified end to end on Elasticsearch 8.17.0
and ClickStack 2.39.1 (collector otelcol-hyperdx 0.155.0). `convert.py` turns an Elasticsearch
ingest pipeline into an `otel-profiles`-shaped collector fragment, every processor classified
and the unconvertible ones left as comments. `check.py` runs the same lines through
`_simulate` and through ClickStack's collector into `otel_logs`, and compares by SQL: on 21
fixture pipelines and 75 lines, 51 PASS, 17 REVIEW, 7 UNSUPPORTED, 0 MISMATCH (2026-10-06,
after `network_direction`, `on_failure` for grok and dissect, and the JSON re-parse note, #64).
`otel-profiles/bin/lint.sh` now also takes a directory path. Filebeat processors convert too
(`convert.py --filebeat`), checked against Filebeat 8.17.0's own output: 5 fixtures, 20 lines,
15 PASS, 3 REVIEW, 2 UNSUPPORTED, 0 MISMATCH (2026-10-07). Logstash filters too (`convert.py --logstash`),
checked against Logstash 8.17.0: 6 fixtures, 25 lines, 18 PASS, 5 REVIEW, 2 UNSUPPORTED, 0 MISMATCH (2026-10-07, #59).

`labs/elastic-migration/AGENTS.md` is written for an agent **running** a migration rather
than changing the lab, and opens with what the lab does not do.

`labs/apm-workflows/` runs entirely inside a ClickHouse Cloud service with Managed ClickStack: an eleven-service shop
generated in SQL by refreshable materialized views (8-day backfill plus live, TTL 30 days), fault switches as rows, and
a ClickStack dashboard (21 SQL tiles) created through the Cloud API. **S1 verified** on ClickHouse 26.6.1.2191 (Cloud,
ap-northeast-2) with Managed ClickStack, 2026-10-03: the replayed S1 check passes 44 of 44 assertions and restores the
block exactly — before the background noise was added; not re-run with it. Background WARN/ERROR noise and small
incidents written ahead by `rmv_incidents` run in live (a manual 3-minute incident showed its errors only inside its
window). S2: six tile alerts to Slack are applied, their firing not verified. S3: `sql/s3_deploy_compare.sql`, a
no-deploy window comes out stable for all services, a real deploy not compared. S4–S7 are documentation only.

## Open work

Tracked as issues — [all open](https://github.com/litkhai/clickstack-hyperdx-hols/issues) · [needs a re-run](https://github.com/litkhai/clickstack-hyperdx-hols/issues?q=is%3Aopen+label%3Are-verify):

- [Roadmap: trace sampling and retention cost, neither scheduled](https://github.com/litkhai/clickstack-hyperdx-hols/issues/2)
- [Dashboard skills design](https://github.com/litkhai/clickstack-hyperdx-hols/issues/5)
