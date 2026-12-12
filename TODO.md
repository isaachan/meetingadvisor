# 待办

- [x] **T67 · Bot 上线会议号空格识别与文案修正**（2026-12-12 完成）：识别「上线 123 456 789」这类数字间带空格的会议号，模型输入、原文校验和会议引用解析统一折叠数字间空白；`outside_window` 错误改为「请在会议【开始时间前30分钟】内开启会参谋；即时会议请先进入飞书会议。」；D 首页两步说明后追加同一句。同步提示词与 bot README。验证：bot 114、advisor 394、auth 71、llm-gateway 101（skip 5）、admin-site 58、prompt-studio 129、shared 7、integrations 52（skip 2）、scripts 26 通过；bot ruff/pyright 通过。

- [ ] **T68 · 会议列表按会参谋是否上线控制订阅入口**（2026-12-12）：非组织者会议只有在存在正常模式 running/paused 会参谋会话时才显示「订阅」，未上线时显示「会参谋：未上线」并隐藏按钮，避免点击后收到含糊的 `not_found`。`GET /meetings` 新增 `advisor_phase`，按实例键或会议号+开始时间匹配当前场次；方案见 [MEETING_LIST_ACTIVE_SESSION.md](docs/plans/MEETING_LIST_ACTIVE_SESSION.md)。

- [x] **T66 · A/D 卡片文案与会议标题排版修正**（2026-12-12 本地完成，bot 0.1.16，未部署）：A/D 共用业务价值、平台说明与 `http://meetingadvisor.nioint.com/#download` 下载链接，移除旧说明中的粗体标记；D 使用用户确认的两步介绍、标点和顺序，A 不显示步骤。普通／Supervisor 会议列表展示标题前清理首尾空白、归一换行，再转义并加粗，原始标题与操作绑定不变；状态消息复用同一清理函数。Bot 112 项通过；全部非 integration 回归为 14 组 Python 1045 项、前端 19 项，无失败（5 项环境跳过），Ruff/Pyright 与 diff 检查通过。按本轮用户要求未运行 integration；未做真实飞书客户端走查。已检查并共享文案／标题清理逻辑，无进一步重构必要；日志见本地 `/tmp/t66-unit-suite/`。

- [x] **T65 · Bot 交互卡片有效期由 10 分钟改为 2 小时**（2026-12-12 完成）：`DialogueStore.save_card` 默认 `ttl` 从 600 改为 7200 秒，调用处未传 `ttl` 故全局生效；卡片记录兜底清理窗口（`runtime.py:158` 的 24 小时）不变。仅代码常量变更，无需迁移。
- [x] **T64 · Jira / NSDP token 管理拆页**（2026-12-12 本地完成，未部署）：分别展示单项凭据页面，短期链接绑定 provider；同步 Bot、被动补交、prompt-studio 与测试床，保留 `/credentials/manage` 公共路径，无需新增反代配置。实施与验收见 [CREDENTIALS_PROVIDER_PAGES.md](docs/plans/CREDENTIALS_PROVIDER_PAGES.md)。

- [x] **T63 · 按 A–E 简化示意图重做 Bot 交付流程**（2026-12-12 本地实现与验证完成，未部署）：统一 OAuth/Jira 开通门与 A/D 兜底、B 授权中心及三项红绿灯、C 现有授权网页、E 聚合上线与订阅状态；保留会议列表、可靠回调与审批权限，支持确定性召唤状态。不做旧数据迁移，不修改 Prod／官网。任务拆解、接口与验收见 [BOT_DELIVERY_A_E.md](docs/plans/BOT_DELIVERY_A_E.md)。

- [x] **T62 · 飞书交付流程互动网站**（2026-12-11 完成）：在 `studies/feishu-card-journey-site` 实现无后端互动原型，明确标注飞书卡片、普通网页、原生确认弹窗和原型控制台；覆盖开启、飞书/Jira 配置、订阅审批、未来建议分发、连接恢复、菜单／文字召唤新卡、过期和旧对象保护。只使用模拟数据，不接收真实 token。12 项网站流程测试及原全量 1074 项（含 integration，7 项按环境跳过）无失败，模块语法、HTML/DOM 引用和静态 HTTP 检查通过；已检查，无额外重构必要。已通过 Sites 私密发布，地址与运行说明见 [README](studies/feishu-card-journey-site/README.md)；浏览器预览通道不可用，视觉与浏览器点击尚待验收。实现、验证及文档合为一个任务、一次 commit。

- [x] **T61 · A1/A2 飞书原生卡片发送 demo**（2026-12-11 完成本地实现）：在 `studies/feishu-card-layout` 提供独立标准库 Python 程序，接收 app id、app secret、接收人 open id 和 A1/A2 卡片编号，直接发送 JSON 2.0 原生卡片；支持 `--dry-run` 和环境变量 secret，错误输出脱敏、不自动重发。仅验证卡片呈现，按钮使用演示链接，不接入会议业务或注册回调监听。运行与真实客户端走查见 [README](studies/feishu-card-layout/README.md)。新增 8 项离线测试；全量 15 组 1074 项（含 integration 49 项，按环境共跳过 7 项）无失败；demo Ruff/Pyright 通过。已检查，无额外重构必要；真实飞书呈现待使用者填入凭据后验收。实现、验证及文档合为一个任务、一次 commit。

- [x] **T60 · 「我的订阅」排除已结束会议（prod incident）**（2026-12-11 完成）：prod 报告「我的订阅」把 11-17～11-23 已结束会话的 3 条 `approved` 订阅持续显示为现行并带「退订」。根因 `SubscriptionRepository.for_subscriber` 只按 `subscriber_open_id` 返回全部行、不看会话状态。修复：查询加 `AND e.phase<>'ended'`，`GET /subscriptions` 只返回未结束会话上的订阅（`draining` 仍列、可退订；不改 `revoke` 写入行为，静态旧卡片退订属已知边界）。同步契约 v2.20 §7.0、`STATE_MACHINES` §3.2、Bot README/BOT_DIALOGUE 与单测、integration。测试：advisor 390、integrations 49（skip 2）、scripts 26 通过，ruff/pyright 通过。诊断与方案见 [INCIDENT_2026-12-11_my-subscriptions-lists-ended-sessions.md](docs/plans/INCIDENT_2026-12-11_my-subscriptions-lists-ended-sessions.md) §5。部署后按 §5.6 走查。

- [x] **T59 · Bot 模型调用瞬时失败可观测与有界重试**（2026-12-11 完成）：prod 文字消息偶发回复「对话服务暂时不可用」，`bot.log` 无任何记录。根因是 `DirectModel.plan` 把所有网络/协议失败折叠成 `ModelUnavailable` 且用 `from None` 丢弃原因，`process_once` 的 `except ModelUnavailable` 又不打日志、任务行 `error` 为空、且不重试。修复：`ModelUnavailable` 携带 `reason`/`status`/`transient`/`elapsed` 并分类抛出；service 记录 warning/error 并把 `model_unavailable:<reason>` 落到任务行；对 `transient` 失败有界重试一次（间隔 1s）。AdvisorApiError 的任务行也带上 `error=exc.code`。测试：bot 102、advisor 386、auth 65、llm-gateway 101（skip 5）、admin-site 58、prompt-studio 129、stt-server 52、shared 7、integrations 48（skip 2）、scripts 26 通过；ruff／pyright 通过。诊断与方案见 [INCIDENT_2026-12-11_bot-dialogue-unavailable-silent.md](docs/plans/INCIDENT_2026-12-11_bot-dialogue-unavailable-silent.md) §5。部署后需按 §5.7 走查失败路径并观察 `reason` 分布。

- [x] **T58 · 凭据管理页异步保存与已配置提示（2026-12-11 完成）**：`/credentials/manage` 的两个表单保存时整页刷新，用户填好两项后点某一个保存，另一个输入框内容会丢失；且已保存的凭据无任何提示。改为 fetch 异步保存（不刷新页面，仅清空本次提交的输入框、保留另一项），服务端对 `Accept: application/json` 返回 `{saved, configured}`，其余请求维持 303 PRG 兼容；GET 渲染时只读布尔状态，已配置项显示「✓ 已配置」徽标，输入框占位符改为圆点，token 仍不回显。同步 `CONTRACT_AUTH` v1.14 §10 与 `auth` 单测。测试：auth 65、integrations 48（skip 2）通过，ruff/pyright 通过。

- [x] **T57 · 删除旧 Jira/NSDP 一次性 token 提交页面（2026-12-11 完成）**：被动补交统一走合并页 `/credentials/manage`。删除 auth 的 `POST /token-submissions/start`、`GET/POST /nsdp/submit`、`GET/POST /jira/submit` 及表单页常量与 `nsdp_submission_start/peek/submit`、`jira_*` 方法；advisor 的 `_get_personal_token` 不再签发链接，入会门与会中提醒改签 `manage_url`；bot 授权卡片改为「打开凭据管理」并复用同一链接；prompt-studio 与 integration 测试床改走合并页；nginx 删除两条 location；同步 CONTRACT_AUTH v1.13、CONTRACT_ADVISOR_API v2.19、DEPLOYMENT。旧的一次性页面与接口不再保留兼容入口。测试：advisor 386、bot 95、auth 62、llm-gateway 101（skip 5）、admin-site 58、prompt-studio 129、shared 7、stt-server 52、integrations 48（skip 2）、scripts 通过；ruff/pyright 通过（stt-server pyright 因本机缺 `sherpa_onnx`/`websockets` 为既有环境问题）。**部署要求：auth、advisor、bot、prompt-studio 必须同批上线。** 同时删除历史方案文档 `CREDENTIALS_MANAGE_PAGE.md`、`OAUTH_CALLBACK_PUBLIC_EXPOSURE.md`，并清理 README / T42 中的引用。风险与实施记录见 [INCIDENT_2026-12-11_passive-credential-link-legacy-page.md](docs/plans/INCIDENT_2026-12-11_passive-credential-link-legacy-page.md) §5。

- [x] **T56 · 会议列表选主日历分页与归属修复（prod incident）**（2026-12-11 完成）：prod 用户日历列表 261 项，`_window_events` 只读第一页（`page_size=50`）且取第一条 `type=primary` 不区分归属，导致找不到自己的主日历并误报 `meeting_not_found`。修复：抽出 `_primary_calendar_id`，`page_size=1000` + `has_more`/`page_token` 翻页（页数上限 5），只认 `type=primary && role=owner && !is_deleted`；新增错误码 `calendar_not_found`（不再复用 `meeting_not_found`，上线不再触发即时会议 VC 兜底），bot 补对应话术，契约错误码表更新。测试：advisor 386、bot 95、integrations 48（skip 2）通过，ruff／pyright 通过。诊断与方案见 [INCIDENT_2026-12-10_calendar-primary-not-on-first-page.md](docs/plans/INCIDENT_2026-12-10_calendar-primary-not-on-first-page.md)。

- [ ] **T55 · STT 最大会话数改为 env 参数**（2026-12-11）：`stt-server` 的 `--max-sessions` 此前硬编码默认 8，启动脚本未暴露。新增 `STT_MAX_SESSIONS` 环境变量，`prod-run.sh` / `local-up.sh` 以 `${STT_MAX_SESSIONS:-8}` 传入 `--max-sessions`，并在 `prod.env.example` / `local.env.example` 中作为可选参数说明。

- [ ] **T54 · LLM-Gateway worker 存储异常韧性（Uncle Bob review A1）**（2026-12-10 立项，方案待实施）：`ExecutionScheduler._worker` 无异常边界，一次 `next_queued()`/`finish()` 存储异常即永久损失一个 worker，`/healthz` 仍固定返回 ok。修复：存储层保留“可恢复（`sqlite3.OperationalError`）vs 致命”错误区分并归一裸异常；worker 循环对可恢复错误有界退避重试、致命错误停活；`finish` 收口为带重试 helper，落库失败保留 `running` 交 lease 超时回收；新增 `/readyz` 反映 worker 存活，`/healthz` 保持 liveness。测试需覆盖“注入一次故障后后续正常任务仍完成”。问题描述与方案见 [LLM_GATEWAY_WORKER_RESILIENCE.md](docs/plans/LLM_GATEWAY_WORKER_RESILIENCE.md)。

- [x] **T53.3 · FAQ macOS 更新失败文案调整**（2026-12-10 完成）：删除「不是客户端 bug」的断言，改为「通常与 App Translocation 有关」「可以尝试…」；仍不成功时提示联系王鹏（pengw.wang）。仅文案。

- [x] **T53.2 · FAQ 新增 macOS 自动更新失败条目**（2026-12-10 完成）：新增问答，简化为「App Translocation 导致、非客户端 bug → 用 Finder 移到 /Applications 后重试 → 仍失败则清除 quarantine 属性」三步；命令以 `<code>` 展示，补对应样式。仅静态页面。

- [x] **T53.1 · FAQ 平台支持文案修正**（2026-12-10 完成）：去掉「laptop」，改为「目前支持 macOS 与 Windows 设备，不支持 iOS、Android 等移动设备」，因为台式机也可使用。仅文案。

- [x] **T53 · 官网新增 FAQ（常见问题）区块**（2026-12-10 完成）：在 `official-site/index.html` 增加「常见问题」站内区块（`<details>` 折叠，默认展开首条），导航新增锚点，下载区编号顺延为 05；内容覆盖安装对象、平台支持、隐私与字幕、订阅审批、停止使用、授权与上线后无建议等高频问题，并同步 `official-site/README.md`。验证：`node --check official-site/site.js`、HTML 标签闭合检查、本地浏览器走查（导航高亮、锚点定位、仅首条展开）及 375px 无横向溢出。仅静态页面，无服务端变更。

- [x] **T52 · 官网核心功能文案去「采集」**（2026-12-10 完成）：`official-site/index.html` 将「从桌面端采集」改为「从桌面端连接」，与客户端连接状态文案保持一致。仅文案，无需跑测试。

- [x] **T51 · Bot 消息文案去「采集」「入会」**（2026-12-10 完成）：状态行改为「客户端已连接／等待客户端连接」；上线结果改为「已上线，会参谋会话已建立…连接状态请查看『当前状态』」，卡片标题改为「上线成功」。`dialogue.txt` 全部「入会」改「上线」、去掉「采集音频」表述；bot/fixture/integration 测试输入与断言不再兼容「入会」；auth GUI 成功页「采集应用」改「会参谋客户端」；同步 bot README、根 README 与官网演示文案。测试：bot 94、auth 65、integrations 48（skip 2）通过，ruff／pyright 通过。

- [x] **T50 · 官网文案微调**（2026-12-10 完成）：`official-site/index.html` 桌面客户端描述中「系统托盘」改为「Windows 系统托盘」。仅文案，无需跑测试。

- [x] **T49 · LLM-Gateway prompt 补充车型代号与软件版本**（2026-12-10 完成）：`llm-gateway/src/llm_gateway/prompts/agent_prompt.txt` 车型代号示例补充 Pisces、Hercules、Leo、Draco、Qinling、Nanling、Kunlun、Dom、Blanc、Castor、Phoenix、Cetus、Mallory 及分款写法（Draco G1.1/G1.2、Cetus G1.1/G1.3），软件版本号补充 BL0350、Cedar210、Cedar+300、Coconut200。仅 prompt 文案。

- [x] **T48 · 音频断线续传诊断**：Advisor 保留序号校验，握手被拒时记录 `resume`、`first_sequence`、已读取的持久化 ACK（未读取则为 `None`）。Advisor 379 项、服务端集成 48 项（跳过 2）及客户端跨仓回归通过。

- [x] **T46 · STT 短音频容错（2026-12-10 本地完成）**：FireRed 跳过不足 100 ms 的识别片段，合法 PCM 分帧不受限；`gap` 清理识别状态并保留源时间轴，正常处理 `stop`。同步 [STT 契约](docs/contracts/CONTRACT_STT_STREAM.md)，保持线协议兼容。STT 52 项、集成 48 项（跳过 2）无失败，本地 FireRedASR2 int8 + Silero WebSocket 回放通过；生产模型和运行库一致性待核对。

- [ ] **T45 · 外部邀请前性能压测（loadtest 模块）**（2026-12-09 立项，方案文档已落，脚本/代码待实现）：评估当前硬件可稳定支撑多少并发会议，验收基线 10 场并发、SLO `end_to_end_ms p95 ≤ 30s` / `final p95 ≤ 2s`（含 40% 余量）。在 bench VM（同 OS/STT/LLM）复刻，Prod/官网只读不参与；完全不碰飞书/OAuth（假 auth+假日历造会话），真模型仅用于 SLO 验收。分 P0–P5：单场画像 → 组件隔离 → 全链路阶梯(1..20) → 规格收敛 → mic 突发 → 长稳/超载。完整方案见 [loadtest/README.md](loadtest/README.md)，简要见 [docs/plans/LOADTEST.md](docs/plans/LOADTEST.md)。预判 `stt-server --max-sessions=8`、`llm-gateway --workers=4` 先于硬件成为瓶颈。

- [x] **T44 · Prompt Studio 错误状态栏自动恢复（2026-12-09 完成）**：`/api/run` 轮询失败时状态栏显示如「HTTP 502」，但后续轮询成功后不会清除，需刷新页面或操作才消失。前端区分瞬态错误（轮询失败、`run.error`）与用户操作错误：成功轮询先清除瞬态错误再应用运行快照，用户操作错误保留到下一次操作。改 `prompt-studio/src/prompt_studio/static/index.html`（`setBanner`/`showError`/`showTransientError`/`clearTransientError` 与 `poll`、`renderRun`），补 `tests/test_frontend.py` 瞬态清除与持久错误用例。测试：prompt-studio 129 通过，ruff 通过、改动文件 pyright 无报错。

- [x] **T43 · 首次授权前自我介绍（2026-12-08 完成）**：Bot 在授权卡片上、`missing_credentials` 含飞书（OAuth 未完成）时，用「开始使用会参谋」作标题并在正文前置自我介绍，强调只支持 laptop（macOS / Windows）、不支持手机，并说明参会者无需客户端；重复遇到 OAuth 缺失时重复展示，不做持久标记。文案常量放新增 `bot/src/bot/onboarding.py`；改 `BotService._error_view`，同步错误与通知两条授权路径天然覆盖。补 bot 测试（飞书缺失出介绍、仅 Jira/NSDP 缺失不出），原有测试不变。测试：bot 94、integrations 48（skip 2）、advisor 378、auth 65、stt-server 48、llm-gateway 101（skip 5）、admin-site 58、prompt-studio 127、shared 7、scripts 26 通过；bot ruff／pyright 与 integrations ruff 通过。

- [x] **T42 · 凭据管理入口与合并页面**（2026-12-08 完成，方案文档已随 T57 删除）：为 NSDP token 与 Jira PAT 增加用户主动更新入口——Bot 常驻导航「凭据管理」+ 自然语言；点开一张合并页面（auth 提供，Skyview 风格 OKLCH/hairline 卡片），同时展示两项输入与各自 token 申请链接（NSDP `https://nsdp.nioint.com/nsdp/access-tokens/`、Jira PAT 页面）。auth 新增 `POST /credentials/manage/start` 与 `GET/POST /credentials/manage`（manage state 短时、TTL 内可分别提交两项、可重复覆盖、token 不回显）；advisor 新增 `POST /credentials/manage-url` 透传；bot 新增导航按钮、`credentials` intent 与卡片。不做状态展示、临期提醒、运维台入口；保留现有被动补交一次性链接。prod-up nginx 暴露 `/credentials/manage`。测试：auth 65、advisor 378、bot 92、integrations 48（skip 2）、scripts 通过，ruff/pyright 通过。

- [x] **T41 · NSDP token 改为可选**（2026-12-08）：普通／监督员新建或复用会话只检查飞书和 Jira；Gateway 将未提交的 NSDP 凭据作为正常降级，跳过查询、不发送授权提醒，已有凭据查询遇到 401 时保留原提醒。同步提交成功页、契约及回归测试。全量 981 项（含集成 46，7 项按环境跳过）无失败，相关模块 Ruff／Pyright 通过。

- [x] **T40 · 核对官网产品演示与近期 Bot 交互**（2026-12-08）：只做本地源码核对，未修改页面、未访问或操作服务器。`official-site/site.js` 的会中建议与订阅审批描述仍成立，但未展示当前实际操作。建议补充组织者「会议列表 → 上线 → 按需授权／检查并继续 → 开启客户端并确认采集 → 收到建议」；订阅场景明确非组织者列表「订阅 → 负责人同意／拒绝 → 只接收批准后的新回答」；补充列表「离开」及「我的订阅 → 退订」的结束路径。演示若展示消息形态，应区分控制／审批／授权卡片与纯文本操作结果，授权卡片仅展示所缺凭据链接及「检查并继续」，不带导航。普通官网主流程无需加入 Supervisor 模式（不支持订阅）。依据：`bot/src/bot/service.py`、`bot/src/bot/prompts/dialogue.txt` 与现有 Bot 测试；页面调整待后续实施。本次仅修改任务记录，无需运行测试。

- [x] **T40.1 · 官网产品演示补齐当前 Bot 操作流程**（2026-12-08 完成）：将 `official-site` 演示从两组文字翻页改为三组可分步场景，使用当前按钮文案并区分交互卡片与纯文本结果。01 上线并收到建议：会议列表「上线」→ 缺授权时「授权飞书」/「检查并继续」→ 入会成功提示上线不等于开始采集 → 当前状态显示客户端采集连接已建立 → 会中建议。02 申请与审批订阅：非组织者「订阅」→ 等待负责人 → 负责人「同意」/「拒绝」→ 批准后只接收新回答，不补发历史、不提供完整字幕或录音。03 结束使用：组织者列表「离开」停止会参谋但仍在飞书会议，订阅者「我的订阅」→「退订」。更新 `index.html` 演示区与卡片样式、`site.js` 场景数据和渲染、README 演示数量说明；未加入 Supervisor 模式。验证：`node --check official-site/site.js`，本地浏览器走查 3 个场景与 1280/375/320 断点；全量模块测试（advisor 375、bot 88、auth 58、stt-server 48、llm-gateway 98、admin-site 58、prompt-studio 127、shared 7）及 integration 46（2 项按环境跳过）、scripts 26 通过，ruff／pyright 通过。

- [x] **T39 · Supervisor session 使用模式隔离**（2026-12-07 完成开发与本地自动化验收，未部署）：按 session 模式而非账号分离小C；新增 `is_supervisor_session`（历史全部 `false`），独立授权与自然语言启动入口，不支持订阅、不占正常会议／人员名额、不计入正式业务统计；服务端允许同账号正常 session 与多个 supervisor session 并存，同 owner 同实例同模式重复创建幂等。Supervisor 逻辑集中组织、共享 advisor 引擎，“可选包”仅为低耦合的比喻，不要求独立发行或卸载。客户端本期不更新，保留只能支持一个 session 的现状，多机选会留待未来实际需求。详见 [方案、实施拆分与验收矩阵](docs/plans/SUPERVISOR_SESSION_ISOLATION.md)，含服务端并发、现有客户端兼容与 VC 绑定核查。SS-01～SS-08 全部完成并分别提交；全量 952 项测试（含 integration 46，7 项按环境跳过）通过，ruff／pyright 与运维 JavaScript 语法检查通过。评审发现验收遗漏「改期后重入」「消息会议号与快照目标冲突」两个组合，跟进见 T39.1～T39.5。

- [x] **T39.1 · 回归：supervisor 会话改期后重入产生重复会话**（2026-12-08 完成）：`store.create_session` 对 supervisor 模式跳过 `find_binding`，改期改变实例键后同 owner 会新建第二个会话，随后两者又被 VC 冲突保护阻止绑定。修复：`find_binding` 支持模式作用域（正常模式规则不变，supervisor 增加 owner 限制）；复用改期会话时实例键跟随新场次（新键被同作用域未结束会话占用时保留原键），使复用后的会话及同场其他会话仍可绑定 VC，未放宽 VC 冲突检查。回归覆盖 running／paused 改期复用、不同 owner 与不同模式互不误复用、新键被占用、复用后 supervisor 与同场正常会话绑定同一 VC。全量 957 项通过，ruff／pyright 通过。

- [x] **T39.2 · 回归：bot 快照 target 覆盖消息中的明确会议号**（2026-12-08 完成）：`_intent` 先执行快照 target 再解析会议引用，过期 target 会盖过当前消息的会议号，影响正常 join／subscribe。修复由程序校验：消息有明确会议号时，target 仅在会议号一致时用于进一步定位（同号多场可消歧），不一致或无法确认时按当前消息处理；仅有 session ID 的结束类 target 先经 `session_status` 查询会议号再比较（advisor 不可达时重试），状态卡与我的订阅的 target 携带 `meeting_no`。回归覆盖 join／supervisor_join、end／supervisor_end、旧快照查询、查询不可达重试与订阅审批一致性。全量 965 项通过，ruff／pyright 通过。

- [x] **T39.3 · 一致性：重新授权通知带模式标识；Bot 结束动作模式对称校验**（2026-12-08 完成）：`insert_owner_notice` 的 payload 补 `is_supervisor_session`，与回答、生命周期通知一致；`end` 与 `supervisor_end` 都校验目标会话模式（不匹配 `invalid_state`），底层按 session ID＋owner 结束会话的通用 API 继续共享。回归见 `test_session_modes.py`、`test_bot_control.py`、`bot/tests/test_supervisor_mode.py`。全量 967 项通过，ruff／pyright 通过。

- [x] **T39.4 · 上线准备：现有 supervisor 使用者迁移说明与真实模型路由验收**（2026-12-08 完成）：部署文档写明非组织者需显式 supervisor 意图（附示例）、历史 session 保留在统计中、新 supervisor session 不计入官网指标及数字停滞的条件、客户端同账号单会话限制。`scripts/probe-bot-llm.py --routing` 提供 16 条路由用例（普通上线、明确 supervisor 上线、上下文切换、会议标题含 Supervisor 字样、含糊表达），判定逻辑有单测。真实模型验收（`DeepSeek-V4.1-Flash`）：首次 15/16，会议标题含 Supervisor 字样被误路由为 supervisor_join；提示词补充规则并把该用例升为明确用例后连续两次 16/16 通过。更换模型或提示词后需重新运行。

- [x] **T39.5 · 分层整理**（2026-12-08 完成）：VC 绑定冲突的同号会话查询收回 `SessionRepository.unfinished_same_meeting`，`meeting_identity` 只接收数据做判断；新增 `advisor.session_creation.SessionCreator` 作为两种入口共享的建会应用服务，API 与 supervisor 用例都依赖它并以回调传入准入，用例不再反向调用 API 私有方法；`ApiError`／`CalendarError` 移到 `advisor.errors`，除入口外无模块导入 `api`。`test_module_boundaries.py` 以 AST 守护上述边界（对整理前源码失败）。行为不变。owner＋会议号快速复用维持已确认的删除取舍，幂等指纹分支不作为阻塞项。

- [x] **T38 · NSDP 凭据按钮文案调整**（2026-12-07 完成）：授权卡片的「提交版本计划凭据」改为「提交NSDP凭据」，同步 bot 单测与集成测试断言。仅文案变更。

- [x] **T37 · 授权卡片隐藏导航按钮**（2026-12-07 完成）：「需要完成授权」卡片只保留各凭据的授权/提交链接和「检查并继续」，不再显示「会议列表」「当前状态」「我的订阅」三个导航按钮。`_error_view` 删除 `actions += navigation()`，并补测试断言按钮集合。测试：bot 70 全绿；ruff/pyright 通过。

- [x] **T36 · 修复授权卡片丢弃内网 http 提交链接**（2026-12-07 完成）：新用户只完成飞书 OAuth 后，点会议「上线」时 advisor 返回 nsdp/jira 的 `submit_url`；生产 `PUBLIC_BASE_URL` 是内网 http，bot `_error_view` 原白名单只接受 `https`/`127.0.0.1`/`localhost`，导致链接被静默丢弃，卡片只剩「检查并继续」，用户陷入死胡同。改为接受任意绝对 `http(s)`（受信内部错误负载，非 LLM 输出），并增加兜底：不可渲染或缺失链接时在卡片正文以可复制文本列出 provider/link，且不再错误提示「链接 10 分钟内有效」。补充 bot 单测覆盖内网 http 链接与兜底文案。测试：bot 70、integrations 44（skip 2）、scripts 19、prompt-studio 127 全绿；ruff/pyright 通过。

- [x] **T35 · bot 会议列表按钮按角色显示**（2026-12-07 完成）：会议列表按 `is_organizer` 简化：组织者只显示「上线」，非组织者只显示「订阅」；viewer 自己的 running/paused session 行只保留「离开」，draining 行无按钮。小C 不在列表特殊处理，仍可通过带会议号/链接的对话上线非组织者会议（`meeting_ref` 路径不受列表 `allowed` 限制）。同步修正来源卡片 rearm（不再无条件补回「订阅」）并更新 bot/integration 测试。

- [x] **T34 · bot 会议列表按钮文案调整**（2026-12-07 完成）：会议列表卡片按钮「入会」改「上线」、「申请订阅」改「订阅」、「停止会参谋」改「离开」，「我的订阅」的「取消订阅」按钮改「退订」。仅文案变更。

- [x] **T33 · 重写 README**（2026-12-05 完成）：按「业务价值 / 架构概述 / 目录结构」三部分重写 `README.md`；目录结构逐项说明顶层模块，并细化 `docs/` 下的核心文档、契约与计划文档。仅文档改动，无需跑测试。

- [x] **T32 · GUI / Server 分仓**（2026-12-05 立项）：把 `gui`、`recorder`、`assets` 迁到独立仓 `isaachan/meetingadvisor-client`，保留 git 历史，client 版本从 0.1.0 起；server 端 `min_supported` 改为配置项 `--gui-min-supported`，删除读 `gui/pyproject.toml` 的 `--gui-policy`；契约仍由 server 仓 `docs/contracts/` 权威维护，支持第三方 GUI；`latest.json` 不再承载 `min_supported`（强制只认 server 426）；GUI 全栈 e2e 移到 client 仓做定时非阻塞 job。方案与风险见 [GUI_SERVER_SPLIT.md](docs/plans/GUI_SERVER_SPLIT.md)。2026-12-05：server 与 client 均已推送；旧仓 `gui-v0.1.x` release/tag 已删除；client `module quality` 通过；`gui-v0.1.1`（含 T4 退出修复）已发布（macOS 自签名 `MeetingAdvisor Self-Signed`，`latest.json` 不含 `min_supported`）；部署时设置 `GUI_MIN_SUPPORTED=0.1.0` 启用强制升级。

- [x] **T31 · 幂等键绑定请求指纹（Uncle Bob review #1）**（2026-12-05 完成）：通用幂等原本只按裸 `X-Idempotency-Key` 判定，同一 key 被不同请求（接口/路径参数/请求体）复用时会把前一个响应直接还回去。`ApiAdvisor.with_idempotency` 改为按 `digest([scope, request])` 校验，同 key 不同请求返回 409 `operation_conflict`；`idempotency` 表新增 `fingerprint` 列（schema v15；历史行 NULL 时兼容重放），与 control-plane `bot_operations` 的 fingerprint 语义对齐。测试：advisor 333、integrations 45（skip 2）、scripts 9、prompt-studio 127 全绿；ruff/pyright 通过。

- [x] **T30 · 发布 gui 0.1.7 并强制 0.1.7**（2026-12-04 完成）：修复 0.1.6 更新检查 SSL 失败后，`gui/pyproject.toml` 的 `project.version` 与 `[tool.gui.release] min_supported` 同时升到 0.1.7；旧客户端收到 426 后经「打开下载页」手动安装一次，新客户端恢复正常自更新。advisor 代码不变，但需部署/重启以读取新的 `min_supported`。

- [x] **T29 · 修复打包客户端更新检查的 SSL 证书校验失败**（2026-12-04 完成）：0.1.6 打包形态拉取 GitHub `latest.json` 报 `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate`，原因是 PyInstaller 目标机没有 Python CA bundle。`gui/src/gui/api.py` 改为用 `truststore` 走系统信任库（macOS Keychain / Windows 证书库，覆盖企业代理根证书），`certifi` 兜底；两个平台构建显式收集 `certifi` 数据。测试：`test_api` 新增 SSL 上下文校验，gui 145 个测试与 integrations 全绿。

- [x] **T28 · 强制升级手动兜底始终可打开下载页**（2026-12-04 完成）：强制对话框在未拿到 manifest `notes_url`（如开发形态或 GitHub 不可达）时回退到 GitHub Releases 页，避免「打开下载页」被禁用、只剩「退出」。仅改 `gui/src/gui/app.py` 的兜底 URL 与测试，不改变 426 硬门与对话框不可关闭语义。

- [x] **T27 · docs 目录分层：contracts / plans / 核心文档**（2026-12-04 完成）：`docs/` 根目录仅保留核心文档 `ARCHITECTURE`、`DEPLOYMENT`、`DOMAIN_MODEL_V2`、`LOCAL_TESTING`、`PROD_MODEL_SWITCH`、`REQUIREMENTS`、`STATE_MACHINES`、`SERVICE_STATE_MACHINES_V2`；`CONTRACT_*` 移入 `docs/contracts/`；其余（BOT_DIALOGUE、INCIDENT_*、LOGGING、OAUTH_CALLBACK_PUBLIC_EXPOSURE、OPENCODE_SERVE_RESUME_VERIFICATION、OPENOBSERVE_GUIDE、PROMPT_STUDIO*、WINDOWS_MIC_MUTE_RESEARCH 等）移入 `docs/plans/`；已同步更新全仓相对链接与代码/脚本中的路径引用。

- [x] **T26 · docs 计划文档归位 `docs/plans`**（2026-12-04 完成）：按会参谋标准流程，把被 TODO task 引用的任务方案/设计稿移入 `docs/plans/`：`FEISHU_RICH_TEXT_REPLY`、`GUI_AUTO_UPDATE`、`LLM_GATEWAY_PERFORMANCE_MEASUREMENT`、`OPENCODE_MEETING_SESSION`、`STT_SHUTDOWN_HANDSHAKE`、`NSDP_OWNER_RELEASE_CACHE`；`DEPLOYMENT`/`STATE_MACHINES` 作为长期 living 文档留在 `docs/`；已同步更新 TODO、docs、llm-gateway 等处的相对链接。

- [x] **T25 · GUI 自动版本检查与升级（推荐 + 强制）**（2026-12-04 立项并实现，待真机与生产验收）：GUI 客户端检查 GitHub Releases 上的新版本并自更新；推荐升级由用户选时机，强制升级由 advisor 校验 `X-Client-Version`、拒绝低于 `min_supported` 的客户端硬保证；macOS 构建改用稳定自签证书，升级后保留 TCC 授权。已完成 A–E 全部实现与 F1–F3/F5 自动化验证；F4 真机（macOS 自更新、Windows 三步替换）待执行。决策、方案、任务拆解见 [GUI_AUTO_UPDATE.md](docs/plans/GUI_AUTO_UPDATE.md)。

- [x] **T22 · 官网接入桌面客户端下载**（2026-12-05 实现，待生产部署验收）：[下载统计方案](docs/plans/DOWNLOAD_STATS.md)。官网下载区从 GitHub Releases 的最新稳定版读取 macOS arm64 ZIP / Windows x64 EXE 直链，按钮默认回退到 release 页面；展示当前版本，某个平台资产缺失时该平台回退，不猜测文件名。
- [x] **T23 · 官网接入客户端累计下载次数**（2026-12-05 实现，待生产部署验收）：[下载统计方案](docs/plans/DOWNLOAD_STATS.md)。官网服务器用只读 GitHub PAT 每 5 分钟拉取 `isaachan/meetingadvisor-client` 的 stable releases，同一份响应汇总 macOS ZIP / Windows EXE 的 `download_count` 并选出最新稳定版；结果写入 `stats/downloads.json`，排除 `latest.json`、源码包和 prerelease。计数是资产下载次数而非独立用户；旧仓已删 release 不可恢复，从 `gui-v0.1.0` 起累计。
- [x] **T24 · 官网接入会参谋累计运行数据**（2026-12-04 实现，待生产部署验收）：[公开统计方案](docs/plans/PUBLIC_STATS.md)。Prod advisor 新增只读 `/public-stats`（仅官网 IP allowlist），官网服务器每 30 分钟拉取并展示参与会议、累计辅助时长、提出建议三项聚合值；页面在无数据时保留「—」。
- [x] **T24.1 · 修复官网累计统计历史会话为 0**（2026-12-04）：历史迁移把 `last_audio_at` 回填为 `started_at`，导致只按 `last_audio_at > started_at` 过滤时历史会议全被排除。改为同时接受 `sources.acked_sequence > 0` 作为历史音频证据；连接过但未确认音频的静默会话仍排除。新增回归用例。
- [x] **T24.2 · 官网统计包含 supervisor 会议**（2026-12-04）：生产 89 场已结束会议全部属于两个 supervisor 账号，原排除规则导致官网始终为 0。按用户确认移除 supervisor 过滤，所有有音频的真实会议计入；同步测试与隐私口径文档。T39 后按 session 模式过滤：历史 false 仍保留，新 true 排除，名单变更不改变统计。

- [x] **T20 · 日志平台（OpenObserve + Vector）（2026-12-01 立项并实现；已在本机 Linux 容器用真实 Vector 0.63 / OpenObserve v1.2 预演通过（`scripts/logs-rehearsal.sh`，修正了 5 个只会在 prod 暴露的问题）；手册见 [LOGGING.md](docs/plans/LOGGING.md)；待生产验收：离线安装 + §4.5 走查）**：同机新增两个单二进制 systemd 单元 `meeting-logs@openobserve|vector`（脚本 `scripts/logs-up.sh` / `logs-down.sh` / `logs-run.sh`，独立于 `prod-up/down` 的应用发布周期）：Vector 采集 `data/prod/logs/*.log`，OpenObserve 单机本地盘、保留 **60 天**、经 nginx `/logs/`（`ZO_BASE_URI`）访问；logrotate（daily / 14 天 / copytruncate）。六个服务日志改为 **JSON 行**（字段 `@timestamp level service logger message session_id … exception version commit`），用 contextvar 在线程/任务入口注入 `session_id`，约 120 处现有日志语句不改。运维台新增「**下载会话日志**」：按 `session_id`（兜底 `str_match(message)`）拉取该会话在全部服务的日志 + transcript/timings + **时间窗内 warning/error 级别的其他日志**（`?window=1` 附带时间窗全部日志）打成 zip。已确认：服务器资源够用；子路径访问若有问题退路为独立 server 块或 SSH 转发；**服务器不能访问 GitHub Release**——二进制在笔记本下载后 scp 到 `data/prod/dist/`，下载/安装流程写入手册 `docs/plans/LOGGING.md`。子任务已全部落地（commit 8ba6363 / 3ad1d54 / 7d6121b / 2e6c839）：T1 六模块 `jsonlog.py` + parity 测试；T2 会话关联注入点（supervisor/ingest/model_backend/gateway/bot 线程入口绑定，message 文本 `s-<32hex>` 兜底）；T3 `scripts/logs-up.sh`/`logs-down.sh`/`logs-run.sh`、`meeting-logs@` 单元、`scripts/logs/vector.toml`、logrotate、nginx `/logs/`；T4 admin-site `openobserve.py`+`logbundle.py`+`/api/sessions/<id>/logs.zip`+按钮+日志页 JSON 渲染（新增 admin-site 节点页签）；T5 文档。模块版本：advisor 0.1.5、bot 0.1.3、auth 0.1.4、stt-server 0.1.1、llm-gateway 0.1.3、admin-site 0.1.3。可选项见 T21。

- [ ] **T21 · 日志平台可选项（2026-12-01 立项，本期不做）**：OpenObserve 告警 → 飞书群机器人 webhook（ERROR 突增、`model job failed`、工作时段 10 分钟无日志入库）；仪表盘与保存视图；运维台「附带时间窗全部日志」勾选框；独立 ingestion token、TLS；nginx/journald 日志采集；recorder/gui/prompt-studio 日志接入；`session_id` secondary index。

- [ ] **T19 · 复杂重叠场次／旧数据的 VC 精确映射**（2026-11-25 立项，T39 已完成并存相关部分）：T39 已将 VC 绑定复核改为场次证据与模式作用域，支持同场跨账号日历／事件引用共享真实 VC，观察者以 owner 在会与场次时间消歧。缺少排期锚点的历史数据、无法唯一证明的复杂重叠场次仍保守返回 unknown；未来确需权威 VC 与 occurrence 映射时继续处理。参见 [T39 方案](docs/plans/SUPERVISOR_SESSION_ISOLATION.md)。

- [x] **T18 · CI 收尾：plan-C 质量门禁转绿**（2026-11-25 立项并完成，run 45547864447 全绿）：plan-C 的 `module quality` 自引入起长期红，本轮修复：CI 环境（[quality.yml](.github/workflows/quality.yml) gui 装 libEGL 等系统库、integration 装 `./gui`）、recorder 跨平台 pyright + dev 补 numpy、advisor/stt-server 类型错误、gui smoke 缺系统库时跳过、stt-server 测试 WS 服务任务强引用（[test_service.py](stt-server/tests/test_service.py) 的 `loop.create_task(main())` 未保存返回值，慢机被 GC 回收 → server.close() → 503 flaky）。17 个 job 全绿（含 integration 3.11/3.14、recorder 3.11/3.14、stt-server 3.14）。**遗留可选项**：recorder 的 `audio/windows_{loopback,mic,mute}.py` 已从 pyright 排除（仅由 Windows 构建流程覆盖），如需类型保障可新增 `windows-latest` 的 pyright 作业。

- [x] **T17 · NSDP release 查询按组织者共享缓存**（2026-11-23 立项并完成，方案与验收见 [NSDP_OWNER_RELEASE_CACHE.md](docs/plans/NSDP_OWNER_RELEASE_CACHE.md)）：gateway 的 `meeting_nsdp_lookup_release` 以组织者为隔离桶、以规范化 release 查询词索引成功结果，跨 advisor session 复用，固定 TTL 60 分钟；命中前复核凭据，凭据变更/删除或 401 使旧结果失效，同键成功查询只执行一次 noam。已补齐 auth/noam/MCP 分段探针；本地 gateway 默认单测运行 83 项（5 项真实模型用例按默认配置跳过），另打开真实模型开关运行集成测试 7 项全部通过。**待生产验收**：新 timings 的命中率、端到端时长及首次约 220 秒工具卡顿归因。

- [x] **T16 · LLM 回答改飞书富文本（reply-md-v1）**（2026-11-22 立项并完成，方案见 [FEISHU_RICH_TEXT_REPLY.md](docs/plans/FEISHU_RICH_TEXT_REPLY.md)）：gateway 接受 `decision-v1|v2`（v2 仅重定义 `reply` 为受限 Markdown）；advisor `--decision-output` 选择版本，outbox `payload.format` 标记 `reply`；bot `bot/src/bot/render.py` 将 Markdown 渲染为飞书 interactive 卡片，`--rich-text`/`BOT_RICH_TEXT` 开关，危险语法清洗、超限/空内容自动回退纯文本；幂等键纳入输出方言。测试：gateway 67、advisor 266、bot 51、集成床 `test_rich_text` 通过。**待真实飞书客户端走查**：卡片观感（是否改 `post`）、链接域名白名单、是否允许多行代码块；当前灰度顺序见 DEPLOYMENT §5。

- [ ] **T15 · OpenCode token usage 可得性验证**（2026-11-19 立项，自性能观测方案移出）：验证 OpenCode HTTP API 的 message/session 是否暴露可验证的 token 计数（半小时级小任务，fake peer + 一次真实会话抽查）。可得则在 gateway `timings` 增记每轮输入/输出/上下文 token，支撑成本与长会话分析；不可得标注 `unavailable`，禁止字符数估算。背景见 [LLM_GATEWAY_PERFORMANCE_MEASUREMENT.md](docs/plans/LLM_GATEWAY_PERFORMANCE_MEASUREMENT.md)。

- [x] **T14 · DEPLOYMENT 服务器 IP 同步**（2026-11-19 立项）：[部署文档](docs/DEPLOYMENT.md) 已同步 Prod `10.112.238.232` 和官网 `10.114.64.190` 的环境信息。

- [ ] **T13 · stt-server FireRedASR2 无标点输出**（2026-11-18 立项）：stt-server 已支持 `sherpa-onnx-fire-red-asr2-zh_en-int8-2026-02-26`（AED 非流式 + silero VAD 切段，仅 `final`，见 [stt-server/README.md](stt-server/README.md)），但该模型输出**无标点**，下游（advisor 会议记录/LLM 决策上下文、字幕展示）断句与阅读体验受损。候选方案：① sherpa-onnx 离线标点模型（CT-Transformer）在 stt-server 内对 final 后处理；② 标点补全挪到 advisor 侧（或随 LLM 决策顺带完成）。需评审选型（精度/CPU 增量）与部署位置；注意 VAD 切段与标点句可能不对齐。

- [x] **T12 · 优先验证飞书会议当前状态查询能力**（2026-11-16 由 [studies/meeting-events](studies/meeting-events/README.md) 完成调研，2026-11-17 SM-08 落地接入）：核实 advisor 能否主动查询指定会议的当前状态（未开始/进行中/已结束）及组织者或小C是否在会，而非依赖可能错过的会议事件；验证 advisor 晚于会议启动、重启后仍可查询，以及所需 API、权限/OAuth scopes、身份与会议实例标识。记录不可查询、查询延迟或会议结束后不可查询时的边界和兜底方案，供后续 session `running ↔ paused` 自动迁移设计使用。结论回链：普通会议无推送事件；采用 [poll_user.py](studies/meeting-events/poll_user.py) 用户身份链路（`list_by_no` 被拒回退 `user_active_meeting`），已实现于 [meeting_observer.py](advisor/src/advisor/meeting_observer.py)——查询失败/人员缺席一律 unknown 不伪造离会（[test_meeting_observer.py](advisor/tests/test_meeting_observer.py)）；剩余现场项（owner 离会后用户身份详情可查性、真实日程会议走查）见 TODO_STATEM_MACHINES SM-08 标注。

- [x] **T11 · advisor/STT 停机握手竞态**（2026-12-02 修复）：`RemoteSttSession` 改为 reader 独占接收，`close()` 发送 `stop` 后等待 reader 按序处理完尾部 `final` 并收到 `stopped`，超时/断连/发送失败返回明确 `StopResult`；ingest 仅在 STT 收尾成功后才 `mark_source_drained` 并回 `stopped`，失败回 `internal` 且不标 drained。方案与验收见 [docs/plans/STT_SHUTDOWN_HANDSHAKE.md](docs/plans/STT_SHUTDOWN_HANDSHAKE.md)、[test_stt_client.py](advisor/tests/test_stt_client.py)、[test_ingest.py](advisor/tests/test_ingest.py)。

- [ ] **T10 · 同一会议复用长期 OpenCode session（待技术验证）**：会议内多次判断复用同一 OpenCode session；先验证多轮上下文与工具结果、并发/取消/重试、重启恢复和长会话压缩，再确定进程隔离与契约迁移。讨论、职责边界和验收要点见 [docs/plans/OPENCODE_MEETING_SESSION.md](docs/plans/OPENCODE_MEETING_SESSION.md)。

- [ ] **T9 · 订阅者实名补全（bot 通讯录回写）（2026-11-13 立项，未实施）**：admin-site 订阅者列当前依赖 advisor 身份目录（CONTRACT_ADVISOR_API v1.4 §9.1），仅授权过/GUI 登录过的用户有实名，纯 IM 小B 显示 open_id。补全路径：bot 收到小B 消息/订阅指令时用 tenant_access_token 调飞书 contact API（`contact/v3/users/{open_id}`）解析 name/email，经 advisor 新内部端点回写身份目录（bot 仍无业务持久状态）。前置：自建应用后台开通 contact 读权限（现 docs/APP_PERMISSIONS_EVENTS.md 已验证清单内没有，需开通并真实验证）；注意 contact 权限的最小化选择与用户可见范围（通讯录可见性范围）限制。

- [x] **T8 · 移除 NSDP `off` 开关及遗留取数路径（2026-11-13 立项，2026-11-25 完成）**：noam 为 advisor 唯一生产取数形态，`off` 档不再提供。落地：advisor `--nsdp` choices 仅留 `noam|stub`；`scripts/local-up.sh` 删 `NSDP_MODE` 开关（固定 `--nsdp noam`）；`integrations/test_bed.py` 默认 `nsdp='stub'`。后续深挖把仅存于单测的 legacy 路径一并删除：`nsdp` 改为必填（无 `None` 判空），移除组织者面 NSDP 硬门、建会预取、`nsdp_hold` 挂起/补取/周期 DM（supervisor `_nsdp_maintenance` 系列）、`NsdpClient`/`StubNsdpClient`/`extract_clues` 及 `store.update_nsdp_material`/`set_nsdp_hold`/`create_session(nsdp_text)`；advisor 的 `NsdpService` 仅保留 NSDP/Jira 重新授权 DM。api 不再接收 `nsdp`；单测用 `tests/fakes.py::MockNsdp` 注入 supervisor。`nsdp_hold` 列/状态字段保留为兼容恒 `false`。注：`--nsdp noam|stub` 行为等价（gateway 受控工具负责实际取数），保留区分仅为部署意图与测试床标识。

- [x] **T7 · NSDP 取数稳定性与策略复核（2026-11-12 立项，2026-11-13 完成 f672e41）**：`noam nsdp info` 全量目录实测 33.7s～>60s（NSDP 后端/VPN 不稳时更糟），无线索会议的入会必走该回退并被 T4 的 fail-closed 拒绝（`nsdp_unavailable`）。已做缓解（0676a44 有线索只跑定向 releases、超时 60s 可配；52f69ef local-up `NSDP_MODE=off` 绕过）。决策与落地（2026-11-13）：① 采纳降级——nsdp_unavailable 不再拒绝入会，无材料建会 + supervisor 首个维护周期自动补取，token 验活移至首次取数（401→hold），契约 v1.2a 修订；② NsdpClient 成功结果 per-(token,clues) TTL 缓存 10 分钟（失败不缓存），有线索只跑定向 releases；③ 入会不再撞 nsdp_unavailable，话术问题随降级自然消失。测试 115→118 + bot 33→35 + e2e 适配。

- [x] **T6 · bot 慢指令改「立即回执 + 异步处理」（2026-11-12 立项，2026-11-13 完成 12fea26）**：入会含 NSDP 取数可近 40s+，bot 顺序 worker 期间阻塞后续消息（审批/其他指令排队），且长沉默诱发用户重发。改法：慢指令（入会先行）立即回「正在处理…」，advisor 调用挪后台线程，完成后主动发结果消息（发消息能力已有，outbox 同款）。协议面无约束（长连接接入无回复时限），属自身架构/UX 改进。范围集中在 `bot/service.py` 指令分发；注意幂等键（message_id 派生）与乱序回复（异步结果 vs 用户后续指令）的交互。

- [ ] **T6 · ASR 模型效率对比 benchmark（2026-11-12 立项，未实施）**：对已下载的多个 ASR 模型建统一效率评测 scaffold，两轮执行——R1 本机（macOS laptop）、R2 远程 Ubuntu server。指标：RTF、流式首字/尾字时延、模型加载时长、峰值内存、CPU 占用（server 侧含 GPU 如有）、并发退化、长会话稳定性；固定音频集与同一 harness 两轮一致，产出跨机对比报告。选址倾向 `asr-bench/` 独立模块（自带 venv/pyproject），与 `stt-server/` 只共享模型文件不共享代码；测试方案文字稿已对齐，随实施落盘为该模块 README/DESIGN。

- [ ] **T5 · gui 客户端（2026-11-12 立项，设计评审稿见 [gui/DESIGN.md](gui/DESIGN.md)）**：recorder 的图形分发形态——零参数采集上行 + 自动发现活跃会话。用户流程：飞书发「入会」→ 打开 GUI（首次：输服务器地址 + 链接登录）→ 单会话主页连接 → 状态监视 → 干净断开。已对齐决策：advisor 新增 `/gui/*` HTTPS 端点（第三对外入口，经现有反代）；链接登录走云端 device-flow，GUI 只持 device_token（设备凭据，user token 不出云，红线不破；登录兼完成日历授权托管）；PySide6 + 同进程 import recorder（TCC 权限归 GUI 一次授权，SCK helper 子进程不变）；主窗口为单会话连接监视器；意外返回多个会话时拒绝任意选择；采集中关窗=隐藏继续（无托盘）；非目标：GUI 入会/结束会议（仍走 bot）。**进展（2026-11-12）：G1–G5 完成**——契约回写（ADVISOR_API v1.2 §8 / AUTH v1.2 发现式登录 + `/authorize/status` / DEPLOYMENT v0.5 第三入口）；auth 实现（discovery 采纳 user_info 落 state，单测 39→48）；advisor GUI 面（`gui_devices` 表 schema v3 哈希存储、login/start·poll 一次性 device_code、sessions 含 recorder_command_args、draining 置 null、logout 幂等，单测 99→111）；gui 模块（无 Qt 核心 config/api/login/sessions + PySide6 壳设置/登录/单会话主页 + capture.py 复用 recorder 库 + 关窗隐藏继续 + 会话消失自动停，26+6 测试）；集成床 GUI e2e（真 advisor/auth 进程：登录→发现→推流→drained→排空→登出 401，integrations 16→17）。本地栈：local-up.sh 装 gui、LOCAL_TESTING.md §3a + schema v3 重置提示。**待办：G6a 命令行形态真实环境验收（用户登录/真会议）、G6b 打包 .app、G7 Windows。**

- [x] **T4 · NSDP 组织者 token 通道（2026-11-11 立项并完成）**：场景（已对齐）——NSDP token 仅属于组织者（小A）、仅用于 advisor 听会决策取数，与小A/小B 对话问答无关，小B 全程无感；组织者面全部指令前置硬门（无 token → 409 `authorization_required` NSDP 变体 + 一次性提交链接，每条指令都回新链接）；建会时 advisor 经 noam 子进程按材料线索（版本号/平台码）取版本计划入材料（兼作 token 隐式验活，NSDP 不可达 fail-closed 拒绝入会）；会中 401 → 删凭据 + `nsdp_hold` 挂起该会话全部模型决策 + outbox 周期 DM 小A（默认 5 分钟一条），重新提交后自动恢复。实现：auth v1.1（CONTRACT_AUTH §8：`/token-submissions/start`、HTTPS 表单 `/nsdp/submit`、`?provider=nsdp` 读、invalidate；state 一次性 10min、提交不验活、token 不进 IM/不回显）；advisor（`nsdp.py`、api 门 + prefetch、supervisor hold/nag/resume、schema v2 `sessions.nsdp_hold`）；bot（provider 话术）；test_bed `nsdp='stub'` 模式 + e2e `test_m1_s6_nsdp.py`。单测 auth 39 / advisor 99 / bot 33、integrations 16 全绿。

- [ ] **T3 · Jira OAuth 接入（2026-11-11 立项）**：jira.nioint.com 实测为 Jira DC 9.12.13（≥9.11，原生 OAuth 2.0 授权码 + PKCE，无需 oauth2-proxy/OAuth 1.0a）。前置：Jira 平台管理员注册 OAuth client（⚙️ 管理 → 应用 → OAuth 2.0；redirect URI 精确指向 auth 节点 HTTPS 回调；scopes 只读）。范围：auth 凭据记录加 jira provider（DC OAuth 无 refresh_token，不复用单飞刷新语义，过期 → 重发授权链接）；advisor/bot 复用 NSDP token 方案的凭据管道与授权提示（NSDP 先行，方案对齐中）；使用点以 `JIRA_URL`/`JIRA_TOKEN` 注入。

- [ ] **T2 · 闲聊/自由问答（待需求评审）**：与 v1 非目标（消息不进模型上下文）冲突；若要做需 REQUIREMENTS 变更评审（谁可聊、上下文边界、成本）。

- [x] **T1 · `会议列表` 指令（2026-11-11 立项并完成）**：小A 对 bot 发「会议列表」，bot 经 advisor 用其已授权的日历 token 列出近期会议（含 9 位会议号、时间、是否组织者、是否进行中），供直接复制入会。规则式实现，不进 LLM，不进入会议模型上下文。范围：advisor 新增 `GET /meetings`（复用 FeishuCalendarValidator 读日历），bot 新增指令解析与格式化回复。
