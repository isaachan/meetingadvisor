# 桌面通知展示 · 客户端需求文档

> 2026-12-22，T81（转交客户端团队实现）。本文是需求与验收规格，**不包含客户端代码改动**。
> 服务端设计见 [SERVER.md](SERVER.md)；目标契约 CONTRACT_ADVISOR_API v2.26 §8.7（additive）。
> 已确认业务决策：仅 owner（含自动模式）设备；macOS 先行、Windows 单列验收；服务端渲染纯文本；不做频率控制；隐私/录屏遮盖本期不做。

## 1. 目标

会议期间用户停留在飞书会议窗口，无法切到飞书聊天查看会参谋消息。客户端常驻在用户电脑上，负责把服务端下发的通知**以不抢焦点的桌面弹窗/贴边卡片展示**：

- 模型 reply → 贴边常驻卡片（可手动关闭）；
- 会话/自动上线/授权类关键状态 → 自动消失 toast；
- 订阅审批、操作结果 → 不弹窗，只写入客户端通知历史（面板留痕）。

飞书 bot 消息保持原样，作为会后的持久记录。桌面通知是尽力展示，允许丢失，不承担可靠投递语义。

## 2. 客户端行为需求

### 2.1 拉取与游标

- 端点：`GET /gui/notifications?after=<cursor>&limit=50`，Bearer `device_token`，带 `X-Client-Version`。请求/响应字段见 §3。
- 轮询节奏：复用现有会话轮询循环（空闲 10s / 采集中 5s）或独立定时器均可；本功能不引入 WebSocket/SSE。一条 reply 从服务端产生到客户端可见允许 ≤10s。
- 游标：客户端本地持久化 `next_cursor`（跟随现有设备配置存储；退出登录时清除，连同本地通知历史）。首次无游标时服务端只返回最近 60s。
- 去重：按 `id` 去重（防止重启/游标落盘与请求交错导致重复展示）；本地保留最近 N 个已展示 id 即可。
- 失败处理：
  - 401 `bad_token` → 复用现有返回登录页逻辑；
  - 426 `upgrade_required` → 复用现有强制升级流程；
  - 网络失败/5xx → 保留游标，下一轮重试，不弹错；
  - 404（旧服务端未部署该端点）→ 静默关闭本功能，不循环报错（服务端先上线可避免）。
- 每次返回的多条事件按顺序处理；`popup=false` 的不弹窗但写入通知历史。

### 2.2 展示规则

| 事件（服务端 `popup` 已综合类别/phase/时效） | 展示 |
|---|---|
| `popup=true` 且 `category=reply` | 贴边常驻卡片（见 §2.3），直到用户关闭或被下一条 reply 替换 |
| `popup=true` 且非 reply（`status` / `notice`，含 `authorization.notice`） | 自动消失 toast（建议 8–10s），不抢焦点 |
| `popup=false`（订阅审批、`operation.*`、过期/非 running 的 reply 等） | 不弹窗，仅写入通知历史 |

- 客户端本地“暂停弹出”开关关闭时：所有事件都不弹窗，但仍更新通知历史与游标。
- 多条状态 toast 同时到达时：可堆叠或替换，不得遮挡到无法关闭/无法点击下方控件；至少保证最新一条完整可见。
- 点击弹窗主体（非关闭按钮）：把会参谋主窗口带到前台（复用现有托盘恢复/置顶逻辑）。
- 关闭按钮：reply 卡片**必须可手动关闭**；状态 toast 也应可关闭（悬停或常驻小叉）。关闭仅影响该卡片，不影响历史记录。
- 渲染：直接显示服务端返回的 `text`（纯文本，保留换行），**不做 Markdown 解析或文案拼接**；长文本限制卡片最大高度，内部滚动或截断省略，不能撑满屏幕；标题优先显示 `title`，缺省用 `meeting_no`，都没有则不显示标题行。
- 隐私/录屏遮盖本期不做（已确认）。

### 2.3 窗口形态与平台适配（macOS）

参考验证过的 PoC：客户端仓库 `studies/desktop-popup-poc/poc.py`，结论见 §4。

- 形态：
  - **reply 卡片**：屏幕右上角（避开菜单栏/刘海）、固定宽度约 420–460px、可随内容长高到上限；无边框圆角、半透明深色底；带关闭按钮。常驻，不自动消失。
  - **状态 toast**：同样位于右上角，在 reply 卡片下方依次排布，自动消失，不抢占焦点。
- 不抢焦点：窗口必须 non-activating；用户在飞书会议里打字/操作时焦点不能被夺走；点击卡片时按 §2.2 聚焦客户端（这是用户主动点击，允许激活）。
- 跨 Space / 全屏可见（macOS 实测结论）：仅 Qt 的 `WindowStaysOnTopHint` / `Qt.Tool` 不够，必须设置原生 NSWindow 属性。已验证可用组合（macOS 26.6.2，飞书会议全屏保持在最上层且跟随 Space）：
  - Qt：`FramelessWindowHint | WindowStaysOnTopHint | Tool`、`WA_ShowWithoutActivating`、`WA_MacAlwaysShowToolWindow`、`WA_TranslucentBackground`；
  - 原生（可用 ctypes 调 objc runtime，不必引入 PyObjC；PoC 已给出做法）：
    - `NSWindow.setLevel:` = `25`（NSStatusWindowLevel）；
    - `setCollectionBehavior:` 包含 `CanJoinAllSpaces(1)` | `Stationary(16)` | `FullScreenAuxiliary(256)`；
    - `setHidesOnDeactivate:NO`、`setCanHide:NO`；
    - `styleMask |= NSWindowStyleMaskNonactivatingPanel(1<<7)`；
    - `NSApplication.setActivationPolicy:` = `1`（Accessory）；
    - 窗口显示后每 1s 重新应用一次原生属性（Qt 会在某些时机覆盖；PoC 以 1000ms 周期验证通过）。
  - 仅设置 level（3/25/1000）而不加 stationary + nonactivating-panel + accessory 时，全屏下不可见；仅 native 集合而不做这些也不行。
- 多显示器：在鼠标所在屏幕（或主屏，若获取失败）的可用区域右上角显示；响应屏幕分辨率/屏幕切换变化，不能跑到屏幕外。
- 既有行为不得回归：Dock/托盘、关窗后台驻留、Cmd+Q 退出、登录/升级流程、单实例等。**注意**：PoC 使用了 `Accessory` 激活策略，在真实 App 中可能与现有 Dock 图标/托盘/退出交互冲突；客户端团队需验证是否必需或改用等价方案（例如仅对弹窗生效的等价配置），最终验收以 §5 的全屏/不抢焦点/退出/托盘体验为准。
- Windows：首版不强制，单列为后续验收任务；代码需平台隔离，macOS 原生逻辑不得影响 Windows 构建/运行。

### 2.4 通知历史（面板留痕）

- 客户端保留最近 50 条通知（含 `popup=false` 与已关闭的弹窗），按时间倒序，展示标题/会议、时间、文本。
- 入口放在托盘菜单“最近通知”或主窗口内可展开区域（客户端团队按现有 UI 风格选择）；需能手动清空。
- 历史存储可用现有客户端配置目录（本地文件）；退出登录时清空。进程重启后历史可保留，也可为空——由游标重放（10 分钟内、`popup=false`）补齐即可，不要求强一致。

### 2.5 设置与开关

- 托盘菜单与设置页提供“暂停弹出”开关（默认开启；持久化；即“暂停桌面弹窗”）。关闭后只更新通知历史。
- 无需新增系统权限：使用自绘窗口，不依赖系统通知中心/通知权限。

## 3. 服务端契约摘要（客户端对接所需）

> 完整定义以 CONTRACT_ADVISOR_API v2.26 §8.7 为准，此处为交付摘要。

`GET /gui/notifications?after=<cursor>&limit=50`

- Header：`Authorization: Bearer dt-…`、`X-Client-Version: X.Y.Z`。
- 200 响应：

```json
{"notifications": [
  {"id": "8f0c…", "kind": "reply", "category": "reply",
   "title": "周会", "meeting_no": "123456789", "session_id": "s-3f9c",
   "text": "建议先确认预算口径，再补充 Q3 数据。",
   "created_at": 1766380000.123, "popup": true,
   "cursor": "1766380000123000000:8f0c…"}
 ],
 "next_cursor": "1766380000123000000:8f0c…"}
```

- 字段：
  - `id`：事件唯一 id（客户端按此去重）；
  - `kind`：`reply` / `session.waiting|running|paused|draining|ended` / `auto_online.created|switched|switch_failed` / `authorization.notice` / `session.binding_mismatch` / `subscription.requested|…` / `operation.…`；
  - `category`：`reply | status | notice | subscription | operation`（可用于卡片样式/图标，而非判断是否弹）；
  - `title`/`meeting_no`/`session_id`：可空；
  - `text`：服务端渲染好的最终纯文本（保留换行），原样显示；
  - `created_at`：Unix 秒（浮点）；
  - `popup`：服务端判断的可弹窗标志（已含 60s 时效、reply 仅 running、订阅/操作类恒 false）；客户端再叠加本地“暂停弹出”开关；
  - `cursor` / `next_cursor`：不透明字符串，请求时原样回传 `after`。
- 分页与时效：
  - 首次无 `after` 只返回最近 60s；带 `after` 返回游标之后且最近 10 分钟内的事件；更早丢弃；
  - 超过 60s 的事件 `popup=false`（可静默进历史）；
  - 空结果时 `next_cursor` 回显请求值（或 null）。
- 错误：401 `bad_token`、400 `bad_message`（非法 `after`/`limit`）、426 `upgrade_required`。
- 安全：响应不含任何用户 OAuth/stream 凭据；使用现有 device_token 与 HTTPS 边界。

## 4. macOS PoC 结论（studies 结果）

PoC 脚本：客户端仓库 `studies/desktop-popup-poc/poc.py`（用 `~/code/meetingadvisor-client/.venv/bin/python` 运行，PySide6 6.12.1）。

验证环境：macOS 26.6.2，飞书会议全屏场景。

结果：

| 配置 | 跟随普通 Space | 飞书会议全屏时可见 |
|---|---|---|
| `--mode qt` | 否 | 否 |
| `--mode qt-tool` | 否 | 否 |
| `native` only（level 3/25/1000，无 stationary/面板/accessory） | 是 | 否 |
| `native --level 25 --stationary --nonactivating-panel --accessory --reapply-ms 1000` | 是 | **是** |

可用命令（已验证）：

```sh
~/code/meetingadvisor-client/.venv/bin/python \
  ~/code/meetingadvisor-client/studies/desktop-popup-poc/poc.py \
  --mode native --level 25 --stationary --nonactivating-panel \
  --accessory --reapply-ms 1000
```

要点：

- 纯 Qt 标志无法跨 Space；必须调整原生 NSWindow；
- 只加 level（3/25/1000）仍无法在全屏会议之上显示；`stationary` + `nonactivating-panel` + `accessory` 组合后可见；
- 每 1s 重设原生属性已包含在组合中（防止 Qt 覆盖）；未逐一隔离每个标志的最小性，建议实现直接沿用整套；
- 非激活/不抢焦点：PoC 期间在全屏 App 中打字未被打断（上线验收需在真实会议中复测）。

## 5. 验收标准

自动化（客户端仓库单测）：

1. 游标请求/持久化/退出登录清除；`id` 去重；`popup=false` 只入历史；多事件顺序处理。
2. 401/426/404/网络失败的错误处理（不弹错、不丢游标、旧服务端静默禁用）。
3. 暂停弹出开关持久化：关闭后不弹窗但历史与游标继续更新。
4. 卡片最大高度/长文本截断/关闭按钮存在；标题回退逻辑。

真机验收（macOS，需真实飞书会议全屏）：

1. 一场会议要求下，模型 reply 到达后约 ≤10s 内右上角出现贴边卡片；内容为服务端 `text` 原文；关闭按钮可关闭；新 reply 到达替换旧内容。
2. 会议进行中切换其他 Space、把飞书会议全屏、全屏下打字：卡片始终可见、焦点不被抢走、输入不受影响。
3. 状态变更（如 `session.paused/running/ended`、`auto_online.created`、`authorization.notice`）显示自动消失 toast，点击后会把会参谋主窗口带到前台。
4. 订阅申请/操作结果类通知不弹窗，但出现在“最近通知”中。
5. 关闭“暂停弹出”后无任何弹窗，历史仍更新；重启客户端保持设置。
6. 断网 2 分钟后重连：60s 前的旧通知不弹、仅进历史；超过 10 分钟的丢弃不发。
7. 重启客户端不重复弹已展示消息（游标持久化生效）。
8. 同一账号两台设备（如另一台/VM）各自独立弹出与游标，互不影响。
9. 非 owner 账号（订阅者）登录客户端：收不到他人会话的 reply/通知。
10. 既有托盘/关窗隐藏/退出/升级/登录行为无回归；Dock 图标与菜单栏表现符合客户端既有约定。

## 6. 边界与已知取舍

- 仅 owner 设备；订阅者首版不展示。
- 不做录屏/共享屏幕隐私遮盖与频率控制（已确认）；reply 约 10–15 分钟一条。
- 桌面通知 best-effort：允许丢失/延迟 ≤10s，不写已读回执；飞书为持久记录。
- v1 纯文本展示，不做 Markdown 富文本渲染。
- macOS 原生属性依赖（level 25 + collectionBehavior + nonactivating panel + accessory + 周期重设）；Windows 单列验收。
- PoC 验证命令与完整说明可参考客户端仓库 `studies/desktop-popup-poc/poc.py` 文件头注释。
