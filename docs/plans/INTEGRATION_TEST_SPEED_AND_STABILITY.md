# Integration 测试提速与降脆弱方案

- **状态**：方案（2026-12-15 立项；同日根据源码审查修订，未实施）
- **关联**：TODO T71
- **范围**：`integrations/`、`scripts/`、`.github/workflows/quality.yml`；按需修改 advisor 有效时间参数，以及 auth / gateway / advisor 的监听地址回报与启动接线，不改变业务判断规则或生产默认值
- **目标读者**：后续实施者（每完成一节拆出的任务 commit 一次）

> **本次修订边界**：只改进 integration 的技术方案，不讨论或调整门禁策略。§3 的触发时机、§4.8 的门禁提案保持原样；它们仍是未实施的提案，不替代当前 `AGENTS.md`。任务实施时按届时有效的仓库规则执行。

## 0. TL;DR

保留分层方向，先测量和修复正确性，再优化成功耗时与失败耗时：

1. **分层门禁**：新增 `smoke`（单 bed、<20s、黄金链路），每次 commit 只跑「模块单测 + smoke」；现有普通 integration 归 `full`，在 push/PR/发版/nightly 跑，live 独立列出。触发规则仍沿用原提案，本轮不调整。
2. **先定位，再调时间**：记录 setup / test / teardown 与各等待阶段耗时。当前 `batch_seconds` 和 `reply_interval_seconds` 只有定义，没有读取点，不新增这两个无效 CLI 参数；只调整实际生效的轮询参数，并明确保留时间边界测试。
3. **等待与资源可靠**：成功事件、无副作用、时间边界分别设计断言；端口由服务绑定 0 并结构化回报；启动失败不重试；失败日志在清理前保存，状态重置必须可验证。
4. **有界执行，再并行**：先建立启动 / 用例 / 文件 / 整套测试的超时与进程组清理，再按文件并发；串行与并行使用同一测试清单。

性能目标：smoke 本机 **<20s**，完整 integration 串行中位数 **<2min**、并行中位数 **<1min**。这些是待测目标，不是已证实的收益；模块测试、依赖安装和重复执行不计入 integration 的单次耗时。20+ 分钟的用户体感需单独拆解，不能直接与单套约 4 分钟等同。

## 1. 问题与实测证据

原方案记录的本机逐文件结果（macOS，Python 3.14.7，`.venv-local`；本次审查未重跑，缺少分段原始报告，暂作基线线索）：

| 文件 | 用例 | 耗时 | 分类 |
|---|---|---:|---|
| `test_m2_s3` | 5 | **77s** | 慢；sleep / teardown 各占多少待测 |
| `test_sm_states` | 4 | **30–52s**，首次失败复跑通过 | 慢 + flaky |
| `test_m1_s4` | 4 | **48s** | 慢；restart / 等待 / teardown 各占多少待测 |
| `test_bot_dialogue` | 6 | 16s | 中（每用例一套 bed） |
| `test_m1_s5_latency` | 1 | 11s | 中 |
| `test_m1_s2` | 2 | 7s | 快 |
| `test_m1_s1` | 2 | 3.7s | 快（已是黄金链路） |
| `test_m1_s6_nsdp` | 1 | 2.8s | 快；文件总耗时不能当作启动耗时 |
| 其余 | — | 0.2–4s | 快 |

原方案估算约 21 次 bed 启动。该次数需由运行报告确认；不能用某个文件的总耗时推导单次启动耗时，更不能据此认定启动合计约 60s。

源码已确认的问题：

- **进程床重**：`TestBed._start_once`（`integrations/test_bed.py`）固定拉起 auth + gateway + advisor 子进程 + 假 STT，无论用例是否用到。
- **等待混杂**：有固定 sleep、0.1s / 0.5s 轮询、drain deadline，以及返回值未检查的 teardown 等待。timeout 是上限，不代表每次实际耗时；例如 `test_bot_dialogue.wait_card()` 已是条件轮询，并非固定等待 10s。
- **两个配置字段未使用**：`rg -n 'batch_seconds|reply_interval_seconds' advisor/src` 只命中 `settings.py` 的定义；`store.prepare_job()` 与 supervisor 当前没有这两个参数的读取点。撤回“77s 多数来自 batch_seconds=2”的归因。为它们新增运行时逻辑属于独立业务变更，不在本任务内。
- **失败路径可能层层耗尽预算**：`wait_healthz()` 默认 40s、消息等待默认 20s、`AdvisorClient` 请求默认 35s、Bot `stop_polling()` 默认 65s；外层短 timeout 无法中断内部阻塞。
- **串行 + 全量门禁**：`AGENTS.md` 要求每次 commit 跑含 integration 的全量。
- **脆弱**：`setUpClass` 共享 bed、顺序依赖、固定 sleep、`free_port()` 的 bind→close→reuse 竞态、`TestBed.start()` 的 `range(2)` 重试掩盖 flaky。

### 1.1 实施前补齐可比较的基线

- 为每次 suite 分配 run id，记录 commit / 工作区差异摘要、Python、OS、CPU、运行入口、worker 数、profile、环境用例选择和退出原因。
- 用标准库 `unittest.TestResult` 的计时钩子、fixture 计时及 TestBed 阶段日志分别记录 class / case setup、test、teardown；不要把 class setup 重复算入每个 case。
- bed 单独记录 auth / gateway / STT / advisor 启动、健康检查、Bot 就绪与清理耗时；等待记录描述、实际耗时、次数和超时与否。输出人可读汇总与 JSON 报告。
- 保留首次失败，不自动复跑覆盖报告。若为诊断手动复跑，另记一次 run，并关联首次失败。
- 同环境至少运行 3 次串行 full，报告总 wall time、各阶段占比、最慢文件和用例；环境安装单独计时。后续性能验收用不少于 10 次同配置样本记录中位数、P95 和失败率。
- 对“20+ 分钟”先查可用日志，区分单套耗时、多个任务重复跑全量、启动重试、用例超时和清理等待；无法追溯的部分标为未知，下一次由报告自动捕获。

## 2. 目标 / 非目标

**目标（可验收）**

- `smoke`：1 个 `TestBed`、单条线性旅程，本机目标 <20s，覆盖 §3 全部检查点；不限制断言数量来牺牲覆盖。
- 日常 commit 门禁：模块单测 + smoke，本机 <60s（含 ruff 可另算）。
- `full` integration：并行前中位数 <2min，并行后 <1min。
- 连续 10 次 `full` 全绿，无启动重试，附首次失败记录与耗时分布；这是初步稳定性证据，不代表零 flaky。
- 正常路径不用盲目固定 sleep 同步；无副作用与时间边界按 §4.5 验证。
- 启动失败、测试卡死、中断和清理异常都有明确上限；失败后无测试拥有的存活子进程、线程、监听端口和未关闭连接。

**非目标**

- 不删除任何现有 integration 用例。
- 不在 `full` 里 mock 跨模块边界（进程级契约保真度保留）。
- 不用「环境变量 + skip」在同一 discover 里挑用例（不可推理、易漏跑）。
- 不为了快而把关键链路只留在单测。

## 3. 分层设计

| 层 | 内容 | 触发时机 | 预算 |
|---|---|---|---|
| 模块单测 | 各模块 `tests/`（ruff/pyright + unittest） | 每次 commit | 现状 |
| **smoke** | 1 个单 bed 黄金链路 + 秒级静态用例 | 每次 commit / 每次 push | <20s |
| **full** | 现有普通 integration + smoke（live 单列，按实际 test id 收集） | push / PR / 发版 / nightly | <1–2min |
| env/live | `test_log_platform_live` 等需真二进制的 | 手动 / nightly 专用机 | 独立性能预算与硬超时 |

> 说明：`smoke` 用例本身也在 `full` 的收集范围内，避免维护两套断言；只是日常门禁用更窄的选择器。历史 discovery 的 52 项包含环境用例，不是新增 smoke 后普通 full 的固定数量；分组规则见 §4.1。

**smoke 必须覆盖（黄金链路）**

1. 未授权 → 授权成功（OAuth + Jira token）。
2. 上线（join）成功回执。
3. GUI device-flow 发现会话 → 拿到 recorder args。
4. 推流 → ack → stream_end / stopped → 本次 session 的字幕持久化（context / 稳定状态投影）。
5. 跨 gateway→advisor→bot 的决策 DM 到达 owner。
6. bot 实际卡片渲染 schema=2.0，至少执行一个真实 callback 并验证业务结果。
7. 结束会议 → `ended` → GUI 会话清空。

订阅 fan-out、重启恢复、并发 claim 等高价值但较慢的场景留在 `full`。

## 4. 具体实现

### 4.1 统一运行入口与解释器

新增 `scripts/test-integration.py`，支持 `--suite smoke|full|live`、`--workers N`、`--list`、`--report-dir`。`--workers 1` 为串行诊断入口；§4.6 的并行与超时管理也由同一入口承担，避免两套收集规则。

`scripts/test-smoke.sh` 只做解释器选择和参数转发，示意如下（脚本及 runner 尚未实现）：

```bash
#!/usr/bin/env bash
set -euo pipefail
ROOT=$(git rev-parse --show-toplevel)
if [[ -n "${INTEGRATION_PYTHON:-}" ]]; then
  TEST_PYTHON="$INTEGRATION_PYTHON"
elif [[ -x "$ROOT/.venv-local/bin/python" ]]; then
  TEST_PYTHON="$ROOT/.venv-local/bin/python"
else
  TEST_PYTHON=$(command -v python3)
fi
exec "$TEST_PYTHON" "$ROOT/scripts/test-integration.py" --suite smoke --workers 1 "$@"
```

runner 以 `sys.executable` 启动测试子进程；解释器必须与安装依赖的解释器相同。子进程 `cwd` 固定为仓库的绝对路径 `integrations/`，用 `python -m unittest <module> -v` 运行当前 `from test_bed import ...` 风格的测试。不要设置相对于该 cwd 又重复一层的 `PYTHONPATH=integrations`。

**测试收集契约**：

- smoke 显式包含 `test_smoke`、`test_log_platform`、`test_deploy_scripts`、`test_skeleton`。
- full 包含 smoke 与其余所有普通 integration 用例；即使已运行 smoke，也不从 full 排除静态用例。
- live 显式包含 `test_log_platform_live`；不因当前 PATH 上恰好有真二进制就混入普通 full。
- 使用 unittest discovery / loader 收集实际 test id；`test_bed.py` 是 helper，不作为空测试文件调度。收集或导入失败、意外空 suite、未知新增测试分类都应报错，不得当作“0 项通过”。
- `--list` 输出 test id 清单。full 与 live 的并集应等于默认 discovery 的测试集合，二者不重叠；smoke 是 full 的子集。串行与并行使用完全相同的 full 清单。
- 原有 `discover -s integrations` 仍作为对照入口；它可能包含按环境 skip 的 live 测试，比较时明确这一差异，不能只比较退出码或历史数字 52。
- JSON 报告记录 collected / executed / passed / failed / error / skipped / timed-out 数量与 id；live 显式执行时缺二进制应前置失败，避免专用任务只得到全 skip。

smoke 输出测试实际耗时；依赖安装与进程启动、测试主体、清理分别计时。20s 的性能目标与用于终止卡死进程的硬超时分开记录；门禁如何使用目标仍沿用 §4.8 的提案，本轮不调整。

### 4.2 `integrations/test_smoke.py`

单 class、单线性方法，单 bed，复用真实 HTTP / WS 契约与当前 stub 组件。下面是验收设计，不是可直接复制执行的完整测试；涉及新 helper 的部分随对应任务实现。

| 步骤 | 必须观察的事实 | 断言与同步方式 |
|---|---|---|
| 未授权 → 授权 | 未授权提示；OAuth 与所需个人 token 保存成功 | 复用授权流程，验证凭据状态；用新 bed，避免历史授权污染 |
| 上线 | 成功结果与唯一 session | 校验目标 owner / meeting_no / session_id，不只检查回复包含某段文字 |
| GUI 发现 | 同一 device-flow token 能发现本次会话及 recorder args | 保留 device token，后续用它验证会话清空；拆出 `gui_sessions(device_token)` helper，`recorder_args` 复用该查询 |
| 推流与字幕 | started、ack、stream_end / stopped；本次 session 的字幕实际持久化 | WS 用上下文管理或立即注册清理；查 `context` 中本次 session 的预期字幕，不能仅靠 ack 或 `pending_model_inputs` |
| 决策与投递 | 本次会话生成的决策经过 gateway → advisor → Bot 到达 owner | 按本次 session 的 outbox / delivery_id 关联消息与持久化结果，等待本次目标投递成功，不能误匹配其他通知 |
| 卡片与按钮 | 真实渲染为 schema 2.0；一个 callback 完成业务动作 | `render(card).content["schema"] == "2.0"`；使用生成的按钮 value 调用 `service.handle_card` 并等待结果，不能只检查内部 view 或手写回调参数 |
| 结束与清空 | 同一个 session 正常结束；原 device token 查不到该会话 | 验证 end 回执、目标 session 存在且 phase=ended、无强制结束原因，再查询 GUI；禁止用可能对空集合返回 True 的 `all(...)` 证明结束 |

卡片与按钮步骤可用“结束会议”按钮完成最后一步，避免为覆盖按钮额外开一场会。已有 `test_bot_dialogue.test_single_card_buttons_and_context_survive_bot_restart` 的 `render(card)` / `handle_card(...)` 调用可作为参考；smoke 不加入重启或重复点击场景。

**关键约束**：

- `OutboundMessage.view` 是内部展示模型，没有 `schema`；必须进入实际 renderer。FakeImBus 仍捕获真实 OutboundMessage，不替换 renderer。
- `pending_model_inputs` / outbox pending 是瞬时状态，快速 profile 下可能观测不到。字幕用持久化 context，投递用目标 delivery 的终态；现有 API 投影若足够也优先使用，不新增仅供测试的业务 HTTP 端点。
- 不限制“断言块 ≤6”；覆盖清单与可读性优先。失败信息包含步骤、session、最近状态和服务日志。
- bed 在启动前注册 `addClassCleanup(bed.stop)`；单方法用例也可用 `addCleanup`。启动内部负责部分失败清理，WS 建立后立即注册 close，断言中途失败也能释放资源。
- 所有 helper 接收同一旅程的剩余 deadline；不能每进入一个 helper 就重新获得完整超时。
- smoke 在当前参数下先跑通再计时，不依赖尚未实现的 fast profile 才能满足覆盖。压小轮询后再次确认字幕、决策与投递的关联断言仍成立。

### 4.3 `TestBed` 改造

1. **阶段计时与失败可见**：为每次 bed 分配 id，记录启动 / 健康检查 / Bot 就绪 / stop。等待服务就绪时同时检查 `proc.poll()`；进程已退出立即报告退出码和日志，不耗尽健康检查超时。
2. **启动不重试**：删除 `start()` 的 `range(2)`；保留首次异常链。先保存 auth / gateway / advisor 日志与 fake STT 异常，再清理部分启动的资源。不得让 `stop()` 删除唯一失败证据，也不得把清理异常覆盖为唯一错误。
3. **幂等、完整的生命周期**：`stop()` 可重复调用；停止 Bot / STT、关闭 store / WS / 日志、结束线程、终止并 wait 子进程。先发终止信号，并在共享清理预算内等待，必要时 kill 后仍 wait 回收。发现线程未结束要显式失败，不只清空线程列表；更外层由 runner 终止文件进程组。
4. **状态隔离**：优先为用例分配唯一 actor / meeting；在启动成本实测占比明显时才继续共享 bed。`reset()` 必须恢复 Bot poller 状态、结束 running / paused / draining 会话、确认 claims 释放、目标 jobs / outbox / notifications 无未完成项、关闭 ingest，并隔离消息计数与 stub 序号。恢复不了就使当前用例清理失败并结束 bed，不能带污染继续跑。重启/故障注入类优先独立 bed。
5. **等待统一**：`wait_event(predicate, deadline, desc)` 接收剩余预算，返回最后观测值或抛带上下文的超时；只重试明确可恢复的连接未就绪等异常，其余异常立即失败。清理等待也必须检查结果。predicate 内 HTTP / WS timeout 不得大于剩余预算。
6. **fast profile 显式启用**：先保持既有测试默认参数，按用例标记后逐步迁移到 `TestBed(fast=True)`；只传入确认在当前测试中生效且不改变断言分支的参数。默认生产 profile 与测试时间边界 profile 的参数写入报告。不要一开始全局缩短 reply validity、approval TTL 或 drain deadline。

### 4.4 有效时间参数与端口回报

#### 时间参数

- 当前可确认的优化候选为 supervisor `poll_interval`（默认 0.5s）；先新增 `--poll-interval`，完成正数 / 有限值校验、settings 映射、默认值不变的单测与 README，再让 TestBed fast profile 传入候选值 0.05s。用分段报告验证收益与额外 CPU / DB 轮询成本。
- `batch_seconds`、`reply_interval_seconds` 当前无读取点，本任务不暴露、不赋予新逻辑。若后续清理这两个历史字段，另立独立任务，不能算作本方案提速。
- 现有 `observe_poll_s` 只有启用 meeting observer 才有意义；当前 calendar stub bed 未启用真实 observer，不能声称把它改小可加速该床。
- drain deadline、reply validity、approval TTL 是业务边界。普通黄金链路验证正常 drain，断言未走 forced-end；专门的 deadline 用例可设置短 deadline，但必须保证 reply validity 更长且 Bot 确实停止，避免实际测成“回复过期后结束”。
- 时间边界的密集组合优先在现有可注入 clock 的单测验证；进程级 full 保留真实经过时间的代表用例和默认参数兼容性用例，列明具体 id 与参数，不能只写“保留 fast=False”。

#### 端口 0 与结构化 ready 协议

该项跨 auth / llm-gateway / advisor 入口与 advisor ingest，不只是 TestBed 修改。每个服务新增可选 `--ready-file <absolute path>`：仅在所有必要监听已绑定且初始化成功后，将含 service、pid、实际监听 host / port 的 JSON 原子替换写入 bed 独立目录；不包含 token。仅显式开启时写文件，默认启动行为不变。

| 组件 | 必须完成的启动接线 |
|---|---|
| auth | bind `--port 0` 后获取实际端口；stub 场景下 base_url / redirect_uri / 凭据管理链接使用实际端口。先核对 config / service 构造顺序，显式配置的生产 public base_url 保持原义 |
| gateway | bind `--port 0` 后回报实际 API 地址；若配置 auth URL，使用 auth 回报的地址 |
| advisor ingest | 持有 `websockets.serve` 的实际 server / sockets，将实际端口回传启动线程；不能继续回报传入的 0 |
| advisor API | API 与 ingest 均就绪后回报两者地址；本地测试 advertised ingest URL 使用实际端口，显式生产 `--ingest-url` 保持原义 |
| TestBed / restart | auth / gateway / STT 地址确认后再接线 advisor 与 Bot；每次启动/重启使用新的 ready 文件并校验 pid，避免读到旧地址；restart 也移除 `free_port()` |

实际端口未知时不能先访问 healthz 来发现它。ready 协议负责发现，随后在同一启动 deadline 内完成健康与 ingest 就绪验证。普通人类日志仅用于诊断，不作为解析协议。保留的 live 真二进制端口分配另行说明，不能声称本项解决了全仓所有 `free_port()`。

### 4.5 按语义治理等待

| 等待类别 | 正确写法 | 禁止的替换 |
|---|---|---|
| 成功事件 | 等待本次会话的持久化事实、目标任务终态或协议回执；轮询允许短 interval | 把所有 timeout 当作固定耗时，或只缩短上限来制造“提速” |
| 无副作用 | 等待相关 generation 的决策、投递任务处理完成及可验证的 poll 周期，再检查目标 recipient / event 无错误投递；若当前没有完成信号，保留有界观察窗口并注明依据，后续补最小同步能力 | `wait_until(没有消息)`；它在错误消息尚未到达时立即通过 |
| 时间边界 | 使用单测 clock 验证临界点；真实进程代表用例验证 deadline 前后的行为、原因和时间范围 | 用很小的 TTL 把正常 drain 变成 forced-end，或把过期当作撤销成功 |
| 恢复与清理 | 恢复 poller / session 后等待明确终态；失败必须检查并报告 | 忽略 `wait_until` 返回值、吞异常，随后继续下一例 |

逐文件处理：

- `test_m2_s3`：审批前不投递、撤销后不投递属于无副作用断言，按 generation / recipient 关联持久化投递结果；结束后拒绝订阅等待目标 session ended；teardown 显式验证 ended 与 claim 释放。不能删除负向断言的观察语义。
- `test_sm_states`：重启 poller 后的“不补发”需要确认恢复后的处理周期与 outbox 终态；deadline 用例保留明确的 forced reason；teardown 覆盖 paused / draining，不只检查“不在 running”。
- `test_m1_s4`：断线、重启前等待需要持久化的 ack / job / source 状态；重复事件用唯一 message_id，确认原事件已处理以及重复事件已被消费或拒绝，再断言副作用计数。
- `test_m1_s5_latency`：保留 warm-up 的条件等待；延迟分解改用持久化 job / outbox 时间戳或处理完成证据，避免 pending 窗口消失。性能测量 profile 单独注明，不用 fast profile 的结果冒充默认节奏延迟。
- `test_bot_dialogue`：现有卡片等待已是条件等待，只统一 deadline / 错误上下文；按分段数据决定是否减少重复启动。
- `test_m1_s1`：字幕断言改看本次 session 的 context 内容，不能要求瞬时 `pending_model_inputs >= 1`；单文件、单方法与改变执行顺序时都应通过。

### 4.6 有界执行与文件级并行

runner 用标准库直接管理测试子进程；可用 `ThreadPoolExecutor` 调度多个 `Popen` 的等待，不额外叠加 ProcessPool。每个测试文件由独立 Python 进程执行，方法仍按 unittest 的正常规则串行运行；支持 workers=1 / 2 / 4，默认值根据实测资源占用确定。

**初始超时预算（实施后由基线校准；属于执行保护，不是性能达标声明）**：

| 层级 | 初始预算 | 行为 |
|---|---:|---|
| bed 完整启动 | 15s | 多组件共用一个 deadline；任何组件退出立即失败 |
| 普通单用例 test 主体 | 60s | fixture 单独计时；超时诊断带完整 test id，不能给每个 helper 重新计时 |
| smoke 文件 | 45s | runner 强制执行，超时保存日志并清理 |
| full 单文件（含 fixture） | 120s | runner 强制执行；慢例需要有依据的显式例外，不隐式无限等待 |
| full 整套 | 300s | 到期取消未启动任务，终止所有仍在运行的测试文件 |
| 统一外层清理宽限 | 5s | 不随 worker / 子进程数累加；到期 kill 并 wait 回收，报告清理失败 |

单用例预算首先传给 helper，并由文件子进程内的 watchdog 覆盖不响应 helper deadline 的阻塞；最外层父 runner 的文件超时负责兜底，不能仅用 `future.result(timeout=...)` 假装已经停止测试。需要确保 watchdog 自身不会等待阻塞的测试线程才能退出。live 使用独立、显式配置的文件 / 整套超时，不继承普通 full 的性能目标。

**进程与日志所有权**：

- runner 对每个文件用 `start_new_session=True` 创建进程组；TestBed 启动的子进程继承该组，不再自行脱离，所有测试拥有的后台进程均受其管理。
- 超时或 Ctrl-C 时先保存 runner 输出、已有 ready 信息和诊断；给文件组发送终止信号，清理宽限后 kill 剩余进程并 wait。即使文件进程已退出，也要处理仍持有输出管道或监听的后代，不能无限等待 `communicate()`。
- 普通失败也要核查资源释放。部分启动失败、断言中断、`setUpClass` 失败都要保留原始故障与清理结果；文件日志在失败/中断时仍可读取。
- 输出按文件保存并缓冲展示：成功一行（用例数 / 耗时），失败输出 test id、步骤、退出原因、最后状态和日志路径。临时资源可删，但失败证据写到 runner 的 report-dir 后再清理。
- 只终止本次 run 创建的进程组，不使用模糊 `pkill` 或按服务名清理用户进程。

**并行启用前提**：端口 0 与 restart 通过；每文件独立目录、DB、ready 文件、日志和可变配置；共享 seed / cache 等资源要明确只读或隔离；用例单独执行与打乱顺序可通过。先跑 workers=1，再对照 workers=2 / 4，核对实际执行 test id、结果和资源残留；不靠降低并发重试掩盖首次失败。

### 4.7 CI 接入（运行环境与依赖）

本节只修正可运行性，沿用原方案的 job 选择与触发提案。当前 workflow 的其他 steps（scripts / prompt-studio 等）须保留；替换 integration runner 不得顺便漏掉它们。

```yaml
smoke:
  runs-on: ubuntu-latest
  steps:
    - uses: actions/checkout@v4
    - uses: actions/setup-python@v5
      with:
        python-version: "3.14"
        cache: pip
        cache-dependency-path: |
          advisor/pyproject.toml
          bot/pyproject.toml
          auth/pyproject.toml
          stt-server/pyproject.toml
          llm-gateway/pyproject.toml
          shared/pyproject.toml
    - run: python -m pip install -e ./shared -e './advisor[dev]' -e ./bot -e ./auth -e ./stt-server -e ./llm-gateway
    - run: ruff check --config advisor/pyproject.toml integrations
    - run: INTEGRATION_PYTHON="$(command -v python)" bash scripts/test-smoke.sh
    - uses: actions/upload-artifact@v4
      if: always()
      with:
        name: smoke-report
        path: test-results/integration/

integration:
  # 原门禁提案保持：仍在 PR / nightly / 手动触发，push 到分支不再跑
  if: github.event_name == 'pull_request' || github.event_name == 'workflow_dispatch' || github.event_name == 'schedule'
```

`advisor[dev]` 提供 Ruff；`stt-server` 是 `test_skeleton` 的真实 import 依赖。首次接入需在干净环境验证实际安装是否需要系统包，并单独记录安装耗时，不假定 pip cache 命中就等于零成本。runner 默认 report-dir 为仓库下 `test-results/integration/<run-id>/`，不把报告自动提交进仓库。

保留现有 full 的 3.11 / 3.14 矩阵，用矩阵版本区分 artifact 名。手动 / schedule 的 workflow 声明按既有提案补全；只写 job `if` 不会创建对应触发事件。串行诊断使用同一个 runner 的 `--workers 1`，不需要为兜底在每次 CI 再重复执行一套 full。

### 4.8 `AGENTS.md` 门禁改写

把「每次 commit 前必须运行所有测试（包括 integration）」改为：

```text
- 每次 commit 前：模块 ruff/pyright/单测 + `bash scripts/test-smoke.sh`；smoke 必须 <20s。
- push/PR/发版前：完整 `python -m unittest discover -s integrations`（或并行 runner）。
- 发版/nightly：full + 环境类（`test_log_platform_live`）。
- 新增关键链路必须同步加入 smoke；smoke 超预算的用例归 full。
```

文档类 commit 仍免测。

## 5. 文件处置表

| 文件 | 分层 | 理由 |
|---|---|---|
| `test_smoke.py`（新增） | smoke + full | 黄金链路，单 bed |
| `test_log_platform.py` / `test_deploy_scripts.py` / `test_skeleton.py` | smoke + full | 不启动 bed 的轻量检查；skeleton 需要 stt-server 等模块可导入 |
| `test_m1_s1` | full | 保留原有主链路与拒绝场景；修正瞬时队列断言 |
| `test_m1_s2` / `test_m1_s6_nsdp` / `test_rich_text` / `test_session_modes` / `test_gui_version_gate` | full | 功能面广 |
| `test_m1_s4` / `test_m1_s5_latency` / `test_m2_s3` / `test_sm_states` / `test_bot_dialogue` / `test_credentials_manage` / `test_bed_up` | full | 慢/状态密集 |
| `test_log_platform_live` | env/live | Linux + 真二进制 |

## 6. 任务拆解（每项一个 commit，测试通过后提交）

本次文档修订归属 T71，不代表下列代码任务已完成。实施时遵循届时有效的 `AGENTS.md`，本轮不决定门禁变更；技术任务不依赖降低门禁才可验证。

**P0 · 测量与有界失败**

- **P0.1 基线与报告**：增加 suite / fixture / bed / wait 阶段计时及 JSON 报告，收集至少 3 次串行基线，说明首次失败与重跑；拆解可追溯的 20+ 分钟成本。验收：总 wall time 与分段统计口径明确，无“文件总耗时=启动耗时”的推导。
- **P0.2 串行 runner 与资源上限**：先实现 full / live 收集、`--list`、`--workers 1`、文件与 suite 硬超时、进程组清理与日志归档；单用例 watchdog 和剩余预算接线一起完成。验收：测试清单无遗漏；故意卡住一个子进程和手动中断均能在预算内结束，无后代进程遗留，首次错误可定位。
- **P0.3 TestBed 生命周期**：取消启动重试，提前检查子进程退出，部分启动失败清理、幂等 stop、kill 后 wait、线程退出确认、失败证据保存。验收：故意令 advisor 启动失败能立即定位；停止动作重复调用安全，正常路径不产生资源残留。

**P1 · 断言与有效时间参数**

- **P1.1 等待与隔离**：统一 deadline / wait_event，按 §4.5 区分成功、无副作用和时间边界；reset 显式验证，恢复不了则结束 bed；修复现有瞬时队列断言。验收：受影响用例可单独、逆序及带记录 seed 的随机顺序执行；失败的清理等待不会被忽略。
- **P1.2 黄金链路 smoke 与入口**：新增 §4.2 的完整检查、必要的 GUI 查询 helper、smoke 分类和 `test-smoke.sh`，作为同一可运行任务提交。验收：本地与不含 `.venv-local` 的干净环境都能运行；正常结束未走 forced-end；故意破坏渲染、字幕落库或 GUI 清空时相应检查失败。
- **P1.3 有效参数支持**：advisor 先新增 `--poll-interval` 的解析、有限正数校验、settings 映射、默认值兼容与 README。验收：生产默认值不变，无未使用的新配置字段。
- **P1.4 按用例启用 fast profile**：依赖 P1.3，TestBed 才开始传新参数；列出默认节奏、短 deadline 和 fast 用例的具体 id 与参数关系。验收：报告证明实际加速来源，正常 drain / forced deadline / 过期仍分别验证，延迟测量 profile 不混用。

**P2 · 端口与启动接线**

- **P2.1 auth ready 协议**：可选 ready-file、真实 bind 端口、stub 本地 base_url / redirect 接线；覆盖 OAuth、device-flow 与凭据表单链接。
- **P2.2 gateway ready 协议**：可选 ready-file 与真实 API 地址，默认行为不变。
- **P2.3 advisor / ingest ready 协议**：回传 ingest 实际端口，API 与 ingest 均就绪后回报；区分显式 advertised URL 和测试动态 URL。
- **P2.4 TestBed 使用 ready 地址**：依赖 P2.1–P2.3，再替换首次启动与 restart 的 `free_port()`；校验本次 pid 与 ready 文件。验收：真实地址互通、重启不读旧地址，full 连续运行无端口占用失败。

每个服务的 ready 支持先独立提交，旧 TestBed 在能力齐备前仍用原接线，保证中间提交可运行。端口实现所需的行为测试归属相应模块，不只检查 CLI 出现了新参数。

**P3 · 并行与 CI 运行环境**

- **P3.1 有界并行**：依赖 P0 与 P2，在同一 runner 启用文件级 workers=2 / 4；校验测试清单、输出归档、资源隔离和失败取消。验收：串行 / 并行执行 id 与结果一致；比较耗时、资源峰值与首次失败率，选定默认 worker 数。
- **P3.2 CI 接入**：修正解释器选择、dev / stt-server 依赖、YAML、report artifact；full 使用同一 runner 与既有版本矩阵，保留其他测试步骤。验收：干净环境可运行，失败/超时也上传报告；不通过每次重复跑串行 full 实现兜底。

原方案的门禁相关待办保持为独立提案：更新 `AGENTS.md`、新增 smoke job / 收窄 full 触发、补充 schedule / 手动触发。本轮不调整其策略，也不把它们当作已经生效。

**P4 · 按测量结果决定的可选优化**

- 仅当报告证明反复启动占主要成本，再考虑共享 bed 或按需启动组件；先定义状态所有权与 reset 验证，不能仅为了节省启动把重启/故障测试并到同一全局床。
- 保留代表性真实进程契约；按需启动不得通过 mock 跨模块契约改变 full 的验证内容。

## 7. 验收指标

### 正确性与覆盖

- smoke 单 bed，覆盖 §3 的七项事实；卡片进入 renderer 并执行 callback，字幕查持久化事实，结束验证目标 session 与原 device token 的 GUI 结果。
- 普通 full 与 live 的并集等于 discovery 实际清单；smoke 属于 full。原 52 项仅作审查时点的规模参考，新增 smoke 后用实际 id 清单核对，不写死总数。
- 串行 / 并行使用相同 test id 与 profile。以单例、逆序、随机顺序检查共享状态；无副作用断言不能退化为立即检查“暂时没有消息”。
- 默认参数兼容性、正常 drain、forced deadline、撤销/审批、重启与延迟测量都有明确归属和不同的判定依据。

### 成功路径性能

- 同一机器 / Python / profile 下，包含 fixture 与清理的 smoke 执行目标 <20s；full 串行中位数 <2min、并行中位数 <1min。至少 10 次样本报告中位数 / P95 / 最大值，失败不能从统计中静默剔除。
- 原 CI <60s（含安装）的预算需在干净 runner 实测；分别报告安装、测试、归档耗时。没有实测前不承诺含网络安装的总时长。
- integration 不为模块单测总耗时背书；日常 commit 的预算与触发规则仍见原门禁提案，本轮不据此宣称总门禁已降到 15–20s。

### 失败路径与稳定性

- 服务启动后立即退出：首次失败即报错，不重试，不等待完整健康检查超时；未就绪但未退出的服务在启动 15s 预算内失败。
- 故意卡住 smoke / full 文件 / 整套：分别在 §4.6 的硬预算加最多 5s 清理宽限内退出，并保留 test id、步骤、退出原因与日志。
- 断言中断、部分 startup 失败、Ctrl-C 与 teardown 失败后，均无本次测试拥有的存活进程组、监听、线程或连接；成功路径也检查清理结果。
- 10 次 full 全绿、无启动重试只是初步稳定性验收；保留以后每次首次执行结果，持续记录失败率、超时率、清理失败与耗时分布。复跑绿不能覆盖首次红。

## 8. 风险与回滚

| 风险 | 缓解 |
|---|---|
| 归因错误，新增参数无收益 | 分段基线先行；只优化真实读取且对当前场景生效的参数；保留调整前后报告 |
| fast 改变行为分支 | 默认不全局启用；时间边界用例明确参数关系；正常 drain 必须没有 forced reason |
| 无副作用断言过早通过 | 用目标任务 / generation 与投递周期完成作为屏障；缺少完成信号时保留有依据的观察窗口 |
| ready 协议扩大生产影响 | 可选参数、默认行为与显式 public URL 不变；按服务先支持、TestBed 最后接入 |
| 并行使竞态与资源争用放大 | 文件级隔离；1 / 2 / 4 workers 对照；保留首次失败和资源报告 |
| 外层 timeout 失效或杀错进程 | runner 拥有文件进程组；硬终止与回收不依赖被测线程响应；只清理本次 run 的组 |
| reset 不完整导致顺序污染 | 清理失败显式失败并结束 bed；单例与随机顺序验证；故障注入优先独立 bed |
| 环境类混入 full 或缺依赖全 skip | 显式 full / live 清单；live 缺二进制前置失败；报告实际执行与 skip id |
| 清理删除失败证据 | 日志先复制到 report-dir，再移除临时资源；CI 在失败/中断时也归档 |
| 指标靠少跑或漏跑变快 | 对照 test id 清单与 profile；报告安装、fixture、test、清理的独立口径 |

**回滚**：计时、runner、等待修复、参数、各服务 ready 支持与 TestBed 接入按任务独立提交。关闭 fast / 并发可回到同入口串行诊断；回滚端口接线时按依赖逆序处理。生命周期修复不应通过恢复启动重试来回滚。门禁相关变更的采纳或回滚不在本次技术修订中决定。

## 9. 不做的事

- 不把慢用例删掉或改成 mock 版塞进 smoke。
- 不在 `full` 中绕过真实子进程契约。
- 不引入 `pytest` 作为唯一测试框架（除非后续明确需要 marker/并行生态）。
- 不以「跳过/重试」掩盖 flaky。
- 不为了让历史配置字段生效而新增批处理或节流业务逻辑。
- 不靠压小所有 timeout 或忽略清理失败制造提速。

## 10. 附录：实施前后运行入口

以下是入口约定；新 runner / helper 尚未实现，不能把命令列在这里视为已验证。

```bash
# 当前串行基线（在仓库根目录执行）
/usr/bin/time -p .venv-local/bin/python -m unittest discover -s integrations -v

# runner 完成后：列清单、串行、并行；同一解释器与同一 suite
.venv-local/bin/python scripts/test-integration.py --suite full --list
.venv-local/bin/python scripts/test-integration.py --suite full --workers 1
.venv-local/bin/python scripts/test-integration.py --suite full --workers 4

# smoke 通过 wrapper 选择解释器；也可显式指定
bash scripts/test-smoke.sh
INTEGRATION_PYTHON="$(command -v python3)" bash scripts/test-smoke.sh

# 真二进制环境单独执行
.venv-local/bin/python scripts/test-integration.py --suite live --workers 1
```

故障注入验收由实现任务补充准确命令和具体测试 id：启动参数无效 / ingest 监听失败、子进程启动后退出、阻塞用例、Ctrl-C、部分 startup 清理、日志保留与 kill 后回收。仅验证正确的生命周期行为，不能写只复刻 runner 实现细节的测试。

## 11. P0.1 实测基线（2026-12-15）

命令：`.venv-local/bin/python scripts/test-integration.py --suite full --workers 1`（commit `79c69f3`，工作区有 T71 改动）。报告保存在 `test-results/integration/<run-id>/`（已 gitignore，不入库）。

三次串行基线（同一机器 / Python / profile）：

| 次数 | wall | health_wait 合计 | 是否发生 40s 启动超时重试 |
|---|---:|---:|---|
| 1 | 224.84s | 51.04s | 是（`test_m1_s5_latency`） |
| 2 | 226.87s | 50.77s | 是（advisor healthz timeout） |
| 3 | 187.56s | 10.68s | 否 |

- 每次均为 **50 tests / 16 files，全部通过**；中位数约 **225s**。
- `bed_ready`：三次分别为 13.07s / 12.53s / 11.98s（22 次），最大 <1.2s。**启动不是主成本**，原“约 21 次 × 2.8s ≈ 60s”的估算作废。
- 等待侧（三次基本稳定）：`drain_acks` 20 次约 **89s**；`bus_message` 104 次约 21–24s；`wait_until` 33 次约 8–9s。
- 最慢用例：`test_m2_s3.test_full_s3_flow...` 27.25s、`test_m1_s4.test_advisor_restart...` 22.06s、`test_m1_s4.test_recorder_disconnect...` 21.23s、`test_sm_states.test_drain_deadline...` 15.86s、`test_sm_states.test_reopen...` 11.84s。
- **flaky 实证（严重）**：3 次运行中 **2 次** 命中 advisor `healthz` 等满 **40s 超时**，`TestBed.start()` 重试第二次 0.6s 内成功。超时那次的四个子进程日志已被 `stop()` 的临时目录清理删除，根因不可查。这既解释了耗时在 187s / 225s 间跳动，也直接验证了 P0.3（去重试、保留失败证据）和 §4.6（有界启动）的必要性；但**不能先删重试再修根因**，否则当前约 2/3 的运行会直接失败。
- 结论：当前耗时主要来自真实业务等待（drain / 决策投递）与被重试放大的失败路径，而不是进程启动。P0.3 应优先诊断 advisor 冷启动偶发 40s 不健康，再收紧启动预算。

## 12. P0.2 有界执行实测（2026-12-15）

`scripts/test-integration.py` 增加：

- 每个测试文件独立进程组（`start_new_session=True`）；超时 / Ctrl-C 先 SIGTERM 整组、grace 5s 后 SIGKILL，并 `wait` 回收。
- 硬预算：full 单文件 120s、suite 300s；smoke 单文件 45s、suite 120s；live 单文件 300s、suite 900s；单用例 watchdog 60s。均可通过 `--timeout-file` / `--timeout-suite` / `--timeout-case` / `--cleanup-grace` 覆盖。
- 子进程监视父 runner：父进程被 SIGKILL 后，文件子进程会终止自己的进程组，避免 TestBed 后代成为孤儿。
- 超时/中断仍写 `report.json` 与每个文件日志；`not_run`、`timed_out`、`cleanup_ok` 进入报告与退出码。

验收实测：

| 场景 | 结果 |
|---|---|
| 正常 full（默认预算） | 50 项全绿，wall 192.51s，无 timeout / cleanup 失败 |
| `--timeout-file 0.5 --timeout-suite 4` | 8 个文件按时超时终止，其余 8 个 `not_run`，`cleanup_ok=True`，无 `m1-bed-` 残留 |
| 运行中 SIGINT runner | 退出码 130，`interrupted=True`，报告落盘，无残留 |
| 运行中 SIGKILL runner | 文件子进程 watchdog 在 ~1s 内终止整组，无残留 |
| 合成 10s 阻塞用例 + `--timeout-case 0.5` | 0.51s 记录为 `timed_out` error，`addCleanup` 正常执行 |

剩余缺口（后续任务）：P1.1 把剩余 deadline 传入各 helper，减少 watchdog 触发时的半初始化资源；P1.2 补 smoke；P3.1 并行。

## 13. P0.3 TestBed 生命周期（2026-12-15）

### 13.1 根因

P0.1 基线里 advisor 冷启动偶发 40s 不健康，实测得到两个叠加原因：

1. **`free_port()` 会返回重复端口**：连续 `bind(0)` 后立刻关闭，下一次可能拿回同一个号。advisor 的 API / ingest 端口可能相同。
2. **端口被内核当作临时源端口借走**：四个端口关闭后、子进程 bind 前，advisor/auth/gateway 的出站连接可能用同一号做源端口（macOS 临时端口段 49152+），导致 advisor ingest `bind 0.0.0.0:<port>` 报 `EADDRINUSE` 退出。
3. **健康检查不看进程退出**：`wait_healthz` 只轮询 HTTP，advisor 已退出仍会等满 40s；`start()` 的重试把这次失败掩盖，并删除临时目录里的唯一日志。

### 13.2 修复

- `free_ports(n)`：在 **20000–30000**（低于 macOS/Linux 临时端口段）随机选端口，同时持有全部 socket 到分配完成，保证互不相同；fake STT 先于端口分配启动，避免它抢走刚释放的号。
- `wait_healthz(url, proc=..., name=..., log=...)`：每轮检查 `proc.poll()`，进程退出立即抛 `StartupError`，附该组件日志尾部；超时也不再返回 False。
- **取消启动重试**（P0.3 目标）：200 次连续 `TestBed().start()/stop()` 冷启动 0 失败。
- 失败证据：`INTEGRATION_BED_ARTIFACT_DIR` 下按 `bed-<pid>-<n>-attempt<k>` 保存各组件日志与 pid/returncode 摘要，再清理临时目录。
- `stop()`：幂等；Bot poller 用 5s 上限并检查线程存活；fake STT 线程存活检查；子进程 SIGTERM → wait → SIGKILL → wait；关闭日志；清理异常汇总后在 `raise_cleanup=True` 时显式抛出。

> 说明：`free_ports()` 是当时的过渡方案；P2 已用结构化 ready 协议替换 TestBed 的端口分配。P3 并行下的跨进程资源隔离仍需在并行 runner 中验证。

### 13.3 验收实测

| 场景 | 结果 |
|---|---|
| 200 次连续冷启动（无重试） | 0 失败，无 artifact |
| 注入 ingest 端口占用 | 0.85s 抛 `StartupError`，含 `address already in use` 与 advisor 栈，artifact 保存，无孤儿 |
| 同一 bed 连续 `stop()` 两次 | 第二次 no-op，`cleanup_errors=[]` |
| full 连续两次 | 50 项全绿，192.52s / 192.86s，`health_wait` 约 10–11s，无 40s 重试 |

## 14. P1.2 黄金链路 smoke（2026-12-15）

### 14.1 产物

- `integrations/test_smoke.py`：单 class、单线性方法、单 bed，覆盖 §4.2 的七步：
  1. 未授权提示 → fake OAuth → 校验 NSDP/Jira token 已保存；
  2. 上线成功，按 owner / meeting_no / 唯一 session_id 校验；
  3. 同一 device token 经 `gui_sessions()` 发现本次会话及 recorder args；
  4. WS `started`、≥10 ack、`stream_end`/`stopped`，本次 session 的 `context` 含 fake STT 字幕；
  5. 按本次 session + recipient + `outbox.uuid`（即 `delivery_id`）等待 IM 投递 `sent`，并核对 DM 内容与会议号；
  6. `render(status_card).content["schema"] == "2.0"`，用卡片生成的 end 按钮 `value` 调 `handle_card`；
  7. 等待 `session.ended` 回执、目标 row `phase=ended` 且 `drain_forced_reason is None`，再用同一 device token 确认 GUI 已清空。
- `scripts/test-smoke.sh`：解释器选择与 `--suite smoke --workers 1` 转发。
- `TestBed.gui_sessions(device_token)`：拆出 GUI 查询；`recorder_args()` 复用并支持传入已有 token。

### 14.2 验收实测

| 场景 | 结果 |
|---|---|
| smoke 连续 5 次 | 14 项全绿，整套 7.2–8.3s；黄金链路 2.18–2.68s；远低于 20s 目标 |
| full（含 smoke） | 51 项全绿，188.45s，无 40s 重试 |
| 收集契约 | smoke 14 ⊂ full 51；full ∩ live = ∅；full ∪ live = 53 |
| 稳定性 | 新 bed、无历史授权污染；WS 用上下文管理；按钮走真实 renderer + `handle_card` |

订阅 fan-out、撤销、重启/断线恢复仍只在 full；门禁（§4.8）与 CI 触发规则本轮未改，待 D1 决策。

## 15. P1.3 有效时间参数（2026-12-15）

- advisor `serve` 新增 `--poll-interval`，默认 **0.5s**，映射到 `AdviserSettings.poll_interval`；校验必须为正且有限（拒绝 `0`、负数、`nan`、`inf`），默认启动行为不变。
- CLI 构造拆为 `build_parser()` / `build_settings(args)`，校验在打开数据库前完成；`main()` 仅负责把 `ValueError` 转成 `parser.error`。
- 新增 `advisor/tests/test_cli.py`：默认值、显式 `0.05`、非正/非有限拒绝、既有预算校验仍在。共 4 项，advisor 单测 414 项通过。
- `docs/DEPLOYMENT.md` 记录新参数；TestBed 尚未传 `--poll-interval`，按用例启用属于 P1.4，避免提前改变时间边界用例。

## 16. P1.4 按用例 fast profile（2026-12-15）

- `TestBed(fast=True)` 只改两个工程轮询：advisor `--poll-interval 0.05`、fake BotService poll `0.05`；默认床仍为 `0.5` / `0.1`。其余预算（drain deadline、reply validity、approval TTL、NSDP nag）不变。
- 已启用：`test_m1_s1`、`test_m1_s2`、`test_m2_s3`、`test_m1_s4`、`test_bot_dialogue`、`test_rich_text`、`test_m1_s6_nsdp`（共 12 个 bed）。
- 保持默认：`test_sm_states`（drain deadline 边界）、`test_session_modes`（3s drain 边界）、`test_m1_s5_latency`（延迟测量）、`test_smoke`（黄金链路默认 profile）、`test_bed_up`、`test_credentials_manage`、`test_gui_version_gate`。
- 报告：`bed_ready` 事件记录 `fast`、`advisor_poll_interval`、`bot_poll_interval`；runner 汇总新增 `bed_profiles: fast=N default=M`。
- 实测：full 51 项全绿，181.66s（fast=12/default=11），对比 P1.2 的 188.45s；`bed_ready` 13.29s，`health_wait` 11.24s。收益有限符合预期——主要耗时仍在 `drain_acks` 与真实业务等待，交由 P1.1。

## 17. P1.1 等待语义治理（2026-12-16）

按 §4.5 逐文件处理，目标不是“把 timeout 改短”，而是用本次会话的可验证终态替代固定睡眠：

| 文件 | 改动 |
|---|---|
| `test_m1_s1` | 字幕断言从瞬时 `pending_model_inputs >= 1` 改为等待本次 session 的 `context` 行，并校验包含 fake STT 文本。 |
| `test_m2_s3` | 审批前/撤销后不再 `sleep(1/2)`：按 `session_id + recipient` 等待 outbox 行 `sent`，用 `outbox.uuid`（即 `delivery_id`）关联 DM；审批前断言该 generation 无 B 行；撤销后断言无新 B 行、无新 B 投递、原 pending 行已 `cancelled`、无未终态行；teardown 校验所有 session `ended` 且 `session_claims.active=0`。 |
| `test_sm_states` | teardown 从“非 running”改为等待全部 `ended` 并校验 claim 释放；死 Bot 重启后改为显式 `poll_once()`，不再 `sleep(1)` 证明不补发。 |
| `test_m1_s4` | 重启前等待 `sources.acked_sequence >= 10` 的持久化 ack，并把首段增至 10 帧以真实触发 ACK 窗口；重复事件等待首任务 `done` 后直接断言任务数仍为 1、回复数不增，去掉两次 `sleep(0.5)`。 |
| 保留 | `test_m1_s4` 断线后 0.5s：当前没有公开的“连接已释放”完成信号，保留有界窗口；`test_m1_s5_latency` 的测量循环与各 helper 的有界轮询不改为固定耗时。 |

实测：full 51 项全绿，175.20s（另一次 159.58s）；`drain_acks` 从 89.3s 降到 69.7s，`m2_s3` 负向断言在连续 3 次单跑中通过。未使用 `wait_until(没有消息)` 这类空集合立即通过的写法。

## 18. P2 端口 0 与 ready 协议（2026-12-16）

### 18.1 实现

- 新增 `meeting_shared.ready.write_ready()`：可选路径、自动建目录、同目录临时文件 + `fsync` + `os.replace` 原子替换；payload 固定 `service`、`pid`、`host`、`port`，可附加结构化字段；不写 token。
- auth：`serve` 新增 `--ready-file`；`--base-url` 在 `--stub` 下可省略并按实际 bind 端口派生。新增 `build_server_for_port()` 先 bind 再构造 service，避免用 0 端口生成 redirect/凭据链接；生产显式 `--base-url` 语义不变。
- gateway：`serve` 新增 `--ready-file`，bind 后写实际 API host/port；TestBed 用 auth ready 的实际地址传 `--auth-url`。
- advisor ingest：`start_ingest_thread()` 从 `websockets.serve` 的实际 socket 回传端口，返回 `(stop, port)`，不再回报传入的 0。
- advisor `serve`：新增 `--ready-file`；`--ingest-url` 默认改为 `None`，未显式提供时用实际 ingest 端口派生 `ws://127.0.0.1:<port>/ingest`，显式生产值保持原义；ingest 先启动，API 绑定后写 `{api:{host,port}, ingest:{host,port}}`，再进入 serve。
- TestBed：auth / gateway / advisor 全部以 `--port 0` 启动；每次启动与 advisor restart 生成新的 ready 文件，读取时校验 `service` 与当前 `pid`，避免旧地址；删除 `free_port()` / `free_ports()` 及随机端口分配。fake STT 仍自行 bind 0。
- 测试 helper：`join_says()` 的 `timeout` 参数现在真正传给 `user_says()`（默认 40s）；此前参数被忽略，全量负载下偶发 20s 空回复。

### 18.2 验收实测

| 场景 | 结果 |
|---|---|
| auth / gateway / advisor ready 文件 | 含实际端口与 pid；advisor 同时含 `api` / `ingest`；`shared/tests/test_ready.py` 覆盖原子写、附加字段、None no-op |
| 模块检查 | auth 71、gateway 101（skip 5）、advisor 414、shared 9 全绿；auth/gateway/advisor/shared Ruff、Pyright 通过 |
| smoke | 1 项黄金链路全绿，6.8s |
| restart 路径 | `test_m1_s4` 4 项、`test_session_modes` 1 项全绿；restart 使用新 ready 文件并校验新 pid |
| full | 多次全绿：239.10s / 228.41s / 229.54s / 231.75s；`bed_ready` 23 次约 52–58s，max <3s，无端口占用或启动失败 |
| 未达成项 | 本轮未取得“连续 5 次全绿”：一次 `test_sm_states` 在 20s 内未收到上线回复（单跑 3/3 绿，已把 join 等待提到 40s），一次 `test_m1_s2` 出现重复决策回复（单跑 7/8 绿，与 ready 协议无关）。两者均非启动/端口失败，留作后续 flaky 治理证据。 |

旧 `free_ports()` 过渡方案已从 TestBed 移除；`test_log_platform_live.py` 的真二进制端口分配不在本项范围。


## 19. 决策落地（2026-12-16）

- **D1 = B（分层门禁）**：`AGENTS.md` 改为 commit 前对应模块 ruff/pyright/单测 + `bash scripts/test-smoke.sh`；full integration 在 push/PR/发版前运行。CI 新增独立 smoke job，full 仍在 push/PR 的既有矩阵运行。nightly 按 D4 暂不启用；live 仍按手动/发版执行。
- **D2 = 推荐方案**：负向断言读取持久化事实（advisor SQLite 的 generation / outbox / claims 终态，经 TestBed 只读查询），不新增测试专用 HTTP 端点。这确实需要直接读 DB，但不改变生产接口。
- **D3 = 长期测试接口**：`--ready-file` 保留为长期集成测试接口，不按临时兼容层处理。稳定字段为 `service`、`pid`、`host`、`port`；advisor 额外提供 `api` / `ingest` 对象。只做向后兼容的 additive 扩展，不写 token；TestBed 继续校验 pid 以防止读到旧文件。
- **D4 = 暂不启用 nightly**：不新增 `schedule` 触发或夜间机器要求；何时补 nightly 另行决定。

## 20. P3.1 文件级并行（2026-12-16）

### 20.1 实现

- `scripts/test-integration.py` 的 `--workers` 已生效：`--workers 1` 是串行诊断入口，默认 **4**；用 `ThreadPoolExecutor` 只调度测试文件子进程，单文件内仍由 unittest 串行执行。
- 每个文件仍保留独立进程组、独立 JSON/文本日志、独立 TestBed 临时目录、ready 文件与端口，不共享可变状态。
- `--workers > 1` 时按文件字节数降序提交，作为最长优先的廉价近似，减少长用例在末尾形成的 tail；`--list` 与测试 id 集合不变。
- suite deadline 到期或 Ctrl-C 时设置停止事件；未启动任务取消并记为 `not_run`，运行中的文件组按既有 SIGTERM→宽限→SIGKILL→wait 流程终止。
- 文件进程退出后先给后代最多 5s 退出的清理宽限，再判定资源残留；避免 TestBed teardown 与 runner 回收并发时把已通过的用例误判为 cleanup failure。
- 报告记录 `workers`、`index`、`timeout_reason`、`cleanup_ok`；输出行带文件索引与文件名，避免并发日志难以对应。

### 20.2 验收实测

| 配置 | 结果 |
|---|---|
| 清单一致性 | 串行与并行 full 均为 58 个相同 test id；无缺失/额外项，58/58 通过 |
| workers=1 smoke | 14 项通过，9.00s |
| workers=2 smoke | 14 项通过，7.10s |
| workers=2 full | 58 项通过，104.19s |
| workers=4 full | 58 项通过，51.34s / 53.86s / 51.57s |
| workers=6 full | 58 项通过，59.03s / 64.02s；首次曾因 teardown 回收竞态误报 cleanup failure，加入退出宽限后不再复现 |
| 故障注入 | `--timeout-file 1`：1 个文件 `TIMEOUT(file,1s)`，其余 13 项执行，退出 1，`file_timeouts=1`，无残留 |
| 默认值选择 | 默认 4：在 18 个文件、边界/smoke 混合负载下稳定低于 1 分钟；6 workers 无稳定收益且并发峰值更高 |

剩余：P3.2 CI 接入；10 次连续 full/smoke 样本与峰值资源记录尚未完成，不能据此宣称长期稳定性达标。


## 21. P3.2 CI 接入（2026-12-16）

- integration job 的 full 步骤由 `python -m unittest discover -s integrations -v` 改为 `python scripts/test-integration.py --suite full --report-dir test-results/integration`，与本地共用同一收集清单、超时与进程清理逻辑。
- 保留既有 Python 3.11 / 3.14 矩阵；`ruff --config advisor/pyproject.toml integrations`、scripts 单测和 prompt-studio 单测步骤不变。
- 新增 `actions/upload-artifact@v4`，`if: always()`，按 `matrix.python-version` 命名 `integration-report-<version>`，上传 `test-results/integration/`，保留 7 天；测试失败、文件超时或 suite 超时仍会上传已写入的报告与日志。
- 不在 CI 额外重复串行 full；串行诊断仍用同一 runner 的 `--workers 1`。
- 本地 `ruby -e 'require "yaml"; YAML.load_file(...)'` 已通过 YAML 解析；干净 runner 安装、3.11/3.14 实际执行与 artifact 下载尚需 push/PR 验证。


## 22. 本地稳定性与资源峰值（2026-12-16）

### 22.1 连续 full

配置：默认 `--workers 4`，同一机器、同一 Python、默认 TestBed profile，连续 10 次；保留首次结果，不重跑覆盖失败。

| 指标 | 结果 |
|---|---|
| 通过 | 10/10 次均为 58/58 通过，0 failed / error / skipped |
| wall | 53.35 / 57.32 / 52.13 / 53.71 / 54.94 / 53.26 / 55.16 / 55.41 / 49.82 / 54.61s |
| 统计 | min 49.82s，median 54.61s，max 57.32s；全部 <1min |
| 超时/清理 | `file_timeouts=0`、`case_timeouts=0`、`cleanup_failures=0` |
| 启动重试 | 运行日志无 retry/重试记录 |

### 22.2 连续 smoke

`scripts/test-integration.py --suite smoke --workers 1` 连续 10 次：14/14 通过，wall 9.86 / 8.89 / 10.72 / 9.49 / 11.23 / 11.48 / 11.27 / 11.03 / 11.02 / 11.82s；median 11.03s，max 11.82s，全部 <20s，0 超时/清理失败。

### 22.3 资源峰值

用 runner 进程树下所有后代 `ps` RSS 每 0.25s 采样：

| workers | wall | 峰值进程数 | 峰值树 RSS |
|---:|---:|---:|---:|
| 2 | 102.71s | 12 | 483.1 MiB |
| 4 | 49.84s | 21 | 827.0 MiB |

结论：默认 4 在本机达到并行 <1min，资源峰值可接受；2 workers 更省资源但约慢一倍。6 workers 在 18 文件负载下无稳定收益，不选为默认。

### 22.4 Ctrl-C 中断

并行 full 运行 12s 后向父 runner 发送 SIGINT：退出码 130，报告 `interrupted=true`，已完成 11 项全绿、12 个文件 `not_run`，`cleanup_failures=0`；随后检查无 `test-integration.py` 进程残留。

### 22.5 剩余

- T71 仍需在 push/PR 的 Python 3.11/3.14 CI 上验证脚本、依赖与 artifact 上传；本地未执行 GitHub Actions。
- live suite 未纳入本次并行/稳定性样本。


## 23. P3.2 CI 首跑失败与修复（2026-12-16）

- 现象：push 后 `integration (3.11)` 与 `integration (3.14)` 均失败；日志显示各测试文件实际 `Ran ... OK`，但子进程写 JSON 时 `FileNotFoundError: test-results/integration/00-test_bot_dialogue.json`，父 runner 汇总 `collected=0`，全部文件 `FAIL(1)`。
- 根因：CI 使用相对 `--report-dir test-results/integration`；父 runner 从仓库根创建目录，但每个测试文件子进程以 `integrations/` 为 cwd，相对路径被解析成 `integrations/test-results/integration`，目录不存在。
- 修复：`_run_suite()` 在创建目录前把 `report_dir` `resolve()` 为绝对路径；子进程的 JSON、trace、artifact 路径因此都绝对化。
- 本地复验：CI 同款相对路径 `--suite smoke` 14 项通过 11.50s；`--suite full` 58 项通过 49.06s，`collected=58`。
- 后续：push 后复跑 3.11/3.14 CI，确认 artifact 可下载；该缺陷说明 CI 命令必须与本地验证使用同一相对路径形态。

### 23.1 CI 复验

修复后 run `49736512675` 全部 job 成功；integration 3.11 full 58 项 32.49s，3.14 full 58 项 36.65s；`integration-report-3.11`、`integration-report-3.14` 与 `smoke-report` artifact 均成功上传，可下载。
