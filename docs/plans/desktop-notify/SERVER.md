# 桌面通知流 · 服务端方案

> 2026-12-22，T81。状态：服务端已实现并通过测试（T81.1–T81.3），待发布；配套客户端需求文档：[CLIENT.md](CLIENT.md)（待转交客户端团队实现）。
> 目标契约：CONTRACT_ADVISOR_API v2.26 §8.7（additive）；不改动 bot、状态机、outbox 投递语义与任何既有字段。

## 1. 背景与目标

会议中用户停留在飞书会议窗口，无法在飞书聊天里及时看到会参谋的模型 reply 与关键状态通知；飞书 bot 消息保留为会后持久记录。服务端负责把**同一份业务事实**投影成一条供组织者桌面客户端拉取的只读通知流：

- 模型 reply（`outbox` local 事实行）
- 会话/自动上线/授权类 `bot_notifications`
- 订阅审批与操作结果类的面板留痕（不弹窗）

服务端统一渲染 `text`（客户端不做文案拼接、不做 Markdown 解析），避免服务端/客户端/飞书文案漂移。桌面通知是**尽力展示**：不承诺送达、不做 ack/重试状态机，飞书仍是可靠事实来源。

## 2. 已确认决策（2026-12-22）

| # | 决策 |
|---|---|
| D1 | **仅 owner（含自动模式）设备**收到通知流；订阅者（小B）首版不弹窗、不收流。设备身份沿用 `device_token` → `open_id`；仅 `session.owner_open_id == 设备 open_id` 或会话无关事件的接收者为该 open_id。 |
| D2 | **弹窗类别**：`reply`、`session.*`、`auto_online.*`、`authorization.notice` 可弹；`subscription.*`、`operation.*` 只进面板（`popup=false`）。是否弹由服务端 `popup` 字段给出，客户端再做本地开关与展示。 |
| D3 | **弹出时机**：`reply` 仅当会话当前 `phase=running` 才 `popup=true`；状态/授权类只要客户端在线即 `popup=true`；`session.*` 中的结束/暂停等状态本身也要弹。 |
| D4 | **轮询拉取**：复用客户端既有 5–10s 轮询节奏与 `GET /gui/*` 通道，不做 SSE/WebSocket。 |
| D5 | **过期策略**：事件超过 60s 不弹（`popup=false`，仍可静默进面板）；服务端只保留最近 10 分钟事件可被拉取，更早的直接丢弃；首次拉取（无游标）只返回最近 60s。 |
| D6 | **多设备**：每台客户端独立游标（游标由客户端保存并回传），服务端不按设备记录游标。 |
| D7 | **客户端形态与平台**：macOS 先行（常驻贴边卡片 + toast，详见 CLIENT.md）；Windows 单列验收。 |
| D8 | **隐私/录屏遮盖**暂不实现；**频率控制**不做（实测 reply 约 10–15 分钟一条，仅按事件 id 去重）。 |

## 3. 非目标

- 不把流令牌、用户 OAuth 凭据或其他任何凭据放进响应（沿用 §8 红线）。
- 不改变 `outbox` / `bot_notifications` 的写入时机、状态机、幂等 UUID 与飞书投递路径。
- 不改 bot 卡片文案与交互（桌面文案由服务端单独渲染，见 §5.2；与飞书文案存在措辞差异属接受项）。
- 不做订阅者桌面通知、不做通知已读回执、不做推送长连接、不做全量历史查询接口。
- 不新增数据库表与 schema 迁移（从既有表动态投影）。

## 4. 契约变更（CONTRACT_ADVISOR_API v2.26）

### 4.1 `GET /gui/notifications?after=<cursor>&limit=<n>` —— 桌面通知流（Bearer）

- 鉴权：`Authorization: Bearer dt-…`；未知/缺失 → 401 `bad_token`（与 §8.3 一致）。
- 版本门：路径属于 `/gui/*`，自动受 §8.5 `X-Client-Version` + `min_supported` 约束，低版本 → 426 `upgrade_required`。§8.5 端点清单补上本端点。
- 查询参数：
  - `after`（可选）：上次响应中最后一条的 `cursor` 原值（不透明字符串）。缺省表示首次拉取。格式非法 → 400 `bad_message`。
  - `limit`（可选）：1–100，默认 50；非法/越界 → 400 `bad_message`。
- 响应 200：

```json
{"notifications": [
  {"id": "8f0c\u2026", "kind": "reply", "category": "reply",
   "title": "周会", "meeting_no": "123456789", "session_id": "s-3f9c",
   "text": "建议先确认预算口径，再补充 Q3 数据。",
   "created_at": 1766380000.123, "popup": true,
   "cursor": "1766380000123000000:8f0c\u2026"}
 ],
 "next_cursor": "1766380000123000000:8f0c\u2026"}
```

字段：

| 字段 | 说明 |
|---|---|
| `id` | 事件唯一 id：`bot_notifications.uuid` 或 reply 的 `outbox.uuid`（local 行 = `answer_uuid`）。客户端按 `id` 去重。 |
| `kind` | 原始 kind：`reply`、`session.waiting/running/paused/draining/ended`、`auto_online.created/switched/switch_failed`、`authorization.notice`、`session.binding_mismatch`、`subscription.requested/approved/denied/owner_revoked/expired`、`operation.succeeded/failed/authorization_required`。 |
| `category` | 便于客户端展示分组：`reply \| status \| notice \| subscription \| operation`。映射：`reply`→reply；`session.*`（含 binding_mismatch）→status；`auto_online.*`、`authorization.notice`→notice；`subscription.*`→subscription；`operation.*`→operation。 |
| `title` / `meeting_no` / `session_id` | 关联会议信息，可能为 `null`（如无会话的 `authorization.notice`、`auto_online.*` 部分场景）。 |
| `text` | **服务端渲染后的最终显示纯文本**；保留换行；v1 恒为纯文本，客户端原样展示、不做 Markdown 解析。 |
| `created_at` | 事件产生时间（Unix 秒，浮点）。 |
| `popup` | 服务端判断的“是否可弹窗”，已综合类别、会话 phase 与 60s 时效（§4.2）。客户端仍需叠加本地“暂停弹出”开关。 |
| `cursor` | 该事件的不透明游标；`next_cursor` 为本页最后一条的游标，空结果时回显请求的 `after`（或 `null`）。 |

### 4.2 过滤、排序、时效与 `popup` 规则

- **来源 A（reply）**：`outbox` 中 `kind='reply' AND channel='local'` 的行，关联会话属于该设备 open_id。`id=outbox.uuid`，`created_at=created_ns/1e9`，`text`=服务端渲染后的纯文本（见 §5.2）。
- **来源 B（通知）**：`bot_notifications` 中 `recipient = 设备 open_id` 且 `state != 'cancelled'`，且 `session_id IS NULL OR session_id 属于该设备 open_id 的会话`。`id=uuid`，`created_at=created_at`。此过滤天然排除发给订阅者的 `session.*` 与 `subscription.approved/denied/owner_revoked/expired`，只保留 owner 自己的事件（含 `subscription.requested`）。
- **排序与游标**：两来源合并后按 `(created_at_ns, id)` 升序；`after` 为上次最后一条的 `(created_at_ns, id)` 键集起点，严格返回更大的记录（同纳秒用 `id` 破平），保证不重不漏。
- **时间窗**：`now = 服务端 clock()`。
  - 若 `after` 缺失：只返回 `created_at >= now - 60s`。
  - 若带 `after`：返回 `created_at >= now - 600s` 且大于游标的记录；更早事件不返回（丢弃）。
  - 对应会话已结束不再影响是否返回（窗口内仍返回、`popup=false`）。
- **`popup`**：
  - `reply`：`popup = (会话当前 phase == 'running') AND (created_at >= now - 60)`。
  - `session.*`、`auto_online.*`、`authorization.notice`：`popup = (created_at >= now - 60)`。
  - `subscription.*`、`operation.*`：`popup = false`。
  - 说明：`session.binding_mismatch` 归 `category=status`，按 D2（`session.*`）可弹，`popup = age <= 60`；`subscription.requested` 虽发给 owner，也按 D2 `popup=false`。
- **长度限制**：`text` 服务端截断到 4000 字符（超出加 `…`），避免超大 popup。

### 4.3 错误与日志

- 401 `bad_token`、400 `bad_message`、426 `upgrade_required`（由 §8.5 统一路径产生）。
- 加入 §8.3/§8.5 同款的 quiet 路径（GET `/gui/notifications` 不逐次 INFO 记日志，避免 5–10s 轮询噪声）。
- 不返回 OAuth/stream token；响应边界与 `/gui/sessions` 同级受信网络 + device_token。

## 5. 服务端实现设计

### 5.1 投影与数据访问

- 新增模块 `advisor/src/advisor/desktop_feed.py`：纯函数渲染 + 游标编解码 + 两来源查询合并 + 所有权过滤 + popup 判定。
- `api.py` 增加路由 `GET /gui/notifications` → `AdvisorApi.gui_notifications(token, after=None, limit=50)`；设备鉴权复用 `store.device(token, now=clock)`；更新 quiet 路径列表。
- 数据读取通过 `SessionStore` 增加只读方法（受既有锁保护，单个读事务内完成两查询 + 会话 phase 查询）：
  - reply：`SELECT o.uuid,o.session_id,o.content,o.created_ns,s.title,s.meeting_no,s.phase FROM outbox o JOIN sessions s ON s.session_id=o.session_id WHERE o.kind='reply' AND o.channel='local' AND s.owner_open_id=? AND o.created_ns>=?`（带时间下界与 session 范围）。
  - notifications：`SELECT n.uuid,n.session_id,n.kind,n.payload,n.created_at,s.title,s.meeting_no,s.phase,s.owner_open_id FROM bot_notifications n LEFT JOIN sessions s ON s.session_id=n.session_id WHERE n.recipient=? AND n.state!='cancelled' AND n.created_at>=? AND (n.session_id IS NULL OR s.owner_open_id=?)`。
  - 合并后按 `(ns, id)` 排序、切掉 `<= after`、取 `limit`。
- **不新增表/迁移**：两表保留期本已有界（outbox 随会话保留，bot_notifications 有 pending 队列），查询带时间下界；当前用户量（5–6 人）无需索引优化。若后续量大再评估 `bot_notifications(recipient,created_at)` 索引与归档。

### 5.2 服务端文本渲染（`desktop_feed.py`）

- **reply**：对 `outbox.content`（`reply-md-v1`）做确定性 Markdown→纯文本降级：去掉强调/行内代码标记，标题去掉 `#` 前缀，链接 `[text](url)` → `text（url）`，保留列表符号与段落换行。纯函数 + 单测固定样例。
- **`session.*`**：会议标题/编号 + 事件文案：
  - `session.waiting`：等待进入目标会议；
  - `session.running`：已开始服务（`reason=meeting_bound` 时“已确认目标会议，开始服务”）；
  - `session.paused`：已暂停，等待负责人回会；
  - `session.draining`：正在停止并收尾；
  - `session.ended`：已结束（按 `reason` 映射 `meeting_ended`/`idle_timeout`/`drain_deadline`/`manual` 等简短说明）。
- **`auto_online.created/switched/switch_failed`**：复用与 bot 同义的精简文案（已自动上线/已切换会议/切换失败），含会议标题与编号。
- **`authorization.notice`**：直接使用 payload 的 `text`（已含授权/凭据管理链接）。
- **`session.binding_mismatch`**：列出目标会议与可选会议标题，说明尚未开始转录。
- **`subscription.requested`**：`X 申请接收《title》的回答`；`subscription.*`：使用 payload `text`。
- **`operation.*`**：`操作结果：<action> 成功/失败（code）` 简短文本，仅面板留痕。
- 渲染容错：payload 字段缺失不抛异常，回退通用文案。文案定位在 advisor，不导入 bot 代码；与飞书卡片文案的差异记录为接受项。

### 5.3 边界与取舍

| 项 | 处理 |
|---|---|
| 桌面通知可靠性 | 尽力展示；拉取失败下次重试，客户端保存游标；无 ack/uncertain。飞书仍是持久事实来源。 |
| 重复/乱序 | 键集游标保证严格递增不重复；客户端按 `id` 再去重。 |
| 离线积压 | 10 分钟内返回（>60s `popup=false`）；超过 10 分钟丢弃；首拉只回 60s。 |
| 取消的通知 | `bot_notifications.state='cancelled'` 不进入桌面流（未发即取消）；`outbox` reply local 行是既有事实来源，照常进入。 |
| 订阅者隔离 | 仅 owner 会话与 owner 接收者；设备属于订阅者时看不到他人会话通知。 |
| 敏感内容 | 通知含会议内容与授权链接；与 `/gui/sessions` 同为 device_token + 受信 HTTPS 边界；录屏遮盖本期不做（已确认）。 |
| 旧版客户端 | 新端点 additive；旧客户端不请求，无影响。新客户端需服务端先上线。 |
| 推送延迟 | 客户端 5–10s 轮询，reply 到达可见延迟 ≤10s（已确认接受）。 |

## 6. 测试与验收

单测（`advisor/tests/test_desktop_feed.py` + 扩展 `test_gui_face.py`）：

1. 鉴权：缺失/未知 token → 401 `bad_token`；版本门 426。
2. reply 与 `session.*`/`auto_online.*`/`authorization.notice` 各自投影字段正确（id/title/meeting_no/session_id/category/popup/text）。
3. 两来源同时间戳排序与游标翻页不重不漏；`limit` 截断与 `next_cursor` 正确。
4. owner 隔离：另一 owner 的 reply/通知不可见；订阅者设备（recipient≠owner 或会话不属于该 open_id）看不到；`subscription.*` 的非 requested 状态不出现。
5. `popup` 规则：reply 在 paused/draining/ended 时 `false`；超过 60s 全类 `false`；`subscription.*`/`operation.*` 恒 `false`；`session.binding_mismatch`、`authorization.notice` 按规则。
6. 时效：无 `after` 只回 60s；带 `after` 回 10 分钟内；超过 10 分钟丢弃；空结果 `next_cursor` 回显。
7. `cancelled` 通知不出现；payload 缺字段渲染回退不抛错。
8. `text` 渲染：各类 kind 文案固定样例；reply Markdown 降级样例；4000 字符截断。
9. 红线：响应不含 `u-x`/`access_token`/`refresh_token`/stream token。

集成（`integrations/`）：
- `test_desktop_notifications.py`：建会→模型产出 reply→owner device 拉取看到 reply 且 `popup=true`；`limit` 截断；另一用户 device 不可见；游标后拉取看到 `session.ended`（`popup=true`）。
- `test_smoke.py`：黄金路径中同时断言 owner device 的 reply 与 `session.ended` 可见且 `popup=true`。
- 自动模式 `auto_online.created` 的类别/`popup` 规则由单测覆盖（`test_bed` 使用 `--calendar-stub`，不启动 watcher）。

## 7. 任务拆分

| 任务 | 内容 |
|---|---|
| T81.1 | 更新 `CONTRACT_ADVISOR_API` v2.26 §8.7（含 §8.5 端点清单与版本日志），确定响应字段与 `popup`/游标语义。 |
| T81.2 | 实现 `desktop_feed.py`（查询/游标/渲染/popup）+ `SessionStore` 只读方法 + `api.py` 路由与 quiet 路径。 |
| T81.3 | 单测 + 集成 e2e + smoke 验证；ruff/pyright。 |
| T81.4 | 本文档与 CLIENT.md 交付客户端团队；发布说明与部署检查（无迁移、无新配置）。服务端文档已收尾；客户端接入待客户端团队实现。 |

## 8. 发布与回滚

- 先发服务端（纯新增只读端点，无 schema 迁移、无新配置项）→ 客户端按 CLIENT.md 实现并接入。
- 回滚：下线 `/gui/notifications` 即可；不影响任何既有端点与飞书投递。
- 兼容：旧客户端无感；新客户端遇 404（旧服务端）应关闭弹窗功能不报错（见 CLIENT.md）。
