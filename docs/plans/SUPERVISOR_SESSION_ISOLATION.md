# Supervisor session 使用模式隔离方案

> 2026-12-07；关联任务：[TODO T39](../../TODO.md)。
> 状态：SS-01～SS-08 已完成开发与本地自动化验收，全部任务独立提交；未部署 Prod／官网，客户端仓库未修改。
> 范围澄清：所谓“可选包”是逻辑聚合的比喻，不要求独立发行、安装或卸载；本期只建设服务端多 session 能力，客户端维持现有单 session 行为，不更新客户端。

## 1. 背景与目标

目前小C（supervisor）作为正常建会规则的特殊分支存在：组织者资格不满足后，再检查 supervisor 名单及参会资格。这使正式业务持续承担“小C怎么办”的额外规则，且小C可能占住正常会议的 session 名额。

Supervisor 的初衷是让获授权的人尽量多参加会议、体验会参谋作为 advisor 的产品表现，并非复制一套组织者和订阅者产品。

本次改造的核心决定：**按 session 使用模式分离，不按账号或人分离。**

目标：

1. 正常会议产品围绕小A（组织者／主持人）与小B（订阅者）设计。
2. Supervisor 成为明确选择、独立授权的可选使用场景，自己的 session 不支持别人订阅。
3. Supervisor session 不占用正常业务的会议名额或人员名额，不计入官网正式业务统计。
4. 服务端允许同一账号同时拥有正常 session 和多个 supervisor session；客户端本期仍只支持一个 session，不要求实现多机并发采集体验。
5. Supervisor 特殊逻辑尽量聚合在清晰的模块和用例边界内，减少散落在正式业务各处的条件分支。“删除一个包”仅用于表达低耦合目标，不作为技术验收要求。
6. 音频、转写、推理、凭据隔离、可靠投递和生命周期继续复用通用 advisor 引擎。

## 2. 已确认的业务决策

### 2.1 身份与模式

- 名单授予账号 supervisor 能力，不自动改变该账号创建的所有 session 的性质。
- 正常入会意图进入正常业务路径；明确的 supervisor 意图进入独立路径。
- 正常入会失败，不自动尝试 supervisor 权限。
- 用户说“我是 supervisor”只表达使用意图，不构成权限证明。
- 服务端使用可信消息发送者／已认证调用身份校验授权，不能相信自然语言中的姓名或客户端自报角色。
- 同一个人在不同场景可作为小A、小B或 supervisor，不能用账号是否在名单中决定历史会话归属或统计口径。

### 2.2 会话模式字段

在 session 中新增持久化属性：

```text
is_supervisor_session: boolean
```

- `false`：正常业务 session。
- `true`：通过 supervisor 专用准入创建的 session。
- 由服务端依据通过授权的创建路径赋值，创建后不可切换。
- 正常创建路径固定写入 `false`，不能通过附带一个 `true` 请求字段绕过正常资格校验。
- Supervisor 专用路径先完成授权及会议准入，再写入 `true`。
- 数据库使用明确的非空约束和布尔值约束（SQLite 可表达为 `INTEGER NOT NULL DEFAULT 0 CHECK (...)`）；最终 DDL 随 schema 迁移落定。
- 对外需要区分模式的服务端 session 响应和运维详情应返回该属性；不要求现有客户端新增模式展示。

目前只需要两个模式，采用清晰的布尔字段；不为假想的更多模式预先引入分类框架。

### 2.3 唯一性、占位与幂等

| 场景 | 目标规则 |
|---|---|
| 同一会议实例，多个不同 owner 的正常 session | 仍只允许一个未结束的正常 session |
| 同一人参与多个正常业务归属 | 保留现有正常 session 的人员占位约束，包括正常订阅占位 |
| 正常 session 与 supervisor session 处于同一会议实例 | 允许，不互相占位 |
| 多个 supervisor 对同一会议实例启动 session | 允许，每人有自己的 session |
| 同一 owner 对同一实例重复启动 supervisor session | 返回本人已有的未结束 supervisor session |
| 同一 owner、同一实例，分别使用正常模式和 supervisor 模式 | 两个独立 session，不互相复用 |
| 同一 owner 同时拥有正常 session 和多个不同实例的 supervisor session | 允许，supervisor 不占用正常业务人员名额 |

Supervisor 的去重键是 **owner + meeting_instance_key + supervisor 模式**；会议实例是具体 occurrence 或即时会议实例，不只是会议号码。

生命周期仍遵循现有约定：`running`／`paused` 可幂等复用；对应实例的 `draining` 不新建、不返回成可采集会话，提示收尾中；`ended` 不阻塞重新创建。正常 session 与 supervisor session 分别应用这些规则。

快速复用必须同时匹配 owner、模式和具体实例；缺少可靠实例标识时先解析当前场次，不按 owner + meeting_no 直接返回旧会话。跨天同号旧会话尚未结束不得误复用。

并发保证必须落在事务与数据库约束中，不能只有“先查询再创建”。现有全局会议唯一索引和用户 claims 必须同步调整，不能只在 API 层跳过检查。

### 2.4 不支持订阅

- Supervisor session 不接收订阅申请，不生成订阅审批卡片，不参与正常订阅列表和可订阅会议查找。
- 服务端拒绝对 supervisor session 的订阅，包括绕过 bot 直接调用 API 的情况。
- 正常 session 与多个 supervisor session 并存时，小B只发现并订阅正常 session。
- Advisor 默认结果只投递给 supervisor session 自己的 owner，并保留通用 local 结果记录。
- 同一账号仍可在正常模式作为小A或小B使用产品；不因其拥有 supervisor 权限而禁用正常功能。

### 2.5 统计

- 官网会议数量、辅助时长、建议数量以及未来正式业务用户指标，统一只纳入 `is_supervisor_session = false` 的数据。
- 保留原有“是否结束、是否有真实音频”等统计条件，只增加模式边界，不顺带改变会议计数单位或音频证据口径。
- 不按 owner 当前是否在 supervisor 名单中过滤；名单增删不改变历史归属。
- 运维诊断可以查看两类 session，并按模式筛选；不能将正式业务过滤无差别加到引擎恢复、音频处理或运维全量列表上。
- 上线后官网聚合快照按新口径重新计算，核对明细来源与汇总一致。

## 3. 产品交互

### 3.1 共享 bot 入口，分离业务处理

正常产品的对话流程和会议列表只围绕小A、小B展开。Supervisor 借用同一个 bot 传输入口，通过专属自然语言意图启动，例如：

> 会参谋，我以 supervisor 身份上线这个会议，会议号码是 xxxxx。

该请求进入聚合的 supervisor 专用用例，不进入正常建会失败后的后备分支。正常会议列表不添加 supervisor 特殊“上线”按钮，也不根据账号名单偷偷切换模式。

正常会议列表只关联正常 session，不能用 instance_key 单值映射覆盖同场的不同模式。Supervisor 提供独立的本人会话查看入口；结束操作绑定具体 session，授权续接、生命周期通知和回答均保留模式及会议来源。

Supervisor 模式至少提供：启动、查看本人会话、明确目标后结束，以及必要的授权补全和失败提示。其专属交互逻辑集中组织，复用通用消息发送与会话操作能力。

### 3.2 多会话下的目标选择

- 明确携带 `session_id` 的卡片／操作直接定位目标，并校验操作者权限。
- 自然语言需结合模式、会议号／具体场次解析；只有唯一目标时才执行。
- 目标有歧义时展示候选供选择，不默认取 owner 的第一个活动 session。
- 重试、异步 bot operation、授权完成后的续接保留原始会议目标和模式。
- 创建请求的幂等指纹包含模式；同 key 不同模式遵循既有 `operation_conflict` 语义。
- 同一 owner 同时接收多个会话的回答时，清楚展示会议标题／可区分场次及 supervisor 标识；不把多会话结果串到同一业务上下文。

## 4. 权限和会议准入

本次是边界隔离，不默认放宽 supervisor 进入目标会议的资格：

- 服务端核验 supervisor 名单 enabled，并绑定稳定的飞书身份。
- 日历会议沿用邀请资格（本人组织者、直接受邀或受邀群组成员）及现有时间窗要求。
- 即时会议沿用当前在会证明；仅知道会议号或拥有 supervisor 授权不足以创建。
- 即使调用者是组织者，明确选择 supervisor 模式仍须核验 supervisor 授权。
- OAuth、NSDP、Jira 等凭据门与 owner 凭据隔离继续复用，不借用正常组织者凭据。
- 撤权不主动停止已有会话，仍允许 owner 查看、结束；每个新的 supervisor 创建请求（包括请求复用已有会话）在复用捷径之前重新检查名单授权。已完成操作的技术幂等重放不代表重新创建。
- Supervisor 请求不能降级为放宽正常准入的路径；无需为此引入包安装检测、动态能力注册或插件机制。

## 5. 技术边界和逻辑聚合

### 5.1 依赖方向

```text
正常会议业务 ──────────────┐
                         ├──→ 通用 advisor 会话引擎
supervisor 专属用例 ───────┘
```

“可选包”是低耦合的比喻：supervisor 专属逻辑应容易定位、集中修改，不让正常功能持续增加特殊身份分支。可用现有服务内的模块、目录或用例实现，不要求新建发行包、独立安装／卸载、可选依赖或动态装配框架。具体组织方式遵循现有代码结构。

| 边界 | 职责 |
|---|---|
| 正常会议业务 | 组织者／主持人准入、正常会议发现、订阅审批、正常人员占位 |
| 通用引擎与基础设施 | session 持久化、音频、STT、推理、owner 凭据、outbox、生命周期、技术幂等 |
| Supervisor 专属模块／用例 | 专用意图及操作、名单授权和管理能力、目标会议准入编排、专属创建／查询路径 |

引擎保留模式字段及必要的数据约束，不需要理解“小C是谁”。模式分支集中在创建准入、业务查询、占位约束和能力开放边界，不能扩散到转写和推理循环。

沿用仓库已有服务边界：bot、advisor、admin-site 等独立进程经契约协作，不直接导入其他服务源码。各服务内聚合自身的 supervisor 适配逻辑，不强求跨服务放进同一个物理包，也不建设通用插件平台。

### 5.2 查询与持久化边界

- 显式区分正常业务查询、supervisor owner 查询、引擎／运维全量查询，避免到处追加临时布尔判断。
- 建会快速复用查询必须含模式；不能先按 owner + meeting_no 返回另一模式的 session。
- 正常会议实例唯一性仅约束未结束且模式为 `false` 的 session。
- Supervisor 未结束唯一性约束 owner + instance，不能使用正常用户的全局占位键。
- 如需 supervisor 自身的 claims，使用独立作用域；不冲突于正常 owner／subscriber claims。
- 跨账号实例识别不能假定日历实例键相同：当前实现读取调用者主日历，实例键包含日历 ID。核查日历 occurrence 与真实 VC 实例的关系，验证不同账号同场并存仍保留正常会议唯一性。
- VC 隔离须同时调整全局唯一索引、创建时 find_vc 查重、绑定时同号冲突检查和观察者候选消解；多个 session 绑定同一个 VC 会议是允许的正常情况，同时保留不同场次的误绑定防护。
- 正常会议发现／订阅解析不能因存在多个 supervisor session 而返回歧义或误选。
- 监督器重启恢复、超时、排空、音频和任务处理继续覆盖全部未结束 session，不套用正常业务列表过滤。

### 5.3 聚合效果的验收原则

1. 正常建会不再包含 supervisor 资格的后备路径；特殊准入集中在专属用例。
2. 正常查询、统计和占位有明确的数据边界，不在每个调用点重复补模式判断。
3. 订阅禁用等模式能力约束在统一边界执行，不依赖多个 UI 各自隐藏按钮。
4. 通用引擎处理 session，不承担 supervisor 名单或角色判断；历史读取、恢复和收尾复用通用能力。
5. 现有 SessionSupervisor 是通用生命周期引擎，与 supervisor 使用模式不同；新增专属模块应使用不混淆的命名。
6. 不将“能卸载一个包”“包缺席仍能启动”作为本期验收项。

## 6. 服务端多 session 与客户端范围

本期只提供服务端能力：同一账号可以同时拥有正常 session 和多个不同实例的 supervisor session。**现有客户端继续只支持一个 session，不更新客户端，不要求实现多会话选择、多设备协同或并发采集体验。**

- 服务端流令牌、采集参数和上传仍绑定具体 `session_id`，不因 owner 相同而串会话。
- 服务端创建、查询、操作、生命周期和重启恢复不得假定一个 owner 只有一个 session。
- 多 session 能力通过服务端 API 和集成测试验证；不以桌面客户端多机现场验收作为完成条件。
- 核查现有 GUI API 的兼容性，保持现有单 session 使用流程和多候选处理行为；不替客户端静默选会，不新增会话选择协议要求。
- 多候选时现有客户端无法开始采集，且会停止当前采集，即使只有一个正常 session 也不自动优先选择；此限制已接受，列入兼容验收，不通过服务端静默选会绕过。
- 同一 session 的多设备／多音源冲突保持现有采集规则，不因本次放开多 session 而默认放开重复采集。
- 不因本功能要求客户端升级或提高最低支持版本。服务端支持多 session，不等于当前客户端能完整使用这些并发能力；这是已接受的本期范围边界。

客户端位于独立仓库 `isaachan/meetingadvisor-client`，本期不在该仓安排修改。未来确有同账号多机 host 多 session 的实际需求时，再单独立项支持选会、模式展示和设备独立绑定；这不阻塞 T39 完成。

## 7. 历史数据迁移与兼容

已确认采用简单、确定的迁移策略：**所有已有 session 的 `is_supervisor_session` 设为 `false`。**

- 不按 owner 与日历组织者是否相同推断，不回查历史名单。
- 历史测试会话仍保留在正式统计中；从新功能上线后才执行新模式归属。
- 包括迁移时仍未结束的历史 session，均按正常 session 继续处理，不自动转换模式。
- 更新 schema、索引及 claims 时检查存量约束，保证迁移后的正常业务唯一性不弱化。
- 核查幂等响应缓存、bot operation 及未完成授权意图；旧正常请求不得在升级后被猜测为 supervisor 请求。新专用入口要求缓存具备匹配指纹，旧 NULL 指纹缓存不能用于 supervisor 重放，返回 operation_conflict；普通历史请求保留兼容。
- 保持当前客户端的单 session 协议和处理行为，不增加模式展示／目标选择的强制要求，不为本功能引入客户端强制升级。
- 记录迁移备份和回滚限制，尤其是允许并存的 session 创建后，旧代码／旧索引可能无法理解新数据，不能承诺直接降级可用。

## 8. 现状核查入口与相关文档

实施前至少检查以下位置，并以届时代码为准：

- `advisor/src/advisor/api.py`：正常建会中的 supervisor 后备准入、快速复用、GUI 会话面、名单管理与公开统计。
- `advisor/src/advisor/store.py`、`persistence.py`、`identity.py`：schema、实例唯一性、claims、名单、会话查询和 VC 绑定。
- `advisor/src/advisor/meeting_observer.py`：多 session 同会绑定和候选解析。
- `bot/src/bot/`：意图、工具注册、卡片、异步操作、授权续接和目标解析。
- `admin-site/`：名单管理与会话展示中的 supervisor 专属逻辑聚合。
- `integrations/`：进程级建会、订阅、重启恢复和采集验证。
- `TODO.md` T19：已有 VC 绑定按会议号而非实例消解的问题；本方案涉及并发时必须处理相关冲突，原任务未覆盖的其他范围继续独立跟踪。

以下是旧口径，实现本方案时必须同步修订，当前记录计划不直接改写冻结契约：

- `docs/REQUIREMENTS.md`：小C定位、S1/S6、先到先得、订阅与归属。
- `docs/STATE_MACHINES.md`：实例唯一性、人员占位、claims 和 schema 迁移。
- `docs/DOMAIN_MODEL_V2.md`、`docs/SERVICE_STATE_MACHINES_V2.md`：角色、owner 与会话关联。
- `docs/contracts/CONTRACT_ADVISOR_API.md`：模式字段、独立创建、错误码、列表、订阅、GUI 和统计。
- `docs/contracts/CONTRACT_INFERENCE_IDENTITY.md`：owner 的凭据语义保持一致，不需要让推理侧识别角色。
- `docs/plans/PUBLIC_STATS.md` 与 TODO T24.2：此前要求包含所有 supervisor 会议；本方案改为按 session 模式过滤，历史全部 `false` 仍保留。
- `README.md`、`docs/ARCHITECTURE.md`、必要的部署和客户端契约说明。

### 8.1 SS-01 核查结论与落定契约

- 新增 `POST /supervisor/sessions`、`GET /supervisor/sessions?owner_open_id=...`；普通 `POST /sessions` 固定正常模式，`GET /sessions` 只列本人正常会话。结束仍复用带 session_id 的 owner 校验接口，撤权不影响查看和结束。
- `is_supervisor_session` 以 JSON boolean 返回创建、状态、列表、GUI、outbox 与运维响应；GUI 仍返回全部本人未结束会话，不改变客户端版本门。
- 新增 `subscription_not_supported`（409）；普通准入失败使用 `not_organizer`，专用入口未授权使用 `not_supervisor`，其他既有错误语义不变。
- Supervisor 不写正常 claims；两种模式分别使用 partial unique index，VC 索引按正常模式、supervisor owner 作用域约束。所有未结束阶段包括 draining 均保留唯一性。
- 日历实例键保持原有 occurrence 表达；跨账号主日历键可不同，不能以键不同拒绝共同绑定同一 VC。VC 绑定根据目标场次时间及 owner 在会证明校验；同一 VC 不允许两个正常 session，supervisor 不与正常 session 冲突。
- 无可靠实例标识的创建先做日历／即时会议解析。精确 instance_key 的正常重复请求可复用；supervisor 请求先验名单再进行复用。
- Bot 使用独立 `supervisor_join`、`supervisor_status`、`supervisor_end` 意图及持久化操作；普通列表和状态保持正常模式。明确目标的结束接口复用通用生命周期。
- 专属准入位于 advisor 的 supervisor 使用模式用例模块，不改造通用 `SessionSupervisor` 循环；两种入口共享的建会流程在 `advisor.session_creation.SessionCreator`，API 与 supervisor 用例都依赖它（见 T39.5）。Bot 的专属路由／展示聚合到本服务模块。admin-site 继续通过 HTTP 契约展示两种模式与管理名单。
- 本地测试 Python 为 3.14；全部模块（含 harness）、scripts 和 integrations 使用隔离测试进程执行；真实供应商／模型测试沿用仓库显式 opt-in，不对生产环境写入。

## 9. 实施任务拆分

T39 是总任务，下列步骤实施时按依赖拆成可独立验证的任务；每个代码任务完成后按仓库流程运行所有测试（包括 integration）、评估重构并独立提交。

- [x] **SS-01 · 契约和核查**：确认实际 schema／查询及现有单 session 客户端兼容行为，落定专属模块／用例边界；更新领域规则和服务端契约，确定错误码，并落实跨账号实例识别、VC 约束、模式内复用、Bot 分流、撤权与客户端多候选限制，不要求客户端改造。
- [x] **SS-02 · 持久化隔离**：模式字段及历史迁移，正常实例唯一索引、supervisor owner+instance 唯一索引和 claims 作用域；并发与迁移验证。
- [x] **SS-03 · 专属用例聚合**：移除正常建会的 supervisor fallback，建立独立授权及创建用例；聚合名单管理和准入逻辑，不引入独立发行包要求。
- [x] **SS-04 · 查询与订阅边界**：正常列表、订阅发现、占位校验、模式内复用、VC 绑定与观测；禁止 supervisor 订阅，全量引擎恢复不漏会话。
- [x] **SS-05 · Bot 及运维交互**：聚合专属意图处理、授权续接、多目标操作、带会议来源的结果、模式展示及名单管理。
- [x] **SS-06 · 服务端多 session 与现有客户端兼容**：验证同账号正常／多个 supervisor session 的服务端并存及 session 级绑定，回归现有客户端单 session API 行为；不修改客户端，不做多机现场验收。
- [x] **SS-07 · 统计和文档收口**：正式指标统一过滤、快照口径、旧文档更新，明确历史 `false` 的含义。
- [x] **SS-08 · 集成与聚合效果验收**：完成下节服务端测试矩阵，回归正常单 session 使用链路；审查特殊逻辑是否集中、通用引擎是否保持角色无关。

建议顺序：SS-01 → SS-02 → SS-03／SS-04 → SS-05／SS-06／SS-07 → SS-08。实现过程中不在 Prod 或官网环境做写入式验证，遵守仓库只读约束。

## 10. 验收矩阵

### 10.1 准入及模式

- 普通用户自称 supervisor、正常请求夹带模式字段均不能获得特殊权限。
- 获授权账号正常入会仍为 `false`；正常入会失败不会自动转入 supervisor。
- 获授权账号即使是组织者，专用入口创建仍为 `true`；非名单账号不能走该入口。
- 日历邀请证明、即时会议在会证明及凭据错误继续按相应准入规则拒绝。
- 授权完成、重试、幂等重放、bot 重启不丢失／切换模式。
- 撤权后已有会话继续运行且可查看、结束；新创建请求不能通过复用捷径绕过撤权。

### 10.2 并发与归属

- A正常建会与C特殊建会并发成功，彼此不产生 `session_claimed`。
- 多个C对同场各自建会成功；同一个C同场重复／并发请求只得到一个未结束 supervisor session。
- 同一 owner 同实例两种模式不互相复用；不同场次／跨天重复会议号不误合并。
- 同一人拥有正常 owner 或 subscriber 归属，同时创建多个 supervisor session；正常人员占位规则仍有效。
- `draining`／`ended` 的重试及重开语义在各模式内正确。
- 不同账号使用不同主日历 ID 解析同场会议时仍正确并存；正常会话唯一性不弱化。
- 无 instance_key 的跨天同号请求先解析当前场次，不误复用旧 session。
- 多个 session 可绑定同一 VC id；正常发现与观察者不会因 supervisor 的存在报冲突／歧义。

### 10.3 订阅、统计、投递

- 正常订阅发现不返回 supervisor；直接订阅 supervisor id 被服务端拒绝。
- Supervisor 不产生审批通知和订阅者投递；owner 收到正确会话的结果，凭据与会话上下文不串。
- 正常订阅流程完整通过，不能因共存 supervisor session 变更审批人。
- 会议、时长、建议等公开指标排除 `true`；名单增删不改变统计；历史 `false` 按原规则计入。

### 10.4 恢复、服务端并发与逻辑聚合

- 多会话重启恢复、暂停／恢复、空闲超时和排空各自正确，不漏 supervisor session。
- 服务端测试验证同账号多 session 分别使用绑定的采集参数／流令牌，令牌不能跨 session 使用，不要求桌面客户端多机验证。
- 多目标自然语言结束操作要求明确选择，不误结束该账号的其他会话；正常会议列表不被同场 supervisor session 覆盖。
- 现有客户端单 session 使用链路和多候选处理行为保持兼容；多候选可能无法采集、不自动优先正常 session，不要求客户端发布或强制升级。
- 历史 `true` 可读取，正常统计排除，通用引擎能恢复并收尾已有 session。
- 架构检查确认 supervisor 专属准入和交互集中，正常业务通过统一查询／约束边界隔离，转写、推理循环不引入角色判断；无需包卸载测试。

代码阶段需运行全部模块测试及 integration；对模式并发、越权、迁移和现有单 session API 兼容补有意义的回归测试。客户端多机选会及实际并发体验留待未来需求，不属于本期验收范围。

### SS-02 实施记录

Schema v16；两种模式的实例与 VC partial unique index 分离，supervisor 不写正常 claims。历史全部 false，历史 schema v3～v15 迁移与重复启动通过。新增跨连接并发、占位、draining／ended 回归 6 项。全量测试通过（advisor 336、auth 58、bot 70、STT 48、gateway 98、admin 58、studio 127、shared 7、harness 47、scripts 19、integration 44；gateway skip 5、integration skip 2 沿用环境条件）。ruff／pyright 通过。重构检查：索引声明统一为 SESSION_MODE_INDEXES，迁移复用定义，无额外框架。

### SS-03 实施记录

新增独立 supervisor 创建入口与集中准入／名单用例；正常路径仅组织者／主持人，无 supervisor fallback。移除仅按 owner+会议号的复用捷径，创建先解析具体 occurrence；技术幂等重放保持稳定。新增模式复用、撤权、伪造字段、跨场次与凭据门回归，advisor 343 项通过。全部模块及 integration 44 项通过；gateway 一项 stderr 超时诊断偶发缺字段，未改相关代码，完整 gateway 98 项复跑通过。ruff／pyright 通过。重构检查：名单管理移入 SupervisorSessionUseCase，创建／材料／引擎复用共享流程，无角色分支进入推理循环。

### SS-04 实施记录

普通／supervisor owner 查询分离，订阅目标仅正常模式，显式 supervisor ID 和 store 直调均拒绝订阅；投递收件人边界统一复用 approved_recipients。VC 绑定允许同 occurrence 的跨日历引用共享真实 VC，保留正常唯一性及重叠场次歧义保护；多 VC 候选按场次时间和 owner 在会证据消解，证据不唯一则 unknown。恢复仍读取全部未结束 session。advisor 352、其他全部模块与 integration 44 通过；ruff／pyright 通过。重构检查：场次证据集中在 meeting_identity，角色无关的观察者与通用生命周期不增加授权判断。

### SS-05 实施记录

Bot 新增 supervisor_join／supervisor_status／supervisor_end，专属选会和会话展示集中在 bot.supervisor_mode；授权卡片续接保留 action／instance，按钮写操作去重覆盖两种模式。普通会议卡片仅关联正常 session；多目标结束展示候选，明确会议号且唯一时执行。通知／回答带 Supervisor 与 session 来源，运维支持模式筛选。advisor 355、bot 79、其余模块及 integration 44 全部通过；三模块 ruff／pyright 通过。重构检查：共享状态卡片生成器支持专属调用，操作复用通用投递及生命周期，不复制推理链路。

### SS-06 实施记录

GUI 响应新增模式 boolean，保留全部本人候选和 running／paused／draining 的既有采集参数规则。新增进程级测试：同账号正常+两个 supervisor 与另一 owner 的同场 supervisor 并存，并发重复创建只生成一个；四路同时采集、跨会话 token 拒绝、正常 claims 仅一条、重启恢复全部会话、结束释放 claims。advisor 356、integration 45 及全部模块通过；ruff／pyright 通过。首次测试发送帧数低于既有 10 帧 ACK 节拍，已按原协议修正测试输入，未改采集实现。重构检查：无客户端协议重设计，无客户端仓库修改。

### SS-07 实施记录

正式会议／分钟／建议统一在 eligible 查询中增加模式 false 边界；账号名单增删不影响历史，历史迁移与音频证据口径不变。已更新需求、状态机、领域图、架构、API／推理身份契约、公开统计及部署回滚说明；快照沿用既有定时拉取协议，本地任务不在 Prod／官网触发写入。advisor 358、其余全部模块与 integration 45 通过；ruff／pyright 通过。重构检查：三项指标共享 eligible 边界，没有在各指标分散追加条件。

### 现有客户端只读核查

核查本地独立客户端仓库 HEAD `65fb8c6`：`gui/sessions.py::normalize_sessions` 接受新增模式字段并保留多个候选（已以单正常、单 supervisor、两者并存的 payload 实际调用验证）；`gui/app.py::do_poll_sessions` 多候选不自动连接，`_auto_stop_ended_session` 多候选会停止当前采集。这是保留现有单 session 行为的具体结果；未修改客户端仓库。

### SS-08 实施记录与最终验收

- 完成真实本地 HTTP／WS 进程链路：未授权自称 supervisor 拒绝；授权卡片跨 Bot 重启续接，双击不重复建会；同账号两种模式同场并存；正常订阅及审批仅影响正常 session；两路音频产生独立回答，supervisor IM 仅 owner；结束 supervisor 不结束正常会话；正式聚合排除 true，名单变更不改变结果。
- 补充跨连接同时创建正常及多个 supervisor 的事务去重、paused 复用、全部未结束阶段恢复、同 owner 暂停／恢复／空闲时钟隔离、快照目标与消息会议号一致时用于消歧的回归（优先级规则见 T39.2）。
- VC 绑定同时支持跨账号日历 ID／事件 ID 不同的引用；多候选详情查询共享既有单次观测超时预算，未检查完的候选一律 unknown，避免候选数量放大阻塞时间。
- 新专用创建入口要求匹配的幂等指纹，旧 NULL 指纹缓存不能跨模式重放；普通历史缓存兼容不变。已删除 owner+会议号快速复用与全局同号冲突的废弃方法。
- 最终全量：advisor 364、bot 80、auth 58、stt-server 48、llm-gateway 98、admin-site 58、prompt-studio 127、shared 7、harness 47、scripts 19、integration 46，共 952 项；通过，gateway 的 5 项真实模型 opt-in 和 integration 的 2 项 Linux 日志平台条件测试沿用环境跳过。
- 全部模块 ruff／pyright 通过（STT 的 pyright 显式选择本地 Python 3.14 虚拟环境）；integration／scripts 按 CI 的 advisor ruff 配置通过；运维页面 JavaScript 通过 Node 语法检查。独立客户端 parser 的只读兼容核查见上节。
- 重构检查：专属授权／准入与交互集中，查询和能力边界明确，未向 STT、转写、推理或通用 SessionSupervisor 增加 supervisor 角色判断；没有新增插件装配框架或跨服务源码依赖。

| 验收范围 | 主要证据 |
|---|---|
| 准入、模式、幂等、统计 | `advisor/tests/test_api.py`，含 CAdmissionTests／ExplicitSupervisorModeTests／PublicStatsTests |
| 迁移、占位、并发及恢复 | `advisor/tests/test_session_modes.py`、`test_schema_upgrade.py`、历史 schema v3～v15 夹具 |
| VC 绑定与候选预算 | `advisor/tests/test_meeting_observer.py`、`test_session_modes.py` |
| 专属交互、续接、目标选择、通知 | `bot/tests/test_supervisor_mode.py`、`advisor/tests/test_bot_control.py` |
| 同账号多路采集、跨 session token、进程重启 | `integrations/test_session_modes.py`、`advisor/tests/test_gui_face.py` |
| Bot 模型 API、授权续接、重启、订阅及正式统计闭环 | `integrations/test_bot_dialogue.py` |

部署后的真实飞书现场表现及官网下一轮聚合快照，按实际发布流程核对；本次未在 Prod／官网执行部署、启停、数据或配置修改。现有客户端多候选会停止／阻止采集，该已接受的范围限制保持。

## 11. 评审跟进修复记录（T39.1～T39.5）

首轮验收遗漏「改期后重入」与「消息会议号／快照目标冲突」两个组合；模式持久化、占位隔离和按模式统计的结论保留。

### T39.1 改期后重入产生重复会话

- 原因：`create_session` 对 supervisor 模式跳过 `find_binding`，改期改变实例键后同 owner 新建第二个会话，随后两者又被 VC 冲突保护阻止绑定。
- 修复：`find_binding` 支持模式作用域——正常模式匹配所有 owner 的正常会话（规则不变），supervisor 仅匹配请求者自己的 supervisor 会话。复用改期会话时把实例键更新为新场次（新键被同作用域未结束会话占用时保留原键），使复用后的会话及同场其他会话仍可绑定 VC；未放宽 VC 冲突检查。
- 回归：running／paused 改期复用并跟随新场次、不同 owner 与不同模式互不误复用、新键被占用时保留原键、复用后 supervisor 与同场正常会话都能绑定同一 VC（`test_session_modes.py`、`test_meeting_observer.py`、`test_api.py`）。

### T39.2 快照 target 覆盖消息中的明确会议号

- 原因：SS-05 把快照 target 的执行提到会议引用解析之前，过期 target 会盖过当前消息里的会议号，影响正常 join／subscribe。
- 规则（程序校验，不依赖 prompt）：当前消息有明确会议号时，target 仅在会议号一致时用于进一步定位（同号多场可消歧）；不一致或无法确认会议号时忽略 target，按当前消息处理。仅有 session ID 的结束类 target 先经 `session_status` 查询会议号再比较（advisor 不可达时按既有语义重试，不猜测）；状态卡、我的订阅的 target 现携带 `meeting_no`，避免额外查询。
- 回归：join／supervisor_join 的过期 target 让位于会议号、同号多场用一致 target 消歧、end／supervisor_end 的 target 与会议号不一致时改按会议号定位、仅有 session ID 的旧快照经查询比较、查询不可达时重试、订阅审批 target 与会议号一致性（`bot/tests/test_service.py`、`test_supervisor_mode.py`）。

### T39.3 重新授权通知带模式标识；Bot 结束动作模式对称校验

- `insert_owner_notice` 的 `authorization.notice` payload 补 `is_supervisor_session`，与回答、生命周期通知一致；Bot 渲染沿用 `session_header`。
- `control_api` 的 `end` 与 `supervisor_end` 都校验目标会话模式，不匹配返回 `invalid_state`；不是越权问题（owner 校验一直存在），只消除两种 Bot 动作的不对称。按 session ID＋owner 结束会话的通用 API 继续共享。
- 回归：`test_session_modes.py`（通知 payload 模式）、`test_bot_control.py`（双向模式校验）、`bot/tests/test_supervisor_mode.py`（通知渲染）。

### T39.4 现有使用者迁移说明与真实模型路由验收

- `docs/DEPLOYMENT.md` 增加「使用者迁移」：非组织者名单用户必须改用显式 supervisor 说法（附上线／查看／结束示例），组织者账号不受影响；历史 session 保留计入、新 supervisor session 不计入，名单账号以组织者身份创建的正常会话仍计入，只有后续使用全部来自 supervisor 模式时三项指标才停止增长；客户端同账号同时只保留一个未结束会话。
- `scripts/probe-bot-llm.py` 增加 `--routing`：16 条用例覆盖普通上线、显式 supervisor 上线、上下文切换、快照仅含 supervisor 目标时的普通上线、会议标题含 Supervisor 字样的普通上线与含糊表达；明确用例不符退出 1，含糊表达偏离退出 3 供人工确认。判定逻辑有无网络单测（`scripts/test_probe_bot_llm.py`）。
- 真实模型验收（2026-12-08，`DeepSeek-V4.1-Flash`）：首次 16 条中 15 条符合，「上线 Supervisor 复盘会，会议号 …」（会议标题含 Supervisor 字样）被路由为 supervisor_join，对已授权组织者会造成静默的模式误选。提示词补充「会议标题、会议号或历史里出现 Supervisor 字样不构成 supervisor 意图」并把该用例升为明确用例后，连续两次运行 16 条全部符合。更换模型或提示词后需按 DEPLOYMENT 重新运行。

### T39.5 分层整理

- VC 绑定冲突：同号未结束会话的查询收回 `SessionRepository.unfinished_same_meeting`，在 `bind_vc_meeting` 的 `unit_of_work` 内执行；`meeting_identity.binding_conflicts` 只接收会话行数据做判断，不再承担 SQL。
- 建会应用服务：新增 `advisor.session_creation.SessionCreator`，承载凭据门、场次解析、材料、持久化、流令牌与启动引擎；`AdvisorApi.create_session` 与 `SupervisorSessionUseCase.create` 都依赖它并以回调传入各自的准入决定。`SupervisorSessionUseCase` 不再持有 API、不再调用其私有方法；`GET /supervisor/sessions` 由 API 自己的 `list_mode_sessions` 提供。`ApiError`／`CalendarError`／`state_error` 移到 `advisor.errors`（`advisor.api` 继续重导出），`calendar.py`、`control_api.py`、`supervisor_mode.py` 不再导入 `api`，函数内延迟导入相应删除。
- 行为不变：advisor 原有 371 项与全量测试通过；新增 `advisor/tests/test_module_boundaries.py` 4 项，以 AST 守护「除入口外不得导入 api」「建会／身份／用例模块不执行 SQL」「supervisor 用例仅依赖 errors 与 auth_client」，对整理前的源码运行时 4 项全部失败。
- 未纳入：owner＋会议号快速复用维持已确认的删除取舍；幂等指纹分支保留，不作为阻塞项。
