> **v2.26（2026-12-22，T81）**：新增 §8.7 桌面通知流 `GET /gui/notifications`（Bearer device_token，additive）：从 `outbox` reply 事实行与 `bot_notifications` 动态投影 owner 自己的通知，服务端统一渲染纯文本，游标分页 + 60s 过期不弹 / 10 分钟保留窗口。仅 owner 设备；旧客户端忽略新端点。详见 [desktop-notify/SERVER](../plans/desktop-notify/SERVER.md)。

> **v2.25（2026-12-21，T77）**：新增互斥手动/自动激活模式及 §14 自动上线控制面。会话来源 `activation=manual|auto`，GUI/owner 状态/Admin 响应追加该字段；自动建会（含显式重开）须先证明在会并绑定目标 VC，直接 `running`。有未结束会话禁止修改模式；自动模式禁用全部 supervisor 用户能力。默认手动，历史数据回填 manual；schema v18。客户端自动会话支持本机在会时退避重连及本地提示，多设备限制见 T77 known issue。

> **v2.24（2026-12-18，T75）**：日历 session 创建返回 phase=waiting、recorder_command_args=null、waiting_deadline_at（权威排期结束+30分钟）。可靠绑定目标会议后才 running；GET /gui/sessions 仅 running 返回采集参数。waiting 不接受新订阅，可取消、恢复与查询；错误/未知观测不激活。

> **T39 / v2.16（2026-12-07）实施契约**：使用模式取代账号角色决定 session 归属。新增 `POST /supervisor/sessions` 与 `GET /supervisor/sessions?owner_open_id=...`，请求、凭据门和 session 响应沿用 §2／§3，新增 boolean `is_supervisor_session`。普通 `/sessions` 创建及 owner 列表仅正常模式，不再回退 supervisor 授权。专用创建先验 enabled 名单（失败 409 `not_supervisor`），再验证日历邀请或即时在会证明；即使 owner 是组织者也不跳过名单。模式不能由普通请求字段指定。正常实例唯一及人员 claims 保留；supervisor 按 owner+实例独立唯一、不占正常 claims、不支持订阅（409 `subscription_not_supported`）。GUI 返回全部本人会话，多候选沿用现有行为；owner 可查看和结束撤权前会话。响应、通知及 outbox 带模式；统计只含 false，迁移历史全部 false。详细规则与旧条款差异见 [T39 方案](../plans/SUPERVISOR_SESSION_ISOLATION.md)。下文历史版本描述中“小C fallback／单人单会话／VC 全局唯一”由本条取代。

# Advisor 内部 API 契约（bot ↔ advisor）

> **v2.23（2026-12-12，T68）**：`GET /meetings` 每场追加 `advisor_phase`（`running|paused|draining|null`，仅正常模式会话）：按会话实例键优先、`meeting_no + occurrence start_ts` 回退匹配当前场次。Bot 用它在会议列表隐藏未上线会议的「订阅」入口，避免点击后才报 `not_found`。忽略该字段的消费端不受影响。

> **v2.22（2026-12-12，T64）**：授权中心改为返回 `authorize_url`、`jira_manage_url`、`nsdp_manage_url`；后两项是独立且绑定 provider 的凭据页面链接。主动签发接口新增必填 provider，缺 Jira 与会中重新授权也签发对应 provider 页面。详见 §13 与 CONTRACT_AUTH §10。

> **v2.21（2026-12-12，T63）**：新增 Bot 交付接口，详见下方 §13；`GET /subscriptions` 的每项追加 `instance_key`、`owner_open_id`、`owner_name`，供列表订阅态和 E 负责人展示；`GET /sessions/{id}/status` 的订阅者追加可空 `subscriber_name`。姓名读取失败回退 ID，不改变审批权限、订阅状态或会话过滤。

> **v2.20（2026-12-11，T60）**：`GET /subscriptions?subscriber_open_id=...`（§7.0）只返回未结束会话上的订阅。会话 `ended` 后订阅行保留为历史数据但不再返回；`draining` 会话中的订阅仍视为现行（列出且可退订）。见 [INCIDENT_2026-12-11](../plans/INCIDENT_2026-12-11_my-subscriptions-lists-ended-sessions.md)。

> **v2.19（2026-12-11，T57）**：`authorization_required` 的凭据项不再返回一次性 `submit_url`，改为 `manage_url`（合并凭据管理页，10 分钟内有效、可重复提交）。入会缺 Jira 由 advisor 签发 manage 链接；会中 NSDP/Jira 401 的重新授权 DM 也改用同一页面。见 [CONTRACT_AUTH v1.13 §10](CONTRACT_AUTH.md)。

> **v2.18（2026-12-11）**：解析主日历改为按 `type=primary && role=owner` 且未删除选择调用者自己的主日历，并分页读取日历列表（`page_size=1000`，按 `has_more`/`page_token` 翻页，设页数上限），不受日历总数与排序影响。新增错误码 `calendar_not_found`：未找到调用者自己的主日历（确定性账号状态，不触发即时会议 VC 兜底）。见 [INCIDENT_2026-12-10](../plans/INCIDENT_2026-12-10_calendar-primary-not-on-first-page.md)。

> **v2.17（2026-12-08）**：普通和 Supervisor 入会（新建或复用）只检查飞书 OAuth 和 Jira PAT。NSDP token 可选，缺失不进入 `missing_credentials`；会中缺少 NSDP token 不触发授权通知，已有凭据被 NSDP 拒绝（401）时仍按原规则通知。本条更新下文 v1.6／v2.10 的入会规则。

> **v2.15（2026-12-05）**：幂等键绑定请求指纹（修复 review #1）——advisor 现在的 `idempotency` 记录 `digest([接口/路径参数, 请求体])`；同 `X-Idempotency-Key` 同请求照旧重放，同 key 不同请求改为 409 `operation_conflict`，不再把前一个响应错发。schema v15 新增 `idempotency.fingerprint`（历史行 NULL 时兼容重放）。语义与 §11 `bot_operations` 的 fingerprint 校验对齐。
> **v2.14（2026-12-04）**：新增 §12 官网公开统计 `GET /public-stats`（additive）：只返回四个聚合值，由生产 nginx 仅放行官网服务器 IP；官网服务器定时拉取后静态发布，见 [PUBLIC_STATS](../plans/PUBLIC_STATS.md)。
> **v2.13（2026-12-03）**：§3.1 `GET /sessions` 每项新增 `instance_key`（即会话的 `meeting_instance_key`，additive）：bot 用它与 `GET /meetings` 的场次 `instance_key` 精确匹配"已入会"场次，在会议列表对已入会场次展示「停止会参谋」按钮。忽略该字段的消费端不受影响。advisor/bot 同仓同步。
>
> **v2.12（2026-11-29）**：§2 支持**即时会议（无日历事件）**。日历解析返回 `meeting_not_found` 或 `outside_window` 时，advisor 用 owner 的 user token 调 VC `user_active_meeting` + 会议详情兜底；只有 VC 证明会议进行中且调用者**在会**并满足准入（VC 主持人，或 admin 名单 enabled 且当前在会的 supervisor）才建会。需要 `vc:meeting.meetingevent:read`，旧 token 缺 scope 返回 `authorization_required`（intent=`instant:<会议号>`）。即时会议绑定 `event_calendar_id=adhoc`、`event=<vc_meeting_id>`、`meeting_instance_key="{meeting_no}|adhoc/{vc_meeting_id}|{vc_start_unix}"`，材料为空；§2 响应新增 `meeting_kind: calendar|instant`；新增错误码 `not_in_meeting`。见 [REQUIREMENTS v0.6](../REQUIREMENTS.md) / [STATE_MACHINES v2.2](../STATE_MACHINES.md)。
>
> **v2.11（2026-11-25）**：§1.1/§2 实例唯一性改为**只约束未结束会话**——`ended` 后可在本场日历时间窗内重新 `POST /sessions`，新建独立 session（新 session_id/令牌/claim，不继承旧订阅与材料）。draining 期间返回新错误码 `instance_draining`（提示稍后重试）；`instance_ended` 不再由建会路径产生，仅保留码位兼容。schema v12 对应把实例键与 VC id 唯一索引改为非 ended 的 partial unique。见 [STATE_MACHINES v2.1 §1.4](../STATE_MACHINES.md)。
>
> **v2.10（2026-11-25）**：移除 advisor 内遗留的 NSDP 取数路径——组织者面 NSDP token 硬门、建会预取、会话内 `nsdp_hold` 挂起/补取/周期 DM 全部删除；实际 NSDP 查询只在 gateway 受控工具按需执行。保留的是入会凭据检查（v1.6：飞书/NSDP/Jira 均已提交）与 gateway 工具报告 `nsdp_authorization_required`/`jira_authorization_required` 时经 outbox 给组织者的重新授权 DM。`nsdp_hold` 字段继续以 `false` 输出以兼容旧消费端，但不再被写入或参与调度。
>
> **v2.9（2026-11-22）**：§7.1 outbox `payload` 新增 `format: text|markdown`（additive）：模型回答 `reply` 为 `markdown`（`reply-md-v1`，见 [FEISHU_RICH_TEXT_REPLY](../plans/FEISHU_RICH_TEXT_REPLY.md)），审批/过期通知仍为 `text`。bot 按该字段决定是否渲染飞书富文本；忽略该字段的消费端按纯文本处理即可。advisor/bot 同仓同步。
>
> **v2.8（2026-11-20）**：§1.1 `claim_conflict` 可附 `conflicting_title`；§4.1 新申请响应新增 `subscriber_display`（user_id → 姓名 → open_id）；§5–§7 审批同意、拒绝、过期及撤销通知以 `subscription_notice` 进入 IM outbox（additive，advisor/bot 同仓同步）。
>
> **v2.7（2026-11-19）**：§9.7 新增会话任务耗时导出 `GET /admin/sessions/{id}/timings`（每任务阶段 timings 明细，gateway 阶段 + advisor 衔接点，additive，仅 admin-site 使用；指标定义见 [LLM_GATEWAY_PERFORMANCE_MEASUREMENT](../plans/LLM_GATEWAY_PERFORMANCE_MEASUREMENT.md)）。同批非契约变更：gateway 任务响应新增 `finished_at`、`timings` 字段扩展（advisor 侧消费，不经本契约面）。
>
> **v2.6（2026-11-19）**：§2 小C 邀请名单语义扩展——邀请名单 = user 直接参与人 ∪ **受邀 chat（群组）参与人的群成员**。直接命中失败后，advisor 按场经专用接口 `GET /calendars/{id}/events/{event_id}/attendees/{attendee_id}/chat_members`（ attendee_id 为 attendees 接口返回的 `chat_*`）分页展开群成员匹配调用者身份；组织者路径与直接命中路径不发起该调用（沿用 v2.5 懒调用）。修复小C 是受邀群组成员却报 `not_invited`。失败语义：飞书侧确定性拒绝（调用者不在群内/参与人列表不可见）视为该群不构成邀请证明；传输/认证故障与分页截断 fail-closed 为 `auth_unavailable`。响应结构不变（additive）。调研：studies/calendar-group-attendee（live 验证待补）。
>
> **v2.5（2026-11-18）**：§2 小C 邀请名单数据源修正——飞书 events 列表 API 不返回 `attendees[]`，advisor 在非组织者路径按场经 attendees 专用接口拉取（`GET /calendars/{id}/events/{event_id}/attendees`，实例 id、分页、removed/非 user 类型剔除；失败 fail-closed 为 `auth_unavailable`）；组织者路径不增加调用。修复 supervisor 明明在参会人列表却报 `not_invited`。响应结构不变（additive）。
>
> **v2.4（2026-11-18）**：§2/§3.0 occurrence 解析支持循环日程——飞书 events 列表返回系列 master（时间=第一场）与例外场而非展开场次，advisor 本地展开 RRULE 并按场次归并/绑定（实例 id `<uid>_<start>`）；同系列条目不再触发 `meeting_ambiguous`，循环会不再从会议列表消失。语义见 §2 新条目，响应结构不变（additive）。
>
> **v2.3（2026-11-18）**：§9.6 新增会话文字记录导出 `GET /admin/sessions/{id}/transcript`（human + LLM 回答合并时间线，additive，仅 admin-site 使用）。
>
> **v2.0（2026-11-16，SM-01）**：状态机 v2 落契约——会话 phase `recording→running` 更名并新增 `paused`（语义见 [STATE_MACHINES](../STATE_MACHINES.md) v2）；会话按**会议实例唯一**（`meeting_instance_key`），新增单人单占位；订阅新增 `expired`/`subscriber_cancelled`/`owner_revoked`、`requested` 可撤回、`owner_revoked` 后可重申；新增 §9.3/§9.4 supervisor（小C）名单配置面；§1.1 新增错误码；§8.3 GUI 面新增 `paused` 展示。不兼容变更（phase 更名、订阅语义）， advisor/bot/admin-site/gui 同仓同步切换（§10）。
>
> **v1.6（2026-11-14）**：`POST /sessions` 入会前检查组织者飞书 OAuth、NSDP token、Jira PAT；缺失时一次返回所有缺失项及链接，bot 转发组织者，完成后重发入会。仅入会设此门，NSDP/Jira 在会中查询失败不暂停其他判断；不在建会时预取数据。飞书 token 可复用 GUI 授权；NSDP/Jira 在入会时仅检查是否已提交，使用时才验证。凭据服务不可用则拒绝入会。以下早期版本中相反的入会规则以本条为准。
>
> **v1.5（2026-11-14）**：不在建会时预取 NSDP。gateway 的受控查询工具报告授权缺失或失效时，经 outbox 通知组织者；会议其余判断继续。`nsdp_hold` 为兼容保留字段，正常运行会清除旧 hold。

状态：v1 于 2026-11-10 冻结（阶段 0.3）；**v1.1（2026-11-11）** 新增 NSDP 组织者凭据门（`authorization_required` 增加 `provider`/`submit_url` 变体与 `nsdp_unavailable`；组织者面全部指令前置该门；`GET /sessions/{id}/status` 响应新增 `nsdp_hold`）。**v1.2（2026-11-12）** 新增 §8 GUI 面（`/gui/login/start`·`/gui/login/poll`·`/gui/sessions`·`/gui/logout` + devices 表；经 HTTPS 反代对 laptop GUI 暴露，成为第三个对外入口，见 DEPLOYMENT §2）；**v1.2a（2026-11-13，T7）** NSDP 取数降级语义：`nsdp_unavailable` 不再拒绝入会（见 §1.1）。**v1.3（2026-11-13）** 新增 §9 运维面（admin-site：全量会话列表 + 手工停止）；**v1.4（2026-11-13）** §9.1 响应扩展身份目录与订阅列表（`owner_name`/`owner_email`/`subscriptions[]`，依赖 CONTRACT_AUTH v1.3）。服务端为 `advisor`（会话域 + 一次性操作），客户端为 `bot`（§1–§7）、`gui`（§8）与 `admin-site`（§9）。变更需 bump API 版本并同步两侧实现与测试。上游设计：[ARCHITECTURE](../ARCHITECTURE.md) D4/D6、[gui/DESIGN](https://github.com/isaachan/meetingadvisor-client/blob/main/gui/DESIGN.md)；outbox 语义沿用旧 advisor（channel=`local`/`im`、uuid 幂等、uncertain 人工裁决）。

## 1. 传输与通用约定

- HTTP/1.1 JSON，`http://127.0.0.1:8380`，仅 localhost（v1 无认证，受信边界内；拆机部署时补服务间认证）。
- 所有 POST 必须携带 `X-Idempotency-Key`（bot 以 `uuid5(NAMESPACE_URL, message_id + ":" + action)` 派生）：同 key 同请求（接口、路径参数、请求体一致）→ 重放原响应，不重复执行；同 key 不同请求 → 409 `operation_conflict`（语义沿用 llm-gateway `request_id`，v2.15 起 advisor 以请求指纹强制校验）。
- 请求者身份以字段显式携带（`owner_open_id` / `subscriber_open_id`，bot 从 IM 事件获得），v1 信任 bot。
- 通用错误体：`{"error": {"code": "...", "message": "..."}}`；HTTP 状态仅作粗分类（400 bad_message / 404 not_found / 409 state / 500 internal）。

### 1.1 错误码总表

| code | 场景 | bot 行为 |
|---|---|---|
| `bad_message` | 字段非法/缺失 | 回用户"指令格式有误" |
| `operation_conflict`（v2.15） | 同一 `X-Idempotency-Key` 被复用于不同请求（接口/路径参数/请求体不一致）；属客户端 bug，正常重试不会触发 | 不应出现在用户可见路径；按内部错误提示稍后重试 |
| `not_found` | 会话/订阅请求不存在；或订阅目标会议未命中 | 回用户"未找到该会议或会议已结束" |
| `authorization_required` | 组织者凭据缺失/失效。飞书变体附 `authorize_url`；凭据变体（jira/nsdp）附 `provider` + `manage_url`（对应 provider 的独立页面，见 CONTRACT_AUTH §10）。即时会议兜底时若旧 token 缺 VC scope，intent 为 `instant:<会议号>` | 把授权链接/凭据管理链接转发给小A |
| `meeting_not_found` | 日历中无此会议，或该会议号无可解析场次（循环系列已结束/该场被删除）；即时会议兜底也未找到调用者正在参加的同号 VC 会议 | 告知原因，并提示即时会议需先进入会议再发送「入会 会议号」 |
| `calendar_not_found`（v2.18） | 未找到调用者自己的主日历（日历列表无 `type=primary && role=owner` 且未删除的条目） | 告知无法读取会议列表，请确认飞书日历可正常打开后重试 |
| `not_organizer` | 正常模式下调用者非日历组织者／即时会议主持人 | 告知原因 |
| `not_in_meeting`（v2.12） | 即时会议中调用者是合资格 supervisor，但当前不在该 VC 会议中 | 告知“即时会议需要先进入会议，再开启会参谋” |
| `outside_window` | 当前不在会议时间窗内；若即时会议兜底也未能证明会议进行中，保留此码 | 告知原因 |
| `auth_unavailable` | 飞书/凭据服务不可达（fail-closed） | 提示稍后重试 |
| `nsdp_unavailable` | NSDP/noam 不可达（**v1.2a 起入会不再触发**：降级建会，见 §1.1；码位保留供后续使用） | 提示"NSDP 服务暂时不可用，稍后再试" |
| `session_ended` / `session_draining` | 会话已结束/排空中，操作被拒 | 告知原因 |
| `session_paused` | 会话 paused（owner 离会）暂停辅助中；仅 ingest 面使用（CONTRACT_RECORDER_STREAM v1.1），API 面以 `phase` 字段表达 | 告知原因（暂停中，owner 回会后恢复） |
| `not_owner` | 操作者不是该会话/订阅的 owner | 回答"只有会话 owner 可以…" |
| `meeting_ambiguous`（v2） | 同会议号有多个**独立**场次同时覆盖当前时间窗（循环系列已按 occurrence 归并解析，同系列 master+例外场不算多场次），无法消歧；即时会议兜底时同号存在多个进行中的 VC 会议 | 请用户稍后在目标场次时间窗内重试 |
| `subscription_not_supported`（T39） | 目标是 supervisor session，不支持订阅 | 引导订阅正常会议 |
| `session_claimed`（v2） | 该实例已有**他人**的非 ended 会话（先到先得，归属不可转移） | 告知"该会议已由他人启动会参谋" |
| `instance_draining`（v2.11） | 该实例的会话正在 draining，尚不可重开 | 告知"该场会议正在结束中，请稍后再试" |
| `instance_ended`（v2，v2.11 起不再产生） | 历史错误码：该实例已有 ended 会话不可复建；现保留仅兼容旧消费端 | 新部署不应出现；如出现按"可重新入会"话术处理 |
| `claim_conflict`（v2） | 申请人在其他非 ended 会话已有归属（owner 或订阅，requested 也算占位）；或 owner 申请订阅自己的会话。错误体可附 `conflicting_title`（当前占用会议标题；无占用则为 null） | 带会议名称提示先结束/退出；无标题时使用通用提示 |
| `not_supervisor`（v2） | 专用 supervisor 创建入口未通过 enabled 名单授权 | 告知"仅组织者或管理员授权的参会者可启动" |
| `not_invited`（v2） | 名单内小C 但不在该场日历邀请名单（也非组织者）；即时会议请使用 `not_in_meeting` | 告知原因 |
| `identity_unresolved`（v2） | supervisor 名单配置时身份无法唯一解析（§9.4） | 面向 admin 显示，不转发用户 |
| `invalid_state` | 状态机非法迁移（含对 `expired` 行审批、终态订阅行 decide 等） | 按 §6.6 对应话术回复 |
| `internal` | 服务端内部错误 | 提示稍后重试 |

**NSDP 门（v1.1，已于 v2.10 移除）**：以下为历史描述，当前实现以 v2.10 为准。组织者面全部指令（入会/会议列表/状态/结束会议/审批/组织者撤销）在执行前要求该 open_id 已有 NSDP token；无/失效 → 409 `authorization_required`（NSDP 变体），bot 每次都回新提交链接（被动持续提醒）。订阅面（小B 的申请/取消）**不经过**该门。会话进行中 token 失效：监督器置 `nsdp_hold=1`（挂起该会话全部模型决策），经 outbox 向小A 周期性 DM 新提交链接（默认 5 分钟一条）；重新提交成功后自动恢复。NSDP 数据由 advisor 侧取（noam 子进程，token 仅存在于子进程环境），以 `kind:"nsdp"` 材料文档进入模型上下文。**v1.2a（2026-11-13，T7）**：NSDP 取数不可达（超时/后端故障）**不再拒绝入会**——降级为无 NSDP 材料建会，监督器首个维护周期起自动补取（成功即入材料，401 即挂起并提醒）；token 隐式验活由建会时点移至该首次取数。取数侧对同一 token 短 TTL 缓存（默认 10 分钟），避免连续建会重复跑全量 `nsdp info`。

## 2. `POST /sessions` —— 入会（S1）

必需凭据缺失返回 409 `authorization_required`，`error.missing_credentials` 按 `feishu`、`jira` 顺序列出缺失项；飞书项含 `authorize_url`，Jira 项含 `manage_url`（凭据管理页，10 分钟内有效、可重复提交）。兼容旧客户端，首项同时复制到 `error` 顶层。链接仅发会话负责人，不含 token。检查先于新建或复用会话，Supervisor 入会同样适用。NSDP 不参与入会检查；NSDP/Jira 提交本身不验活，失效在实际查询时报告。

```json
{"owner_open_id": "ou_A", "meeting_ref": {"no": "123456789", "password": ""},
 "mic_enabled": false}
```

成功（201）：

```json
{"session_id": "s-3f9c", "meeting_no": "123456789", "title": "周会",
  "phase": "waiting", "meeting_kind": "calendar",
  "meeting_instance_key": "123456789|cal_x/evt_y|1762801200",
  "started_at": "2026-11-10T14:00:00+08:00",
  "waiting_deadline_at": 1762806600,
  "recorder_command_args": null}
```

即时会议的 `meeting_kind` 为 `instant`，`title` 取 VC 会议主题（缺失时 `即时会议`），`meeting_instance_key` 形如 `123456789|adhoc/<vc_meeting_id>|1762801200`，`recorder_command_args.event` 为 `adhoc/<vc_meeting_id>`；不读取日历描述/文档，材料为空。

- 即时会议兜底（v2.12）：仅当日历解析返回 `meeting_not_found` / `outside_window` 时触发；advisor 用 owner 的 user token 调 `GET /open-apis/vc/v1/bots/user_active_meeting` 找本人正在参加的同号会议，再调 `GET /open-apis/vc/v1/meetings/{meeting_id}?with_participants=true` 确认 `status=2`（进行中）。所需 scope 为 `vc:meeting.meetingevent:read`；旧 token 无此 scope → `authorization_required`（intent=`instant:<会议号>`），其余 VC 查询失败 fail-closed；VC 未证明“进行中 + 本人在会”时保留原日历错误（通常是 `outside_window`）。
- 即时会议准入（T39）：普通 `/sessions` 仅 VC 主持人；专用 supervisor 路径必须名单 enabled 且本人在 active participant 列表（status=2），即使本人是主持人仍需名单。其余即时会议解析、scope 与凭据规则不变。
- 正常准入链（T39）：凭据门 → 解析具体 occurrence／既有即时会议兜底 → 组织者／主持人资格 → 正常实例与人员占位 → 创建 false 模式、写 controller claim → 铸流令牌并启动通用引擎。无 supervisor fallback；普通请求附带模式字段不能放宽准入。缺少可靠实例标识时先解析当前场次再决定复用。
- 循环日程解析（v2.4，2026-11-18 小A daily 会 bug）：飞书 events 列表 API 返回系列 master（`<uid>_0`，start/end=**第一场**）与例外场（`<uid>_<original_time>`，`is_exception`/`recurring_event_id`），不展开场次且不限查询窗（anchor 语义）。advisor 本地展开 RRULE 子集（FREQ=DAILY/WEEKLY/MONTHLY/YEARLY + INTERVAL/COUNT/UNTIL/BYDAY(周)/BYMONTHDAY(月)），同系列条目归并：例外场按原槽位覆盖、取消的例外场=删除该场；"此日程及后续"拆分出的同号系列各自展开。绑定 occurrence 实例 id `<uid>_<start>`（对齐 legacy 方案 B materials.py 的实例规则）——同系列每场各占独立 `meeting_instance_key`，与 STATE_MACHINES §0 每场一会对齐。不支持的 RRULE（如 `FREQ=MONTHLY;BYDAY=2TU`）回退按第一场绑定（修复前行为）。
- 小C 邀请名单数据源（v2.5，2026-11-18 supervisor 误报 not_invited bug）：events 列表 API **不返回** `attendees[]`；准入需命中邀请名单（非组织者）时，advisor 按绑定场次实例 id 调用 attendees 专用接口拉取真实名单（removed 与非 user 类型不参与匹配），组织者路径不发起该调用；拉取失败 fail-closed 为 `auth_unavailable`。
- 邀请名单含受邀群组成员（v2.6，2026-11-19 小C 群邀误报 not_invited bug）：attendees 名单中的 chat（群组）类型参与人（`attendee_id=chat_*`）同样构成邀请证明。user 直接命中失败且存在 chat 参与人时，advisor 以调用者本人 token 按场分页拉取 chat_members（≤20 页×100，removed 成员剔除，user_id/open_id/union_id 多键匹配）——该接口仅对**在群内**的调用者开放，恰与"受邀群组成员"场景自洽。飞书侧确定性拒绝（不在群内/参与人列表不可见，如 194001/194000）= 该群不构成证明、继续其余群；传输/认证故障与页数截断 fail-closed 为 `auth_unavailable`（截断只可能漏掉真命中）。组织者路径与 user 直接命中路径不发起该调用。
- v2 提醒义务（bot 话术层，SM-12 落实）：日历创建回复“等待确认入会”，确认绑定后通知开始服务；首次 running 后才起算 900 秒无音频，waiting 不使用该计时。
- 凭据缺失/失效（409）：

```json
{"error": {"code": "authorization_required", "message": "user token missing/expired"},
 "authorize_url": "https://<域名>/oauth/start?state=…"}
```

  小A/小C 完成授权后重发入会指令（state 已绑定意图，auth 侧可提示续接）。
- 拒绝码全集：`authorization_required` / `meeting_not_found` / `calendar_not_found` / `meeting_ambiguous` / `not_organizer` / `not_supervisor` / `not_invited` / `not_in_meeting` / `outside_window` / `session_claimed` / `instance_draining` / `claim_conflict`（`instance_ended` 保留兼容、不再产生）。
- 幂等与并发：同一 owner 对同一实例的 waiting/running/paused 会话重试 → 返回既有会话（`existing:true`，不重建、令牌不换）；同一日历事件改期后再入会 → 复用本人同模式的 waiting/running/paused 会话并把实例键更新为新场次（新键已被同作用域未结束会话占用时保留原键）；draining 重试 → `instance_draining`；已 ended 后再发入会（新 message_id/幂等键）→ 新建会话。并发双人抢占同一实例 → 事务级唯一约束，后到者 `session_claimed`；同 key 重放 → 原响应。

### 2.1 `POST /supervisor/sessions` —— 显式 supervisor 上线（T39）

请求结构与 `/sessions` 相同；服务端先校验 owner 的 enabled 名单，然后复用凭据门、日历邀请／群组证明与时间窗或即时在会证明。普通入会失败不会调用此入口。响应固定 `is_supervisor_session: true`（普通入口为 false），同 owner、同实例或同事件绑定（含改期）复用 waiting/running/paused，不与其他 owner 或正常会话互相复用，draining 返回 instance_draining，ended 后可新建。正常会话、其他 owner 的 supervisor 会话不占该名额；不写正常 claims，不支持订阅。

`GET /supervisor/sessions?owner_open_id=...` 返回本人未结束 supervisor 会话，与 §3.1 相同结构；撤权后仍可查看。结束复用 §3.3，按 session_id 与 owner 校验，不要求当前仍在名单。

模式是服务端创建路径决定的 boolean，不是账号属性。创建、状态、列表、GUI、运维、outbox、生命周期事件及 `authorization.notice` 均携带 `is_supervisor_session`。Bot 专用动作 supervisor_join／supervisor_end 在持久化指纹中与普通动作分离；技术幂等重放保留原模式，不能用同 key 更换动作；专用入口不能重放没有指纹的历史缓存（operation_conflict），普通历史请求保留兼容。Bot 的 `end` 与 `supervisor_end` 都校验目标会话模式（不匹配返回 409 `invalid_state`）；按 session ID＋owner 结束会话的通用接口（§3.3）继续共享，不区分模式。

## 3. 会话查询与结束

### 3.0 `GET /meetings?owner_open_id=ou_A` —— `会议列表` 指令的数据源（T1）

```json
{"now": 1762800000, "meetings": [{"meeting_no": "123456789", "title": "周会",
  "start_ts": 1762801200, "end_ts": 1762804800,
  "is_organizer": true, "in_progress": false,
  "advisor_phase": "running"}]}
```

- 时间窗：[now−30min, now+7d]，按 start 升序，至多 10 条；`meeting_no` 取自事件 `vchat.meeting_url`，无视频链接的事件为 `null`。循环日程按展开后的 occurrence 列出（v2.4，master 的第一场时间不再直接作为列表时间）。
- `advisor_phase`（v2.23）：当前场次正常模式会参谋会话的 phase，`waiting` 等待绑定且不可订阅，`running`/`paused` 可订阅，`draining` 正在停止，`null` 表示尚未开启；Supervisor 会话不计入。匹配优先用 `instance_key`，跨账号事件 id 不同时回退到 `meeting_no + start_ts`。
- 凭据缺失/失效 → 409 `authorization_required`（附 `authorize_url`，intent=`list:meetings`），与入会同门。
- 只读，不建会话、不进模型上下文。

### 3.1 `GET /sessions?owner_open_id=ou_A` —— 正常模式 `状态` 数据源

只返回本人正常模式的未结束会话；supervisor 使用 §2.1 独立查询。

```json
{"sessions": [{"session_id": "s-3f9c", "meeting_no": "123456789", "title": "周会",
  "phase": "running", "instance_key": "123456789|cal_x/evt_y|1762801200",
  "started_at": "…", "idle_timeout_s": 900}]}
```

只返回 waiting/running/paused/draining 会话（v2：全部非 ended，按 started_at 倒序；"最近一场未结束会话" = 首元素）。`instance_key`（v2.13）为会话绑定的 `meeting_instance_key`，与 `GET /meetings` 场次的 `instance_key` 同构，bot 据此把会话对应到日历场次（即时会议 `adhoc/…` 不会出现在会议列表中）。

### 3.2 `GET /sessions/{id}/status?owner_open_id=ou_A`

```json
{"session_id": "s-3f9c", "phase": "running", "started_at": "…",
 "sources": [{"source": "loopback", "connected": true, "acked_sequence": 5183, "drained": false},
             {"source": "mic", "connected": false, "acked_sequence": 0, "drained": false}],
 "model": {"pending_jobs": 1, "inflight_jobs": 1, "decisions": 12},
 "subscriptions": [{"request_no": 7, "subscriber_open_id": "ou_B", "state": "approved"}],
 "material_present": true}
```

### 3.3 `POST /sessions/{id}/end` —— `结束会议`（S5）

```json
{"owner_open_id": "ou_A"}
```

成功（200）：`{"session_id": "s-3f9c", "phase": "draining"}`。会话（waiting、running 或 paused）进入 draining：在途输入/模型任务/待发回答在**绝对排空截止**（STATE_MACHINES §1.3）内落定后自动置 ended。已 ended 再调 → 幂等返回 `{"phase": "ended"}`。非 owner → `not_owner`（日历组织者不是 owner 时同样 `not_owner`）。

## 4. 订阅申请（S3.1–S3.2）

### 4.1 `POST /subscription-requests`

目标解析仅限正常模式；显式 supervisor session_id 返回 409 `subscription_not_supported`，不产生 claim、审批卡片或投递。

```json
{"subscriber_open_id": "ou_B", "meeting_no": "123456789"}
```

成功（201）：

```json
{"request_no": 7, "session_id": "s-3f9c", "state": "requested",
  "approval_deadline_at": 1762801800.0,
  "owner_open_id": "ou_A", "title": "周会", "meeting_no": "123456789",
  "subscriber_display": "kai.han"}
```

- 会议号解析到唯一实例的 `running`/`paused` 会话才受理（v2：**paused 也受理**，已定 2026-11-16）；未命中 / draining / ended → `not_found`（bot 回"未找到该会议或会议已结束"）。
- 申请人在任何**非 ended** 会话已有归属（owner/订阅，`requested` 也算占位）→ `claim_conflict`（STATE_MACHINES §3.1）。
- `request_no`（即 #rN）**全局唯一**、单调递增，advisor 分配；`approval_deadline_at`（Unix 秒）为持久化审批截止，到期未决自动 `expired`。
- 审批请求随申请创建写入独立 `bot_notifications` 队列，由 Bot claim 后投递；离线积压 pending，未知结果保留 uncertain，见 §11。
- 新申请响应附 `subscriber_display`：飞书 `user_id` 优先，缺失时用姓名，最后回退 `subscriber_open_id`；仅供审批通知显示。已存在申请的幂等响应不含该字段。
- `title` / `meeting_no`（v2.10，2026-11-25）：供 bot 审批通知展示会议归属；`meeting_no` 恒为请求中的 9 位会议号。

## 5. 审批与撤销（S3.3–S3.5）

### 5.1 `POST /subscription-requests/{request_no}/decide`

```json
{"owner_open_id": "ou_A", "decision": "approve" | "deny"}
```

成功（200）：`{"request_no": 7, "state": "approved" | "denied"}`。

- 仅 `requested` 可 decide；重复 decide（含各终态行）幂等返回当前状态；**对 `expired` 行 decide → `invalid_state`**（逾期审批不得复活，重申请走新行）；非该会话 owner → `not_owner`。
- `approve` 生效口径：**从下一条决策起**该收件人进入 fan-out 集合（仅前向，不回溯）。
- 实际从 `requested` 决定为 `approved` / `denied` 时，同事务为申请人生成一条 `subscription_notice` IM 通知；重复 decide 不重复通知。

### 5.2 `POST /subscriptions/{request_no}/revoke`

调用者必须是**会话 owner 或该订阅的 subscriber 本人**（二选一字段：`owner_open_id` / `subscriber_open_id`）。v2 按调用者与当前状态落不同终态：

| 调用者 | 当前状态 | 结果 | 语义 |
|---|---|---|---|
| subscriber 本人 | `requested` | `subscriber_cancelled` | **撤回申请**（v2 新增）：释放占位，可再申请新行 |
| subscriber 本人 | `approved` | `subscriber_cancelled` | 退订：取消该收件人 pending IM，释放占位 |
| owner | `approved` | `owner_revoked` | 撤销：即时止血（取消 pending IM），释放占位；**可重新申请**（新行重审） |
| owner | `requested` | `invalid_state`（409） | owner 对未审批行应使用 decide |
| 其他组合 | 非 `requested`/`approved` | `invalid_state`（409） | 终态行幂等回显见下 |

- 终态行重复 revoke → `200 {request_no, state: <当前终态>}`（幂等回显，含旧 `revoked` 历史行）。
- 撤销/退订即刻止血：该收件人 pending 的 IM 行置 `cancelled`，后续决策不再 fan-out；已 `sent`/`uncertain` 不追回。
- owner 撤销时取消尚未发送的批准提醒，并为申请人生成撤销通知；本人退订时取消尚未发送的批准提醒。

## 6. 与 REQUIREMENTS S3 边界的逐条对应

| S3 边界 | 契约落点 |
|---|---|
| 仅前向，不回溯 | §5.1 approve 只影响后续决策的 fan-out 集合 |
| 小B 只收回答，非字幕/录音 | outbox 行仅 `kind=reply` 的 IM 投递（§7） |
| 小B 消息不进听会模型上下文 | Bot 对话 context 独立；订阅面不写听会上下文 |
| 审批请求与结果可靠通知 | §4.1／§11 独立持久队列，不参与回答收尾 |
| 已批准分发走 outbox，可靠 | §7 pending/result 状态机 |
| approved 再申请幂等 | §6.1 |
| denied / expired / subscriber_cancelled / owner_revoked 再申请 | §6.2/§6.3 一律新行新 request_no、重新审批 |
| ended 拒新订阅 | §4.1 draining/ended → not_found |

### 6.1 approved 再申请（幂等提示，不新建）

```json
{"subscriber_open_id": "ou_B", "meeting_no": "123456789"}
→ 200 {"request_no": 7, "state": "approved", "existing": true}
```

### 6.2 denied / expired / subscriber_cancelled 再申请（新建审批）

```json
→ 201 {"request_no": 12, "state": "requested",
        "previous": {"request_no": 7, "state": "denied"}}
```

### 6.3 owner_revoked 再申请（v2：允许，推翻 v1 终态拒绝）

```json
→ 201 {"request_no": 13, "state": "requested",
        "previous": {"request_no": 7, "state": "owner_revoked"}}
```

v1 中「revoked 终态再申请 → 409」作废（已定 2026-11-16）；旧 `revoked` 历史行同样可再申请。bot 不再使用"该订阅已被组织者撤销（不可再申请）"话术。

### 6.4 审批超时（v2 新增）

`requested` 行到期未决 → 系统 `expired` 并释放占位，同时为申请人生成一条 `subscription_notice` IM 通知；逾期的 decide 返回 `invalid_state`，subscriber 重新申请即可。

## 7. outbox 拉取与回写（通知面）

### 7.0 `GET /subscriptions?subscriber_open_id=ou_B` —— 参会者查询自己的订阅

```json
{"subscriptions": [{"request_no": 7, "session_id": "s-3f9c", "meeting_no": "123456789",
  "title": "周会", "state": "approved"}]}
```

（T1 新增：供 bot 的「取消订阅 [会议号]」指令定位订阅。）

只返回**未结束会话**上的订阅（v2.20）：会话 `ended` 后订阅行保留为历史数据（状态不迁移）但不再出现在本响应；`draining` 会话中的订阅仍返回。`state` 仍可能是 `requested`/`approved` 或终态；是否「现行」由调用方结合 `state` 与会话是否结束判断，本接口已保证不含 `ended` 会话。

### 7.1 `GET /outbox/pending?limit=10&owner_open_id=ou_A`

```json
{"rows": [{"uuid": "u-1a2b", "kind": "reply", "channel": "im",
  "recipient_open_id": "ou_A", "session_id": "s-3f9c",
  "title": "周会", "meeting_no": "123456789",
  "payload": {"text": "**结论**：建议补充预算数据…", "format": "markdown"},
  "created_at": "…", "attempts": 0}]}
```

- 只返回 `channel=im` 且 `state=pending` 的行（`local` 行是决策事实来源，不经传输）；按 created_at 升序、limit 上限 50。
- 行种类包括模型回答 `reply` 与审批结果/过期提醒 `subscription_notice`；后者不包含字幕或录音。
- `title` / `meeting_no`（v2.10，2026-11-25）：行内携带会议标题与 9 位会议号（即用户入会/订阅时输入的编号），供 bot 投递时让接收者辨识会议归属；`meeting_no` 恒非空，`title` 可能为空串。
- `payload.format` 为 `text | markdown`（v2.9，2026-11-22）：`kind=reply` 恒为 `markdown`，内容遵循 `reply-md-v1`（见 [FEISHU_RICH_TEXT_REPLY.md](../plans/FEISHU_RICH_TEXT_REPLY.md)）；其余行恒为 `text`。消费端可忽略该字段按纯文本处理。
- `owner_open_id` 可选：缺省返回全部 owner 的待发行（bot 单实例拉全量）。

### 7.2 `POST /outbox/{uuid}/result`

```json
{"status": "sent" | "uncertain", "error": "…", "message_id": "om_…"}
```

- `sent`：pending→sent；`uncertain`（超时/未知结果）：pending→uncertain，人工裁决后经运维面终定（沿用旧语义）；非 pending 状态收到重复结果 → 幂等忽略（200）。
- 发送侧幂等：bot 用 `uuid5(NAMESPACE_URL, outbox_uuid)` 作为飞书回复 uuid，重复发送被飞书去重。

## 8. GUI 面（v1.2，gui ↔ advisor）

服务 GUI 客户端（`gui`）的登录与会话发现。与 §1–§7 的差异：**经 TLS 反代对外暴露**（`https://<域名>/gui/*` → `127.0.0.1:8380`，受信网络内 GUI 可达），鉴权用 **device_token**（设备凭据，非用户 OAuth 凭据；身份与登录时序见 CONTRACT_AUTH v1.2 与 [gui/DESIGN](https://github.com/isaachan/meetingadvisor-client/blob/main/gui/DESIGN.md) §4）。错误体沿用通用格式；本节专属错误码不进 §1.1 总表。

### 8.1 `POST /gui/login/start` —— 生成登录链接

```json
{}
```

→ 201：

```json
{"login_url": "https://accounts.feishu.cn/open-apis/authen/v1/authorize?…",
 "device_code": "dc-…", "expires_at": "2026-11-12T15:10:00+08:00"}
```

- advisor 调 auth `POST /authorize/start`（`{"open_id": null, "intent": "gui:login"}`，discovery 变体），`login_url` 即返回的 `authorize_url`；本地生成随机一次性 `device_code`（TTL 10 min）并映射到 auth state。
- auth 不可达 → 409 `auth_unavailable`。

### 8.2 `GET /gui/login/poll?device_code=…` —— 轮询登录结果

```json
{"status": "pending"}
```

完成时：

```json
{"status": "completed", "device_token": "dt-…",
 "user": {"open_id": "ou_A", "name": "Kai Han", "email": "kai.han@nio.com"}}
```

- advisor 内部轮询 auth `GET /authorize/status?state=`；completed 时铸造 `device_token`（`dt-` 前缀 + ≥32B urlsafe 随机），devices 表落 `sha256(token)`、`open_id`、`created_at`、`last_seen_at`，**只返回一次**（重复 poll 同 device_code → 已核销，404）。
- 防冒领：领 token 需同时持有 `device_code`（仅 GUI）与完成 OAuth 的 `state`（仅登录链路）。
- 错误：404 `unknown_device`（不存在/已核销）/ 410 `expired`（TTL 过期）。

### 8.3 `GET /gui/sessions` —— 活跃会话发现（Bearer）

T39：返回全部本人未结束会话，包含两种模式；新增 boolean `is_supervisor_session`。现有单 session 客户端多候选时阻止新采集并停止当前采集，不静默优先正常会话，不变更版本门或要求升级。

请求头 `Authorization: Bearer dt-…` → 200：

```json
{"user": {"open_id": "ou_A", "name": "Kai Han", "email": "kai.han@nio.com"},
 "sessions": [{"session_id": "s-3f9c", "meeting_no": "123456789", "title": "周会",
   "phase": "running", "started_at": "…",
   "recorder_command_args": {"session": "s-3f9c", "event": "cal_x/evt_y",
     "url": "ws://server:8400/ingest", "token": "st-xxx", "mic": false}}]}
```

- 会话集（v2）：该 open_id 名下全部**非 ended** 会话，按 `started_at` 倒序——`waiting`（参数 null，等待目标会议绑定）；`running`（含完整 `recorder_command_args`，可启动采集）；`paused`（`recorder_command_args` 为 `null`，GUI 展示"owner 离会暂停中"，**不自动重开**，恢复 running 后用户手动重新开始采集）；`draining`（`null`，仅展示）。args 组装复用建会逻辑（§2），白名单与 CONTRACT_RECORDER_STREAM 附录 A 一致。
- 鉴权：device_token 未知/不匹配 → 401 `bad_token`（GUI 引导重新登录）。
- 红线：**响应不得含任何用户 OAuth 凭据**；流令牌 `st-xxx` 本就要下发 laptop 内存（仅由已登录客户端读取，不进入 Bot 卡片，见 §8.5）。

### 8.4 `POST /gui/logout` —— 注销设备（Bearer）

→ 200 `{"ok": true}`：删除 devices 表对应行，幂等（不存在的 token 同样 200）。

### 8.5 客户端版本门（v2.15，advisor ↔ gui）

所有 `/gui/*` 请求带 `X-Client-Version: X.Y.Z`（缺省或无法解析按 `0.0.0`）。advisor 以启动参数 `--gui-min-supported <X.Y.Z>`（或环境变量 `GUI_MIN_SUPPORTED`）配置最低支持版本；未配置或为空则不校验（本地与 `integrations/` 测试床默认不加门）。该值由部署方独立维护，advisor 不读取客户端仓库文件；非空但不是 `X.Y.Z` 时 advisor 启动即失败（fail-fast）。

低于 `min_supported` 的请求在进入业务逻辑前被拒绝，错误体沿用通用格式并附 `min_supported`：

```json
{"error": {"code": "upgrade_required",
           "message": "client version 0.1.5 is below minimum 0.1.6",
           "min_supported": "0.1.6"}}
```

- HTTP 状态 `426 Upgrade Required`，响应体至少含 `error` 与 `min_supported`；适用于 `/gui/login/start`、`/gui/login/poll`、`/gui/sessions`、`/gui/logout`、`/gui/notifications`。
- ingest（CONTRACT_RECORDER_STREAM）不设版本门，`device_token` 不因版本门吊销；进行中的采集不中断。
- 版本门自行回复并记录，不走通用 `ApiError` 路径。每个进程内按 `client_version` 去重：首次拒绝记一条 WARNING（路径、`client_version`、`min_supported`），之后降为 DEBUG，避免低版本客户端持续轮询刷屏。

### 8.6 风险与边界（固化）

| 项 | 评估 | 处置 |
|---|---|---|
| device_token 被盗 = 可领该用户活跃会话的流令牌 | 与 ingest 明文 ws 同级受信面 | v1 受信网络接受；公网前补设备绑定/短 TTL/服务端吊销面 |
| `/gui/sessions` 携流令牌过 HTTPS | 与 bot IM 下发命令同级 | 接受并记录（本表） |
| device_token 无 TTL | 长期有效 | 手动退出/服务端清理即失效；公网前补 |
| 版本头为客户端自报 | 可伪造以绕过强制 | 面向内部受信客户端，防呆不防篡改；公网前结合设备绑定/吊销 |

### 8.7 `GET /gui/notifications` —— 桌面通知流（v2.26，Bearer）

服务 owner 的桌面客户端在会议中展示模型 reply 与关键状态通知；飞书 bot 消息仍是持久记录。只读、尽力展示（无 ack/重投状态机），旧客户端无感。

请求头 `Authorization: Bearer dt-…`、`X-Client-Version: X.Y.Z`。查询参数：

- `after`（可选）：上次响应最后一条的 `cursor` 原值（不透明字符串）；缺省为首次拉取。格式非法 → 400 `bad_message`。
- `limit`（可选）：1–100 整数，默认 50；非法/越界 → 400 `bad_message`。

→ 200：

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

响应字段：

- `id`：事件唯一 id（`bot_notifications.uuid` 或 reply 的 `outbox.uuid`）；客户端按此去重。
- `kind`：`reply`、`session.waiting|running|paused|draining|ended`、`auto_online.created|switched|switch_failed`、`authorization.notice`、`session.binding_mismatch`、`subscription.requested|approved|denied|owner_revoked|expired`、`operation.succeeded|failed|authorization_required`。
- `category`：`reply | status | notice | subscription | operation`。映射：`reply`→reply；`session.*`（含 `session.binding_mismatch`）→status；`auto_online.*`、`authorization.notice`→notice；`subscription.*`→subscription；`operation.*`→operation。
- `title` / `meeting_no` / `session_id`：关联会议信息，可空。
- `text`：服务端渲染后的最终显示纯文本（保留换行）；reply 的 restricted Markdown 由服务端降级为纯文本；超过 4000 字符截断并加 `…`。客户端原样展示，不做 Markdown 解析或文案拼接。
- `created_at`：事件产生 Unix 秒（浮点）。
- `popup`：服务端判断的可弹窗标志（见下）；客户端仍可叠加本地“暂停弹出”开关。
- `cursor`：该事件的不透明游标；`next_cursor` 为本页最后一条的游标，空结果回显请求的 `after`（首次为空则 `null`）。

投影来源与过滤：

- reply：`outbox` 中 `kind='reply' AND channel='local'` 且会话 `owner_open_id` 等于设备 open_id 的行；`id=outbox.uuid`，`created_at=created_ns/1e9`。
- 通知：`bot_notifications` 中 `recipient` 等于设备 open_id、`state != 'cancelled'`，且 `session_id IS NULL` 或对应会话 `owner_open_id` 等于该 open_id。天然排除发给订阅者的通知。
- 合并后按 `(created_at_ns, id)` 升序，`after` 之后严格更大；保证分页不重不漏。

时效与 `popup`：

- 首次（无 `after`）：只返回 `created_at >= now - 60s`。
- 带 `after`：只返回 `created_at >= now - 600s` 且大于游标的事件；更早事件丢弃（不返回）。
- `popup`：`reply` 为 `(会话当前 phase == 'running') AND (age <= 60s)`；`session.*`（含 `session.binding_mismatch`）、`auto_online.*`、`authorization.notice` 为 `(age <= 60s)`；`subscription.*`、`operation.*` 恒为 `false`。
- 超过 60s 的事件仍可返回（`popup=false`）供客户端静默进历史；对应会话已结束不影响返回。

日志与安全：

- 与 `/gui/sessions` 同级受信 HTTPS + device_token 边界；本节专属错误码不进 §1.1 总表（401 `bad_token`、400 `bad_message`、426 `upgrade_required`）。
- 响应不得含任何用户 OAuth 凭据或流令牌。
- 端点加入 quiet 日志路径（不逐次 INFO，避免 5–10s 轮询噪声）。

## 9. 运维面（v1.3，admin-site ↔ advisor）

服务运维工具 `admin-site`（v1 无登录，仅 localhost 受信边界内可达）。与 §1 同端口、同无认证；**不经过 NSDP 门、不校验 owner**（运维动作，非用户动作）。

### 9.1 `GET /admin/sessions` —— 全量会话列表（含 ended 与身份/订阅）

返回两种模式全部历史，含 boolean `is_supervisor_session`；运维界面按模式筛选，不复用正式业务过滤。

```json
{"sessions": [{"session_id": "s-3f9c", "owner_open_id": "ou_A", "owner_name": "Kai Han",
  "owner_email": "kai.han@nio.com", "meeting_no": "123456789", "title": "周会",
  "phase": "running", "started_at": 1762800000.0, "ended_at": null, "nsdp_hold": false,
  "subscriptions": [{"request_no": 7, "subscriber_open_id": "ou_B", "state": "approved",
    "subscriber_name": "Bob Li", "subscriber_email": "bob@nio.com"}]}]}
```

- 全部 owner、全部 phase（recording/draining/ended），按 `started_at` 倒序，至多 500 条；`started_at`/`ended_at` 为 Unix 秒（`ended_at` 未结束为 `null`）；`subscriptions` 为该会话全部订阅行（按 request_no 升序，含 requested/approved/denied/revoked 全状态）。
- **身份目录（v1.4）**：`owner_name`/`owner_email`/`subscriber_name`/`subscriber_email` 来自 advisor 身份目录表（`users`）；目录缺失项回源 auth `GET /users/{open_id}/profile`（CONTRACT_AUTH v1.3 §2.4）懒补——授权过的用户即有实名，从未授权者（典型为仅走 IM 的小B）为 `null`，前端回落显示 open_id；auth 不可达时降级为仅 open_id 显示。未知名（null）5 分钟内不重复回源。
- 会话明细复用 §3.2 `/sessions/{id}/status`（该端点本就无 owner 校验）；不新增状态端点。

### 9.2 `POST /admin/sessions/{id}/end` —— 手工停止（进排空）

- 无请求体、无需幂等键（动作天然幂等）；语义与 §3.3 相同（recording→draining，监督器排空后自动 ended）。
- 幂等口径：draining 再调 → 200 `{"phase": "draining"}`；ended 再调 → 200 `{"phase": "ended"}`；不存在 → 404 `not_found`。
- 审计：advisor 记 `admin ending` 日志行（区别于 owner 面的 `session ending`）。

### 9.3 `GET /admin/supervisors` —— supervisor（小C）名单（v2 新增）

```json
{"supervisors": [{"login_name": "kai.han", "open_id": "ou_C",
  "enabled": true, "updated_at": 1762800000.0, "updated_by": "admin"}]}
```

- 返回全部名单行（含禁用与未解析项：`open_id` 为 `null` 即未解析/多解，不参与准入）。
- 名单是**会话 owner 权限面**：admin-site 维持 localhost-only/受信网络边界（REQUIREMENTS 非目标：公网匿名访问）；部署面扩大前必须先加认证。

### 9.4 `POST /admin/supervisors` —— 配置/启停（v2 新增）

```json
{"login_name": "kai.han", "enabled": true}
```

→ 200 `{"login_name": "kai.han", "open_id": "ou_C", "enabled": true, "updated_at": …}`。

- `login_name` 形如 `kai.han`（v2.1）：advisor 先按身份目录（`users` 表，源为 CONTRACT_AUTH v1.7 身份摘要的飞书 `user_id`）精确匹配登录名，未命中再以 `<login_name>@<配置的默认邮箱域>` 兜底；也可直接提交完整邮箱或 `ou_` 开头的 open_id。bare login 解析失败时 advisor 会先对目录中缺 `user_id` 的行做一次 auth profiles 惰性刷新再重试（依赖该用户完成过一次 GUI 登录/飞书授权）。
- 解析失败/多解 → 409 `identity_unresolved`（行保留 `open_id=null`、`enabled=false`；该用户完成一次 GUI 登录/飞书授权进入目录后可重新启用）。**名字缺失/多解一律拒绝启用，不得以展示名作权限主键。**
- 启停/删除幂等；写审计（`updated_by` + 时间戳持久化）。名单移除对已启动 session 的影响：**不追溯**——已建会话不因名单变更终止/迁移（准入只在建会时校验）。
- bot/GUI 不可经任何端点声明 supervisor 身份（本面仅 §9 admin 入口，localhost 边界内）。

### 9.5 `GET/POST /admin/config` —— 运行时配置（v2.2 新增）

`GET` →

```json
{"idle_timeout_s": 900, "default_idle_timeout_s": 900,
 "updated_at": null, "updated_by": null}
```

`POST`（须携带 `X-Idempotency-Key`）：

```json
{"idle_timeout_s": 1200}
```

→ 200 `{"idle_timeout_s": 1200, "default_idle_timeout_s": 900, "updated_at": …, "updated_by": "admin"}`。

- 目前仅 `idle_timeout_s`（无音频排空阈值，STATE_MACHINES §5）一项。值为 **60–86400 的整数秒**；非法值 → 400 `bad_message`。
- 值持久化于 advisor（`app_config` 表，schema v10），重启保留；未写过该键时 `idle_timeout_s` 回显进程默认（`default_idle_timeout_s` 恒为进程默认，用于前端「恢复默认」提示），`updated_at/by` 为 `null`。
- 生效范围与 §9.4 同口径**不追溯**：仅对此后**新建**的会话生效（建会时把当时值持久化进会话行）；已建 running/paused/draining 会话保持建会时的值。bot 建会提醒话术中的「900 秒」为默认业务口径文案，修改本配置不改话术（已知差异）。
- 与 §9 同端口、同无认证、同 localhost/受信网络边界；仅 admin-site 使用。

### 9.6 `GET /admin/sessions/{id}/transcript` —— 文字记录导出（v2.3 新增）

→ 200：

```json
{"session_id": "s-3f9c", "meeting_no": "123456789", "title": "周会",
 "records": [
   {"type": "human", "time": 1762800123.4, "speaker": "本机", "text": "我们过一下预算"},
   {"type": "human", "time": 1762800130.0, "speaker": null, "text": "好的"},
   {"type": "llm", "time": 1762800135.2, "speaker": "LLM", "text": "建议补充预算数据…"}]}
```

- `records` 按 `time` 升序合并两类条目（`time` 为 Unix 秒，无法解析时为 `null`，排末尾）：
  - `type=human`：会话 context 表中的 STT final（人说的话）。`time` 取 caption `end_time`（Unix 毫秒）折秒，缺失依次回退 `event_time` / `received_at`；`speaker` 取 `speaker_name`，缺失回退 `speaker_id`，均无为 `null`（admin-site 渲染为「未识别」；mic 源在 ingest 固定写 speaker_name）。
  - `type=llm`：outbox 中 `kind=reply` 且 `channel=local` 的回答事实行（每条 answer 一行，天然去重 im 投递；owner notice 走 `channel=im` 不在此列）。`speaker` 恒为 `"LLM"`；`time` 取 `created_ns` 折秒。
- 只读运维面：无 NSDP 门、无 owner 校验、无需幂等键；不存在的 session → 404 `not_found`。
- 与 §9 同端口、同无认证、同 localhost/受信网络边界；仅 admin-site 使用（导出 JSON/TXT 文件）。

### 9.7 `GET /admin/sessions/{id}/timings` —— 任务耗时导出（v2.7 新增）

→ 200：

```json
{"session_id": "s-3f9c", "meeting_no": "123456789", "title": "周会",
 "jobs": [
   {"job_id": "j-8f2a", "generation": 3, "state": "succeeded",
    "created_ns": 1762800135000000000,
    "timings": {"request_id": "req-c1a2", "end_to_end_ms": 8123, "advisor_submit_ms": 41,
                "finish_gap_ms": 235, "execution_ms": 7800, "process_start_ms": 950,
                "verify_config_ms": 12, "verify_agent_ms": 8, "verify_mcp_ms": 190,
                "verify_provider_ms": 310, "verify_tool_ms": 9, "session_prepare_ms": 55,
                "prompt_submit_ms": 30, "prompt_visible_ms": 210, "decision_wait_ms": 6012,
                "reply_validate_ms": 3, "tool_calls": [
                  {"tool": "meeting_nsdp_lookup_release", "status": "ok", "ms": 830,
                   "source": "mcp"}],
                "peak_rss_kb": 118000, "process_count": 4}}]}
```

- `jobs` 为该会话全部模型任务行，按 `created_ns` 升序；未到终态或后端无观测（如规则后端）的任务 `timings` 为 `null`。
- `timings` = gateway 阶段数字（`execution_ms`、顺序段、`tool_calls`、资源采样、`failed_stage`/`attempts` 等见 [LLM_GATEWAY_PERFORMANCE_MEASUREMENT](../plans/LLM_GATEWAY_PERFORMANCE_MEASUREMENT.md) §3）+ advisor 衔接点（`end_to_end_ms`、`advisor_submit_ms`、`finish_gap_ms`）+ `request_id`（对账 gateway 结构化日志）。字段可缺省，零值不表示"未测到"。
- 只读运维面：无 NSDP 门、无 owner 校验、无需幂等键；不存在的 session → 404 `not_found`。进行中会话可重复拉取（任务行随执行更新）。
- 隐私边界：仅低基数阶段数字、工具名、状态与终态；不含字幕、prompt、skill 正文、reply 正文或任何凭据。与 §9 同端口、同无认证、同 localhost/受信网络边界；仅 admin-site 使用（导出 JSON 文件）。

## 10. 版本

API v1（响应体保留 `"api": 1` 字段位，首版不强制）；v1.1 NSDP 门；v1.2 GUI 面（§8）；v1.3 运维面（§9）；v1.4 §9.1 身份目录与订阅列表（依赖 CONTRACT_AUTH v1.3）；**v2.0（2026-11-16）状态机 v2**：phase 更名/新增 `paused`、实例唯一建会、单人单占位、订阅新状态与重申/撤回、§9.3/§9.4 supervisor 名单面、GUI §8.3 paused 展示；v2.1（2026-11-17）§9.4 bare login 优先按飞书 `user_id`（CONTRACT_AUTH v1.7）解析，email 兜底保留；**v2.2（2026-11-17）§9.5 运行时配置面：`idle_timeout_s` 运维可配（仅新会话生效）**（additive）；**v2.3（2026-11-18）§9.6 会话文字记录导出面：`GET /admin/sessions/{id}/transcript`（human STT final + LLM 回答，additive）**；**v2.4（2026-11-18）§2/§3.0 循环日程 occurrence 解析：RRULE 本地展开、同系列归并、实例 id `<uid>_<start>` 绑定（additive，响应结构不变）**；**v2.5（2026-11-18）§2 小C 邀请名单按场经 attendees 接口拉取（additive）**；**v2.6（2026-11-19）§2 邀请名单扩展为直接参与人 ∪ 受邀群组成员（chat_members 按场展开，additive）**；**v2.7（2026-11-19）§9.7 会话任务耗时导出面：`GET /admin/sessions/{id}/timings`（gateway 阶段 + advisor 衔接点，additive）**；**v2.8–v2.11（2026-11-20 ~ 2026-11-25）订阅展示/通知补充、NSDP 取数路径移除、实例唯一性改为仅约束未结束会话**；**v2.12（2026-11-29）§2 即时会议（无日历事件）兜底、`meeting_kind`、`not_in_meeting`（additive）**；**v2.14（2026-12-04）§12 官网公开统计 `GET /public-stats`（additive）**；**v2.15（2026-12-04）§8.5 客户端版本门：`X-Client-Version` + `min_supported` → 426 `upgrade_required`（additive）**；**v2.26（2026-12-22）§8.7 桌面通知流 `GET /gui/notifications`（additive）**。不兼容变更递增版本号并同步 bot/advisor/gui/admin-site 侧实现、测试与 `integrations/` 用例；v2.0 为同仓整体切换（单机 `local-up` 一次拉起全部节点），无 v1/v2 双轨窗口。


## 11. Bot 对话控制面（v2.13，2026-11-30）

Bot 独立直连模型，不走 inference gateway。以下内部 API 与既有端点一样只允许可信网络访问；actor 从飞书消息／卡片回调身份绑定，LLM 不能提供 actor。

| 方法／路径 | 输入／输出 |
|---|---|
| POST `/bot/operations` | `{operation_id,actor,action,arguments}`；原子入队，返回 `{operation_id,state}`。同 ID 同内容幂等，换内容 409 `operation_conflict` |
| GET `/bot/operations/pending` | `{operations:[...]}`；每次最多 10 项，同 actor 只暴露最早一项 |
| POST `/bot/operations/{id}/execute` | `{}`；执行或恢复已记录 effect，返回 `{state}` |
| GET `/bot/notifications/pending` | `{notifications:[...]}`；最多 10 项，含 uuid、event_id、recipient、session_id、kind、JSON 字符串 payload、state、created_at |
| POST `/bot/notifications/{uuid}` | `{state,error?,message_id?}`；返回 `{claimed:bool}`，用于发送前 claim 与结果回写 |

操作 action 仅 `join/end/subscribe/approve/deny/revoke/unsubscribe`。参数按 action 白名单校验；不接收任意工具或 endpoint。pending 操作 600 秒未开始且无 effect 时失败为 stale_card。终态 `succeeded/failed/authorization_required`；终态和对应结果通知同事务落盘。授权后通过新操作 ID 重试原目标。

`GET /meetings` 每个可解析日历场次新增 `instance_key`。`POST /sessions` 的 `meeting_ref.instance_key` 可指定所选场次；经当前日历／VC 校验后不一致则 409 `stale_card`。订阅的 `session_id`／`instance_key` 同样可约束目标，旧场次不能误订新 session。

事件包括 `operation.*`、`session.binding_mismatch/paused/running/draining/ended`、`subscription.requested/approved/denied/expired/owner_revoked` 和 `authorization.notice`。payload 是渠道无关业务数据；卡片仅由 Bot 构造。会议号、标题、申请编号均由真实资源提供。入会结果不包含流令牌或 recorder 参数。

通知独立于原回答 outbox：`pending → sending → sent/uncertain`；明确拒收可从 sending 回 pending，至少 5 秒后重试。sending 超过 120 秒未落定则变 uncertain，不盲目重发。claim 采用条件更新，未成功 claim 的发送者不能投递。`sent` 后的来源卡片更新属于尽力展示，不影响通知事实。

schema 14 迁移说明和 Bot 私有 context／卡片数据保留规则见 [BOT_DIALOGUE.md](../plans/BOT_DIALOGUE.md)。

## 12. 官网公开统计（v2.14，2026-12-04）

T39：原有 ended／真实音频条件不变，只增加 `is_supervisor_session=false` 条件；历史全部 false，名单增删不改变统计。

`GET /public-stats` 供官网服务器拉取，不接收参数、无需幂等键。应用层不做身份校验；生产 nginx 仅 `allow 10.114.64.190; deny all;`，其余来源 403。响应：

```json
{"schema":1,"generated_at":"2026-12-04T10:00:00Z","meetings":128,"minutes":6420,"suggestions":386}
```

- `meetings`：已结束且有实际音频证据（`last_audio_at > started_at`，或历史会话 `sources.acked_sequence > 0`）的会话按 `meeting_instance_key` 去重；同场重开只算一场。
- `minutes`：合格会话时长之和，单场上限 12 小时，向下取整为分钟。
- `suggestions`：合格会话中 `kind='reply' AND channel='local'` 的 `COUNT(DISTINCT answer_uuid)`。
- 包含 supervisor 等所有账号的真实会议；不返回 owner、会议号、标题、建议正文或凭据。
- 官网服务器每 30 分钟拉取并原子写入 `stats/stats.json`；失败保留上一份。完整口径与回滚见 [PUBLIC_STATS](../plans/PUBLIC_STATS.md)。


## 13. Bot A–E 交付入口（T63）

- `GET /bot/credentials?open_id=ou_A`：返回 `{"configured":{"feishu":true,"jira":true,"nsdp":false}}`；只含布尔状态，读取 auth §v1.15，不生成页面链接，不通过日历查询推断授权。
- `POST /bot/authorization-center`，JSON `{"open_id":"ou_A"}`：返回相同 `configured`，追加 `authorize_url`、`jira_manage_url` 与 `nsdp_manage_url`。分别打开 OAuth、Jira PAT、NSDP token 独立页面，后两条链接各自绑定 provider，TTL 10 分钟内可重复保存。Bot 直接使用各链接，不再追加 fragment。链接仅用于卡片跳转，不写入模型上下文。
- `POST /credentials/manage-url`，JSON `{"open_id":"ou_A","provider":"jira"}`：返回 `{manage_url}`，只签发指定 provider 页面；provider 必填 `jira|nsdp`，缺失/非法 400 `bad_message`。被动补交错误项仍返回对应 `provider` + `manage_url`。
- 身份缺失／类型非法返回 400 `bad_message`；auth 读取或链接签发不可用返回 409 `auth_unavailable`，不把未知状态当作已开通或缺失。
- 文本缺 OAuth/Jira 时 Bot 回 A；B「继续」重新检查后回 B/D，不自动重放旧操作。NSDP 可选，订阅者也统一通过此 Bot 门；advisor 的会话、订阅权限与幂等操作接口不因展示状态而放宽。
- E 由现有 sessions/status/subscriptions 聚合，每次查询新发卡片。菜单与已展示卡片的状态／下线／退订／审批不要求重新提供 Jira；服务端仍按 owner/subscriber 校验权限。
- T64 需要 auth 0.1.11、advisor 0.1.19、bot 0.1.15、prompt-studio 0.1.11 配套发布。无 DB schema 变更或 token 数据迁移；原合并页链接需重新获取。


### T75：等待绑定与用户选择（v2.24）

日历创建先 waiting；等待期 `recorder_command_args=null`，ingest 返回 `session_waiting`。目标会议已可靠绑定且确认 owner present 后原子进入 running，首次写 `activated_at` 和空闲起点。waiting 纳入实例唯一与 claim，支持查询/取消/重启恢复，不允许新订阅。

`session.binding_mismatch` 仅通知 owner，payload 包含 `session_id/title/meeting_no/meeting_instance_key/is_supervisor_session` 和 `alternatives: [{meeting_id,meeting_no,title}]`。同一状态不重复发；变化后更新持久化证据；飞书查询失败不伪造不一致。Bot 发送前丢弃已激活/结束的旧通知，快照更新不得覆盖更新的用户选择。

`POST /bot/operations` 新增动作（均为可靠操作，原 operation_id 幂等规则不变）：

| action | arguments | 行为 |
|---|---|---|
| keep_waiting | session_id, source_instance_key | 仅 owner 的对应 waiting 场次可操作，继续等待且不延长截止 |
| cancel_waiting | session_id, source_instance_key | 取消未开始采集的上线尝试，draining 后可立即排空 ended |
| switch_waiting | session_id, source_instance_key, meeting_no, vc_meeting_id | 保持源模式，校验目标日历/准入/当前在会与精确 VC 场次；原子结束旧 waiting、新建/取得目标会话并转移 claim |

切换预检或事务失败均保留源 waiting。成功 effect 同事务保存目标 session_id 与 previous_session（session_id/title/meeting_no）；提交后进程中断按 effect 重放，不重新上线已结束的目标。旧卡片不得结束/替换已 running 或场次已改变的源。按钮无需二次确认。自然语言仅在当前未过期快照能唯一定位源与目标时执行；多个候选让用户选择。正常模式失败不自动使用 supervisor；supervisor 切换仍检查当前 grant 和目标准入。

旧客户端会忽略未知 waiting 行，但仅 running 获取采集参数的行为兼容：绑定后仍自动发现/开录；不要求本轮发布客户端。若新版客户端展示 waiting，应显示“等待进入目标会议”并禁用开始采集。等待期间不得缓存音频并在绑定后补传。

`GET /sessions/{id}/status`（v2.24）追加 `meeting_instance_key`、`waiting_deadline_at`、`binding_alternatives`，Bot 的“当前状态”据此恢复等待选择卡片，即使首次通知未送达也可操作。

## 14. 自动上线控制面（v2.25，T77）

- 用户偏好默认手动；只经 Bot 持久化操作修改。`sessions.activation` 由 advisor 写入，不接受调用者指定；历史行均为 `manual`。手动 `POST /sessions` 及 supervisor 用户 API 要求手动模式，失败 `409 manual_mode_required`；自动内部建会和 `restart_auto` 要求自动模式，失败 `409 auto_mode_required`。
- `waiting/running/paused/draining` 任意本人 owner 会话（含 supervisor）阻止修改模式，返回 `409 mode_change_blocked`。同模式重复设置幂等无变更。模式、占位与历史检查和建会插入在同一事务；远端查询在事务外完成。旧卡片、排队操作、直接 API 均不能绕过。
- 自动创建先验证本人组织/主持、账号在会、目标唯一、凭据与日历 occurrence；绑定 `vc_meeting_id` 后直接 `running`。日历读取完整分页，失败/不完整不回退 adhoc。按实例键或 VC ID 任一命中历史 auto 行阻止 watcher 重建（`auto_already_activated`）；manual 历史不阻止。

### 14.1 查询状态

`GET /auto/status?owner_open_id=...`（Bot 内部）返回：

- `auto_online: bool`、`reason: string`、`observed_at: number|null`、`can_change_mode: bool`。
- `sessions[]`：本人未结束会话的 `session_id/meeting_no/title/phase/activation/vc_meeting_id/meeting_instance_key/is_supervisor_session`，不返回流令牌。
- `meetings[]`：已发现会议的 `meeting_no/vc_meeting_id/title/reason/instance_key/can_restart`；只有当前唯一合格目标、无未结束会话且存在自动历史时可显式重新上线，执行时重新验证。
- 原因包括 `client_offline`、`missing_scope`、`authorization_required`、`not_host`、`not_organizer`、`meeting_too_large`、`meeting_ambiguous`、`outside_window`、`presence_unknown`、`calendar_not_resolved`、`auto_already_activated`、`discovering`、`not_in_meeting`、`session_active`、`paused`、`running`；临时错误不写终局分类。
- `GET /meetings` 顶层追加 `auto_online`，每场追加 `auto_reason`，已发现的可重开场次附 `can_restart/vc_meeting_id`。
- `GET /supervisor/meetings?owner_open_id=...` 沿用会议列表返回形状，服务端检查手动模式。所有 supervisor 用户能力在自动模式均拒绝。

### 14.2 Bot 操作与通知

沿用 §11 的 `operation_id/actor/action/arguments`、指纹与持久化效果语义：

| action | arguments | 行为 |
|---|---|---|
| `set_auto_mode` | `{enabled: bool}` | 检查未结束会话后写偏好与审计 |
| `restart_auto` | `{vc_meeting_id, instance_key, meeting_no?}` | 重新分类及证明在会，经内部自动入口创建 running；仅豁免自动历史门禁；目标变化返回 stale_card，同一 operation 不重复建会 |
| `switch_manual_join` | `{meeting_no, password?, instance_key?}` | 检查 D1 后切手动，再执行普通建会；失败不假报上线成功 |

新增 `auto_online.created`、`auto_online.switched`、`auto_online.switch_failed` 通知。创建/切会通知带会议名、会议号、session_id 与「下线」动作，不声称客户端已开始采集。规则 A 切会时，旧会话订阅者仍收到 session.ended。`authorization.notice` 允许无 session_id，按 owner+提供方+时间窗去重，附重新授权链接。

### 14.3 GUI 与 Admin

`GET /gui/sessions` 每项追加 `activation=manual|auto`；旧字段、running 才给采集参数及多会话停采行为不变。缺少 activation 的旧响应按 manual 处理。auto 会话在客户端自动连接偏好启用、本机飞书确认在会且唯一 running 时，可退避自动重连；paused/draining 停传。首次自动连接显示本地已自动上线提示。仅能确认本机飞书在会，不能确认目标会议身份，设备级限制见 T74。

`GET /admin/sessions` 每项追加 `activation/meeting_kind`，顶层追加近期 `auto_online_audit[]`，只读；审计不含 token、会议标题和参会人明细。自动会话属于正常模式，官网统计自然包含。
