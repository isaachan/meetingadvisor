# 自动上线（进入飞书会议即上线）技术方案

状态：2026-12-21 立项。对应 TODO T77。本文是实现前的方案决策稿，不代表已实现；现有冻结契约（[STATE_MACHINES v2.4](../STATE_MACHINES.md)、[CONTRACT_ADVISOR_API](../contracts/CONTRACT_ADVISOR_API.md)）仍是运行基线。

## 0. 结论摘要

- **可做，但只能做到“账号级在会”自动发现，不能天然证明“这台采集电脑在目标会议中”**。普通会议没有推送事件，唯一可用信号是用户身份 `vc:meeting.meetingevent:read` 调 `GET /vc/v1/bots/user_active_meeting`，它返回授权用户当前所在会议的 `meeting_id/meeting_no`，不区分设备（[README.md](../../studies/meeting-events/README.md:11)、[calendar.py:53](../../advisor/src/advisor/calendar.py:53)）。
- **推荐架构：服务端发现轮询 + 客户端心跳 + 可选本机 hint + 服务端权威校验**。不新增飞书权限，不采用租户级会议列表（50k 体量下权限/成本都不可控）。
- **手动“上线”保持原样，自动上线是 per-user 的可选项，默认关闭**。开关只控制是否由服务端自动建会；现有 GUI 没有“开始采集”步骤：`/gui/sessions` 轮询发现**唯一**非 ended 会话进入 `running` 且拿到采集参数后即自动连接（`auto_connect` 默认开，每个 session 只自动尝试一次，见 §4.3）。双模式成本不高：新增一张偏好表、一个发现循环、少量 API 和客户端开关。
- **不建议把自动会话简化成 `start → drained → ended`**。自动上线只改变“谁来触发建会”，不改变生命周期；`waiting/running/paused/draining/ended` 继续统一使用。理由见 §5。
- **多设备按 known issue 处理**：当前没有设备级权限，`user_active_meeting` 只能证明“账号在会”，不能证明“这台采集电脑在会”；手机入会而电脑未入会时可能误自动上线。v1 接受该风险，用“每次自动上线必发可中止通知 + 客户端本地提示”兜底，不因 T74 阻塞首发；设备级判定仍由 T74 跟踪，暂不作为前置。
- **自动上线必须让 owner 知情且可中止**：每个自动创建的 session 都要通过 bot 发一条可操作消息（含“中止”），客户端同时显示本地提示；owner 中止后，该会议实例不再自动重建。
- **跨会切换走 bot 卡片**：检测到 owner 从 X 切到 Y 时，bot 发卡片给出选项，默认项为“结束 X 并开始 Y”；不做无提示静默切会。

## 1. 目标与非目标

### 1.1 目标

1. 用户在飞书客户端进入**自己组织/主持**的会议后，无需再点“上线”，会参谋在可接受延迟内自动建立会话并开始采集。
2. 保留现有手动上线，用户可在客户端选择“手动/自动”，切换成本低、可回滚。
3. 自动模式不引入新的飞书权限，不改变现有准入、占位、订阅、材料与排空语义。
4. 每次自动上线都通知 owner 并可一键中止；owner 中止过的会议实例不再自动重建，但允许手动重新上线。
5. owner 跨会时通过 bot 卡片提供切换选项，默认项为“结束旧会并开始新会”。
6. 在账号级信号不足以判定时 fail-closed：不建会话、不录音，只记录诊断或提示。

### 1.2 非目标

- 不监听普通会议的推送事件：官方四事件仅对 Open API 预约会议产生，已实测普通会议零事件（[README.md:11](../../studies/meeting-events/README.md:11)）。
- 不做租户级会议扫描/管理后台数据：公司体量 50k，权限、频控、合规均不合适。
- 不自动创建 supervisor 会话：supervisor 必须显式选择并单独验权（[STATE_MACHINES.md:18](../STATE_MACHINES.md:18)、[session_creation.py:30](../../advisor/src/advisor/session_creation.py:30)）。
- 不为“被邀请的普通参会者”自动开录：这会把 owner/准入模型从“组织者或名单内 supervisor”扩大为任意受邀者，属于独立的产品与合规变更。
- 不在 v1 承诺“任意设备入会都能自动开录”；多设备误判作为 known issue 跟踪（T74），不阻塞首发。

## 2. 现状与可复用能力

| 能力 | 现状 | 位置 |
|---|---|---|
| 手动上线 | GUI 选会议 → `POST /sessions`；校验凭据、日历 occurrence、准入后建 `waiting/running` | [api.py:207](../../advisor/src/advisor/api.py:207)、[session_creation.py:30](../../advisor/src/advisor/session_creation.py:30) |
| 账号在会查询 | 用户 token → `user_active_meeting`，返回当前会议列表 | [calendar.py:306](../../advisor/src/advisor/calendar.py:306)、[meeting_observer.py:109](../../advisor/src/advisor/meeting_observer.py:109) |
| 会议详情/参会人 | `GET /vc/v1/meetings/{id}?with_participants=true`，用 `status=2` 证明进行中、`status=2/4` 证明本人在会/离会 | [meeting_observer.py:155](../../advisor/src/advisor/meeting_observer.py:155)、[meeting_observer.py:251](../../advisor/src/advisor/meeting_observer.py:251) |
| 会话观测 | 每个非 ended 会话由 supervisor 每 `observe_poll_s`（默认 15s）轮询，驱动 `waiting→running`、`running↔paused`、结束 | [supervisor.py:172](../../advisor/src/advisor/supervisor.py:172) |
| 客户端心跳 | GUI 每次 `GET /gui/sessions` 都会刷新 `gui_devices.last_seen_ns` | [api.py:681](../../advisor/src/advisor/api.py:681)、[identity.py:166](../../advisor/src/advisor/identity.py:166) |
| 日历窗口 | 权威 occurrence `start/end`，准入窗口 `start-30min ~ end+30min` | [calendar.py:45](../../advisor/src/advisor/calendar.py:45)、[calendar.py:247](../../advisor/src/advisor/calendar.py:247) |
| 设备与采集绑定 | 已知限制：`user_active_meeting` 只有账号级信号；`participant_list` 需额外权限，企业可得性未验证；多设备按 known issue 处理 | [TODO T74](../../TODO.md) |

关键推论：

- 自动发现只能在**已有会话之前**新增一个“发现轮询”；现有 observer 只服务已存在会话，不能直接复用其循环位置，但应复用其 VC 调用与证据判断代码（见 §4.2）。
- 客户端心跳已经天然存在，可作为“这台电脑在线、可采集”的门槛；不需要新增高频心跳接口。
- `user_active_meeting` 的调用成本是每用户每次 1 个请求；日历窗口已知时无需每轮重新读取日历。当前窗口候选须通过专用查询取得，不直接复用 GUI 最多 10 条的 `list_meetings()` 响应。

## 3. 总体方案

### 3.1 组件

1. **`VcPresence`（共享能力，重构）**：从 `meeting_observer.py` 抽出 `user_active_meeting`、会议详情、身份匹配、`status→present/left/unknown` 证据函数，供既有 observer 与新的 watcher 共用。避免两套飞书解析。
2. **`AutoOnlineWatcher`（advisor 新模块）**：独立后台循环，按用户调度 `user_active_meeting`，匹配候选会议，调用现有 `SessionCreator` 建会。单进程、单线程调度，不引入新服务。
3. **偏好与审计存储**：`user_preferences.auto_online` + `auto_online_audit`（见 §6）。
4. **客户端开关与提示**（独立仓 `meetingadvisor-client`）：自动/手动选择、同步的本地“已自动上线/中止”提示；新建会话 `running` 后由现有 GUI 自动开始采集，心跳沿用现有 `/gui/sessions` 轮询。
5. **Bot 通知与切换卡片**：每个自动 session 发可中止消息；跨会时发切换卡片（默认结束 X 并开始 Y）；复用现有 bot 卡片回调与 outbox。
6. **可选本机 hint**：客户端检测到“本机疑似进入会议”时上报一次；服务端仍以 VC 查询为准。v1 可先不做。

### 3.2 发现轮询的两层节奏

自动用户 = `auto_online=1` **且** `gui_devices.last_seen_ns` 在最近 90s 内（客户端在线）。离线用户不轮询。对在线用户：

| 层 | 触发 | 间隔 | 目的 |
|---|---|---|---|
| 日历锚定层 | 当前时刻落在本人某日历 occurrence 的 `[start-2min, end+2min]` | 5s（可配） | 已知会议，低延迟发现 |
| 空闲层 | 不在任何锚定窗口 | 60s（可配，30–120s） | 即时会议/临时会议兜底 |
| hint 加速层 | 收到本机 hint | 立即一次，60s 内不重复 | 降低即时会议延迟，避免盲轮询 |

- 日历锚定层复用现有日历解析/重复场次展开能力，但使用专用的“当前窗口候选”查询：读取本人日历当前时间附近的事件，按飞书日历接口 `has_more/page_token` 完整翻页，不受 GUI `list_meetings(owner)` 默认 10 条结果和底层单页 250 条限制；只保留本人为组织者且当前落入 `[start-2min, end+2min]` 的场次。需设置合理页数/时间预算上限，超限或页缺失时将该用户的日历候选标为不完整，不凭部分结果自动建日历会议；可继续用空闲层探测，但建会仍须完成权威校验。完整结果可按短 TTL 缓存（建议 10–15min），临近窗口边界刷新；读取失败时降级为空闲层，不影响手动上线。
- 单用户同一时刻最多 1 个在途查询；按用户做抖动、429/5xx 指数退避（上限 120s），退避不影响已有会话的 observer。
- 快速进出仍可能漏检（轮询固有），漏检不补建、不推断离会。

### 3.3 候选匹配与准入

一次 `user_active_meeting` 返回若干会议。对每个会议：

1. **日历会议**：用 `meeting_no` 匹配本人日历 occurrence，且 `binding.organizer_ok == true`（本人是组织者），再拉会议详情确认 `status=2` 且本人在参会人里 `status=2`。→ 候选。
2. **即时会议**：无日历匹配时，用现有 `validate_live(owner, meeting_no)` 证明“进行中 + 本人是 VC 主持人”。→ 候选。
3. **其他**：本人只是被邀请参会者、或详情显示本人不在会、或多会议同号无法消歧 → 跳过并记录 reason，不建会话。
4. **同实例已有任何 session（含 ended）**：自动路径跳过，不再自动重建。现有会话幂等查询只覆盖非 ended 行，自动路径须新增按权威实例键/VC ID 检查历史行的查询，并在建会事务内再次检查以避免并发发现绕过；不能只在 watcher 中预检查。手动 `POST /sessions` 仍按 v2.1 允许在 ended 后新建（draining 期间仍返回 409）。
5. **本人已有其他非 ended 会话**：若新会议符合准入且能证明已切会，进入 §5.3 切换卡片；否则跳过并给 owner 一次提示（1 小时去重）。不静默结束旧会话。
6. **supervisor**：即使本人在 supervisor 名单，也不自动创建 supervisor 会话。

命中候选后调用 `SessionCreator.create`，新增内部参数 `verified_vc_meeting_id`（仅内部调用，不经公共 API）：

- 日历会议：先 `validate()` 拿 occurrence，再核对 VC 详情 `start_time` 与 occurrence `start` 偏差 ≤ 1h（沿用 [session_creation.py:56](../../advisor/src/advisor/session_creation.py:56) 的消歧规则），最后把 `vc_meeting_id` 带入，`initial_phase='running'`。
- 即时会议：沿用 `validate_live()`，已有 `vc_meeting_id`，直接 `running`。
- 任何一步失败 → 不建会。**自动模式不预建 `waiting` 空会话**：`waiting` 会占 claim 且最长到 `end+30min`，自动预建会阻塞用户的其他会议，收益低于风险。

### 3.4 为什么不需要租户级扫描

- `user_active_meeting` 是用户身份接口，天然按用户隔离，不产生跨用户数据面。
- 租户级“当前会议列表/参会人”需要会议管理权限，50k 员工场景下管理员授权、数据范围与审计都不可控；且高峰期会议数远大于会参谋用户数，成本未必更低。
- 本方案的调用量只与“装了客户端且开启自动”的在线用户数成正比，与公司总人数无关。

### 3.5 知情权、可中止与多设备 known issue

- **账号级信号不等于本机在会**：手机/会议室/另一台电脑入会时，`user_active_meeting` 同样返回“在会”。当前没有设备级权限，v1 接受这一 known issue（T74 跟踪），不把它作为首发阻塞项。
- **每次自动上线必须通知**：自动创建 session 成功后，bot 立即发一条消息/卡片：会议名、已自动上线（采集由客户端自动连接后开始，服务端发卡时无法确认客户端已开录，不写“已开始采集”）、`中止`按钮；客户端同时显示同步的本地提示。`中止`调用 owner 的结束语义（`draining → ended`），并记录 `owner_aborted`，该实例此后不再自动重建。
- **通知与开录的顺序**：客户端本地提示必须与自动开录同时出现（不等待 bot 送达才开录，避免 bot 离线导致功能不可用）；bot 消息进入现有 outbox，尽力送达并留痕。bot 长期离线属于已知残余风险。
- **防止隐私会议被误听**：默认关闭自动上线；用户可随时在客户端关闭；每次自动上线都可一键中止；中止后同实例不自动重来（§5.4）。
- **采集范围（2026-12-21 已按客户端代码核实，取代此前“系统回路、mic 默认关”的表述）**：recorder 只采集飞书相关音频——macOS 经 ScreenCaptureKit 按 Feishu 相关应用过滤（独立会议应用仅在会议窗口打开后出现；采集先于入会启动时会漏掉会议音频并得到静音，静音重启看门狗最多重建 6 次后持续上传静音帧），Windows 对常驻飞书主进程做进程级 loopback（本机未开会也 attach 并上传静音帧）。**本机麦克风随连接固定启用**（客户端忽略服务端下发的 `mic`，强制开启），仅在本机飞书确认未静音时打开，静音或状态未知时关闭（[REQUIREMENTS.md](../REQUIREMENTS.md) S1.5）。对自动上线的含义：①电脑上其他应用的声音不会被采，残余风险是同机其他飞书账号/其他会议的音频仍会被采集；②自动建会会在零操作下打开本机麦克风，知情权与可中止要求更高；③客户端一旦开始采集就持续上行音频帧（含静音），900 秒无音频兜底不会触发，“手机入会、电脑未入会”的误建会不会自行结束，只能靠通知+中止或 observer 判定离会；④能否在开录前本地确认“这台电脑的 Feishu 在目标会议”仍待取证（T74）。
- **可选中止范围**：bot 卡片至少提供“中止本次自动上线”；是否提供“本会议不再自动上线/今天不再自动上线”作为后续增强，不阻塞首发。

## 4. 与现有代码的集成点

### 4.1 建会入口

- 公共 `POST /sessions` 不变；自动上线走 `SessionCreator.create(..., admission=admit_organizer, verified_vc_meeting_id=...)`。
- 复用现有幂等：同实例已有未结束会话返回 `existing=true`，不重复铸流令牌。
- 复用现有凭据门：缺飞书 OAuth / Jira PAT 时自动失败并给出与手动一致的重新授权提示，不静默重试。
- 复用现有 `SessionClaim`：单人单占位仍由 store 事务保证，自动 watcher 只是另一个调用方。

### 4.2 VC 查询复用

- 把 `meeting_observer.py` 中 `_active_meetings`、`_details`、`_presence_evidence` 抽到独立模块（例如 `vc_presence.py`），observer 与 watcher 共用；`_report` 诊断格式沿用，新增 `source=auto` 字段。
- `list_by_no` 在自动路径默认不用：`user_active_meeting` 已给出会议号与 ID，少一次调用；被拒绝时也不影响自动。

### 4.3 客户端

客户端仓需要的最小改动：

1. 设置页新增“进入会议自动上线”开关（默认关），调用 `GET/PUT /gui/preferences`。
2. 继续用现有 `/gui/sessions` 轮询：列表态 10s、采集中 5s（[gui app.py](https://github.com/isaachan/meetingadvisor-client/blob/main/gui/src/gui/app.py)）。该请求已刷新 `last_seen_ns`，即心跳；90s 在线阈值对 10s 轮询有 9 次容错。发现到开录的延迟需计入这 10s；若要压到 2–3s 属于客户端节奏变更，需评估 `/gui/sessions` 负载，不是沿用现状。
3. 沿用现有自动连接行为，其前置条件（缺一不自动开录）：恰好 1 个非 ended 会话、`auto_connect` 开启（默认开）、`phase == 'running'` 且有 `recorder_command_args`、无在跑 job、该 session 尚未自动尝试过（`_auto_attempted_session_id`）。任何第二个非 ended 会话（含手动上线的 `waiting`）都会阻止自动开录。无论会话由手动还是自动上线创建，都不因上线方式分流采集启动逻辑。
4. `waiting` 不自动开录；`paused` 时客户端停传并展示“会话已暂停”，回会转 `running` 后不自动重连，由用户点「连接」手动重开（每个 session 只自动尝试一次）；若要改变恢复策略，另行决策。自动连接失败或 recorder 退出后，同一 session 同样不会自动重连。
5. 自动建会成功时显示本地“已自动上线《会议名》，可中止”提示；提示与自动开录同时出现，不依赖 bot 送达。
6. 自动建会失败/降级时给一条非侵入提示；中止只结束本次 session，不改变“自动上线”偏好。
7. 跨会时配合 bot 切换卡片：用户选择“结束 X 并开始 Y”后，客户端按新 session 的 `recorder_command_args` 切换采集。

### 4.4 Bot / 管理面

- 新增自动上线通知卡片：`中止`按钮（owner 校验、操作幂等），并可在卡片上显示会议名与开始时间。
- 新增跨会切换卡片：默认项“结束 X 并开始 Y”，另有“保留 X，不切换”；卡片结果回写审计并驱动 advisor 的 switch 用例。
- 可选后续增加“自动上线 开/关”指令，仍只改偏好。
- admin-site 增加只读审计列表与全局 kill switch（`app_config.auto_online_enabled`，默认 false 用于灰度）。关闭后 watcher 停止发现，已有会话不受影响。

## 5. 自动模式的会话生命周期（问题 2）

### 5.1 结论：不简化，继续用现有五态

自动上线只改变**建会触发者**，不改变“会议中发生了什么”：

- 进入会议 → 建会话并 `running`（已证明绑定 + 在会）。
- owner 短暂离会/断网/切设备 → `paused`（现有 S2）。
- owner 回会 → `running`（现有 S3）；GUI 按现有规则不自动恢复采集，由用户手动重开。
- 会议结束 / 900 秒无真实音频 → `draining`（现有 S4）。
- 排空完成或截止 → `ended`（现有 S5/S6）。

不建议改成 `start → drained → ended`，原因：

1. **会破坏订阅与材料连续性**：`ended` 后重开是新 session，旧订阅、审批历史、材料不继承（[STATE_MACHINES.md:68](../STATE_MACHINES.md:68)）。一次 10 秒网络抖动就丢失订阅，产品代价高。
2. **与 900 秒规则冲突**：900 秒是“无真实音频”的业务兜底，不是“离会即结束”。自动模式如果离会立即 drain，会让短暂离会与真正结束无法区分，且 `paused` 连续计时规则失去意义（[STATE_MACHINES.md:46](../STATE_MACHINES.md:46)）。
3. **双状态机成本更高**：两条生命周期意味着 supervisor、store、bot、GUI、测试矩阵都要分支，且自动/手动之间切换会产生迁移问题。统一 FSM、只分支触发与客户端行为，维护成本最低。
4. **自动模式反而更需要 pause**：笔记本合盖、网络切换、手机/电脑切换都是自动场景的高频事件；直接结束会造成会话碎片化。

如果未来确实要“离会即结束”，应作为独立产品开关实现为“S2 直接 S4”的迁移变体，并明确订阅/材料不继承；不建议在自动上线首版引入。

### 5.2 自动模式需要补充的两条策略

1. **离会去抖**：自动模式建议在 `present→left` 后增加一个可配置确认窗口（默认 30s，或连续 2 次观测），避免瞬时断连触发 `paused`。该去抖应放在 observer/watcher 的共享证据层，对手动模式可保持关闭以不改变既有语义。
2. **暂停上限**：`paused` 已受 900 秒无音频约束；如产品希望更短，可增加 `paused_max_s`（配置，默认沿用 900s），到期转 `draining`。这是配置项，不是新状态。

### 5.3 跨会切换（会话 X 进行中，owner 直接切到会议 Y）

场景：A 正在主持 X，另一个由他人先启动的会议 Y 开始并 call A，A 直接切到 Y 继续主持。

**触发条件**（缺一不可）：

1. A 有正常的非 ended 会话 X（`running` 或 `paused`）；
2. A 在 eligible 的 Y 中（Y 是 A 的日历 occurrence 且 A 是组织者，或 Y 是即时会议且 A 是 VC 主持人）；
3. 已从绑定的 X 会议详情取得明确离会证据：能唯一匹配 A 的参会记录且 `status=4`。`user_active_meeting` 不包含 X 只表示当前未解析到 X，即使连续多次也不能证明离会，不作为切换依据；X 已确认结束则由既有 observer 收尾，之后按正常自动发现 Y；
4. 上述状态连续满足 `switch_confirm_s`（建议默认 30–60s），避免短暂切窗/断连误触发。

X 的参会记录缺失、重复（含同账号多设备）、状态未知或查询失败时，**不发切换卡片、不自动结束 X**，保持 X 现状并记诊断；可提示 owner 手动处理。明确的 `status=4` 只证明账号在该会议详情中的唯一匹配记录已离会，不推断其他会议或采集设备状态。

**Bot 切换卡片**（原确认式与自动式合并后的唯一入口）：

- 触发后 bot 给 owner 发卡片，展示 X、Y 的标题与会议号，选项：
  1. **结束 X 并开始 Y（默认项/主按钮）**；
  2. 保留 X，不切换；
  3. 保留 X 并稍后提醒（可选）。
- 默认项是否在用户无操作时自动执行由 `switch_default_after_s` 控制：`0` = 必须点击；`>0` = 卡片提示“N 秒后自动执行默认项”，超时执行。建议首发用 `0` 或 15s 灰度，卡片内容必须明确默认动作，避免“悄悄结束 X”。
- 用户选“保留 X”后，记录该 X→Y 组合的 dismissed 状态（TTL 建议 30min 或到 X 结束），期间不重复弹卡；A 仍停留在 Y 时可再给一次轻提醒，但不自动切换。

**执行顺序**：

1. 再次确认 Y 仍进行中且 A 仍在 Y、X 仍未结束，并重新取得 X 的明确离会证据；任一不满足或证据转为 unknown 则取消并提示。
2. 结束 X：新增 `switch` 语义，X → `draining` 时**立即取消在途模型 job 与未发送 IM、标记未终态源**，以缩短默认 600s 排空对 Y 的阻塞；仍遵守 `drain_deadline_s` 上限与 S5/S6。
3. 等 X `ended` 释放 claim 后，用 §3.3 的已验证建会路径创建 Y 并 `running`。
4. Y 创建成功后再发“已自动上线 Y，可中止”通知（§3.5）；失败则通知“切换失败，X 已结束，需手动上线 Y”。X 一旦 ended 不可复活，这是该流程的既有代价。

**边界**：

- X 在卡片等待/执行期间被飞书自然结束：不再需要结束 X，直接按正常自动发现创建 Y；Y 走普通自动上线通知，不重复发切换卡。
- Y 在卡片等待期间结束或 A 离开 Y：取消切换，保留 X 现状。
- 若产品要求“A 切走后 X 仍继续为其他人服务”，当前 owner 模型不支持；需要 owner 转移/多 owner，属于独立设计，不在本方案范围。

### 5.4 提前中止与手动重新上线

前提：A 自动上线了 X，X 仍在进行中，A 提前中止了 session。

**统一规则：自动 watcher 只对“该会议实例从未有过 session 行”的实例建会。** 只要该 `meeting_instance_key` / VC id 已有任意 session（active 或 ended），自动路径一律跳过；这与 §3.3 第 4 条一致，不需要额外 tombstone 表。现有 `find_instance` / `find_vc` 只查非 ended 会话，因此必须增加历史查询，并把最终历史检查与自动建会放在同一事务内；手动建会不使用该历史门禁。

- **场景 1（不能再次自动上线 X）**：中止使 X 进入 `draining → ended`；watcher 看到同实例有未结束行时跳过，看到 ended 历史时也跳过。即使 A 仍在 X 中、`user_active_meeting` 仍返回 X，也不会被自动拉起。
- **场景 2（A 稍后手动继续 X）**：`POST /sessions` 的手动路径仍按 v2.1 允许在 ended 后新建 session（新 session_id、流令牌与 claim；旧订阅/材料不继承）。手动创建不依赖 watcher，也不清除“该实例不再自动重建”的规则。若 X 仍在 `draining`，手动请求按现有契约返回 `409 instance_draining`，需等排空结束后重试。
- **自然结束/空闲结束同样不自动重来**：会议自然结束、`waiting_expired` 或 900s 无音频导致的 ended 也视为该实例已有历史，自动不再重建；避免“会议没结束但被判定空闲 → 自动反复重建”的循环。手动仍可恢复。
- **同一会议号的新场次不受影响**：跨天/下一场 occurrence 或新的 VC 会议 ID 会产生新的 `meeting_instance_key`，自动上线正常生效。
- **审计**：中止/结束来源写入 `ended` 原因（如 `owner_aborted`、`idle_timeout`、`meeting_ended`），并在 `auto_online_audit` 记录 `skipped_existing_instance`，便于核对“为什么没有再次自动上线”。

## 6. 数据模型与契约

### 6.1 Schema v18（建议）

```sql
CREATE TABLE user_preferences (
  open_id TEXT PRIMARY KEY,
  auto_online INTEGER NOT NULL DEFAULT 0 CHECK (auto_online IN (0,1)),
  updated_ns INTEGER NOT NULL,
  updated_by TEXT NOT NULL DEFAULT 'user'
);

CREATE TABLE auto_online_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  open_id TEXT NOT NULL,
  device_token_hash TEXT,
  action TEXT NOT NULL,          -- check|candidate|created|notified|skipped|
                                 -- aborted|switch_offered|switch_decided|error
  reason TEXT NOT NULL,
  meeting_no TEXT,
  vc_meeting_id TEXT,
  session_id TEXT,
  created_ns INTEGER NOT NULL
);
CREATE INDEX auto_online_audit_owner ON auto_online_audit(open_id, created_ns);

CREATE TABLE auto_switch_offers (
  offer_id TEXT PRIMARY KEY,
  owner_open_id TEXT NOT NULL,
  from_session_id TEXT NOT NULL,
  to_meeting_no TEXT NOT NULL,
  to_instance_key TEXT NOT NULL,
  state TEXT NOT NULL,           -- pending|switched|kept|expired|failed
  created_ns INTEGER NOT NULL,
  decided_ns INTEGER,
  UNIQUE(owner_open_id, from_session_id, to_instance_key, state)
);
```
- **不再自动重建同一实例**的规则直接由现有 `sessions` 表推导（同实例存在任意 session 行即跳过），不新增 tombstone 表；自动建会事务需原子执行历史检查与插入，不能复用只查活跃会话的幂等查询作为历史门禁。
- `auto_switch_offers` 用于切换卡片去重：pending 的 offer 不重复发卡；`kept` 作为 dismissed 记录（TTL 30min 或到 X 结束）。
- 偏好按用户，不按设备；设备级覆盖留到有明确需求再加。
- 审计只存决策与原因，不存 token、标题、参会人明细。
- 迁移为 additive，不改变现有表；旧客户端不调用新端点即保持手动模式。

### 6.2 API（additive）

| 端点 | 变更 | 说明 |
|---|---|---|
| `GET /gui/preferences` | 新增 | 返回 `{auto_online: bool}` |
| `PUT /gui/preferences` | 新增 | 只接受 `auto_online` 布尔；写审计；幂等 |
| `POST /gui/presence-hint` | 可选 P2 | `{event: "entering"|"leaving", meeting_no?}`；仅触发一次校验，不作为建会依据 |
| `POST /auto-switch/{offer_id}/decide` | 新增（内部） | bot 卡片回调经 advisor API：`{owner_open_id, decision: switch|keep}`；幂等；switch 走 §5.3 顺序 |
| `GET /admin/auto-online` | 新增 | 灰度状态、在线自动用户数、近期审计与 pending 切换 offer（只读） |
| `PUT /admin/config` | 扩展 | 新增 `auto_online_enabled`、`auto_online_window_poll_s`、`auto_online_idle_poll_s`、`switch_confirm_s`、`switch_default_after_s` |

- 自动上线通知与切换卡片使用现有 bot 卡片回传与 outbox；`中止`复用 owner 的结束会话语义，不新增写端点。
- `CONTRACT_ADVISOR_API` bump 到下一小版本；bot 卡片回调新增 `auto_abort` 与 `auto_switch` 动作，需同步 bot 侧动作白名单、owner 校验与幂等 operation id。
- `POST /sessions`、`GET /gui/sessions` 响应不变；客户端契约补充开关、心跳语义与本地提示约定；新建会话 `running` 后沿用现有自动采集行为。
- 不新增飞书 scope；沿用 `vc:meeting.meetingevent:read`（[CONTRACT_AUTH.md:47](../contracts/CONTRACT_AUTH.md:47)）。

## 7. 成本评估（问题 1）

### 7.1 运行时成本

设 `N` = **在线且开启自动**的用户数（不是公司总人数）：

| N | 空闲 60s | 空闲 15s | 窗口内 5s |
|---|---|---|---|
| 100 | 1.7 QPS | 6.7 QPS | 20 QPS |
| 500 | 8.3 QPS | 33 QPS | 83 QPS |
| 1000 | 17 QPS | 67 QPS | 167 QPS |

- 实际同一时刻处于“日历窗口内”的用户只占少数；窗口外按 60s，1000 人约 17 QPS，仍属可控。
- 每次 `user_active_meeting` 只在有候选会议时才追加详情请求；详情调用是事件级，不是每用户每轮。
- 日历候选短期缓存避免每轮读日历；首次读取及刷新需计入分页请求成本与峰值预算；token 刷新是低频摊销。
- 真正需要压测的是“同一时刻大量会议开始”的尖峰；建议窗口内加入抖动（0–2s）和单用户退避。

### 7.2 研发与维护成本

| 部分 | 工作量（相对） | 内容 |
|---|---|---|
| advisor 发现器 + 共享 VC 能力 | 中 | 新模块、调度、去重、审计、测试；最大风险是与 observer 的证据语义保持一致 |
| store/schema/API | 小 | 偏好表 + 审计表 + 切换 offer 表 + 2–4 个端点 |
| 客户端 | 中 | 开关、本地提示/中止、沿用现有新建会话自动采集行为、与心跳/轮询节奏配合；独立仓发版 |
| bot/admin | 中 | 自动上线通知卡片、切换卡片与回调、灰度与只读审计 |
| 文档/合规 | 小–中 | 契约、隐私告知、默认关闭策略 |

**结论：双模式成本不高**。手动路径完全不变，自动是增量；主要成本在客户端 UX、bot 卡片交互与多设备 known issue 的兜底，不在服务端。风险点不是性能，而是误触发与隐私观感，因此默认关闭、灰度、每次上线可中止是必须的。

## 8. 降级与错误处理

| 情形 | 行为 |
|---|---|
| 缺 `vc:meeting.meetingevent:read` | 不自动建会；一次性提示重新授权（复用 observer 的 notice） |
| token 失效/刷新失败 | 跳过该用户本轮，退避；不伪造在会 |
| `user_active_meeting` 超时/5xx/429 | 退避，未知不建会；不影响已有会话 observer |
| 多会议同号/详情不唯一 | 跳过并记 `ambiguous`，不建会 |
| 本人在会但非组织者/非主持人 | 跳过并记 `not_eligible` |
| 已有其他非 ended 会话且新会议 eligible | 进入 §5.3 切换卡片（默认结束 X 并开始 Y）；证据不足则跳过并提示 |
| 同实例已有 ended 历史（含被中止） | 自动跳过；手动 `POST /sessions` 仍可新建（draining 期间 409） |
| 切换卡片用户选“保留 X” | 记 dismissed TTL，不切会；期间不重复弹卡 |
| 切换执行时 Y 已结束/A 已离开 Y | 取消切换，保留 X 现状并提示 |
| 切换执行时 X 已自然 ended | 直接按正常自动发现创建 Y（走普通自动上线通知） |
| 切换失败（Y 建会失败） | X 已 ended 不可逆；提示“切换失败，需手动上线 Y”；审计 `switch_failed` |
| bot 离线导致通知未送达 | 本地客户端提示同步展示；bot 消息留在 outbox 重试；审计记 `notified=false` |
| 采集到非目标飞书音频 | known issue：同机其他 Feishu 账号/其他会议的声音可能被采并上行 STT（其他应用不在采集范围）；通知+中止仅事后兜底 |
| 客户端离线（90s 无心跳） | 不轮询该用户；已有会话照常由 supervisor 观测 |
| 自动建会后客户端未开录 | 仅当客户端未自动连接、或自动连接失败/recorder 退出（同一 session 不自动重连）时，900 秒无音频 → `draining`，审计记 `no_audio`，此后按 §5.4 不自动重建，需手动上线。客户端一旦开始采集即持续上行音频帧（含静音），900 秒不会触发 |
| 多设备（手机在会、电脑不在会） | known issue：可能误触发自动上线；以每次通知+一键中止+关闭开关兜底 |
| 全局开关关闭 | 停止新发现，已有会话不变 |

## 9. 分阶段实施

### P0 · 决策与取证（先做，不改代码）

- 用真实账号复现：组织者进入日历会议 / 即时会议，`user_active_meeting` 的返回形态与延迟。
- recorder 采集范围已于 2026-12-21 按客户端代码核实（macOS 按飞书相关应用过滤、Windows 飞书进程 loopback、本机麦克风固定启用），结论见 §3.5。仍待取证：同机多飞书账号时能否区分目标会议；能否在开录前本地确认“这台电脑的 Feishu 在目标会议”。此项决定 §3.5 的多设备残余风险等级。
- 确认自动上线范围：仅组织者/主持人；即时会议是否默认纳入；跨会切换卡片文案与默认项超时（建议首发 `0` 或 15s）。
- 确认多设备 known issue 的接受口径（不阻塞首发）；确认本地提示与 bot 通知的双通道策略。
- 产出：本文更新 + 决策记录；回链 TODO T77。

### P1 · 服务端骨架（默认关闭）

- schema v18、偏好/审计/切换 offer 存储、`VcPresence` 抽取、专用当前窗口日历候选查询（完整翻页及不完整时 fail-closed）、`AutoOnlineWatcher`、内部建会参数、`switch` 快速排空语义。
- 自动上线通知事件与切换 offer 生成（供 bot 拉取/投递）；全局 `auto_online_enabled=false`，仅白名单可开。
- 测试：假 VC/假日历下的匹配、GUI 前 10 场之外但仍在当前窗口的会议、日历分页/截断/缓存边界、同实例 ended 跳过、自动并发建会的事务门禁、手动重建、切换卡片决策、去重、占位冲突、退避、重启恢复。

### P2 · 客户端与 Bot

- 客户端：开关、心跳及新建会话自动采集行为沿用现状，同步本地提示/中止。
- Bot：自动上线通知卡片（中止按钮）、跨会切换卡片（默认结束 X 开始 Y）、回调幂等与 owner 校验。
- 版本门：通过现有 `X-Client-Version`/426 机制保证旧客户端不受影响；bot 动作白名单兼容旧卡。

### P3 · 灰度与观测

- admin 只读审计、灰度名单、指标（发现延迟、误触发、中止率、切换选择分布、建会失败原因）。
- 先内部白名单，再扩大；任一阶段可全局关闭。

## 10. 验收矩阵

| # | 场景 | 期望 |
|---|---|---|
| A1 | 组织者进入本日历会议（客户端在线、自动开） | `user_active_meeting` 发现 → 建会话 `running` → 客户端本地提示 + bot 通知含“中止” |
| A2 | 组织者进入即时会议（VC 主持人） | 同上；走普通自动上线通知 |
| A3 | 被邀请参会者进入他人会议 | 不自动建会；审计 `not_eligible` |
| A4 | 手机入会、电脑未入会（多设备 known issue） | 可能自动上线并自动连接采集（上传静音帧，900 秒不触发）；同机其他飞书账号的音频可能被采；本机麦克风仅在飞书确认未静音时打开；本地+bot 通知可中止；T74 解决前接受 |
| A5 | 同一账号手机+电脑同会 | 不重复建会；多记录判 unknown 时不误判/不误切 |
| A6 | owner 离会 10s 后回会 | 去抖后不 pause；若已 pause，回会转 `running`，GUI 仍需用户手动重开采集 |
| A7 | owner 真正离会 | 去抖后 `paused`；900s 无音频转 `draining` |
| A8 | 会议结束 | `draining → ended`；订阅/材料按现有规则收尾 |
| A9 | 手动与自动同时触发 | 幂等 `existing=true`；不重复铸流令牌 |
| A10 | 已有其他会话时进入 eligible 新会 | 满足 §5.3 证据才发切换卡片；不静默切会 |
| A11 | 缺 VC scope / token 失效 | 不建会；一次性重新授权提示 |
| A12 | 飞书 429/5xx/超时 | 退避，不建会；不影响已有会话 observer |
| A13 | advisor 重启 | watcher 恢复调度；已有会话继续；不重复建会；pending 切换 offer 可恢复 |
| A14 | 偏好关闭 / 全局关闭 | 行为与当前手动版完全一致 |
| A15 | 旧客户端 | 不调用新端点；手动上线不受影响 |
| A16 | A 在 X 中，切到 Y，X 仍进行，X 详情唯一匹配 A 且明确 `status=4` | bot 发切换卡片，默认“结束 X 并开始 Y”；选默认前重新核实离会证据 → X 快速 draining/ended → Y running（Y 需准入） |
| A17 | A 切到 Y 后 X 被飞书结束 | X 自动 ended；下一轮 watcher 正常自动建 Y（普通自动上线通知） |
| A18 | 切换卡片选“保留 X” | 不切会；X 保持当前 phase；30min/TTL 内不重复弹卡 |
| A19 | 切换执行时 Y 已结束/A 已离开 Y | 取消切换，保留 X，提示并审计 |
| A20 | 自动上线 X 后 A 提前中止 | X `draining → ended`；同实例不再自动上线；审计 `skipped_existing_instance` |
| A21 | A 中止后再次手动上线 X | `POST /sessions` 成功（ended 后新 session）；不继承旧订阅/材料；draining 期间 409 并提示重试 |
| A22 | 自动上线通知 | 每次自动建会（含切换产生的 Y）都有 bot 消息含“中止”；点击后 owner 结束 session，幂等 |
| A23 | bot 离线 | 本地提示仍出现；bot 消息排队重试；不因通知未送达而阻塞建会（残余风险已记录） |
| A24 | 当前窗口内的目标会议不在 GUI 前 10 条、或日历事件跨页 | 专用候选查询完整覆盖并正常发现；分页不完整时不凭部分结果自动建日历会议 |
| A25 | `user_active_meeting` 多次不含 X，但 X 详情无唯一匹配的 `status=4`（缺失、重复、多设备或查询失败） | 证据判 unknown；不发切换卡片、不自动结束 X，可提示 owner 手动处理 |

## 11. 风险与未决问题

1. **多设备 known issue**：没有设备级权限，手机入会/电脑未入会可能误触发自动上线。v1 接受，用“每次通知+一键中止+客户端开关”兜底；T74 后续跟踪，不作为首发阻塞项。采集范围已核实为飞书相关应用/进程（§3.5），其他应用的音频不会被采；残余风险是同机其他飞书账号/其他会议的音频，以及自动建会在零操作下打开本机麦克风（仅飞书确认未静音时）。
2. **跨会切换会结束 X**：X ended 不可逆，订阅/材料不继承；切换失败时只能手动恢复 Y。切换卡片默认项与超时策略需产品确认（建议首发必须点击或短倒计时）。
3. **bot 送达不保证**：现有 outbox 是尽力投递；bot 长期离线时 owner 只能看到客户端本地提示。需要评估是否要求本地提示为强提示/声音。
4. **多人同会的 owner 竞争**：自动 watcher 只处理组织者/主持人，避免与“先点先得”的 owner 规则冲突；同会 supervisor 仍手动。
5. **轮询漏检**：快速进出、网络抖动、飞书状态延迟都会漏；漏检不补建，靠 900 秒与用户手动兜底。
6. **飞书频控**：窗口内尖峰需要实测；必要时把窗口内间隔调到 10s，或对用户分片（hash 抖动）。
7. **隐私与合规**：自动录音必须默认关闭、每次通知、可中止；需要更新用户告知与内部合规说明。
8. **偏好粒度**：v1 按用户；若出现“这台电脑想自动、另一台不想”，再引入 `device_id` 级覆盖。
9. **即时会议是否默认纳入**：即时会议无日历锚定，只能空闲层 60s 或 hint；建议默认纳入但延迟可接受，或首版仅日历会议。
10. **单线程发现器排队**：5s/60s 是目标检查间隔，不保证高峰时实际发现延迟。首版保留分层轮询与单线程调度，记录在线自动用户数、应检查与实际检查的时间差、发现延迟、在途请求耗时、429/超时与积压情况；灰度后依据实际数据决定是否引入有界并发/全局限速。Prod 仅只读采集和分析已有诊断数据，不在 Prod 上调参或修改服务。

## 12. 回链

- 任务：[TODO T77](../../TODO.md)
- 既有调研：普通会议无推送事件、`user_active_meeting` 用户身份链路（[studies/meeting-events/README.md](../../studies/meeting-events/README.md)）
- 设备级证据：T74（[studies/meeting-events/PARTICIPANT_LIST.md](../../studies/meeting-events/PARTICIPANT_LIST.md)）
- 状态机：[STATE_MACHINES v2.4](../STATE_MACHINES.md)
- 建会与观测代码：[session_creation.py](../../advisor/src/advisor/session_creation.py)、[meeting_observer.py](../../advisor/src/advisor/meeting_observer.py)、[supervisor.py](../../advisor/src/advisor/supervisor.py)
