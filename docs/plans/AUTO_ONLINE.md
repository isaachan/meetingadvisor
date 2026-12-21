# 自动上线（手动 / 自动双模式）PRD

> 2026-12-21，T77。状态：方案已定（决策见 §3），代码待实现。
> 现有冻结契约（[STATE_MACHINES v2.4](../STATE_MACHINES.md)、[CONTRACT_ADVISOR_API](../contracts/CONTRACT_ADVISOR_API.md)）仍是运行基线，本文列出的契约变更随 T77.9 落地。

## 1. 背景

- **现状**：用户要在 bot 会议列表点「上线」（或发"入会 会议号"）才建会。客户端登录后没有"开始采集"这一步：发现唯一的 `running` 会话就自动连接（[gui app.py](https://github.com/isaachan/meetingadvisor-client/blob/main/gui/src/gui/app.py)）。
- **痛点**：每场会都要记得点，临时会议尤其容易漏；忘了点就是整场没有辅助，订阅者也找不到会话；提前点又会占住单人名额。
- **可行性**：普通会议没有推送事件（四类事件只对 Open API 预约的会议产生），唯一可用信号是用户身份 `vc:meeting.meetingevent:read` 轮询 `GET /vc/v1/bots/user_active_meeting`。它是账号级信号，不区分设备（[studies/meeting-events](../../studies/meeting-events/README.md)、T74）。
- **为什么推翻上一版**：手动与自动并存会带来并发竞态、"中止后能否重建"、切换卡片的默认项与超时等一整串规则。在保留 `paused` 的前提下改为互斥模式，这些问题整体消失。

## 2. 业务价值

1. 组织者进入自己组织/主持的会议即有辅助，不需要任何操作；临时会议不再因为"忘了点"而整场没有辅助。
2. 订阅者更容易找到"已上线"的会话：自动会话按日历绑定，会议列表与订阅链路原样可用。
3. 手动模式零变化，用户随时可切回，风险可控。
4. 自动会话带来源标识，为后续评估"自动上线使用率、下线率、平均建会延迟"提供数据。

## 3. 已确认的业务决策（2026-12-21）

| # | 决策 |
|---|---|
| D1 | **模式互斥**：用户某一时刻处于手动或自动模式之一，默认手动；只通过 bot 指令切换；切换只影响下一次建会，进行中的会话按创建时的模式走完。 |
| D2 | **会话来源持久化**：`sessions.activation = manual\|auto`。由谁触发（watcher 还是用户点「重新上线」）只记审计，不上升为第三种状态。 |
| D3 | **不改变状态机**：`waiting/running/paused/draining/ended` 原样使用。自动建会直接 `running`（日历会议须先证明在会并绑定 VC），不预建 `waiting`。 |
| D4 | **不自动重建**：一场会议实例只要有过自动会话（不论结束原因），watcher 不再建。恢复靠「重新上线」——仍是自动模式，`activation=auto`。 |
| D5 | **规则 A（切会）**：证据 = 在会列表出现 Y 且连续 K 次没有 X。Y 合格 → 先校验 Y，再立即结束 X，再建 Y，发通知；Y 不合格 → 该证据视为"owner 已离会"，X 暂停（S2），回会恢复（S3）。 |
| D6 | **在会判定（仅自动路径）**：存在一条本人 `status=2` 的参会记录即在场；多设备不再判 unknown。 |
| D7 | **自动模式的 bot 列表**：组织者行只有「下线」（会话存在）与「重新上线」（有已结束的自动会话且会议进行中），没有「上线」；参会者行按现有规则给「订阅」。 |
| D8 | **自然语言「入会 会议号」**在自动模式下回状态卡或一键「切换到手动并上线」卡片，不直接建会。 |
| D9 | **supervisor 只支持手动**：watcher 不自动建 supervisor 会话；supervisor 建会不受模式影响；名下有 supervisor 会话时 watcher 不建会。 |
| D10 | **历史门禁只统计自动创建的行**，按实例键或 `vc_meeting_id` 任一命中即跳过。 |
| D11 | **即时会议纳入 v1**：只看 watcher 首次发现时本人是否主持人；主持人转移不处理；1:1 通话不过滤；大型会议不支持。 |
| D12 | **不做灰度**：直接面向现有 5–6 名用户上线，不做灰度名单；必须有"为什么没上线"的提示。 |
| D13 | **「下线」后本场不再自动上线**，确认文案必须说明这一点。 |

## 4. 关键场景

| # | 场景 | 期望 |
|---|---|---|
| S1 | 组织者进入自己的日历会议（客户端在线、自动模式） | 5–70 秒内自动建会 `running`，按日历绑定、带材料；客户端自动连接；bot 通知"已自动上线"含「下线」 |
| S2 | 组织者发起或主持一个即时会议 | 同上，无材料；以 VC 会议 ID 锚定实例 |
| S3 | 旁听他人会议 | 不建会、不发消息；「状态」卡可查到原因"你不是组织者/主持人" |
| S4 | 短暂离开后回来（≤15 分钟） | `paused` → `running`；客户端自动重连；订阅保留 |
| S5 | 从 X 切到 Y | Y 合格：结束 X、建 Y、通知；Y 不合格：X 暂停，回来即恢复 |
| S6 | 下线与重新上线 | 「下线」后本场不再自动上线；列表/状态卡给「重新上线」，重建的会话仍是自动 |
| S7 | 自动没生效 | 列表行或状态卡说明原因：客户端离线 / 需重新授权（附链接）/ 不是主持人 / 会议规模过大 / 候选不唯一 |
| S8 | 切换模式 | bot 指令即时生效于下一次建会；进行中会话不受影响 |
| S9 | 订阅者 | 会议列表对自动会话显示"已上线"与「订阅」；订阅、审批、退订流程不变 |
| S10 | 管理员与统计 | admin 列表用角标区分手动/自动；官网统计包含两种模式 |

## 5. 非目标

- 不监听普通会议推送事件；不做租户级会议扫描。
- 不自动创建 supervisor 会话；不为被邀请的参会者自动上线。
- 不在自动模式下预建 `waiting`；不自动重建已结束的实例。
- 不处理主持人转移；v1 不做客户端在会提示（`presence-hint`）加速。
- 不改手动模式的任何行为。
- 多设备问题（手机在会、电脑不在）沿用 T74 的 known issue，不作为前置。

## 6. 技术架构

### 6.1 组件

| 组件 | 位置 | 职责 |
|---|---|---|
| `AutoOnlineWatcher` | advisor 新模块 | 单线程后台循环：按用户调度轮询、分类、门禁、建会、规则 A、判定记录 |
| `VcPresence` | 从 `meeting_observer.py` 抽出，并收编 `calendar.py` 的第三份 VC 解析 | `user_active_meeting`、会议详情、在会证据；observer 与 watcher 共用 |
| 内部建会入口 | `SessionCreator` 新增 | 跳过日历校验，用已验证的绑定直接建 `running`，写 `activation` |
| 偏好与审计 | schema v18 | `user_preferences`、`auto_online_audit`、`sessions.activation` |
| Bot | `bot/src/bot/service.py` | 模式切换指令、列表动作、状态卡、通知卡片、自然语言分流 |
| 客户端 | 独立仓 `meetingadvisor-client` | 自动会话的自动重连、本地提示 |

### 6.2 发现轮询

轮询对象 = 自动模式 **且** `gui_devices.last_seen_ns` 在 90 秒内的用户（客户端在线即心跳，沿用 `/gui/sessions` 的 10 秒轮询）。

| 层 | 条件 | 间隔 |
|---|---|---|
| 日历窗口层 | 当前落在本人日历 occurrence 的 `[start-2min, end+2min]` | 5s |
| 空闲层 | 其他情况 | 60s |
| 快速确认 | 在会集合发生变化（某会议出现或消失） | 5s，持续约 30s |

- 单用户同一时刻最多 1 个在途请求；429/5xx 按用户指数退避（上限 120s）；退避不影响已有会话的 observer。
- 快速进去仍可能漏检，漏检不补建。

### 6.3 分类与准入

对 `user_active_meeting` 返回的每个会议：

1. **判定记录**：按 `(owner, vc_meeting_id)` 记录一次分类结论，之后不再评估。记录写在 `auto_online_audit`，进程重启后重建。结论为瞬时错误的下一轮重试，其余终局。
2. **分类**：日历缓存（TTL 10–15 分钟）能对上 → 日历路径；对不上 → **实时读一次日历**再下结论。读到事件 → 日历路径并回填缓存；读到事件但在准入窗外 → 暂不处理，进窗后再来；`meeting_not_found` 或日历确定性不可读（`calendar_not_found`）→ 即时路径；瞬时错误 → 不下结论。
3. **日历路径**：本人是组织者，且在场（D6）。按日历 occurrence 绑定实例键与材料。**判定窗口与准入窗口一致（±30 分钟）**，`[start-2min, end+2min]` 只决定轮询节奏；日历会议**禁止**回退为即时会议绑定；候选以 watcher 的完整翻页结果为准，不再用单页 `validate()` 重查。
4. **即时路径**：用现有 `validate_live`。首次发现时本人是主持人 → 候选；不是 → 终局 `ineligible(not_host)`，不发消息。
5. 多个候选同时合格 → 不建（候选唯一）。

### 6.4 建会门禁（全部满足才建）

1. 用户模式 = 自动。
2. 名下没有任何未结束会话，**包括 supervisor 会话**（客户端单会话，多一个会停掉现有采集）。
3. 候选唯一。
4. 历史门禁：同实例键或同 `vc_meeting_id` 存在 `activation=auto` 的任意行 → 跳过；检查与插入在同一事务。
5. 凭据门（飞书 token + Jira PAT）通过；不通过走无会话的重新授权通知。
6. 资格通过（组织者 / 主持人）。

### 6.5 生命周期

与手动模式完全相同，由现有 observer（15s）驱动：会议 `status=3` → draining；确认离会 → `paused`；900 秒无音频 → draining；「下线」/admin 结束 → draining。

自动会话特有的两条：

- **规则 A**：在会列表出现 Y 且连续 K 次（默认 3）没有 X。先对 Y 做凭据、分类、准入校验；通过后以 `force_end`（S6 语义，立即释放名额）结束 X，再建 Y，发"已结束 X，开始在 Y"通知。Y 不合格时，该证据作为 X 的离会输入（S2）。X 已在 draining/ended 时不触发，Y 按普通自动发现处理。
- **不重建**：实例有过自动会话后 watcher 跳过。恢复入口是「重新上线」（D4），走现有 `create()`，按用户当前模式打 `activation`。

即时会议注意两点：`start_time` 可能一开始拿不到而使实例键第三段为 0，所以门禁必须同时按 `vc_meeting_id`；规则 A 的确认必须落在快速确认层，不能等 60 秒空闲层。

### 6.6 客户端（独立仓）

- `GET /gui/sessions` 每项新增 `activation`。对 `activation=auto` 的会话放开"每个会话只自动尝试一次"的守卫：`running` 且本机飞书在会即自动（重）连，带退避；`paused/draining` 按现有逻辑停传。手动会话行为不变。
- 自动建会成功时显示本地"已自动上线《会议名》"提示；该提示与自动连接同时出现，不依赖 bot 送达。
- 已核实的前提（不再作为待办）：客户端没有"开始采集"步骤；本机麦克风随连接固定启用，仅在本机飞书确认未静音时打开；采集范围只含飞书相关应用/进程（macOS 按应用过滤，Windows 按飞书进程）；客户端一旦开始采集就持续上行音频帧（含静音），900 秒不会触发。

### 6.7 Bot 交互

- **模式切换**：bot 写操作 `set_auto_mode {enabled}`，走现有 `bot_operations` 幂等机制，写偏好并审计。
- **会议列表（自动模式）**：组织者行——会话存在给「下线」；有已结束自动会话且会议进行中给「重新上线」；否则无动作，并给原因说明（客户端离线 / 需重新授权 / 会议规模过大 / 候选不唯一）。参会者行不变。
- **状态卡**（「状态」指令，自动模式）：列出当前所在的即时会议、会参谋状态与未上线原因；按钮按情况给「下线」或「重新上线」。这是即时会议唯一的交互入口。
- **自然语言「入会」**：自动模式下回状态卡或一键「切换到手动并上线」卡片。
- **「下线」确认文案**：说明"本场不会再自动上线"。
- 文案区分：客户端的"发现会话后自动连接"与"自动上线"是两回事。

### 6.8 数据模型（schema v18）

```sql
ALTER TABLE sessions ADD COLUMN activation TEXT NOT NULL DEFAULT 'manual'
  CHECK (activation IN ('manual','auto'));           -- 历史行全部 manual

CREATE TABLE user_preferences (
  open_id TEXT PRIMARY KEY,
  auto_online INTEGER NOT NULL DEFAULT 0 CHECK (auto_online IN (0,1)),
  updated_ns INTEGER NOT NULL,
  updated_by TEXT NOT NULL DEFAULT 'user'
);

CREATE TABLE auto_online_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  open_id TEXT NOT NULL,
  action TEXT NOT NULL,      -- classified|created|restarted|notified|skipped|
                             -- switched|paused|ended|error
  reason TEXT NOT NULL,
  meeting_no TEXT,
  vc_meeting_id TEXT,
  session_id TEXT,
  created_ns INTEGER NOT NULL
);
CREATE INDEX auto_online_audit_owner ON auto_online_audit(open_id, created_ns);
CREATE INDEX auto_online_audit_meeting ON auto_online_audit(open_id, vc_meeting_id);
```

- 迁移全部为增量；审计只存决策与原因，不存 token、标题、参会人明细。

### 6.9 API 与契约变更

| 面 | 变更 |
|---|---|
| `GET /gui/sessions` | 每项新增 `activation`（增量） |
| `GET /admin/sessions` | 每项新增 `activation`；只读的近期自动审计 |
| `GET /auto/status?owner_open_id=` | 新增（bot 内部）：模式、当前会议的状态/原因/可用动作 |
| bot 动作 | 新增 `set_auto_mode`、`restart_auto`（「重新上线」）；「下线」复用 `end` |
| 通知 | 新增 `auto_online.created`、`auto_online.switched`；`authorization.notice` 允许无会话 |
| `POST /sessions` | 公共契约不变；`activation` 由 advisor 按用户当前模式写入，不接受外部指定 |
| STATE_MACHINES v2.5 | S1 增加"已证明在会的日历会议可直接 running"；S4 增加规则 A 触发（仅自动会话）；S2 增加规则 A 证据作为离会输入 |
| CONTRACT_ADVISOR_API | bump 小版本，记录以上增量 |

不新增飞书 scope，沿用 `vc:meeting.meetingevent:read`。

### 6.10 通知

- 每个自动创建的会话（watcher 或「重新上线」）发一条卡片：会议名、会议号、"已自动上线，客户端连接后开始采集"、「下线」。发卡时服务端无法确认客户端已开录，不写"已开始采集"。
- 规则 A 切会后发"已结束 X，开始在 Y"。
- **无会话的 owner 通知**：`bot_notifications.session_id` 可空、`emit()` 的 `session_id` 默认 `None`（[control.py](../../advisor/src/advisor/control.py)），bot 拉取不按会话过滤。只需新增一个无会话版本的 `insert_owner_notice`（去重键改为 owner + 提供方 + 时间窗）和对应卡片渲染。用于建会前的重新授权链接。
- bot 消息走现有 outbox，尽力送达；客户端本地提示同步出现。

### 6.11 成本

设 N = 在线且处于自动模式的用户数：

| N | 空闲 60s | 窗口内 5s |
|---|---|---|
| 10 | 0.17 QPS | 2 QPS |
| 100 | 1.7 QPS | 20 QPS |
| 500 | 8.3 QPS | 100 QPS |

- 每次轮询 1 个请求；分类、建会、规则 A 是事件级，不在每轮。
- 单线程调度吞吐约为 1/单次延迟；现有 5–6 名用户远低于上限。用户规模扩大到单线程不够时（在线自动用户约 20 人以上同时处于窗口层）再引入有界并发。
- 真正的尖峰是"整点大量会议同时开始"，窗口层已含抖动与退避。

### 6.12 降级与错误处理

| 情形 | 行为 |
|---|---|
| 客户端离线（90 秒无心跳） | 不轮询；列表/状态卡提示"客户端离线" |
| 缺 VC scope / token 失效 / 缺 Jira PAT | 不建会；无会话通知附重新授权链接 |
| 飞书 429/5xx/超时 | 按用户退避；不下结论；不影响已有会话的 observer |
| 日历读取瞬时失败 | 不分类，下一轮重试；手动上线不受影响 |
| 日历会议在准入窗外 | 暂不处理，进窗后再来；绝不按即时会议建会 |
| 本人不是组织者/主持人 | 终局 `ineligible`，不发消息，状态卡可查 |
| 同号多场 / 候选不唯一 | 不建会；提示 |
| 详情超过 256KB（大型会议） | 不建会；提示"会议规模过大"（`calendar.py:154`、`:167`） |
| 名下已有未结束会话（含 supervisor） | 不建会 |
| 规则 A 执行时 Y 建会失败 | X 已结束不可逆；通知"切换失败，可用重新上线" |
| bot 离线 | 本地提示仍出现；bot 消息排队重试 |

### 6.13 Admin 与统计

- admin 列表增加"手动/自动"角标（`activation`）与 `meeting_kind`。
- 官网统计只统计正常模式会话，自动会话属于正常会话，天然包含，不改接口。

## 7. 风险与已知问题

1. **多设备**：`user_active_meeting` 只能证明账号在会，手机在会而电脑不在时可能误建会；客户端一旦采集就持续上行静音帧，900 秒不会触发，只能靠通知、下线或 observer 判离会。T74 跟踪。
2. **同机多飞书账号**：采集范围已限定飞书应用/进程，但同机其他账号的会议音频仍可能被采；待取证。
3. **临时会议的产品风险（已接受）**：替别人开会、误点新会议、1:1 通话都会自动上线；主持人转移不处理；发现延迟约 60–70 秒。
4. **bot 送达不保证**：尽力投递；客户端本地提示兜底。
5. **轮询漏检**：不补建，靠用户「重新上线」或切换模式。

## 8. 任务拆分

每个任务完成后模块 ruff/pyright/单测与 smoke 通过再提交；最终跑完整 integration。

| # | 任务 | 完成标准 |
|---|---|---|
| T77.0 | P0 取证（§10） | 结论回写本文 §10 |
| T77.1 | 数据模型 | schema v18、偏好读写、审计写入与判定记录重建、历史门禁查询（同事务） |
| T77.2 | `VcPresence` 抽取 | observer 与 watcher 共用；收编 `calendar.py` 的 VC 解析；自动路径在会判定按 D6 |
| T77.3 | 内部建会入口 | 跳过日历校验、保留凭据门、写 `activation`；日历与即时两种绑定 |
| T77.4 | `AutoOnlineWatcher` | 调度三层节奏、分类（缓存 + 实时）、门禁、退避、重启恢复；假 VC/假日历下的单测 |
| T77.5 | 规则 A | 证据、Y 预校验、`force_end` X、建 Y、通知；Y 不合格时作为 S2 输入 |
| T77.6 | 无会话通知与 `GET /auto/status` | 建会前重新授权链接可送达；状态卡数据完整 |
| T77.7 | Bot | 模式切换指令、列表动作（D7）、状态卡、自然语言分流（D8）、「下线」文案、新通知卡片 |
| T77.8 | 客户端 | `activation=auto` 自动重连；本地提示；三平台发版 |
| T77.9 | Admin 与契约文档 | 角标与只读审计；STATE_MACHINES v2.5；CONTRACT_ADVISOR_API bump；REQUIREMENTS 补自动模式 |
| T77.10 | 验收与上线 | §9 矩阵全部通过；面向现有用户上线并观察一周 |

## 9. 验收矩阵

| # | 场景 | 期望 |
|---|---|---|
| A1 | 自动模式进入自己的日历会议 | 自动建会 `running`，按日历绑定带材料；客户端自动连接；通知含「下线」 |
| A2 | 自动模式发起/主持即时会议 | 同上，无材料，以 VC 会议 ID 锚定 |
| A3 | 旁听他人会议 | 不建会、不发消息；状态卡显示原因 |
| A4 | 提前 ≤30 分钟进入自己的日历会议 | 按日历绑定建会 |
| A5 | 提前 >30 分钟，或日程不在日历接口第一页 | 不产生 adhoc 绑定：窗外暂不建；跨页按 watcher 结果正确绑定 |
| A6 | 临开会前新建的日程（缓存未命中） | 实时读日历，走日历路径，审计记录正确 |
| A7 | 手动模式用户 | 列表、上线、订阅与现状完全一致；无 watcher 轮询 |
| A8 | 自动模式下的 supervisor | 仍可手动建 supervisor 会话；watcher 不建 supervisor；名下有 supervisor 会话时不自动建会 |
| A9 | 离开 ≤15 分钟后回来 | `paused` → `running`；客户端自动重连；订阅保留 |
| A10 | 离开 >15 分钟 | 900 秒后 ended；不重建；列表出现「重新上线」 |
| A11 | X → Y，Y 合格 | 规则 A：结束 X、建 Y、通知；X 订阅者收到结束 |
| A12 | X → Y 旁听 5 分钟后回 X | X 暂停后恢复；订阅保留；不发切换通知 |
| A13 | 「下线」后 | 本场不再自动上线；确认文案说明；「重新上线」可用且仍为自动 |
| A14 | 客户端离线 | 不轮询；列表/状态卡提示"客户端离线" |
| A15 | token 失效 / 缺 Jira PAT | 不建会；无会话通知附授权链接 |
| A16 | 手机与电脑同时在会 | 在会判定通过；手机单独在会的误建沿用 known issue |
| A17 | 同时在两个合格会议 | 不建会；提示候选不唯一 |
| A18 | 大型会议（详情 >256KB） | 不建会；提示"会议规模过大" |
| A19 | 1:1 通话出现在在会列表 | 按即时会议处理，发起者自动上线（已接受） |
| A20 | 切换模式 | 只影响下一次建会；进行中会话不受影响 |
| A21 | 自动模式下自然语言「入会」 | 回状态卡或一键切手动卡片；不直接建会 |
| A22 | 手动模式遗留的已结束会话 | 不阻止切换到自动后接管当前会议 |
| A23 | admin 与官网统计 | 列表显示来源角标；统计包含自动会话 |
| A24 | 飞书 429/5xx | 退避，不建会；不影响已有会话 |
| A25 | advisor 重启 | 判定记录恢复；不重复建会 |

## 10. P0 取证清单

已核实（2026-12-21，按客户端代码）：采集范围（macOS ScreenCaptureKit 按飞书应用过滤；Windows 飞书进程 loopback）；本机麦克风固定启用、仅飞书确认未静音时打开；客户端无"开始采集"步骤，10 秒轮询自动连接；静音帧持续上行。

待实测（即时会议进入 v1，以下为前置）：

1. 1:1 语音/视频通话、个人会议室、纯屏幕共享是否出现在 `user_active_meeting`，`meeting_source` 取值。
2. 入会后多久出现在 `user_active_meeting`；会议结束后 `GET /meetings/{id}` 的 `status=3` 能查多久；即时会议 `start_time` 是否稳定。
3. 双设备分别进两个会时，`user_active_meeting` 是否两个都返回。
4. 即时会议详情里 `host_user` 是否稳定出现。
5. 同机多飞书账号时能否区分目标会议；能否在开录前本地确认"这台电脑的飞书在目标会议"（T74）。

若第 1 项发现 1:1 通话不可接受，备选是加"最少参会人数"过滤；它需要"暂时不够、以后再看"的暂定判定，属于额外工作，不在 v1。

## 11. 回链

- 任务：[TODO T77](../../TODO.md)
- 设备级证据与多设备：T74（[PARTICIPANT_LIST.md](../../studies/meeting-events/PARTICIPANT_LIST.md)）
- 状态机：[STATE_MACHINES](../STATE_MACHINES.md)；需求：[REQUIREMENTS](../REQUIREMENTS.md)
- 相关代码：[session_creation.py](../../advisor/src/advisor/session_creation.py)、[calendar.py](../../advisor/src/advisor/calendar.py)、[meeting_observer.py](../../advisor/src/advisor/meeting_observer.py)、[store.py](../../advisor/src/advisor/store.py)、[control.py](../../advisor/src/advisor/control.py)
