# 待办

本文件保留未完成任务；已勾选任务见 [2026-12-18 历史归档](docs/HISTORICAL_TODO_2026_12_18.md)。原任务编号保持不变，新增任务从 T77 起继续编号。

- [x] **T82 · 自动上线通知去掉「采集」字样**（2026-12-23 立项并修复）：客户端弹窗与 Bot 通知统一改为「客户端连接后开始服务」，与既有状态文案一致（`advisor/src/advisor/desktop_feed.py`、`bot/src/bot/auto_online.py`）。

- [x] **T80 · 自动模式会议列表误显示「你不是组织者」**（2026-12-22 立项并修复）：Bot 会议列表把所有组织者行都附上 watcher 的全局 reason，导致未开始的本人会议出现「你是组织者 / 自动模式：你不是组织者」矛盾。修复：未开始行显示「会议还未开始，开始后将自动上线」；仅进行中行显示 watcher 原因；已结束行不显示自动模式原因；`not_organizer`/`not_host` 改为中性文案「未确认你是本场会议的组织者／即时会议的主持人」，手动入口同步。

- [x] **T79 · 官网去掉「飞书会议 AI 助理」字样，统一为「会参谋」**（2026-12-22 立项并完成）：`official-site/index.html` 共 3 处——首屏 eyebrow 改为 `Meeting Adviser / 会参谋`；meta description 改为复用首屏文案「会参谋结合实时讨论与会议材料，在需要时把建议送到你的飞书私聊。」（字面替换会变成「会参谋是会参谋」）；页脚 `<small>` 标语删除（品牌名已是「会参谋」，避免相邻重复），并清理随之失效的 `.footer small` 两条样式。**生效前提**：需发布到官网机后才生效，本次仅改仓库。

- [x] **T78 · prod-stop 活跃会话判定沿用 v1 phase，停机保护失效**（2026-12-22 立项并修复）：`scripts/prod-stop.py` 以 `phase in ('recording','draining')` 判活跃，但状态机 v2 已将 `recording` 更名 `running` 并新增 `waiting/paused`（`advisor/src/advisor/persistence.py` 的 `SESSION_PHASES`），导致不带 `--drain` 时 `waiting/running/paused` 会话不触发拒绝、带 `--drain` 时排空循环直接跳过便停服务、停机前「新会话出现」复查同样失效，会打断进行中的会议；夹具仍用旧 phase 致 `scripts/test_prod_stop.py` 假绿。修复：改为仅 `ended` 视为非活跃（fail-closed，未知/缺失 phase 一律算活跃），夹具改用 v2 phase 并补齐拒绝/排空/ended 不阻塞/停机期新会话/未知 phase 用例，同步 `docs/DEPLOYMENT.md`、`docs/PROD_MODEL_SWITCH.md` 的停机说明。**生效前提**：`prod-down.sh` 直接执行仓库内脚本，prod 机 `git pull` 后新脚本才生效；在此之前停机前须人工确认无活跃会话。

- [ ] **T81 · 桌面通知展示（服务端通知流 + 客户端弹窗）**（2026-12-22 立项；服务端已实现并通过单测/smoke/e2e，待发布；客户端需求文档已就绪，待客户端团队实现）：会议中用户在飞书会议窗口无法看飞书聊天，需把模型 reply 与关键状态通知同时展示在桌面；飞书 bot 消息保留为会后持久记录。范围：仅 owner 设备、macOS 先行、服务端统一渲染纯文本、5–10s 轮询、60s 过期不弹/10 分钟丢弃、可关闭 reply 常驻卡片 + 自动消失 toast + 暂停弹出开关。macOS 全屏/Space 覆盖已 PoC 验证（客户端仓库 `studies/desktop-popup-poc/poc.py`）。服务端方案见 [SERVER](docs/plans/desktop-notify/SERVER.md)（目标契约 API v2.26 §8.7）；客户端需求文档见 [CLIENT](docs/plans/desktop-notify/CLIENT.md)（转交客户端团队）。

- [ ] **T77 · 进入飞书会议自动上线（手动/自动双模式，互斥）**（2026-12-21 立项，主体实现与自动化验证已完成）：共享 watcher、自动建会/切会/重新上线、模式互斥、Bot/Admin 与客户端代码已提交；服务端全量 integration 61 项通过。本版范围 P0 真实 API 采样已完成（Rooms 个人会议室经用户确认暂不支持），继续发布客户端 0.1.14；三平台正式包、真实端到端及上线观察待完成。多设备及其暂停恢复问题作为 T74 known issue。PRD、任务拆分、实施进度与验收矩阵见 [docs/plans/AUTO_ONLINE.md](docs/plans/AUTO_ONLINE.md)。

- [ ] **T74 · 多设备参会与采集电脑／目标会议绑定：继续 deep dive 并确定最终技术方案**（2026-12-18 立项）：研究入口见 [studies 说明](studies/meeting-events/PARTICIPANT_LIST.md)、[权限探针](studies/meeting-events/probe_participant_list.py)及[双接口对照探针](studies/meeting-events/probe_multi_device.py)。**已有实测**：仅用户 scope `vc:meeting.meetingevent:read` 调用 `/vc/v1/participant_list` 被拒；个人测试应用实际授予该 scope + `vc:room:readonly` 后可读取同账号 MAC／IPHONE 的设备类型、版本和入离会时间，但企业应用的权限可申请性、管理员要求与最小权限尚待核实。双接口三阶段对照（双端在线 → 手机退出 → 手机重入，每阶段两次）已确认 `meetings/{id}.participants` 返回同一 open_id 的多条记录，状态分别为 `[2,2]`／`[2,4]`／`[2,2]`；当前 advisor 均判 `unknown / owner_multiple_matches`，存在单条 owner 记录假设导致的兼容性问题。离会记录会保留，重入后数组顺序会变化，`final_leave_time` 可能保留上次退出时间；设备接口还存在请求 `open_id` 却返回短 `user_id` 的身份关联问题。**必须覆盖的 corner cases**：①电脑与手机同会在线，以及任一端退出／重入；②仅手机在线时，应按“必须采集电脑在目标会议中”的业务要求判定不可用；③同一用户两台电脑分别进入不同会议，须区分“目标会议有某台电脑”与“当前采集的这台电脑就在目标会议中”，防止会议与音频串绑；④相同设备类型、多设备切换、网络断连、状态未知／延迟／过期时的处理。**待研究方向**：飞书 API 的设备标识与关联边界、macOS／Windows 本机读取当前会议号的可行性和稳定性、客户端实例与会议／采集流的绑定及状态上报；心跳或自定义 device_id 本身不能证明本机飞书在目标会议中。**DoD**：继续 deep dive，补齐上述场景的可复现实测与证据，明确权限及 ID 映射、状态判定与时效／降级规则，对比云端查询和本机检测等候选方案，核对现有单人占位／会话约束，最终确定可落地的技术方案；在 `docs/plans` 形成方案决策文档，说明选型依据、能力边界、客户端／服务端职责、契约变更和验收矩阵，并回链本项。

- [ ] **T45 · 外部邀请前性能压测（loadtest 模块）**（2026-12-09 立项，方案文档已落，脚本/代码待实现）：评估当前硬件可稳定支撑多少并发会议，验收基线 10 场并发、SLO `end_to_end_ms p95 ≤ 30s` / `final p95 ≤ 2s`（含 40% 余量）。在 bench VM（同 OS/STT/LLM）复刻，Prod/官网只读不参与；完全不碰飞书/OAuth（假 auth+假日历造会话），真模型仅用于 SLO 验收。分 P0–P5：单场画像 → 组件隔离 → 全链路阶梯(1..20) → 规格收敛 → mic 突发 → 长稳/超载。完整方案见 [loadtest/README.md](loadtest/README.md)，简要见 [docs/plans/LOADTEST.md](docs/plans/LOADTEST.md)。预判 `stt-server --max-sessions=8`、`llm-gateway --workers=4` 先于硬件成为瓶颈。

- [ ] **T21 · 日志平台可选项（2026-12-01 立项，本期不做）**：OpenObserve 告警 → 飞书群机器人 webhook（ERROR 突增、`model job failed`、工作时段 10 分钟无日志入库）；仪表盘与保存视图；运维台「附带时间窗全部日志」勾选框；独立 ingestion token、TLS；nginx/journald 日志采集；recorder/gui/prompt-studio 日志接入；`session_id` secondary index。

- [ ] **T13 · stt-server FireRedASR2 无标点输出**（2026-11-18 立项）：stt-server 已支持 `sherpa-onnx-fire-red-asr2-zh_en-int8-2026-02-26`（AED 非流式 + silero VAD 切段，仅 `final`，见 [stt-server/README.md](stt-server/README.md)），但该模型输出**无标点**，下游（advisor 会议记录/LLM 决策上下文、字幕展示）断句与阅读体验受损。候选方案：① sherpa-onnx 离线标点模型（CT-Transformer）在 stt-server 内对 final 后处理；② 标点补全挪到 advisor 侧（或随 LLM 决策顺带完成）。需评审选型（精度/CPU 增量）与部署位置；注意 VAD 切段与标点句可能不对齐。

- [ ] **T10 · 同一会议复用长期 OpenCode session（待技术验证）**：会议内多次判断复用同一 OpenCode session；先验证多轮上下文与工具结果、并发/取消/重试、重启恢复和长会话压缩，再确定进程隔离与契约迁移。讨论、职责边界和验收要点见 [docs/plans/OPENCODE_MEETING_SESSION.md](docs/plans/OPENCODE_MEETING_SESSION.md)。

- [ ] **T3 · Jira OAuth 接入（2026-11-11 立项）**：jira.nioint.com 实测为 Jira DC 9.12.13（≥9.11，原生 OAuth 2.0 授权码 + PKCE，无需 oauth2-proxy/OAuth 1.0a）。前置：Jira 平台管理员注册 OAuth client（⚙️ 管理 → 应用 → OAuth 2.0；redirect URI 精确指向 auth 节点 HTTPS 回调；scopes 只读）。范围：auth 凭据记录加 jira provider（DC OAuth 无 refresh_token，不复用单飞刷新语义，过期 → 重发授权链接）；advisor/bot 复用 NSDP token 方案的凭据管道与授权提示（NSDP 先行，方案对齐中）；使用点以 `JIRA_URL`/`JIRA_TOKEN` 注入。
