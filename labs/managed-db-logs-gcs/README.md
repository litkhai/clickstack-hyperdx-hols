# Managed-database logs from a bucket into ClickStack: audit and CRUD views

[English](#english) | [한국어](#한국어)

## English

Verified on ClickHouse Cloud 26.8.1.969 (AWS ap-northeast-2) with Managed ClickStack app 2.47.0 and ClickPipes object storage (S3, *Any order* with SQS and *Lexicographical order*), 2026-12-04. The log files are generated in the layout and field shapes Google documents for Cloud SQL for MySQL logs exported to Cloud Storage. No Cloud SQL instance or GCS bucket was used; see [What was run and what was not](#what-was-run-and-what-was-not).

**The question.** A team on Managed ClickStack (GCP) exports its managed MySQL logs (assumed here to be Cloud SQL for MySQL) to a GCS bucket through a Cloud Logging sink. How do the files get into ClickHouse, and what audit and CRUD views can ClickStack show? PostgreSQL, SQL Server, Cassandra and a self-installed MongoDB come later.

### Answer

1. **Load with a ClickPipe (object storage), continuous, in *Any order*.** The pipe reads each file as one JSON object per line (`JSONAsObject`) into a raw table with one `JSON` column. A materialized view turns every LogEntry into a row of an OTel-shaped log table (`db_logs`), and that table is a ClickStack log source. On GCS, *Any order* is driven by a Pub/Sub subscription on the bucket's `OBJECT_FINALIZE` events. It needs service-account authentication; HMAC keys are not enough ([ClickPipes GCS docs](https://clickhouse.com/docs/integrations/clickpipes/object-storage/gcs/overview), read 2026-12-03).
2. **Do not use the default *Lexicographical order* on a sink bucket.** Measured: after the initial load, one new hour of four logs plus two late `_A0` shards (audit, general) arrived. The *Any order* pipe took all 6 files in about 22 s. The lexicographic pipe took 1 of 6 and never took the other 5 (2,492 entries), because a Cloud Logging sink writes each log to its own folder (`cloudaudit.googleapis.com/…` sorts before `cloudsql.googleapis.com/mysql.err/…`) and writes late entries as `_An` shards named after an earlier hour.
3. **What ClickStack shows** (counts from the UI, each equal to the SQL count):

   | Search (Lucene) | What it answers | Rows |
   |---|---|---|
   | `LogType:audit DbOperation:DELETE` | every DELETE, with user, table and statement | 111 |
   | `LogType:audit DbUser:support SeverityText:ERROR` | one user's denied statements (error 1142) | 43 |
   | `LogType:audit (DbOperation:DROP OR DbOperation:ALTER OR DbOperation:GRANT)` | schema and privilege changes | 33 |
   | `LogType:audit DbTable:payments` | who touched one table | 505 |

   A dashboard (5 tiles): statements per type, errors and denied statements, slow queries per user, slowest query in seconds, writes per user.
4. **Use the audit log for "who did what".** The general log has no user on a `Query` line, only on the `Connect` line of that thread, so per-statement user, database and result come from the database audit plugin (`cloudsql_mysql_audit`). Its entries land in the Data Access audit log, which is off by default ([Cloud SQL database auditing](https://docs.cloud.google.com/sql/docs/mysql/db-audit), read 2026-12-03).

### Layout

```
Cloud SQL ──▶ Cloud Logging ──sink──▶ bucket: <LOG_ID>/YYYY/MM/DD/HH:00:00_HH:59:59_S0.json (+ _An late shards)
                                          │  object-created event (GCS: Pub/Sub, here: SQS)
                                          ▼
                          ClickPipe "Any order", JSONAsObject ──▶ dblog_lab.raw_any (entry JSON, _file = object key)
                                                                        │ mv_db_logs
                                                                        ▼
                                                     dblog_lab.db_logs (OTel log columns) ──▶ ClickStack log source
```

Four logs, one table. `LogType` is `audit`, `general`, `slow` or `error`. `DbUser`, `DbOperation` and `DbTable` are materialized from `LogAttributes` (`db.user`, `db.operation.name`, `db.collection.name`; OTel semantic-convention names), and the audit result is kept in `db.response.status_code` and `db.audit.status`.

### Steps (screens)

The full step log with UTC times and the exact UI messages: [`results/2026-12-04-steps.md`](results/2026-12-04-steps.md).

| # | Screen | |
|---|---|---|
| 1 | Data sources → Create ClickPipe | [`01`](images/01-clickpipes-source.webp) |
| 2 | Amazon S3, IAM role, path `…/**/*.json`, Continuous ingestion: the default *Lexicographical order* and its rule | [`02`](images/02-connection-lexicographic.webp) |
| 3 | *Any order* and the SQS queue URL | [`03`](images/03-connection-any-order.webp) |
| 4 | Incoming data: the role is accepted, 12 files listed, file type `JSONAsObject` | [`04`](images/04-incoming-data.webp) |
| 5 | Parse information: one `json` column and the virtual columns `_path`, `_file`, `_size`, `_time` | [`05`](images/05-parse-information.webp) |
| 6 | Existing table `dblog_lab.raw_any`: `json` → `entry`, `_path` → `_file` (`_file` is only the object name) | [`06`](images/06-existing-table-mapping.webp) |
| 7 | Permissions: *Full access*, because the destination feeds a materialized view | [`07`](images/07-permissions-full-access.webp) |
| 8 | Created; the second pipe (lexicographic) is created with `lab.py pipe-lexi` | [`08`](images/08-pipe-created.webp) |
| 9 | After the late files: 3,840 records (lexicographic) against 6,332 (any order) | [`09`](images/09-pipes-after-late-files.webp) |
| 10 | Pipe metrics: files ingested 12 and 6 | [`10`](images/10-any-order-metrics.webp) |
| 11–13 | ClickStack → Team settings → Sources → Add source: inferred from the schema, Default Select, saved | [`11`](images/11-source-inferred.webp) · [`12`](images/12-source-default-select.webp) · [`13`](images/13-source-created.webp) |
| 14–19 | Search: everything, the four searches above, one audit entry's attributes | [`14`](images/14-search-all.webp) · [`15`](images/15-search-audit-delete.webp) · [`16`](images/16-search-support-denied.webp) · [`17`](images/17-audit-entry-attributes.webp) · [`18`](images/18-search-ddl-grant.webp) · [`19`](images/19-search-table-payments.webp) |
| 20 | Dashboard "Cloud SQL MySQL audit" | [`20`](images/20-dashboard.webp) |
| 21 | After `lab.py cleanup`: no lab pipe left | [`21`](images/21-pipes-after-cleanup.webp) |

### On GCS, for the team's service on GCP

What changes from this run (documented, not run):

- **URL**: `https://storage.googleapis.com/<bucket>/**/*.json`. The GCS ClickPipe uses the XML API, so the path takes that prefix, not `gs://`.
- **Authentication**: in the console, *Credentials* (HMAC), *Service Account* (a JSON key) or *Public* (screens seen 2026-12-03). *Any order* needs a service account. The Cloud API also offers `SERVICE_ACCOUNT_WORKLOAD_IDENTITY` (Beta), which needs no key: you grant the ClickPipes principal `roles/storage.objectViewer` on the bucket and `roles/pubsub.subscriber` + `roles/pubsub.viewer` on the subscription. Whether a service supports it: `GET …/services/{id}/clickpipes/context` → `gcpWorkloadIdentity`. On this AWS service it returned `supported: false`. Check it on the GCP service.
- **Events**: a Pub/Sub notification on the bucket for `OBJECT_FINALIZE`, and one subscription per pipe, given as `projects/<p>/subscriptions/<s>`.
- **Latency**: a Cloud Logging sink writes hourly batches, and the files "typically appear within 2 to 3 hours" ([export to Cloud Storage](https://docs.cloud.google.com/logging/docs/export/storage), read 2026-12-03). The pipe adds seconds (22 s here). For audit searches within minutes, a sink to Pub/Sub with a Pub/Sub ClickPipe is the path to test next.
- **Duplicates**: the same page says exported entries can be duplicated. `insertId` is kept in `gcp.insert_id`. A `ReplacingMergeTree` keyed on it would remove them at merge time (not done here).

### Other paths, weighed (not run)

- **`gcs()` / `s3()` with a refreshable materialized view**: works with HMAC keys, but the view has to remember which files it has read (a glob over the whole bucket gets slower as it grows), and it runs on the service's own compute.
- **S3Queue table engine**: tracks files itself and has ordered and unordered modes. It runs inside the service, and the keys sit in the table definition or a named collection. Not tried on Cloud for this lab.
- **ClickPipes**: separate compute, retries, an error table, a UI, and the event-driven mode measured here. It was picked for that reason.

### Cost (price list × usage)

The console created both pipes at 125 millicores / 0.5 GB (`GET …/clickpipes`), which is the 0.0625-unit size. ClickPipes compute is $0.20 per unit-hour, and object-storage pipes pay compute only ([ClickPipes billing](https://clickhouse.com/docs/products/cloud/reference/billing/clickpipes/clickpipes-for-streaming-and-object-storage.md), read 2026-12-03). One pipe running all month: 0.0625 × $0.20 × 730 h ≈ **$9.13**. This lab: two pipes for about 16 minutes ≈ $0.007. Not included: ClickHouse storage and compute for the inserts, bucket and Pub/Sub or SQS charges, and egress when the bucket and the service are in different regions or clouds.

### Where the shapes come from

| Part | Source | Confirmed in the docs |
|---|---|---|
| Object path `LOG_ID/YYYY/MM/DD/HH:MM:SS_HH:MM:SS_Sn.json`, `_An:<unix>` late shards | [export to Cloud Storage](https://docs.cloud.google.com/logging/docs/export/storage) | yes |
| LogEntry fields (`insertId`, `logName`, `resource`, `timestamp`, `receiveTimestamp`, `severity`, `textPayload` / `protoPayload`) | [LogEntry](https://docs.cloud.google.com/logging/docs/reference/v2/rest/v2/LogEntry) | yes |
| `resource.type = cloudsql_database`, labels `database_id` (`project:instance`), `project_id`, `region` | [SecOps Cloud SQL parser](https://docs.cloud.google.com/chronicle/docs/ingestion/default-parsers/gcp-cloudsql) | yes |
| Log IDs `cloudsql.googleapis.com/mysql-general.log`, `…/mysql.err` | [Cloud SQL for MySQL logging](https://docs.cloud.google.com/sql/docs/mysql/logging) | yes |
| `…/mysql-slow.log` as a log ID, and one entry per slow query (not one per line) | — | **no** |
| Audit entries in `cloudaudit.googleapis.com/data_access`; `protoPayload.request.query`, `protoPayload.request.ip` | [db-audit](https://docs.cloud.google.com/sql/docs/mysql/db-audit), SecOps parser | yes |
| Other audit fields: `request.@type = …MysqlAuditEntry`, `methodName = cloudsql.instances.query`, `privUser`, `cmd`, `db`, `errCode`, `status`, `threadId`, `queryId` | — | **no** |
| General-log line `time<TAB>thread Command<TAB>argument`, slow-log block, error-log `[Level] [MY-…] [Subsystem]` | MySQL's own log formats | not Cloud SQL specific |

Every field the view reads is in one place, the `WITH` block of `mv_db_logs` in [`sql/schema.sql`](sql/schema.sql). Before pointing it at real files, compare it with one exported entry of each log, starting with the unconfirmed ones.

### What was run and what was not

- **Run**: generated files → S3 bucket in ap-northeast-2 → two ClickPipes (Amazon S3, IAM role, no keys) → `raw_any` / `raw_lexi` → MV → `db_logs` → ClickStack source, searches, dashboard. The GCS ClickPipe uses the same object-storage pipe with a different source type and authentication.
- **Not run**: a Cloud SQL instance, a Cloud Logging sink, a GCS bucket, Pub/Sub, GCS authentication. They were not run because the gcloud login on the lab machine had expired and could not be renewed during the run. The field shapes therefore come from the documentation table above, not from a live export.

### Later databases and AWS (documented, not run)

| Database | Log that answers "who did what" | Where it is | Collector input |
|---|---|---|---|
| Cloud SQL for PostgreSQL | pgAudit (`cloudsql.enable_pgaudit=on` with a restart, `CREATE EXTENSION pgaudit`, `pgaudit.log`); server log `cloudsql.googleapis.com/postgres.log` | Data Access audit log → same sink → same pipe ([pg-audit](https://docs.cloud.google.com/sql/docs/postgres/pg-audit)) | this lab's pipe, a second MV branch for the pgAudit fields |
| Cloud SQL for SQL Server | SQL Server Audit; error log `sqlserver.err` | audit files uploaded to a bucket (`--audit-bucket-path`, every 10 min by default), read with `msdb.dbo.gcloudsql_fn_get_audit_file` ([db-audit](https://docs.cloud.google.com/sql/docs/sqlserver/db-audit)) | the files are binary: read them with that function and export, not with a pipe |
| SQL Server (self-managed) | SQL Server Audit to a binary file, or the Windows Application/Security log ([SQL Server Audit](https://learn.microsoft.com/en-us/sql/relational-databases/security/auditing/sql-server-audit-database-engine)) | the host | OTel `windowseventlog` receiver (beta) or Vector `windows_event_log`; file targets through `fn_get_audit_file` |
| Apache Cassandra 4.0+ | audit log: `BinAuditLogger` (binary, read with `auditlogviewer`) or `FileAuditLogger` (text `audit/audit.log`); `system.log`, `debug.log` in `/var/log/cassandra` ([audit logging](https://cassandra.apache.org/doc/latest/cassandra/managing/operating/audit_logging.html)) | each node | `FileAuditLogger` + OTel `filelog` or Vector `file` |
| MongoDB (self-installed) | auditing is Enterprise only (JSON or BSON file, syslog, console) ([auditing](https://www.mongodb.com/docs/manual/core/auditing/)); the server log is structured JSON, slow operations as "Slow query" ([log messages](https://www.mongodb.com/docs/manual/reference/log-messages/)) | each `mongod` | OTel `filelog` with `json_parser` or Vector `file` + `parse_json` |

Collector docs: [OTel `filelog`](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/main/receiver/filelogreceiver/README.md), [OTel `windowseventlog`](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/receiver/windowseventlogreceiver), [Vector `file`](https://vector.dev/docs/reference/configuration/sources/file/), [Vector `windows_event_log`](https://vector.dev/docs/reference/configuration/sources/windows_event_log/) (read 2026-12-03).

**AWS, the same idea with AWS terms:**

- RDS/Aurora MySQL publishes `audit` (MariaDB Audit Plugin option), `error`, `general` and `slowquery` to **CloudWatch Logs** ([publish to CloudWatch Logs](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_LogAccess.MySQLDB.PublishtoCloudWatchLogs.html)).
- From CloudWatch Logs to S3: a subscription filter → Data Firehose → S3 for a continuous feed ([subscription filters](https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/SubscriptionFilters.html)). An export task is one-off and can take up to 12 hours ([export to S3](https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/S3Export.html)). Then a ClickPipe on S3, as in this lab.
- **CloudTrail** records API activity (who called which AWS API) as log files in S3 (gzip JSON with a `Records` array) ([CloudTrail](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/cloudtrail-user-guide.html), [log file examples](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/cloudtrail-log-file-examples.html)). Those are logs, not metrics, and not the SQL statements inside the database.
- Metrics come from **CloudWatch Metrics**, streamed through a metric stream to Firehose in JSON or OpenTelemetry 1.0.0 format ([metric streams](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Metric-Streams.html)).

### Files

- [`bin/gen_cloudsql_logs.py`](bin/gen_cloudsql_logs.py): writes sink-layout files: `--hours N`, `--hour T` (one more hour), `--addendum T` (a late `_A0` shard).
- [`sql/schema.sql`](sql/schema.sql): `raw_any`, `raw_lexi`, `db_logs`, `mv_db_logs`.
- [`bin/lab.py`](bin/lab.py): `schema`, `selftest`, `bucket`, `upload`, `notify`, `pipe-lexi`, `dashboard`, `counts`, `sql`, `cleanup`.
- [`results/`](results/): step log, counts after the initial load and after the late files, SQL checks.

### Run

```bash
export AWS_PROFILE=<profile> CH_IAM_ROLE_ARN=<service IAM role from Settings → Network security information>
bin/lab.py schema && bin/lab.py selftest
bin/lab.py bucket
bin/gen_cloudsql_logs.py /tmp/dblog --hours 3 && bin/lab.py upload /tmp/dblog && bin/lab.py notify
# console: create the "Any order" ClickPipe (steps 1–8), then:
bin/lab.py pipe-lexi
bin/gen_cloudsql_logs.py /tmp/dblog-late --hour <next hour> --addendum <an earlier hour> && bin/lab.py upload /tmp/dblog-late
bin/lab.py counts
# ClickStack: add the log source on dblog_lab.db_logs (steps 11–13), then:
bin/lab.py dashboard
```

**Keep** (default): everything stays, the pipes keep billing. **Clean up**: `bin/lab.py cleanup` deletes the ClickPipes, the ClickStack source and dashboard, the bucket, both queues, the IAM role and database `dblog_lab`. On 2026-12-04 the pipes were deleted at 01:59:58 UTC and the rest at 02:05 UTC, each checked absent ([`results/cleanup.txt`](results/cleanup.txt)).

---

## 한국어

2026-12-04, ClickHouse Cloud 26.8.1.969(AWS ap-northeast-2), Managed ClickStack 앱 2.47.0, ClickPipes 오브젝트 스토리지(S3, SQS를 쓰는 *Any order*와 *Lexicographical order*)에서 확인했습니다. 로그 파일은 Google이 문서로 밝힌 Cloud SQL for MySQL 로그의 Cloud Storage 내보내기 경로와 필드 모양대로 생성했습니다. Cloud SQL 인스턴스나 GCS 버킷은 쓰지 않았습니다. [실행한 것과 하지 않은 것](#실행한-것과-하지-않은-것)을 보세요.

**질문.** GCP에서 Managed ClickStack을 쓰는 팀이 관리형 MySQL 로그를 Cloud Logging 싱크로 GCS 버킷에 내보내고 있습니다(여기서는 Cloud SQL for MySQL이라고 가정합니다). 이 파일을 어떻게 ClickHouse에 넣고, ClickStack에서 감사·CRUD 화면을 어떻게 보나요? PostgreSQL, SQL Server, Cassandra, 직접 설치한 MongoDB는 그 다음입니다.

### 답

1. **ClickPipe(오브젝트 스토리지)를 연속 모드, *Any order*로 씁니다.** 파이프는 파일을 한 줄에 JSON 하나씩(`JSONAsObject`) 읽어 `JSON` 컬럼 하나짜리 원본 테이블에 넣습니다. 구체화 뷰가 LogEntry마다 OTel 모양 로그 테이블(`db_logs`)의 한 행으로 바꾸고, 그 테이블을 ClickStack 로그 소스로 등록합니다. GCS에서 *Any order*는 버킷의 `OBJECT_FINALIZE` 이벤트를 받는 Pub/Sub 구독으로 움직입니다. 서비스 계정 인증이 필요하고, HMAC 키로는 안 됩니다([ClickPipes GCS 문서](https://clickhouse.com/docs/integrations/clickpipes/object-storage/gcs/overview), 2026-12-03 읽음).
2. **싱크 버킷에 기본값 *Lexicographical order*를 쓰지 마세요.** 실측했습니다. 첫 적재 뒤 로그 네 종류의 새 한 시간치와 늦게 온 `_A0` 조각 두 개(감사, 일반)가 들어왔습니다. *Any order* 파이프는 파일 6개를 약 22초 안에 모두 가져갔습니다. 사전순 파이프는 6개 중 1개만 가져갔고, 나머지 5개(2,492건)는 끝내 가져가지 않았습니다. Cloud Logging 싱크가 로그마다 다른 폴더에 쓰고(`cloudaudit.googleapis.com/…`이 `cloudsql.googleapis.com/mysql.err/…`보다 앞에 정렬됩니다), 늦은 항목을 이전 시각 이름의 `_An` 조각으로 쓰기 때문입니다.
3. **ClickStack에서 보이는 것**(UI의 건수이고, 모두 SQL 건수와 같습니다):

   | 검색(Lucene) | 답하는 질문 | 건수 |
   |---|---|---|
   | `LogType:audit DbOperation:DELETE` | 모든 DELETE와 사용자·테이블·문장 | 111 |
   | `LogType:audit DbUser:support SeverityText:ERROR` | 한 사용자의 거부된 문장(오류 1142) | 43 |
   | `LogType:audit (DbOperation:DROP OR DbOperation:ALTER OR DbOperation:GRANT)` | 스키마·권한 변경 | 33 |
   | `LogType:audit DbTable:payments` | 한 테이블을 누가 건드렸나 | 505 |

   대시보드(타일 5개): 유형별 문장 수, 오류·거부 문장, 사용자별 느린 쿼리, 가장 느린 쿼리(초), 사용자별 쓰기.
4. **"누가 무엇을 했나"는 감사 로그로 봅니다.** 일반 로그의 `Query` 줄에는 사용자가 없고, 그 스레드의 `Connect` 줄에만 있습니다. 그래서 문장별 사용자·데이터베이스·결과는 데이터베이스 감사 플러그인(`cloudsql_mysql_audit`)에서 옵니다. 그 항목은 Data Access 감사 로그에 쌓이는데, 이 로그는 기본으로 꺼져 있습니다([Cloud SQL 데이터베이스 감사](https://docs.cloud.google.com/sql/docs/mysql/db-audit), 2026-12-03 읽음).

### 구성

```
Cloud SQL ──▶ Cloud Logging ──싱크──▶ 버킷: <LOG_ID>/YYYY/MM/DD/HH:00:00_HH:59:59_S0.json (+ 늦은 _An 조각)
                                          │  오브젝트 생성 이벤트(GCS: Pub/Sub, 여기: SQS)
                                          ▼
                          ClickPipe "Any order", JSONAsObject ──▶ dblog_lab.raw_any (entry JSON, _file = 오브젝트 키)
                                                                        │ mv_db_logs
                                                                        ▼
                                                     dblog_lab.db_logs (OTel 로그 컬럼) ──▶ ClickStack 로그 소스
```

로그 네 종류가 테이블 하나에 들어갑니다. `LogType`은 `audit`, `general`, `slow`, `error`입니다. `DbUser`, `DbOperation`, `DbTable`은 `LogAttributes`(`db.user`, `db.operation.name`, `db.collection.name`, OTel 시맨틱 컨벤션 이름)에서 구체화한 컬럼입니다. 감사 결과는 `db.response.status_code`와 `db.audit.status`에 남깁니다.

### 단계(화면)

UTC 시각과 UI 메시지 원문이 있는 전체 단계 기록은 [`results/2026-12-04-steps.md`](results/2026-12-04-steps.md)에 있습니다.

| # | 화면 | |
|---|---|---|
| 1 | Data sources → Create ClickPipe | [`01`](images/01-clickpipes-source.webp) |
| 2 | Amazon S3, IAM role, 경로 `…/**/*.json`, Continuous ingestion: 기본값 *Lexicographical order*와 그 규칙 | [`02`](images/02-connection-lexicographic.webp) |
| 3 | *Any order*와 SQS 큐 URL | [`03`](images/03-connection-any-order.webp) |
| 4 | Incoming data: 역할이 통과해 파일 12개가 보이고, 파일 형식은 `JSONAsObject` | [`04`](images/04-incoming-data.webp) |
| 5 | Parse information: `json` 컬럼 하나와 가상 컬럼 `_path`, `_file`, `_size`, `_time` | [`05`](images/05-parse-information.webp) |
| 6 | 기존 테이블 `dblog_lab.raw_any`: `json` → `entry`, `_path` → `_file`(`_file`은 오브젝트 이름뿐) | [`06`](images/06-existing-table-mapping.webp) |
| 7 | Permissions: 대상 테이블이 구체화 뷰를 거치므로 *Full access* | [`07`](images/07-permissions-full-access.webp) |
| 8 | 생성 완료. 두 번째(사전순) 파이프는 `lab.py pipe-lexi`로 만듦 | [`08`](images/08-pipe-created.webp) |
| 9 | 늦은 파일 뒤: 3,840건(사전순) 대 6,332건(Any order) | [`09`](images/09-pipes-after-late-files.webp) |
| 10 | 파이프 지표: 적재한 파일 12개, 6개 | [`10`](images/10-any-order-metrics.webp) |
| 11–13 | ClickStack → Team settings → Sources → Add source: 스키마에서 추론, Default Select, 저장 | [`11`](images/11-source-inferred.webp) · [`12`](images/12-source-default-select.webp) · [`13`](images/13-source-created.webp) |
| 14–19 | 검색: 전체, 위 검색 네 개, 감사 항목 하나의 속성 | [`14`](images/14-search-all.webp) · [`15`](images/15-search-audit-delete.webp) · [`16`](images/16-search-support-denied.webp) · [`17`](images/17-audit-entry-attributes.webp) · [`18`](images/18-search-ddl-grant.webp) · [`19`](images/19-search-table-payments.webp) |
| 20 | 대시보드 "Cloud SQL MySQL audit" | [`20`](images/20-dashboard.webp) |
| 21 | `lab.py cleanup` 뒤: 실습 파이프가 남지 않음 | [`21`](images/21-pipes-after-cleanup.webp) |

### GCP 서비스에서 GCS로 할 때

이번 실행과 달라지는 점입니다(문서 확인, 실행하지 않음).

- **URL**: `https://storage.googleapis.com/<bucket>/**/*.json`. GCS ClickPipe는 XML API를 쓰므로 경로가 `gs://`가 아니라 이 접두사로 시작합니다.
- **인증**: 콘솔에는 *Credentials*(HMAC), *Service Account*(JSON 키), *Public*이 있습니다(2026-12-03 화면). *Any order*에는 서비스 계정이 필요합니다. Cloud API에는 키가 필요 없는 `SERVICE_ACCOUNT_WORKLOAD_IDENTITY`(Beta)도 있습니다. ClickPipes 주체에 버킷의 `roles/storage.objectViewer`와 구독의 `roles/pubsub.subscriber` + `roles/pubsub.viewer`를 주면 됩니다. 서비스가 이를 지원하는지는 `GET …/services/{id}/clickpipes/context` → `gcpWorkloadIdentity`로 확인합니다. 이번 AWS 서비스에서는 `supported: false`였으니, GCP 서비스에서 다시 확인하세요.
- **이벤트**: 버킷에 `OBJECT_FINALIZE` Pub/Sub 알림을 걸고, 파이프마다 구독 하나를 `projects/<p>/subscriptions/<s>`로 지정합니다.
- **지연**: Cloud Logging 싱크는 한 시간 단위로 묶어 쓰고, 파일은 "보통 2~3시간 안에" 나타납니다([Cloud Storage로 내보내기](https://docs.cloud.google.com/logging/docs/export/storage), 2026-12-03 읽음). 파이프가 더하는 시간은 초 단위입니다(여기서는 22초). 몇 분 안에 감사 검색이 필요하면 다음에 시험할 경로는 Pub/Sub 싱크와 Pub/Sub ClickPipe입니다.
- **중복**: 같은 문서에 따르면 내보낸 항목이 중복될 수 있습니다. `insertId`를 `gcp.insert_id`에 남겼습니다. 이 값을 키로 한 `ReplacingMergeTree`를 쓰면 머지 때 중복이 사라집니다(여기서는 하지 않음).

### 비교한 다른 경로(실행하지 않음)

- **`gcs()` / `s3()` + 갱신형 구체화 뷰**: HMAC 키로 됩니다. 다만 어떤 파일을 읽었는지 뷰가 기억해야 하고(버킷 전체 glob은 버킷이 커질수록 느려집니다), 서비스 자체 컴퓨팅에서 돕니다.
- **S3Queue 테이블 엔진**: 파일을 스스로 추적하고 순서·무순서 모드가 있습니다. 서비스 안에서 돌고, 키는 테이블 정의나 named collection에 둡니다. 이번 실습에서는 Cloud에서 시험하지 않았습니다.
- **ClickPipes**: 별도 컴퓨팅, 재시도, 오류 테이블, UI, 그리고 여기서 잰 이벤트 기반 모드가 있습니다. 그래서 이 경로를 골랐습니다.

### 비용(가격표 × 사용량)

콘솔이 만든 두 파이프는 모두 125 millicore / 0.5 GB(`GET …/clickpipes`)로, 0.0625 unit 크기입니다. ClickPipes 컴퓨팅은 unit-시간당 $0.20이고, 오브젝트 스토리지 파이프는 컴퓨팅만 냅니다([ClickPipes 과금](https://clickhouse.com/docs/products/cloud/reference/billing/clickpipes/clickpipes-for-streaming-and-object-storage.md), 2026-12-03 읽음). 파이프 하나를 한 달 내내 돌리면 0.0625 × $0.20 × 730시간 ≈ **$9.13**입니다. 이번 실습은 파이프 두 개를 약 16분 돌려 약 $0.007입니다. 여기에 들어가지 않은 것: 적재에 드는 ClickHouse 저장·컴퓨팅, 버킷과 Pub/Sub·SQS 요금, 버킷과 서비스의 리전이나 클라우드가 다를 때의 송신 요금.

### 모양의 출처

| 부분 | 출처 | 문서로 확인 |
|---|---|---|
| 오브젝트 경로 `LOG_ID/YYYY/MM/DD/HH:MM:SS_HH:MM:SS_Sn.json`, 늦은 조각 `_An:<unix>` | [Cloud Storage로 내보내기](https://docs.cloud.google.com/logging/docs/export/storage) | 예 |
| LogEntry 필드(`insertId`, `logName`, `resource`, `timestamp`, `receiveTimestamp`, `severity`, `textPayload` / `protoPayload`) | [LogEntry](https://docs.cloud.google.com/logging/docs/reference/v2/rest/v2/LogEntry) | 예 |
| `resource.type = cloudsql_database`, 라벨 `database_id`(`project:instance`), `project_id`, `region` | [SecOps Cloud SQL 파서](https://docs.cloud.google.com/chronicle/docs/ingestion/default-parsers/gcp-cloudsql) | 예 |
| 로그 ID `cloudsql.googleapis.com/mysql-general.log`, `…/mysql.err` | [Cloud SQL for MySQL 로깅](https://docs.cloud.google.com/sql/docs/mysql/logging) | 예 |
| 로그 ID `…/mysql-slow.log`, 그리고 느린 쿼리 하나가 항목 하나(줄마다 하나가 아님) | — | **아니요** |
| 감사 항목은 `cloudaudit.googleapis.com/data_access`, `protoPayload.request.query`, `protoPayload.request.ip` | [db-audit](https://docs.cloud.google.com/sql/docs/mysql/db-audit), SecOps 파서 | 예 |
| 그 밖의 감사 필드: `request.@type = …MysqlAuditEntry`, `methodName = cloudsql.instances.query`, `privUser`, `cmd`, `db`, `errCode`, `status`, `threadId`, `queryId` | — | **아니요** |
| 일반 로그 줄 `time<TAB>thread Command<TAB>argument`, 느린 쿼리 블록, 오류 로그 `[Level] [MY-…] [Subsystem]` | MySQL 자체 로그 형식 | Cloud SQL 고유 아님 |

뷰가 읽는 필드는 모두 [`sql/schema.sql`](sql/schema.sql)의 `mv_db_logs` `WITH` 블록 한곳에 있습니다. 실제 파일에 붙이기 전에 로그마다 내보낸 항목 하나와 비교하고, 확인되지 않은 필드부터 보세요.

### 실행한 것과 하지 않은 것

- **실행**: 생성한 파일 → ap-northeast-2 S3 버킷 → ClickPipe 두 개(Amazon S3, IAM 역할, 키 없음) → `raw_any` / `raw_lexi` → 구체화 뷰 → `db_logs` → ClickStack 소스, 검색, 대시보드. GCS ClickPipe도 같은 오브젝트 스토리지 파이프이고, 소스 종류와 인증만 다릅니다.
- **실행하지 않음**: Cloud SQL 인스턴스, Cloud Logging 싱크, GCS 버킷, Pub/Sub, GCS 인증. 실습 머신의 gcloud 로그인이 만료됐고 실행 중에 갱신할 수 없었기 때문입니다. 그래서 필드 모양은 실제 내보내기가 아니라 위 문서 표에서 왔습니다.

### 이후 데이터베이스와 AWS(문서 확인, 실행하지 않음)

| 데이터베이스 | "누가 무엇을 했나"에 답하는 로그 | 위치 | 수집기 입력 |
|---|---|---|---|
| Cloud SQL for PostgreSQL | pgAudit(`cloudsql.enable_pgaudit=on` 후 재시작, `CREATE EXTENSION pgaudit`, `pgaudit.log`), 서버 로그 `cloudsql.googleapis.com/postgres.log` | Data Access 감사 로그 → 같은 싱크 → 같은 파이프([pg-audit](https://docs.cloud.google.com/sql/docs/postgres/pg-audit)) | 이 실습의 파이프에 pgAudit 필드용 MV 분기 하나 추가 |
| Cloud SQL for SQL Server | SQL Server Audit, 오류 로그 `sqlserver.err` | 감사 파일을 버킷에 올림(`--audit-bucket-path`, 기본 10분마다), `msdb.dbo.gcloudsql_fn_get_audit_file`로 읽음([db-audit](https://docs.cloud.google.com/sql/docs/sqlserver/db-audit)) | 파일이 바이너리이므로 파이프가 아니라 그 함수로 읽어서 내보냄 |
| SQL Server(직접 운영) | SQL Server Audit을 바이너리 파일이나 Windows Application/Security 로그로([SQL Server Audit](https://learn.microsoft.com/en-us/sql/relational-databases/security/auditing/sql-server-audit-database-engine)) | 해당 호스트 | OTel `windowseventlog` 리시버(beta)나 Vector `windows_event_log`, 파일 대상은 `fn_get_audit_file`로 |
| Apache Cassandra 4.0+ | 감사 로그: `BinAuditLogger`(바이너리, `auditlogviewer`로 읽음)나 `FileAuditLogger`(텍스트 `audit/audit.log`), `/var/log/cassandra`의 `system.log`, `debug.log`([감사 로깅](https://cassandra.apache.org/doc/latest/cassandra/managing/operating/audit_logging.html)) | 노드마다 | `FileAuditLogger` + OTel `filelog`나 Vector `file` |
| MongoDB(직접 설치) | 감사는 Enterprise 전용(JSON·BSON 파일, syslog, 콘솔)([감사](https://www.mongodb.com/docs/manual/core/auditing/)). 서버 로그는 구조화 JSON이고, 느린 작업은 "Slow query"로 남음([로그 메시지](https://www.mongodb.com/docs/manual/reference/log-messages/)) | `mongod`마다 | OTel `filelog` + `json_parser`, 또는 Vector `file` + `parse_json` |

수집기 문서: [OTel `filelog`](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/main/receiver/filelogreceiver/README.md), [OTel `windowseventlog`](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/receiver/windowseventlogreceiver), [Vector `file`](https://vector.dev/docs/reference/configuration/sources/file/), [Vector `windows_event_log`](https://vector.dev/docs/reference/configuration/sources/windows_event_log/)(2026-12-03 읽음).

**AWS에서는, AWS 용어로 같은 구조입니다.**

- RDS/Aurora MySQL은 `audit`(MariaDB Audit Plugin 옵션), `error`, `general`, `slowquery`를 **CloudWatch Logs**로 보냅니다([CloudWatch Logs로 게시](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_LogAccess.MySQLDB.PublishtoCloudWatchLogs.html)).
- CloudWatch Logs에서 S3로 계속 보내려면 구독 필터 → Data Firehose → S3를 씁니다([구독 필터](https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/SubscriptionFilters.html)). 내보내기 작업은 일회성이고 최대 12시간이 걸릴 수 있습니다([S3로 내보내기](https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/S3Export.html)). 그 뒤는 이 실습처럼 S3 ClickPipe입니다.
- **CloudTrail**은 API 활동(누가 어떤 AWS API를 호출했나)을 S3에 로그 파일(`Records` 배열이 든 gzip JSON)로 남깁니다([CloudTrail](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/cloudtrail-user-guide.html), [로그 파일 예](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/cloudtrail-log-file-examples.html)). 이것은 로그이지 지표가 아니고, 데이터베이스 안의 SQL 문장도 아닙니다.
- 지표는 **CloudWatch Metrics**에서 옵니다. 메트릭 스트림으로 Firehose에 JSON이나 OpenTelemetry 1.0.0 형식으로 보냅니다([메트릭 스트림](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Metric-Streams.html)).

### 파일

- [`bin/gen_cloudsql_logs.py`](bin/gen_cloudsql_logs.py): 싱크 경로대로 파일을 씁니다. `--hours N`, `--hour T`(한 시간 더), `--addendum T`(늦은 `_A0` 조각).
- [`sql/schema.sql`](sql/schema.sql): `raw_any`, `raw_lexi`, `db_logs`, `mv_db_logs`.
- [`bin/lab.py`](bin/lab.py): `schema`, `selftest`, `bucket`, `upload`, `notify`, `pipe-lexi`, `dashboard`, `counts`, `sql`, `cleanup`.
- [`results/`](results/): 단계 기록, 첫 적재 뒤와 늦은 파일 뒤의 건수, SQL 확인.

### 실행

```bash
export AWS_PROFILE=<profile> CH_IAM_ROLE_ARN=<Settings → Network security information의 서비스 IAM 역할>
bin/lab.py schema && bin/lab.py selftest
bin/lab.py bucket
bin/gen_cloudsql_logs.py /tmp/dblog --hours 3 && bin/lab.py upload /tmp/dblog && bin/lab.py notify
# 콘솔: "Any order" ClickPipe 만들기(1–8단계), 그다음:
bin/lab.py pipe-lexi
bin/gen_cloudsql_logs.py /tmp/dblog-late --hour <다음 시각> --addendum <이전 시각> && bin/lab.py upload /tmp/dblog-late
bin/lab.py counts
# ClickStack: dblog_lab.db_logs에 로그 소스 추가(11–13단계), 그다음:
bin/lab.py dashboard
```

**유지**(기본값): 모두 남고, 파이프 과금도 계속됩니다. **정리**: `bin/lab.py cleanup`이 ClickPipe, ClickStack 소스·대시보드, 버킷, 큐 두 개, IAM 역할, 데이터베이스 `dblog_lab`을 지웁니다. 2026-12-04에는 파이프를 01:59:58 UTC에, 나머지를 02:05 UTC에 지우고 각각 남지 않았음을 확인했습니다([`results/cleanup.txt`](results/cleanup.txt)).
