# Fewer repeat notifications from a firing ClickStack alert: re-notify interval and Ack

[English](#english) | [한국어](#한국어)

## English

A threshold alert that keeps breaching notifies on every evaluation: with a 1-minute interval,
one message a minute for as long as it fires. ClickStack has two controls for that:

1. **Re-notify interval** — Alert → Advanced Settings → *Re-notify every N minutes*: while the
   alert keeps firing, notify again at most every N minutes.
2. **Ack** — *Acknowledge and silence for* 30 minutes, 1 hour, 6 hours or 24 hours: someone is on
   it, stop notifying until then.

> **Verified on** Managed ClickStack, our ClickHouse Cloud Seoul service (ClickHouse 26.8.1.969),
> 2026-12-03 16:57–17:16Z, one run. The re-notify setting came with ClickStack PR #3863 (merged
> 2026-12-01; no OSS release after 2.47.0 carried it yet) and was live on Managed that day.
> [`managed/renotify_ack.py`](managed/renotify_ack.py) created a metric source, a dashboard with
> three identical alerts and one generic webhook each through the ClickHouse Cloud API, sent
> synthetic `system.memory.utilization` every 20 s, silenced one alert through the API call the
> Ack menu makes, and counted the notifications at a local receiver behind a tunnel. Screens are
> from the same run. Report: [`results/2026-12-03-managed.md`](results/2026-12-03-managed.md);
> step log: [`results/2026-12-03-steps.md`](results/2026-12-03-steps.md).

### Result

Two hosts at 0.50; game-a-01 at 0.95 for 13 minutes (16:59:38–17:12:55), then back at 0.50.
Three alerts on the same chart: Average of memory used, grouped by `host.name`, at least 0.9,
evaluated every minute.

| Alert | Setting | Notifications while firing (13 min) | When (minutes after the breach) | Resolved notification |
|---|---|---|---|---|
| R0 | none (default) | **13** | +0.4, +1.4, … +12.4 (every minute) | yes, +13.4 |
| R5 | Re-notify every **5** minutes | **3** | +0.4, +5.4, +10.4 | yes, +13.4 |
| S | none, **Ack for 30 min** after its 3rd notification (+2.5) | **3**, none after the Ack | +0.4, +1.4, +2.4 | **no** |

What this means:

1. **The re-notify interval does what it says.** The first notification is immediate; while the
   alert stays in Alert, the next ones come every N minutes instead of every evaluation. The
   resolve notification still arrives, at the same time as without the setting.
2. **Ack stops everything for that alert until it resumes, including the resolve.** S kept being
   evaluated (Alert every minute in its history, then OK at 17:12) but sent nothing after the Ack,
   and nothing when it resolved. Whoever acknowledges takes over watching it, or presses
   *Resume alert*.
3. **Use both.** The interval for "remind me while it lasts", Ack for "I'm on it".

### Step by step

**1. The alert.** Dashboard chart → Edit alert, as in [`labs/threshold-alerts`](../threshold-alerts/README.md)
(Average of `system.memory.utilization`, Where `Attributes['state'] = 'used'`, Group By
`ResourceAttributes['host.name']`, is at least 0.9).

![Dashboard renotify-ack lab: three identical charts R0, R5 and S; game-a-01 rises above game-a-02 at 9:00 AM UTC−8, each bell shows a red dot](images/01-dashboard.webp)

**2. Re-notify interval.** Alert → Advanced Settings → *Re-notify every* `5` minutes. Empty means
the default: every evaluation.

![Alert panel, Advanced Settings: Consecutive windows 1, Re-notify every 5 minutes, Send to webhook renotify-ack lab R5](images/02-renotify-setting.webp)

The alert page then reads "Re-notifies every 5 min while firing".

![R5 alert page: Evaluates every 1m, Re-notifies every 5 min while firing, chart with the breach at the right](images/08-r5-alert-page.webp)

**3. Ack.** While the alert is in Alert, the **Ack** button appears in the alert panel and on the
Alerts page → *Acknowledge and silence for* 30 minutes / 1 hour / 6 hours / 24 hours.

![Ack menu: Acknowledge and silence for 30 minutes, 1 hour, 6 hours, 24 hours](images/03-ack-menu.webp)

![Alerts page while firing: R0 and R5 with an Ack button, S already Ack'd](images/06-alerts-list.webp)

**4. Ack'd.** The button turns into **Ack'd**; it shows who/when, when it resumes, and
*Resume alert* to end the silence early.

![Alert panel with the Ack'd button](images/04-ackd.webp)

![Ack'd detail: Acknowledged on Dec 3 9:02:07 AM, Resumes Dec 3 9:32:07 AM, Resume alert](images/05-ackd-detail.webp)

**5. Where to check.** Each alert's Evaluation History shows a *Notification duration* only on the
windows that sent something: for R5 8:59 (the first, below the screen), 9:04, 9:09 and the resolve
at 9:12 (UTC−8).
For S, none after the Ack.

![R5 Evaluation History: Alert 1/2 groups firing from 9:00 to 9:11, notification duration on 9:04, 9:09 and the OK at 9:12](images/09-r5-history.webp)

![S Evaluation History: Alert until 9:11, OK from 9:12, no notification duration after the Ack, Ack'd button at the top](images/10-s-history.webp)

![Alerts page after the run: all three OK, S still Ack'd](images/07-alerts-list-after.webp)

The alert pages show local time (UTC−8 here); the notifications and the report use UTC.

### What to know before rolling it out

- **The interval counts per group** (per host when grouped by host): a host that keeps breaching
  is reminded every N minutes, a host that newly breaches is notified at once. After a resolve, a
  new breach notifies at once. (From the PR #3863 source, read 2026-12-03; this run had one
  breaching host.)
- **Ack is per alert, not per host.** It silences every group of that alert.
- **Ack is offered only while the alert is firing** (state Alert); an alert in OK has no Ack button.
  Silence ahead of planned maintenance is not offered in the UI.
- **The Ack menu has four fixed durations** (30 min, 1 h, 6 h, 24 h). The API takes any end time:
  `POST /alerts/{id}/silenced` with `mutedUntil`, `DELETE` to resume (through the ClickHouse
  Cloud API: `/v1/organizations/{org}/services/{service}/clickstack/alerts/{id}/silenced`).
- **An alert created through the API with `interval: 1m` shows "5 minute" in the panel's
  picker**; the alert page says "Evaluates every 1m" and notifications came every minute (also
  seen in `labs/threshold-alerts`). Pick the interval you want when you create the alert in the UI.
- **The notification title rounds the value:** 0.95 arrived as "1.0 meets or exceeds 0.9";
  `{{value}}` in the message carried 0.95.

### Run it

```bash
ngrok http 9311                    # or any tunnel to 127.0.0.1:9311
managed/renotify_ack.py --webhook-url https://<tunnel> [--keep] [--ack-by-hand]   # ~20 min
managed/renotify_ack.py --cleanup                                                  # after --keep
managed/renotify_ack.py --report <date>                                            # report again from results/
```

Env files: `CH_HOST`, `CH_USER`, `CH_PASSWORD` (`--ch-env`) and `CHC_KEY`, `CHC_SECRET`
(`--api-env`). Everything it creates is named `renotify-ack lab` and lives in the database
`renotify_ack_lab`; `--cleanup` removes it. `--ack-by-hand` waits for you to press Ack on S in the
UI instead of calling the API. Links and per-alert hashes are redacted before anything is written
to `results/`.

| File | What |
|---|---|
| `managed/renotify_ack.py` | source, dashboard, alerts, webhooks; data sender; receiver; silence; report |
| `results/2026-12-03-managed.md` | phases, notifications per alert, alert states every 30 s |
| `results/2026-12-03-steps.md` | step log with the screens |
| `results/2026-12-03-webhook.jsonl`, `-managed-states.jsonl`, `-phases.json` | the raw records |
| `images/` | the screens above, from the same run |

Not covered: several hosts breaching at different times (per-group timing is from the source), a
Slack channel (the generic webhook carries the same text), Resume alert before the end, Ack by
hand in the UI (screens 3–5 show the state the API call produced), and the local OSS build.

---

## 한국어

임계치를 계속 넘는 알림은 평가할 때마다 알림을 보냅니다. 평가 간격이 1분이면 울리는 동안 1분에 한 번씩
옵니다. ClickStack에는 이를 줄이는 설정이 두 가지 있습니다.

1. **재발송 간격** — 알림 → Advanced Settings → *Re-notify every N minutes*: 알림이 계속 울리는 동안
   최대 N분에 한 번만 다시 보냅니다.
2. **Ack** — *Acknowledge and silence for* 30분, 1시간, 6시간, 24시간: 누가 보고 있으니 그때까지 알림을
   멈춥니다.

> **검증:** Managed ClickStack, 우리 ClickHouse Cloud 서울 서비스(ClickHouse 26.8.1.969),
> 2026-12-03 16:57–17:16Z, 1회. 재발송 간격은 ClickStack PR #3863(2026-12-01 머지, 2.47.0 이후 OSS
> 릴리스에는 아직 없음)으로 들어왔고 이날 Managed에 배포되어 있었습니다.
> [`managed/renotify_ack.py`](managed/renotify_ack.py)가 ClickHouse Cloud API로 메트릭 소스, 같은 알림
> 세 개가 달린 대시보드, 알림마다 generic webhook을 만들고, 합성 `system.memory.utilization`을 20초마다
> 보내고, Ack 메뉴가 부르는 API로 알림 하나를 silence 하고, 터널 뒤 로컬 수신기에서 알림을 셌습니다. 화면도
> 같은 실행에서 찍었습니다. 보고: [`results/2026-12-03-managed.md`](results/2026-12-03-managed.md),
> 단계 기록: [`results/2026-12-03-steps.md`](results/2026-12-03-steps.md).

### 결과

호스트 2대가 0.50에서 시작하고, game-a-01만 13분 동안(16:59:38–17:12:55) 0.95로 올렸다가 0.50으로
되돌렸습니다. 같은 차트에 알림 세 개: 메모리 사용률 Average, `host.name`으로 group by, 0.9 이상, 1분마다 평가.

| 알림 | 설정 | 울리는 동안 알림 수(13분) | 시점(초과 시작 후 분) | 해소 알림 |
|---|---|---|---|---|
| R0 | 없음(기본값) | **13** | +0.4, +1.4, … +12.4 (1분마다) | 옴, +13.4 |
| R5 | **5**분마다 재발송 | **3** | +0.4, +5.4, +10.4 | 옴, +13.4 |
| S | 없음, 세 번째 알림 뒤(+2.5) **30분 Ack** | **3**, Ack 뒤 없음 | +0.4, +1.4, +2.4 | **안 옴** |

뜻:

1. **재발송 간격은 설정한 대로 동작합니다.** 첫 알림은 바로 오고, 계속 Alert 상태인 동안 다음 알림은
   평가마다가 아니라 N분마다 옵니다. 해소 알림은 설정이 없을 때와 같은 시점에 그대로 옵니다.
2. **Ack는 다시 켜질 때까지 그 알림의 모든 알림을 멈춥니다. 해소 알림도 멈춥니다.** S는 평가는 계속되어
   (이력에 1분마다 Alert, 17:12부터 OK) 있었지만 Ack 뒤에는 아무것도 보내지 않았고 해소됐을 때도 보내지
   않았습니다. Ack 한 사람이 이어서 지켜보거나 *Resume alert*를 눌러야 합니다.
3. **둘을 같이 씁니다.** "계속되는 동안 가끔 알려 줘"는 재발송 간격, "내가 보고 있음"은 Ack.

### 따라 하기

**1. 알림.** 대시보드 차트 → Edit alert. [`labs/threshold-alerts`](../threshold-alerts/README.md)와 같습니다
(`system.memory.utilization`의 Average, Where `Attributes['state'] = 'used'`, Group By
`ResourceAttributes['host.name']`, 0.9 이상).

![대시보드 renotify-ack lab: 같은 차트 R0, R5, S 세 개. UTC−8 오전 9:00에 game-a-01이 game-a-02 위로 올라가고 종 아이콘마다 빨간 점](images/01-dashboard.webp)

**2. 재발송 간격.** 알림 → Advanced Settings → *Re-notify every* `5` minutes. 비워 두면 기본값,
평가마다 보냅니다.

![알림 패널 Advanced Settings: Consecutive windows 1, Re-notify every 5 minutes, webhook renotify-ack lab R5로 보냄](images/02-renotify-setting.webp)

설정하면 알림 페이지에 "Re-notifies every 5 min while firing"이 나옵니다.

![R5 알림 페이지: Evaluates every 1m, Re-notifies every 5 min while firing, 오른쪽에 초과 구간이 있는 차트](images/08-r5-alert-page.webp)

**3. Ack.** 알림이 Alert 상태일 때 알림 패널과 Alerts 페이지에 **Ack** 버튼이 생깁니다 →
*Acknowledge and silence for* 30분 / 1시간 / 6시간 / 24시간.

![Ack 메뉴: Acknowledge and silence for 30 minutes, 1 hour, 6 hours, 24 hours](images/03-ack-menu.webp)

![울리는 중의 Alerts 페이지: R0, R5에는 Ack 버튼, S는 이미 Ack'd](images/06-alerts-list.webp)

**4. Ack'd.** 버튼이 **Ack'd**로 바뀌고, 언제 Ack 했는지, 언제 다시 켜지는지, 일찍 끝내는
*Resume alert*가 보입니다.

![Ack'd 버튼이 있는 알림 패널](images/04-ackd.webp)

![Ack'd 상세: Acknowledged on Dec 3 9:02:07 AM, Resumes Dec 3 9:32:07 AM, Resume alert](images/05-ackd-detail.webp)

**5. 확인하는 곳.** 알림마다의 Evaluation History에서 무언가 보낸 구간에만 *Notification duration*이
찍힙니다. R5는 8:59(첫 알림, 화면 아래), 9:04, 9:09, 9:12 해소(UTC−8). S는 Ack 뒤에 하나도 없습니다.

![R5 Evaluation History: 9:00부터 9:11까지 Alert 1/2 groups firing, 9:04, 9:09, 9:12 OK에 notification duration](images/09-r5-history.webp)

![S Evaluation History: 9:11까지 Alert, 9:12부터 OK, Ack 뒤 notification duration 없음, 위에 Ack'd 버튼](images/10-s-history.webp)

![실행 뒤 Alerts 페이지: 셋 다 OK, S는 아직 Ack'd](images/07-alerts-list-after.webp)

알림 페이지는 현지 시각(여기서는 UTC−8), 알림 본문과 보고서는 UTC입니다.

### 적용 전에 알아 둘 것

- **간격은 그룹(호스트로 group by 하면 호스트)마다 셉니다.** 계속 넘는 호스트는 N분마다 다시 알리고, 새로
  넘은 호스트는 바로 알립니다. 해소된 뒤 다시 넘으면 바로 알립니다. (PR #3863 소스, 2026-12-03에 읽음.
  이번 실행은 넘은 호스트가 하나였습니다.)
- **Ack는 호스트가 아니라 알림 단위입니다.** 그 알림의 모든 그룹을 멈춥니다.
- **Ack는 알림이 울리는 동안(Alert 상태)에만 나옵니다.** OK 상태의 알림에는 Ack 버튼이 없습니다. 계획된
  점검 전에 미리 멈추는 기능은 UI에 없습니다.
- **Ack 메뉴의 시간은 네 가지로 고정**(30분, 1시간, 6시간, 24시간)입니다. API는 아무 끝 시각이나 받습니다:
  `POST /alerts/{id}/silenced`에 `mutedUntil`, 다시 켤 때는 `DELETE`(ClickHouse Cloud API로는
  `/v1/organizations/{org}/services/{service}/clickstack/alerts/{id}/silenced`).
- **API로 `interval: 1m`을 넣어 만든 알림은 패널의 선택 상자에 "5 minute"으로 보입니다.** 알림 페이지에는
  "Evaluates every 1m"으로 나오고 알림도 1분마다 왔습니다(`labs/threshold-alerts`에서도 봤음). UI에서
  만들 때는 원하는 간격을 직접 고르세요.
- **알림 제목의 값은 반올림됩니다:** 0.95가 "1.0 meets or exceeds 0.9"로 왔습니다. 메시지의
  `{{value}}`에는 0.95가 그대로 들어갔습니다.

### 실행

```bash
ngrok http 9311                    # 127.0.0.1:9311로 가는 터널이면 무엇이든
managed/renotify_ack.py --webhook-url https://<tunnel> [--keep] [--ack-by-hand]   # 약 20분
managed/renotify_ack.py --cleanup                                                  # --keep 뒤에
managed/renotify_ack.py --report <date>                                            # results/에서 보고서 다시 만들기
```

환경 파일: `CH_HOST`, `CH_USER`, `CH_PASSWORD`(`--ch-env`)와 `CHC_KEY`, `CHC_SECRET`(`--api-env`).
만드는 것은 모두 이름이 `renotify-ack lab`이고 데이터베이스는 `renotify_ack_lab`이며, `--cleanup`이
지웁니다. `--ack-by-hand`를 주면 API 대신 UI에서 S의 Ack를 직접 누를 때까지 기다립니다. 링크와 알림별
해시는 `results/`에 쓰기 전에 가립니다.

| 파일 | 내용 |
|---|---|
| `managed/renotify_ack.py` | 소스, 대시보드, 알림, webhook; 데이터 전송; 수신기; silence; 보고서 |
| `results/2026-12-03-managed.md` | 단계, 알림별 알림 수, 30초마다의 알림 상태 |
| `results/2026-12-03-steps.md` | 화면이 붙은 단계 기록 |
| `results/2026-12-03-webhook.jsonl`, `-managed-states.jsonl`, `-phases.json` | 원본 기록 |
| `images/` | 위 화면, 같은 실행 |

다루지 않은 것: 여러 호스트가 서로 다른 시각에 넘는 경우(그룹별 시점은 소스에서 읽음), Slack 채널(generic
webhook에 같은 본문이 옴), 끝나기 전 Resume alert, UI에서 손으로 누르는 Ack(화면 3–5는 API 호출로 만든
상태), 로컬 OSS 빌드.
