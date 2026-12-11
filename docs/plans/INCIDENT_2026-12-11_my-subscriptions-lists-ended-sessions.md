# 问题诊断与修复方案 · 「我的订阅」把已结束的会议显示为现行订阅（3 个「退订」按钮）

- **日期**：2026-12-11 19:37 首次看到（测试中）；20:11 定位
- **环境**：prod（`10.112.238.232`，`deployed-commit` = `a0209ee`，`release-2026.12.11-1304`）
- **涉及用户**：Kai HAN 韩锴（`ou_4aec59355011bbe1d7ec8c4c36e59230`），即报告人
- **现象**：为测试删掉自己的飞书 OAuth、NSDP、Jira 凭据后，在 Bot 里点「我的订阅」，卡片列出 3 场会议，每场都是「已订阅」并带「退订」按钮。没有点任何「退订」。这 3 场会议的会参谋会话在 11-17、11-20、11-23 就已结束。
- **状态**：已定位。与删凭据无关，订阅数据也没有错；问题在「我的订阅」的查询没有排除已结束的会话。方案已收敛为只做查询过滤（见 §5，不引入退订写入保护）；prod 只读，本次诊断没有改代码、配置或数据。

## 1. 结论

分三层看。

**订阅还在，和删凭据无关。** 订阅和凭据是两套独立的存储，之间没有联动：

- 凭据存在 auth 的文件里（`data/prod/auth/credentials/`），组织者读日历、上线时才检查。
- 订阅存在 advisor 库的 `subscriptions` 表，按 `open_id` 查。申请订阅和查看「我的订阅」都不检查凭据，参会者本来就不需要任何凭据。

删凭据已经生效：advisor.log 里当天三次 `GET /meetings` 都返回 `409 authorization_required`（19:37:06、20:07:06、20:07:10）。

**这 3 条是真实的历史订阅，不是脏数据。** 账号在 11-17、11-20、11-23 分别订阅过三场会议并获批准，会话当天就结束了。订阅行按设计保留为 `approved`，占位已释放。

**缺陷在查询：会话结束后，订阅没有从「我的订阅」里消失。**

| 环节 | 位置 | 现在的行为 | 应有的行为 |
|---|---|---|---|
| 会话结束时的数据 | `advisor/src/advisor/store.py:656-663`、`:692-698` | `requested` 置为 `expired`，占位全部释放，`approved` 行保留 | 符合设计，不改 |
| 「我的订阅」的查询 | `advisor/src/advisor/persistence.py:820-828` | 按 `subscriber_open_id` 返回全部订阅行，不看会话状态 | 排除已结束会话上的订阅 |
| Bot 卡片 | `bot/src/bot/service.py:623-655` | 只按订阅行状态过滤 `requested` / `approved` | 不用改 |

「会话结束即关闭」在别处已经落实，只有订阅者这一侧漏了：

- 负责人的「当前状态」只列未结束的会话（`advisor/src/advisor/persistence.py:496-499`）。
- 迁移脚本给历史订阅补占位时，条件是「`approved` 且会话未结束」（`advisor/src/advisor/store.py:135-140`）。
- 状态机文档写明「旧 approved 订阅随旧 session ended 关闭」（`docs/STATE_MACHINES.md:65`），以及「会话 ended 后订阅行不迁移（历史保留），claim 全部释放」（`docs/STATE_MACHINES.md:110`）。

## 2. 时间线（2026-12-11，北京时间）

数据来源：Bot 对话库 `tasks` 表（只读副本）、advisor.log。

| 时间 | 用户操作 | 结果 |
|---|---|---|
| 19:33:19、19:33:40、19:36:34 | 发「hi」3 次 | 菜单卡片（会议列表、当前状态、我的订阅、凭据管理） |
| 19:37:03 | 点「当前状态」 | 「当前没有进行中的会参谋会话。」 |
| 19:37:06 | 点「会议列表」 | `409 authorization_required`；收到的授权卡片没有可用链接（见 §6） |
| 19:37:16 | 点「我的订阅」 | 列出 3 场会议，都是「已订阅」+「退订」 |
| 19:39:04 | 点「凭据管理」 | 「凭据管理」卡片；19:39 NSDP token 文件被写入 |
| 20:05:26 | 点击已过期卡片上的按钮（由任务形态推断） | 菜单卡片 |
| 20:05:33 | 发「hi」 | 菜单卡片 |
| 20:05:38 | 点「我的订阅」 | 同样 3 行 |
| 20:06:54 | 点「凭据管理」 | 「凭据管理」卡片 |
| 20:07:06 | 点「会议列表」 | `409`；同 19:37:06 |
| 20:07:10 | 点「检查并继续」 | `409`；再收到一张同样的卡片 |

## 3. 证据

### 3.1 订阅行（advisor 库只读副本）

| 申请号 | 会议 | 申请 | 批准 | 会话结束 | 订阅行状态 |
|---|---|---|---|---|---|
| #1 | test1（671207262） | 11-17 16:52:54 | 11-17 16:53:05 | 11-17 17:20:17 | `approved` |
| #2 | NT3.x DMT meeting（259203978） | 11-20 10:06:09 | 11-20 10:06:20 | 11-20 11:19:00 | `approved` |
| #3 | NT3 NIO Vehicle DMT Weekly meeting（379883592） | 11-23 15:57:42 | 11-23 16:01:44 | 11-23 16:03:19 | `approved` |
| #4 | NT3 DPM weekly Meeting（193154615） | 11-30 10:07:03 | 未批准，10:37:03 过期 | 11-30 10:49:17 | `expired`，卡片不显示 |

- 三场的负责人都是 `ou_b9f89caf1e59230eebc9dfd95117f4f5`。
- 卡片按申请号倒序排列，和库里 #3、#2、#1 的顺序一致。
- 这三场会议期间，该账号实际收到过回答（outbox 里发给它的 IM 有 9 行，均为 `sent`），所以是用过的订阅。
- 该账号的订阅占位全部已释放（`session_claims.active = 0`），不会挡住新的订阅或上线。
- 全库「`approved` 且会话已结束」的订阅只有这 3 行。

### 3.2 Bot 对话库（只读副本）

- 19:37:16 和 20:05:38 各有一次「我的订阅」按钮操作，两张卡片内容相同：3 行「已订阅」，每行一个「退订」。
- 当天该账号没有任何退订或撤销操作。库里三行的 `closed_by` 都是空，状态仍是 `approved`，说明没有被退订过。和「没有点过退订」一致。

### 3.3 凭据状态

只看了文件是否存在和修改时间，没有打开内容。

| 凭据 | 文件 | 状态 |
|---|---|---|
| 飞书 OAuth | `data/prod/auth/credentials/ou_4aec….json` | 不存在 |
| Jira PAT | `data/prod/auth/credentials/jira/ou_4aec….json` | 不存在 |
| NSDP token | `data/prod/auth/credentials/nsdp/ou_4aec….json` | 存在，修改时间 19:39 |

NSDP token 在 19:39 被重新写入，时间上紧接 19:39:04 点「凭据管理」。如果要测「三项全缺」，这一项目前不成立。

### 3.4 代码路径

「我的订阅」：`bot/src/bot/service.py:623`（`_subscriptions`）→ `GET /subscriptions`（`advisor/src/advisor/api.py:510-513`）→ `store.subscriptions_for_subscriber`（`advisor/src/advisor/store.py:1381-1382`）→ `SubscriptionRepository.for_subscriber`（`advisor/src/advisor/persistence.py:820-828`）。SQL 只按 `subscriber_open_id` 过滤，联表 `sessions` 只为取会议号和标题。

## 4. 影响评估

- **功能**：没有影响。占位已释放，会话已结束，不会再有回答分发；该账号可以正常订阅别的会议或上线。
- **体验**：每订阅一场会议，「我的订阅」就多一行，而且不会消失。对已结束的会议显示「退订」没有意义，列表会越来越长。
- **现在点「退订」的后果**：订阅行被改成 `subscriber_cancelled`、`closed_by = subscriber`，Bot 回复「已取消订阅」。没有别的副作用，但会把历史改写成「会议结束几周后本人退订」。
- **波及范围**：prod 上目前只有该账号的 3 行。所有订阅者都会逐渐累积。

## 5. 修复方案

### 5.1 目标

| 场景 | 修复前 | 修复后 |
|---|---|---|
| 会议进行中，已批准 | 「已订阅」+「退订」 | 不变 |
| 会议已结束 | 仍显示「已订阅」+「退订」，不会消失 | 不再出现在「我的订阅」 |
| 聊天记录里已渲染的静态旧卡片，点「退订」 | 「已取消订阅」，历史行被改写 | 不变（已知边界，判定可接受；无业务副作用） |
| 负责人的「当前状态」 | 只列未结束的会话 | 不变 |

一条口径，把已有文档的规定落到代码：

- 一条订阅是否现行 = 订阅行是 `requested` 或 `approved`，**并且**会话未结束；`GET /subscriptions` 只返回现行订阅，会话 `ended` 后的历史行保留、不返回。

本次只做查询过滤，**不加**「会话 ended 后拒绝退订」的写入保护。理由见 §5.3。

### 5.2 改动清单

**advisor**（版本号按现有发布流程递增，当前 0.1.17）

| # | 位置 | 改动 |
|---|---|---|
| 1 | `advisor/src/advisor/persistence.py:820-828`（`for_subscriber`） | SQL 增加 `AND e.phase<>'ended'` |

只改 `for_subscriber`。`draining` 不排除：排空期间订阅仍列为现行、仍可退订（止损），但本就不接受新申请（T1）。

**bot**：无代码变更。`_subscriptions` 只渲染 `GET /subscriptions` 返回的行，过滤后旧会议不再出现，「退订」按钮自然不会生成。

**文档与契约**

| 文件 | 改动 |
|---|---|
| `docs/STATE_MACHINES.md` §3.2 | 补上 5.1 的口径：现行订阅定义、`GET /subscriptions` 只返回现行订阅、draining 仍列可退订 |
| `docs/contracts/CONTRACT_ADVISOR_API.md` | 升 v2.20：§7.0 写明只返回未结束会话上的订阅 |
| `bot/README.md`、`docs/plans/BOT_DIALOGUE.md` | 说明「我的订阅」只列未结束的会议 |
| `TODO.md` | 新增一条任务引用本文档 |

### 5.3 不采用的方案

| 方案 | 不采用的原因 |
|---|---|
| 会话结束时把 `approved` 行改成新的终态（如 `closed`） | 和 `docs/STATE_MACHINES.md:110`「会话 ended 后订阅行不迁移（历史保留）」相抵触；要新增状态、改状态机和 Bot / 运维台文案、做一次数据迁移，而没有地方需要这个区分 |
| 在 Bot 的 `_subscriptions` 里按会话状态过滤 | 「会话结束即关闭」是 advisor 的领域规则，放在 Bot 等于每个调用方各实现一遍，接口还要加会话状态字段 |
| 在 `revoke_subscription` 里对 `ended` 会话抛 `invalid_state`（写入保护） | 过滤后新卡片不再提供 ended 入口；自然语言「退订」也走同一 `GET /subscriptions` 列表，拿不到 ended 行。唯一残留路径是聊天记录里已渲染的静态旧卡片，影响仅是把历史行改写为 `subscriber_cancelled`（占位已释放、会话已 ended，无业务副作用），判定可接受，不为它引入 advisor 行为变更和新错误语义 |
| 手工清理：逐个点「退订」，或直接改库 | 只处理这 3 行，以后每个订阅者还会累积；prod 只读，也不能手改数据 |

### 5.4 测试

改写或扩展现有用例：

- `advisor/tests/test_subscriptions_spec.py`（现有 `test_subscriptions_for_subscriber_listing`，`:263-268`）：
  1. 批准后会话 `ended`，`subscriptions_for_subscriber` 返回空，`subscriptions_for` 仍返回那条 `approved` 行，占位 `active = 0`。注意 `ended` 必须走 `running→draining→ended`，或 draining 后 `force_end`；`set_phase` 不允许直接从 `running` 到 `ended`。
  2. 走 `force_end` 结束时结果相同。
  3. 会话 `draining` 期间订阅仍在列表里，仍可退订。
- `advisor/tests/test_api.py`（`test_full_subscription_lifecycle` 附近，`:903`）：会话 `ended` 后 `GET /subscriptions?subscriber_open_id=…` 返回空列表。
- `integrations/test_m2_s3.py` 新增一条端到端用例：批准后小 B 说「我的订阅」，卡片列出会议并带「退订」；会话结束后再说「我的订阅」，正文是「当前没有待审批或已批准的订阅。」。不覆盖静态旧卡片退订（§5.3 已判定可接受）。

### 5.5 任务拆分

每个任务一次 commit，每次 commit 前全量测试（含 integration）通过：

1. 文档：`TODO.md` 加一条引用本文档，本文档落库。
2. advisor 查询：`for_subscriber` 排除 `ended`，对应单测，契约 §7.0、状态机 §3.2。
3. integration 回归用例，Bot README 与 BOT_DIALOGUE 的说明。

### 5.6 部署与验证

- 只涉及 advisor。没有数据迁移、schema 变更或配置变更，bot 不用重新部署。
- prod 上现有的 3 行不需要处理：状态保留为 `approved`，只是不再出现在「我的订阅」。
- 已经发出去的卡片是静态的，不会自动更新；用户重新点一次「我的订阅」就恢复。

验证：

1. 用该账号点「我的订阅」，显示「当前没有待审批或已批准的订阅。」
2. 进行中的会议不受影响：批准后仍列出，可以退订。
3. 只读核对 advisor 库，#1–#3 仍是 `approved`。

### 5.7 风险

| # | 事项 | 说明 |
|---|---|---|
| 1 | 旧卡片上的「退订」 | 过滤后新卡片不再出现 ended 入口。聊天记录里已渲染的静态旧卡片仍可点，会回「已取消订阅」并改写历史行；判定可接受（占位已释放、会话已 ended，无业务副作用） |
| 2 | 接口语义收窄 | `GET /subscriptions` 不再返回已结束会话的订阅。目前唯一调用方是 Bot 的「我的订阅」；以后要查历史再加显式参数，不放宽默认行为 |

## 6. 附带观察：「需要完成授权」卡片没有飞书授权链接（独立问题）

时间线里 19:37:06、20:07:06、20:07:10 三张「需要完成授权」卡片，都只有「检查并继续」一个按钮，正文是：

> 请打开凭据管理页面提交缺失的凭据，然后点击「检查并继续」。
> 以下凭据缺少可点击的链接，请复制链接到浏览器打开或联系管理员：
> - 打开凭据管理：链接不可用

这是 T57（`fd74df0`，今天 18:33 随 `release-2026.12.11-1304` 上线）带来的回归，和订阅问题无关，需要单独处理。

- **原因**：`GET /meetings` 的 `409` 载荷把飞书授权链接放在顶层 `authorize_url`，没有 `provider`，也没有 `missing_credentials`（`advisor/src/advisor/api.py:209-211`）。T57 之后 Bot 的 `_error_view` 只在 `provider == "feishu"` 时读 `authorize_url`，其余一律当作凭据管理项去读 `manage_url`，于是链接被丢弃（`bot/src/bot/service.py:668-672`）。T57 之前（`ab09720`，`bot/src/bot/service.py:667-668`），这一项显示为「前往授权」按钮。
- **影响**：飞书 OAuth 缺失或过期的用户点「会议列表」拿不到授权链接，「检查并继续」只会再发一张同样的卡片。这是 `bot/README.md:7` 写的首次使用入口。走「上线」入会门不受影响，那里的载荷带 `missing_credentials` 和 `provider`（`advisor/src/advisor/session_creation.py:115-139`）；即时会议路径也不受影响，它带 `provider='feishu'`（`advisor/src/advisor/session_creation.py:161-163`）。
- **测试缺口**：Bot 单测和 integration 只覆盖 `missing_credentials` 形态，没有 `GET /meetings` 这条路径的断言。
- **建议**：单独出诊断文档并立项。修法二选一：advisor 给这条路径的载荷补上 `provider: 'feishu'`，或 Bot 兼容顶层 `authorize_url`。

## 7. 本次诊断做了什么

只读：代码（含用 `git show ab09720:…` 对比 T57 之前的版本）、日志、advisor 库和 Bot 对话库的副本（拷到 `/tmp`，查完已删）、凭据文件是否存在及修改时间（没有打开内容）。除本文档外没有写入任何文件；没有修改代码、配置、数据或服务状态，没有提交或推送。

## 8. 范围说明

本文只覆盖「我的订阅」显示已结束会议的问题。§6 的授权卡片回归是独立问题，本文只记录现象和原因，不含修复方案。
