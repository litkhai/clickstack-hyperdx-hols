# One incident per game, re-notify, resolve and a Slack channel per alert in ClickStack

[English](#english) | [한국어](#한국어)

## English

Four things an on-call team asks of ClickStack alerts before they move from another tool, all
measured here in one run against real Slack channels:

1. **Incident grouping:** hosts of the same game breaching together should be one incident, not
   one message per host.
2. **Re-notify while it lasts**, and **a resolved message** when it is over.
3. **Slack** as the channel.
4. **A destination per alert:** different alerts go to different Slack channels.

> **Verified on** Managed ClickStack, our ClickHouse Cloud Seoul service (ClickHouse 26.8.1.969),
> 2026-12-15 07:48–08:16Z (main run) and 08:21–08:27Z (message templates), one run each.
> [`managed/slack_routing.py`](managed/slack_routing.py) created a metric source, a dashboard with
> five alerts and three Slack webhooks (one Slack incoming webhook per channel of a test
> workspace) through the ClickHouse Cloud API, sent synthetic `system.memory.utilization` for four
> hosts in two games every 20 s, silenced and resumed alerts through the API call the Ack menu
> makes, and read each alert's state every 30 s. The evidence is the Slack messages themselves,
> read back from the three channels after the run. Screens are from the same run. Report:
> [`results/2026-12-15-managed.md`](results/2026-12-15-managed.md); step log:
> [`results/2026-12-15-steps.md`](results/2026-12-15-steps.md).

### Setup

Hosts `game-a-01`, `game-a-02` (resource attribute `svc.group = game-a`) and `game-b-01`,
`game-b-02` (`game-b`), all at 0.50 memory used, then raised to 0.95 in staggered phases (minutes
from the first breach):

| Phase | From | Hosts at 0.95 |
|---|---|---|
| P1 | +0.0 | game-a-01 |
| P2 | +3.2 | game-a-01, game-a-02 |
| P3 | +6.4 | game-a-01, game-a-02, game-b-01 |
| P4 | +12.7 | game-a-02, game-b-01 |
| P5 | +15.9 | game-b-01 |
| P6 | +19.1 | none |

Five alerts on the same chart (memory used is at least 0.9, evaluated every minute, re-notify every
5 minutes), each sending to one Slack webhook:

| Alert | Chart | Group By | Slack channel | Extra |
|---|---|---|---|---|
| G | **Maximum** of memory used | game (`svc.group`) | A `#ops-game-incidents` | — |
| H | Maximum | host (`host.name`) | B `#ops-infra-hosts` | — |
| V | **Average** | game | C `#ops-alert-tests` | — |
| K | Maximum | game | C | Ack'd 30 min at +1.8, **Resume** at +9.2 |
| S | Maximum | game | C | Ack'd 30 min at +1.8, never resumed |

### Result

**1. Grouping: group by game and use Maximum.** G sent one thread of messages per game, not per
host. When game-a-02 joined game-a-01 at +3.2, G sent nothing new; H (per host) notified
game-a-02 at once.

| Alert | Group | Alert messages (offset, min) | Resolved (offset) |
|---|---|---|---|
| G | game-a | +0.6, +5.6, +10.6, +15.6 | +16.6 |
| G | game-b | +6.6, +11.6, +16.6 | +19.6 |
| H | game-a-01 | +0.6, +5.6, +10.6 | +13.6 |
| H | game-a-02 | +3.6, +8.6, +13.6 | +16.6 |
| H | game-b-01 | +6.6, +11.6, +16.7 | +19.6 |
| V | game-a | +3.6, +8.6 | +13.6 |
| V | game-b | none | — |

Average (V) is the wrong aggregate for "any host of this game": it fired only while **both** game-a
hosts breached, resolved at +13.6 while game-a-02 was still at 0.95 (average 0.725), and never fired
for game-b (one of two hosts gives 0.725).

**2. Re-notify and resolve: both arrive, per group.** Every group was reminded every 5 minutes
while it lasted and got its own resolved message when it ended. The interval counts per group: a
new group (game-b at +6.6, game-a-02 at +3.6 in H) is notified at once, not at the next
5-minute mark. Messages arrive about 1 s after the 1-minute window closes.

**3. Ack: resume it.** While an alert is Ack'd it sends nothing for **any** of its groups.

| Alert | What happened | Slack |
|---|---|---|
| K | Ack'd at +1.8, game-b breached at +6.4, Resume at +9.2 | +0.6 game-a; nothing during the Ack; +9.7 **both** games (game-b's first message, 3.3 min after its breach); +14.6 both; resolved +16.6 game-a, +19.6 game-b |
| S | Ack'd at +1.8, not resumed | **one** message (+0.6). game-b's breach never notified, **no resolved message** for either game |

**4. A Slack channel per alert: works as is.** 9 messages in A (all G), 12 in B (all H), 11 in C
(V 3, K 7, S 1), **none** in another alert's channel. Each Slack incoming webhook posts to the
one channel it was created for, so one ClickStack webhook per channel, picked in each alert's
*Send to*, is the whole setup.

| Channel | Alert | Messages | From other alerts |
|---|---|---|---|
| A `#ops-game-incidents` | G | 9 | 0 |
| B `#ops-infra-hosts` | H | 12 | 0 |
| C `#ops-alert-tests` | V | 3 | 0 |
| C `#ops-alert-tests` | K | 7 | 0 |
| C `#ops-alert-tests` | S | 1 | 0 |

**5. Readable group names: name the group, use triple braces.** The group label in Slack is the
Group By expression and its value. A second run sent three alerts to channel C:

| Alert | Group By | In the alert title or message | Slack shows |
|---|---|---|---|
| T1 | `ResourceAttributes['svc.group']` | `{{{group}}}` in the message | `arrayElement(ResourceAttributes, 'svc.group'):game-a` |
| T2 | `ResourceAttributes['svc.group'] AS game` | `{{{group}}}` | `Group: "game:game-a"`, message `game:game-a` |
| T3 | `ResourceAttributes['svc.group']` | `{{{group}}}` and `{{value}}` in the **alert name** | title `T3 · arrayElement(…):game-a memory at 0.95` |

With double braces `{{group}}` (main run) the quote arrived as `&#x27;` in 32 of 32 messages;
with triple braces it arrived as `'`.

### Step by step

**1. Slack: one incoming webhook per channel.** In a Slack app → *Incoming Webhooks* → *Add New
Webhook* → pick the channel; repeat for each channel ([Slack docs](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/)).
Each URL posts only to its channel.

**2. ClickStack: one webhook per channel.** Team settings → Webhooks → *Add Webhook*, service type
Slack (Incoming Webhook), the URL from step 1. The list masks the URLs.

![Team settings, Webhooks: Slack (Incoming Webhook) entries for #ops-game-incidents, #ops-infra-hosts and #ops-alert-tests, URLs shown as https://hooks.slack.com/****](images/04-webhooks.webp)

**3. The alert.** Dashboard chart → Edit alert, as in [`labs/threshold-alerts`](../threshold-alerts/README.md):
**Maximum** of `system.memory.utilization`, Where `Attributes['state'] = 'used'`, Group By the game
attribute (`ResourceAttributes['svc.group'] AS game` reads best in Slack), is at least 0.9.
Advanced Settings → *Re-notify every* 5 minutes. *Send to* → Webhook → the channel's webhook.
*Add another channel* adds a second destination (not tested here).

![Alert panel: Maximum of memory used, is at least 0.9, Re-notify every 5 minutes, Send to Webhook slack-routing lab #ops-game-incidents, Add another channel](images/03-g-alert-panel.webp)

![Dashboard slack-routing lab: G memory per game (max) with game-a and game-b, H per host, V per game average](images/05-dashboard.webp)

![Alerts page: G, H, K, S, V; S Ack'd](images/01-alerts-list.webp)

![G alert page: Evaluates every 1m, Re-notifies every 5 min while firing, Notify via the #ops-game-incidents webhook](images/02-g-alert-page.webp)

**4. What Slack receives.** G in `#ops-game-incidents`: one message per game, the next one five
minutes later, game-b on its own the moment it breaches.

![#ops-game-incidents: G memory per game (max) for game-a at 7:50, again at 7:55, then game-b](images/06-slack-a-game.webp)

Resolved messages, one per game:

![#ops-game-incidents: G alert for game-b, then resolved messages for game-a (window 8:06) and game-b (window 8:09)](images/07-slack-a-resolved.webp)

H in `#ops-infra-hosts`, per host:

![#ops-infra-hosts: H memory per host (max) for game-a-02 and game-a-01](images/08-slack-b-hosts.webp)

**5. Where to check per group.** Each alert's Evaluation History shows *n/2 groups firing*; expand
a window to see which group notified.

![G Evaluation History: the 5:06 PM window expanded, game-b Alert Notified 0.95, game-a OK 0.5](images/09-g-history-groups.webp)

V (Average) resolving game-a at 0.725 while one host is still at 0.95:

![#ops-alert-tests: V memory per game (average) resolved for game-a with value 0.725](images/10-slack-c-v-resolve.webp)

**6. Ack and Resume.** S stayed Ack'd until its silence expired, with no notification duration after
the Ack, including the resolve. K's history shows nothing during the Ack and a notification in the
window it was resumed; Slack got both games at once.

![S alert page: Ack'd, Acknowledged, expired Dec 15 5:22:10 PM](images/11-s-ackd.webp)

![S Evaluation History: Alert until 5:08 PM, OK from 5:09 PM, no notification duration](images/12-s-history.webp)

![K Evaluation History: no notification duration from 4:51 to 4:58 PM, notified at 4:59 PM after Resume](images/13-k-history.webp)

![#ops-alert-tests: K per game for game-a and game-b in the window after Resume](images/14-slack-c-k-resume.webp)

**7. Message templates.** T1–T3 (section 5 of the result):

![#ops-alert-tests: T1 with the raw expression, T3 title with the value, T2 Group: game:game-a](images/15-slack-template-fired.webp)

![#ops-alert-tests: resolved messages for T3, T1 and T2; T2 reads game:game-a](images/16-slack-template-resolved.webp)

The ClickStack pages show local time (UTC+9 here); Slack's message body and the report use UTC.

### What to know before rolling it out

- **Max, not Average, for "any host of the group".** Average needs every host of the group above
  the threshold (or a high enough share) and resolves early.
- **Grouping is by an attribute you set.** The game attribute has to be on every host's data
  (here `svc.group`, a resource attribute). One alert per game is not needed: Group By gives one
  incident per value.
- **The re-notify interval counts per group;** a new group is notified at once.
- **Ack is per alert, not per group, and swallows the resolved message.** An Ack'd alert sends
  nothing for any group, including groups that start breaching during the Ack and the resolves. Resume
  sends what is still firing in the next window. Use the re-notify interval for noise, Ack only
  when someone is on it.
- **One Slack incoming webhook per channel.** The channel is fixed when the Slack webhook is
  created; there is no channel field in ClickStack.
- **Name the group (`… AS game`) and use `{{{group}}}`** in the alert name or message; double
  braces HTML-escape the quote.
- **The title rounds the value** (0.95 arrived as "1.0 meets or exceeds 0.9"); `{{value}}` carries
  0.95. An alert created through the API with `interval: 1m` shows "5 minute" in the panel's picker
  while the alert page says "Evaluates every 1m" (as in `labs/alert-renotify-ack`).

### Run it

```bash
managed/slack_routing.py [--keep]           # ~28 min; needs three Slack incoming webhooks
# read the three channels back into results/<date>-slack.jsonl (channel, ts, alert, group, kind, …)
managed/slack_routing.py --report <date>    # build the report from results/
managed/slack_routing.py --cleanup          # after --keep
managed/template_check.py [--keep]          # ~8 min, T1–T3 to channel C, cleans up unless --keep
```

Env files: `CH_HOST`, `CH_USER`, `CH_PASSWORD` (`--ch-env`), `CHC_KEY`, `CHC_SECRET` (`--api-env`)
and `SLACK_WEBHOOK_A`, `SLACK_WEBHOOK_B`, `SLACK_WEBHOOK_C` (`--slack-env`, three different
channels). Webhook URLs are never printed or written to `results/`. Everything it creates is named
`slack-routing lab` (template check: `slack-template lab`) and lives in the database
`slack_routing_lab` (`slack_template_lab`).

| File | What |
|---|---|
| `managed/slack_routing.py` | source, dashboard, alerts, Slack webhooks; data sender; silence and resume; states; report |
| `managed/template_check.py` | the T1–T3 message-template run |
| `results/2026-12-15-managed.md` | phases, messages per channel, per alert and group, alert states every 30 s |
| `results/2026-12-15-steps.md` | step log with the screens |
| `results/2026-12-15-slack.jsonl`, `-template-slack.jsonl` | the Slack messages read back |
| `results/2026-12-15-managed-states.jsonl`, `-phases.json`, `-meta.json`, `-template-phases.json` | raw records |
| `images/` | the screens above, from the same run |

Not covered: *Add another channel* (two destinations on one alert), `@webhook-…` mentions in the
message, Slack's own app setup screens, CPU or other metrics, a group that resolves and breaches
again, and the local OSS build.

---

## 한국어

다른 도구에서 옮겨 오기 전에 운영팀이 ClickStack 알림에 묻는 네 가지를, 실제 Slack 채널을 상대로 한 번의 실행에서
모두 측정했습니다.

1. **장애 묶기:** 같은 게임의 호스트가 함께 넘으면 호스트마다 메시지가 아니라 장애 하나로.
2. **계속되는 동안 재발송**, 끝나면 **해소 메시지**.
3. 채널은 **Slack**.
4. **알림마다 수신처:** 알림마다 다른 Slack 채널로.

> **검증:** Managed ClickStack, 우리 ClickHouse Cloud 서울 서비스(ClickHouse 26.8.1.969),
> 2026-12-15 07:48–08:16Z(본 실행)와 08:21–08:27Z(메시지 템플릿), 각 1회.
> [`managed/slack_routing.py`](managed/slack_routing.py)가 ClickHouse Cloud API로 메트릭 소스, 알림 다섯 개가
> 달린 대시보드, Slack webhook 세 개(테스트 워크스페이스의 채널마다 Slack incoming webhook 하나)를 만들고,
> 게임 두 개의 호스트 네 대에 대해 합성 `system.memory.utilization`을 20초마다 보내고, Ack 메뉴가 부르는 API로
> silence와 resume을 하고, 30초마다 알림 상태를 읽었습니다. 근거는 실행 뒤 세 채널에서 다시 읽은 Slack 메시지
> 자체입니다. 화면도 같은 실행에서 찍었습니다. 보고: [`results/2026-12-15-managed.md`](results/2026-12-15-managed.md),
> 단계 기록: [`results/2026-12-15-steps.md`](results/2026-12-15-steps.md).

### 구성

호스트 `game-a-01`, `game-a-02`(리소스 속성 `svc.group = game-a`)와 `game-b-01`, `game-b-02`(`game-b`). 모두
메모리 사용률 0.50에서 시작해 단계별로 시차를 두고 0.95로 올렸습니다(첫 초과부터 분).

| 단계 | 시작 | 0.95인 호스트 |
|---|---|---|
| P1 | +0.0 | game-a-01 |
| P2 | +3.2 | game-a-01, game-a-02 |
| P3 | +6.4 | game-a-01, game-a-02, game-b-01 |
| P4 | +12.7 | game-a-02, game-b-01 |
| P5 | +15.9 | game-b-01 |
| P6 | +19.1 | 없음 |

같은 차트에 알림 다섯 개(메모리 사용률 0.9 이상, 1분마다 평가, 5분마다 재발송), 각각 Slack webhook 하나로 보냅니다.

| 알림 | 차트 | Group By | Slack 채널 | 추가 |
|---|---|---|---|---|
| G | 메모리 사용률 **Maximum** | 게임(`svc.group`) | A `#ops-game-incidents` | — |
| H | Maximum | 호스트(`host.name`) | B `#ops-infra-hosts` | — |
| V | **Average** | 게임 | C `#ops-alert-tests` | — |
| K | Maximum | 게임 | C | +1.8에 30분 Ack, +9.2에 **Resume** |
| S | Maximum | 게임 | C | +1.8에 30분 Ack, Resume 안 함 |

### 결과

**1. 묶기: 게임으로 group by 하고 Maximum을 씁니다.** G는 호스트가 아니라 게임마다 메시지를 보냈습니다.
+3.2에 game-a-02가 game-a-01에 더해졌을 때 G는 새로 보낸 것이 없고, H(호스트별)는 game-a-02를 바로 알렸습니다.

| 알림 | 그룹 | 알림 메시지(분) | 해소(분) |
|---|---|---|---|
| G | game-a | +0.6, +5.6, +10.6, +15.6 | +16.6 |
| G | game-b | +6.6, +11.6, +16.6 | +19.6 |
| H | game-a-01 | +0.6, +5.6, +10.6 | +13.6 |
| H | game-a-02 | +3.6, +8.6, +13.6 | +16.6 |
| H | game-b-01 | +6.6, +11.6, +16.7 | +19.6 |
| V | game-a | +3.6, +8.6 | +13.6 |
| V | game-b | 없음 | — |

"이 게임의 호스트 중 하나라도"에는 Average(V)가 맞지 않습니다. game-a 호스트 **둘 다** 넘는 동안에만 울렸고,
game-a-02가 아직 0.95인데 +13.6에 해소됐고(평균 0.725), game-b는 한 번도 울리지 않았습니다(두 대 중 한 대면 0.725).

**2. 재발송과 해소: 둘 다 그룹마다 옵니다.** 그룹마다 계속되는 동안 5분마다 다시 알렸고, 끝나면 그룹마다 해소
메시지가 왔습니다. 간격은 그룹마다 셉니다. 새 그룹(+6.6의 game-b, H의 +3.6 game-a-02)은 다음 5분을 기다리지 않고
바로 알립니다. 메시지는 1분 구간이 끝나고 약 1초 뒤 도착합니다.

**3. Ack: Resume 하세요.** Ack 된 알림은 **모든** 그룹에 대해 아무것도 보내지 않습니다.

| 알림 | 일어난 일 | Slack |
|---|---|---|
| K | +1.8 Ack, +6.4 game-b 초과, +9.2 Resume | +0.6 game-a; Ack 동안 없음; +9.7 **두 게임 모두**(game-b의 첫 메시지, 초과 3.3분 뒤); +14.6 둘 다; 해소 +16.6 game-a, +19.6 game-b |
| S | +1.8 Ack, Resume 안 함 | 메시지 **하나**(+0.6). game-b 초과는 끝내 알리지 않았고 두 게임 모두 **해소 메시지 없음** |

**4. 알림마다 Slack 채널: 그대로 됩니다.** A에 9건(모두 G), B에 12건(모두 H), C에 11건(V 3, K 7, S 1),
다른 알림의 채널로 간 메시지는 **없음**. Slack incoming webhook은 만들 때 고른 채널 하나에만 올리므로, 채널마다
ClickStack webhook 하나를 만들고 알림마다 *Send to*에서 고르면 끝입니다.

| 채널 | 알림 | 메시지 | 다른 알림에서 온 것 |
|---|---|---|---|
| A `#ops-game-incidents` | G | 9 | 0 |
| B `#ops-infra-hosts` | H | 12 | 0 |
| C `#ops-alert-tests` | V | 3 | 0 |
| C `#ops-alert-tests` | K | 7 | 0 |
| C `#ops-alert-tests` | S | 1 | 0 |

**5. 읽기 쉬운 그룹 이름: 그룹에 이름을 붙이고 중괄호 세 개.** Slack의 그룹 표시는 Group By 식과 값입니다. 두 번째
실행에서 알림 세 개를 C 채널로 보냈습니다.

| 알림 | Group By | 알림 제목이나 메시지 | Slack 표시 |
|---|---|---|---|
| T1 | `ResourceAttributes['svc.group']` | 메시지에 `{{{group}}}` | `arrayElement(ResourceAttributes, 'svc.group'):game-a` |
| T2 | `ResourceAttributes['svc.group'] AS game` | `{{{group}}}` | `Group: "game:game-a"`, 메시지 `game:game-a` |
| T3 | `ResourceAttributes['svc.group']` | **알림 이름**에 `{{{group}}}`과 `{{value}}` | 제목 `T3 · arrayElement(…):game-a memory at 0.95` |

중괄호 두 개 `{{group}}`(본 실행)에서는 따옴표가 32건 중 32건 `&#x27;`로 왔고, 세 개에서는 `'` 그대로 왔습니다.

### 따라 하기

**1. Slack: 채널마다 incoming webhook 하나.** Slack 앱 → *Incoming Webhooks* → *Add New Webhook* → 채널 선택,
채널마다 반복([Slack 문서](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/)). URL마다 그 채널에만 올립니다.

**2. ClickStack: 채널마다 webhook 하나.** Team settings → Webhooks → *Add Webhook*, 서비스 유형 Slack (Incoming
Webhook), 1단계의 URL. 목록에서 URL은 가려집니다.

![Team settings, Webhooks: #ops-game-incidents, #ops-infra-hosts, #ops-alert-tests용 Slack (Incoming Webhook) 항목, URL은 https://hooks.slack.com/****로 표시](images/04-webhooks.webp)

**3. 알림.** 대시보드 차트 → Edit alert, [`labs/threshold-alerts`](../threshold-alerts/README.md)와 같습니다.
`system.memory.utilization`의 **Maximum**, Where `Attributes['state'] = 'used'`, Group By 게임 속성(Slack에서는
`ResourceAttributes['svc.group'] AS game`이 가장 읽기 쉬움), 0.9 이상. Advanced Settings → *Re-notify every* 5분.
*Send to* → Webhook → 그 채널의 webhook. *Add another channel*로 수신처를 하나 더 붙일 수 있습니다(여기서는 시험 안 함).

![알림 패널: 메모리 사용률 Maximum, 0.9 이상, Re-notify every 5 minutes, Send to Webhook slack-routing lab #ops-game-incidents, Add another channel](images/03-g-alert-panel.webp)

![대시보드 slack-routing lab: game-a와 game-b가 있는 G memory per game (max), 호스트별 H, 게임별 평균 V](images/05-dashboard.webp)

![Alerts 페이지: G, H, K, S, V. S는 Ack'd](images/01-alerts-list.webp)

![G 알림 페이지: Evaluates every 1m, Re-notifies every 5 min while firing, #ops-game-incidents webhook으로 알림](images/02-g-alert-page.webp)

**4. Slack이 받는 것.** `#ops-game-incidents`의 G: 게임마다 메시지 하나, 5분 뒤 다음 메시지, game-b는 넘는 순간 따로.

![#ops-game-incidents: 7:50과 7:55에 game-a의 G memory per game (max), 그다음 game-b](images/06-slack-a-game.webp)

해소 메시지, 게임마다 하나:

![#ops-game-incidents: game-b의 G 알림, 이어서 game-a(8:06 구간)와 game-b(8:09 구간) 해소 메시지](images/07-slack-a-resolved.webp)

`#ops-infra-hosts`의 H, 호스트마다:

![#ops-infra-hosts: game-a-02와 game-a-01의 H memory per host (max)](images/08-slack-b-hosts.webp)

**5. 그룹별 확인하는 곳.** 알림마다의 Evaluation History에 *n/2 groups firing*이 보이고, 구간을 펼치면 어느
그룹이 알렸는지 보입니다.

![G Evaluation History: 오후 5:06 구간을 펼침, game-b Alert Notified 0.95, game-a OK 0.5](images/09-g-history-groups.webp)

V(Average)가 호스트 하나가 아직 0.95인데 game-a를 0.725로 해소:

![#ops-alert-tests: game-a의 V memory per game (average) 해소, 값 0.725](images/10-slack-c-v-resolve.webp)

**6. Ack와 Resume.** S는 silence가 끝날 때까지 Ack'd였고, Ack 뒤로는 해소를 포함해 notification duration이 없습니다.
K의 이력은 Ack 동안 비어 있고 Resume 한 구간에 알림이 있으며, Slack에는 두 게임이 한꺼번에 왔습니다.

![S 알림 페이지: Ack'd, Acknowledged, expired Dec 15 5:22:10 PM](images/11-s-ackd.webp)

![S Evaluation History: 오후 5:08까지 Alert, 5:09부터 OK, notification duration 없음](images/12-s-history.webp)

![K Evaluation History: 오후 4:51부터 4:58까지 notification duration 없음, Resume 뒤 4:59에 알림](images/13-k-history.webp)

![#ops-alert-tests: Resume 다음 구간에 game-a와 game-b의 K per game](images/14-slack-c-k-resume.webp)

**7. 메시지 템플릿.** T1–T3(결과 5번):

![#ops-alert-tests: 식이 그대로인 T1, 값이 들어간 T3 제목, T2 Group: game:game-a](images/15-slack-template-fired.webp)

![#ops-alert-tests: T3, T1, T2 해소 메시지. T2는 game:game-a](images/16-slack-template-resolved.webp)

ClickStack 페이지는 현지 시각(여기서는 UTC+9), Slack 메시지 본문과 보고서는 UTC입니다.

### 적용 전에 알아 둘 것

- **"그룹의 호스트 중 하나라도"는 Average가 아니라 Max.** Average는 그룹의 호스트가 모두(또는 충분한 비율이)
  넘어야 울리고 일찍 해소됩니다.
- **묶는 기준은 직접 넣는 속성입니다.** 게임 속성이 모든 호스트의 데이터에 있어야 합니다(여기서는 리소스 속성
  `svc.group`). 게임마다 알림을 따로 만들 필요는 없습니다. Group By가 값마다 장애 하나를 만듭니다.
- **재발송 간격은 그룹마다 셉니다.** 새 그룹은 바로 알립니다.
- **Ack는 그룹이 아니라 알림 단위이고 해소 메시지도 막습니다.** Ack 된 알림은 Ack 중에 새로 넘은 그룹과 해소까지
  어떤 그룹에 대해서도 보내지 않습니다. Resume 하면 다음 구간에 아직 울리는 것을 보냅니다. 소음은 재발송 간격으로
  줄이고, Ack는 누가 보고 있을 때만 씁니다.
- **채널마다 Slack incoming webhook 하나.** 채널은 Slack webhook을 만들 때 정해지고, ClickStack에는 채널 칸이 없습니다.
- **그룹에 이름을 붙이고(`… AS game`) `{{{group}}}`을** 알림 이름이나 메시지에 씁니다. 중괄호 두 개는 따옴표를 HTML
  이스케이프합니다.
- **제목의 값은 반올림됩니다**(0.95가 "1.0 meets or exceeds 0.9"로 옴). `{{value}}`에는 0.95가 들어갑니다. API로
  `interval: 1m`을 넣어 만든 알림은 패널 선택 상자에 "5 minute"으로 보이지만 알림 페이지에는 "Evaluates every 1m"으로
  나옵니다(`labs/alert-renotify-ack`와 같음).

### 실행

```bash
managed/slack_routing.py [--keep]           # 약 28분, Slack incoming webhook 세 개 필요
# 세 채널을 results/<date>-slack.jsonl로 다시 읽기(channel, ts, alert, group, kind, …)
managed/slack_routing.py --report <date>    # results/에서 보고서 만들기
managed/slack_routing.py --cleanup          # --keep 뒤에
managed/template_check.py [--keep]          # 약 8분, T1–T3을 C 채널로, --keep 아니면 스스로 정리
```

환경 파일: `CH_HOST`, `CH_USER`, `CH_PASSWORD`(`--ch-env`), `CHC_KEY`, `CHC_SECRET`(`--api-env`),
`SLACK_WEBHOOK_A`, `SLACK_WEBHOOK_B`, `SLACK_WEBHOOK_C`(`--slack-env`, 서로 다른 채널 세 개). webhook URL은 출력하거나
`results/`에 쓰지 않습니다. 만드는 것은 모두 이름이 `slack-routing lab`(템플릿 확인은 `slack-template lab`)이고
데이터베이스는 `slack_routing_lab`(`slack_template_lab`)입니다.

| 파일 | 내용 |
|---|---|
| `managed/slack_routing.py` | 소스, 대시보드, 알림, Slack webhook; 데이터 전송; silence와 resume; 상태; 보고서 |
| `managed/template_check.py` | T1–T3 메시지 템플릿 실행 |
| `results/2026-12-15-managed.md` | 단계, 채널별·알림과 그룹별 메시지, 30초마다의 알림 상태 |
| `results/2026-12-15-steps.md` | 화면이 붙은 단계 기록 |
| `results/2026-12-15-slack.jsonl`, `-template-slack.jsonl` | 다시 읽은 Slack 메시지 |
| `results/2026-12-15-managed-states.jsonl`, `-phases.json`, `-meta.json`, `-template-phases.json` | 원본 기록 |
| `images/` | 위 화면, 같은 실행 |

다루지 않은 것: *Add another channel*(알림 하나에 수신처 둘), 메시지 안의 `@webhook-…` 멘션, Slack 앱 설정 화면,
CPU 등 다른 메트릭, 해소된 뒤 다시 넘는 그룹, 로컬 OSS 빌드.
