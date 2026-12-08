# Uncle Bob 全仓审查（2026-12-08）

关联任务：TODO.md T40。

## 范围与步骤

- 基于本地当前 HEAD，审查各模块 `src`；排除研究代码、依赖和构建产物。
- 先核对模块边界与既有重构，再追踪状态、并发、持久化、异步 I/O 和错误路径。
- 对候选问题核对调用链、契约及测试；必要时在本地临时目录做最小复现。
- 记录按严重程度排序的问题、文件行号、修复方向及最多五条行动建议。
- 本次仅修改任务台账与审查文档，不改产品代码、不提交、不访问生产环境。

## 审查结果

基线：`1d3c3e3`（`release-2026.12.08-0856`）。开始时工作区干净。本轮扫描 9 个模块、112 个 Python 源文件、20,347 行源码；深查状态、消息投递、恢复和异步边界，并抽查其余模块。研究代码、客户端独立仓及运行环境不在范围内；没有访问 Prod 或官网服务器。

**结论：已有重构值得保留，但投递准入与 STT 排空确认存在可复现的正确性缺陷，应优先修复。** 本轮确认 4 项功能缺陷、3 项架构／工具链债务。P1 表示优先修复，P2 表示应排期；不将文件长度或原则取舍等同于线上故障。

### 做对了，应该保留

- **数据库访问已从 HTTP 用例收回存储边界。** `advisor/src/advisor/api.py:177` 使用门面完成幂等查询；`advisor/src/advisor/store.py:399` 将同一把 RLock 交给 UnitOfWork；`advisor/src/advisor/persistence.py:1057` 在事务开始前拿锁。旧版“API 裸 SQL＋共享连接绕锁”的结论不适用于当前代码。
- **建会与模式判断的职责方向有改善。** `advisor/src/advisor/session_creation.py:30` 接收入场策略；`advisor/src/advisor/supervisor_mode.py` 注入创建服务；`advisor/tests/test_module_boundaries.py:31` 保护入口依赖方向。继续保留模块间 HTTP/WS 契约，不建议互相 import 领域代码。
- **技术共享内核和模型隔离是真正的进展。** 日志来自 `shared/src/meeting_shared/jsonlog.py`；迁移表位于 `advisor/src/advisor/store.py:273`；OpenCode 私有 XDG、关闭外部插件和默认 deny 权限见 `llm-gateway/src/llm_gateway/backends/opencode_runtime.py:56`、`:83`，传输禁重定向见 `backends/opencode_transport.py:15`。旧版日志多份复制、迁移手工 if 链、OpenCode 单文件约千行均不再作为问题重复列出。

### C1 · 🔴 P1：回答的发送接口没有返回领取结果，已撤销消息仍会投递

**性质：已复现的正确性缺陷，涉及撤销／退订后的消息控制。**

位置：`advisor/src/advisor/store.py:1129`、`advisor/src/advisor/api.py:521`、`bot/src/bot/service.py:881`。

`pending_outbox` 返回的是快照。Bot 取得快照后，订阅撤销、会话暂停、回复替换或过期处理都可能把对应行改为 `cancelled`。随后 `ack_outbox(..., 'sending')` 对非 pending 行直接返回旧行，API 却一律返回 `acknowledged`；Bot 接着无条件 `send_dm`。因此数据库“取消成功”与实际消息仍被投递可以同时发生。即使最终 `sent` 回调被忽略，也不能撤回已经发出的内容。

本地复现：临时 SessionStore 中用 `tx.outbox.save_reply` 创建一条 IM reply，调用 `api.pending_outbox(10)` 缓存行，再执行 `tx.outbox.cancel_pending(session_id)`，将缓存行交给真实 `BotService._deliver_outbox`（真实 AdvisorApi，记录发送次数的假 transport）。结果：

```text
CANCELLED_OUTBOX {"db_state":"cancelled","sends":1,"claim_reply":{"state":"acknowledged",...}}
```

修法：发送领取必须是事务内 `pending → sending` 的条件更新，返回明确的 `claimed`；Bot 只有领取成功才发送。重复领取、cancelled、sent、uncertain 都必须拒绝再次发送。通知路径已有类似行为，可参考 `bot/src/bot/service.py:899`，但应统一领取语义而非复制两套规则。增加“列表读取后、领取前退订／暂停／替换”的回归。

### C2 · 🔴 P1：正常关闭 WebSocket 被误认为 STT 已确认排空

**性质：已复现的协议正确性缺陷，有尾句丢失风险。**

位置：`advisor/src/advisor/stt_client.py:58`、`:105`、`:143`、`:152`；后果入口为 `advisor/src/advisor/ingest.py:407`。

`_stopped` 同时表示“reader 已结束”和“收到 stopped”。`_read` 在 finally 无条件 set；若服务端在收到 stop 后以 1000 正常关闭、没有发送 `stopped`，异步迭代正常结束，不进入 `except ConnectionClosed`，`_stop_reason` 仍为 None。`close()` 因而返回 `StopResult(True, 'stopped')`。Ingest 会继续落最终游标并标记 source drained，客户端失去按失败重试尾部的机会。

本地复现：真实本地 WebSocket server 接收 start/audio/stop，收到 stop 后仅执行 `await ws.close(code=1000)`，从未发送 `stopped`。真实 RemoteSttSession 输出：

```text
MISSING_STOPPED {"ok":true,"reason":"stopped"}
```

修法：分别记录 reader 完成和协议确认；仅收到合法 `stopped` 才允许成功，任何未确认的 EOF 都失败。现有 `advisor/tests/test_stt_client.py:96` 测的是 stop 发送前已断开，不能覆盖本例；新增“stop 已发送后正常 EOF 且无 stopped”的用例，并断言 ingest 不标 drained。

### C3 · 🟠 P2：过期推理任务重提后以空输入执行

**性质：已复现的功能缺陷，与远程推理契约不符。**

位置：`llm-gateway/src/llm_gateway/store.py:155`、`:240`；`llm-gateway/src/llm_gateway/service.py:124`；`llm-gateway/src/llm_gateway/scheduler.py:83`。

`expire()` 清掉 system/input/metadata。`submit()` 虽然校验了客户端重新提供的完整请求，却只调用 `requeue(request_id)`；后者只重置状态，未恢复输入。worker 再把 NULL 转成空字符串和空字典，连 owner/session 身份也丢失。真实 OpenCode 路径缺 owner 将失败，fake 路径也会按空上下文执行。契约 `docs/contracts/CONTRACT_REMOTE_INFERENCE.md:65` 明确要求 expired 后按新任务执行。

本地复现：真实 GatewayService 提交带角色、captions 和 owner/session 的请求，完成任务，用 `expire(retention_hours=24, now=当前时间+48小时)` 触发清理，同 id/hash 再提交，然后 `next_queued()`：

```text
EXPIRED_RESUBMIT {"status":202,"state":"running","system":null,"input":null,"metadata":null}
```

修法：过期重提必须原子恢复本次已校验的执行负载，重新准备所需上下文，再转 queued；必要时区分“重试保留负载”和“过期重建”。`llm-gateway/tests/test_store.py:96` 目前只验证重新 queued，没有验证实际执行内容，应补 submit→expire→resubmit→执行的行为测试。

### C4 · 🟠 P2：GUI 登录码的单次兑换在并发下失效

**性质：已复现的并发缺陷；同一授权身份获得两个有效设备令牌，不声称能跨身份越权。**

位置：`advisor/src/advisor/api.py:566`、`:578`、`:591`、`:597`。

锁只覆盖查询和最后删除，中间网络状态查询与注册设备都在锁外。两个 poll 均可读到同一 entry、得到 completed，并各自 register_device，最后的 pop 不校验谁已消费。当前 one-shot 只对串行调用成立。

本地复现：真实 AdvisorApi 和临时 SessionStore，同一 device_code 交给两个线程；假 auth 的 `authorize_status` 使用 Barrier 保证两者同时读到 completed：

```text
GUI_ONE_SHOT {"completed":2,"distinct_tokens":2}
```

修法：以每个 device_code 的锁或带所有权的领取状态完成单次消费，不要让慢 auth 网络请求占用全局登录锁；失败应明确恢复或终结领取。增加并发 poll 回归，断言只有一个令牌被注册并交付。

### A1 · 🟠 P2：async 路径仍直接等待数据库锁和加载模型，连接之间没有时延隔离

**性质：可复现的阻塞机制；未测量生产负载或真实模型加载时延。**

位置：`advisor/src/advisor/ingest.py:356`、`:384`、`:282`；`stt-server/src/stt_server/service.py:171`；`stt-server/src/stt_server/session.py:109`、`:256`。

Advisor 已将每帧写库改成 ACK 窗口写库，这是进步，但每帧同步 `require_session`、ACK 的同步事务、final 回调写库仍在同一个 asyncio loop 上。它们会等待全局 RLock、SQLite 或磁盘；每条连接拥有单独协程并不能隔离这种阻塞。STT 的 feed 已 to_thread，start 却仍在 loop 上直接构造 ONNX recognizer/VAD，新增连接会阻塞已有连接。

本地合成探针：另一个线程持有真实 SessionStore 锁 250ms，再调真实 `_Connection._frame`；另一个探针给真实 `SttService.handle` 注入耗时 250ms 的 session.start。并行安排的 10ms timer 分别约 262ms、270ms 后完成。此数据只证明 loop 被阻塞，不代表生产性能测量。

修法：持久化通过有界工作队列／worker 或 `to_thread` 执行并等待提交，再 ACK；final 的落库完成也必须纳入 stop/drain 确认，不能 fire-and-forget。模型初始化移到 worker，或由有界模型池负责。补两个连接并行时的响应性检查。

### A2 · 🟠 P2：领域门面与 Bot 应用服务仍聚合了过多变化原因

**性质：SRP/ISP 维护债务，文件大小本身不是 bug。**

位置：`advisor/src/advisor/store.py:333`；`bot/src/bot/service.py:95`、`:190`、`:415`、`:675`、`:860`、`:955`。

SessionStore 仍有 98 个方法，文件 1,409 行；除会话聚合外还包含迁移、身份目录、运行配置、设备、任务和消息投递。BotService 983 行、25 个方法，同时负责意图解释、会议筛选、视图构造、任务状态、IM 交付与线程调度。一个投递缺陷要穿越多个类的隐含约定，C1 就是具体例子。

修法：保留 SessionStore 作为兼容门面，先按变化原因拆出 migration、device/config、delivery 服务及窄端口；Bot 先抽消息交付协议和交付器，再拆视图与调度。保留会话状态＋业务事件在同一 UnitOfWork 内的原子性，不按表机械拆服务，也不引入服务间 Python import。

### A3 · 🟠 P2：质量门禁偏向语法，测试存在跨状态组合盲区

**性质：已确认的工具链配置与测试覆盖不足。**

位置：`advisor/pyproject.toml:25`、`bot/pyproject.toml:25`（其余模块相同）；`.github/workflows/quality.yml:41`、`:65`；`llm-gateway/tests/test_store.py:96`、`advisor/tests/test_stt_client.py:96`。

Ruff 仅启用 E9/F63/F7/F82，未启用完整 F/E、B、I、UP 等规则；CI 有分支覆盖率报告，但各模块没有 fail_under 阈值，bot 的真实 Lark 适配器被 pyright 排除（`bot/pyproject.toml:30`）。STT 的 Python 3.11 job 仍因测试框架 flaky 被排除。测试数量可观，但 C1–C4 的交错顺序／完整生命周期未覆盖，全部现有测试通过不能证伪这些复现。

修法：先补四项缺陷的行为回归，再逐模块启用 F/B/I/UP 等有实际价值的规则并记录必要例外；覆盖率用现状基线渐进约束。把 STT 测试服务的任务取消与等待收口，恢复缺失矩阵。不要用更多结构快照测试代替行为验证。

### 编码层面的次要发现

| 严重度 | 位置 | 事实与建议 |
|---|---|---|
| Minor | `advisor/src/advisor/store.py:742` | 状态迁移以 assert 校验，`-O` 下消失；当前分支生成的迁移都在允许集合内，因此本轮不把它报成已触发 bug。若承担契约防线应显式 raise。 |
| Minor | `advisor/src/advisor/store.py:754` | 此函数 target 只有 draining/paused/running，`target == 'ended'` 分支不可达；删掉误导性的 claims 释放分支。 |
| Minor | `advisor/src/advisor/errors.py:35` | StateError 仍按 `exc.args[0]` 映射 HTTP 错误。逐步改成带类型的 code，避免改错误文案就改变接口行为。 |

### 验证结果

本地使用 `.venv-local/bin/python`（Python 3.14.7）。命令为 `python -m unittest discover -s <模块>/tests -v`，集成与脚本分别用 `-s integrations`、`-s scripts`。

| 测试范围 | 发现用例数 | 结果 |
|---|---:|---|
| shared | 7 | 通过 |
| advisor | 375 | 通过 |
| bot | 88 | 通过 |
| auth | 58 | 通过 |
| stt-server | 48 | 通过 |
| llm-gateway | 98 | 通过，含 5 项真实模型用例跳过 |
| admin-site | 58 | 通过 |
| prompt-studio | 127 | 通过 |
| harness | 47 | 通过 |
| integrations | 46 | 通过，含 2 项 Linux 日志平台用例跳过 |
| scripts | 26 | 通过 |

合计 978 项：971 通过、7 按环境跳过；所有测试进程退出码均为 0。

9 个模块的当前 Ruff 配置均通过；Pyright 均通过，STT 需显式指定 `--pythonpath <仓库>/.venv-local/bin/python` 才能找到本地依赖（初次未指定时报告 4 个 missing import，属于解释器发现问题）。本轮未重跑 Python 3.11、真实 OpenCode/飞书/模型硬件链路；7 项环境跳过不能算实际验证通过。

测试退出码均为 0，但存在 unclosed socket/database ResourceWarning，STT 测试退出还有 pending task destroyed 提示（清理路径见 `stt-server/tests/test_service.py:99`、`:327`）；测试资源收尾值得纳入 A3。

所有缺陷复现仅用临时目录、临时数据库、本地临时端口和假外部服务，没有发送飞书消息，没有使用生产凭据。没有修改产品源码或提交。完整测试日志位于本机临时目录 `/var/folders/v1/xfmznf1j46b9f3_bbwzxzllc0000gq/T/uncle-bob-tests-9u5m_4b0`，并非长期归档；本报告保存了关键复现结果和执行命令。

### 建议执行顺序（最多五项）

1. 修复 C1 的事务领取结果与发送准入，补退订／暂停／替换竞态回归。
2. 修复 C2，严格区分 EOF 和 stopped，再验证最终游标与 source drained。
3. 分别修复 C3 的过期任务重建、C4 的登录单次消费；各自补完整行为回归。
4. 处理 A1 的 ingest 持久化和 STT 初始化阻塞，保留有界背压与持久化后确认。
5. 根据 A2 小步拆交付职责与存储旁支，再按 A3 渐进强化门禁；修复任务仍须按 AGENTS.md 单独登记、每任务全量测试后提交。

T40 的完成范围为本次审查与报告交付。
