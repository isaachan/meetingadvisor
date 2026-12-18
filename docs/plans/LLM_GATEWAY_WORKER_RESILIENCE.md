# LLM-Gateway worker 存储异常韧性（Uncle Bob review A1）

关联任务：TODO.md T54。

- 来源：Uncle Bob Review 反馈 A1（2026-12-10）。
- 模块：`llm-gateway`。
- 性质：已复现的可靠性 bug（非性能、非契约变更）。
- 状态：已实施（2026-12-18 本地完成，未部署）。

## 1. 问题陈述

`ExecutionScheduler` 的 worker 线程缺少异常边界，任何一次存储异常都会永久损失一个 worker；`/healthz` 无法反映执行能力已经下降。

### 1.1 缺陷位置

- `llm-gateway/src/llm_gateway/scheduler.py:51-57`：`_worker()` 循环无异常边界，`next_queued()` 抛异常即终止线程。
- `llm-gateway/src/llm_gateway/scheduler.py:59-130`：`_execute()` 内多处 `store.finish(...)`（`:72`、`:93`、`:104`、`:113`、`:119`）不在可捕获 `StorageError` 的位置，落库失败会穿透 `_execute()`。
- `llm-gateway/src/llm_gateway/api.py:73-77`：`/healthz` 固定返回 `{"status": "ok"}`，与 worker 存活无关。
- `llm-gateway/src/llm_gateway/store.py:115-122`：`_writing()` 把所有 `sqlite3.Error` 统一成 `StorageError`，丢弃“可恢复 / 致命”的区别。
- `llm-gateway/src/llm_gateway/store.py:222-230`：`next_queued()` 的 `SELECT` 未走 `_writing()`，抛出的是裸 `sqlite3.Error`。
- `llm-gateway/src/llm_gateway/store.py:232-238`：`recover_interrupted()` 只在进程启动时（`__main__.py:94`）运行，运行期卡住的 `running` 任务无人回收。

### 1.2 复现结果

给 `next_queued()` 注入一次 `sqlite3.OperationalError`，唯一的 worker 线程退出，`is_alive() == False`；HTTP 服务仍存活并继续返回 `healthz: ok`，但队列无人消费。

### 1.3 后果

- 短暂存储故障（SQLite locked/busy、磁盘抖动）可演变为持续执行能力下降。
- 所有 worker 退出后服务“看似健康”，任务堆积但无人处理。
- `running` 状态任务若落库失败且进程不重启，会永久卡在 `running`（既不完成也不重排队）。

## 2. 设计约束与关键判断

修复前必须先厘清以下几点，否则“只捕获 `StorageError` / 只重试”都不成立：

1. **错误类型必须保留可恢复性信息。** 当前 `_writing()` 把 `sqlite3.OperationalError`（locked/busy/timeout，通常可恢复）与 schema 不支持、库已关闭、损坏（致命）一并折叠成 `StorageError`。需要区分：
   - 可恢复：`sqlite3.OperationalError`（busy/locked/disk I/O 瞬时），可退避重试；
   - 致命：`StorageError` 中的 schema 不支持、`sqlite3.ProgrammingError`、`sqlite3.DatabaseError`（corrupt）等，重试无意义。
2. **裸异常要归一。** `next_queued()` 的 `SELECT` 未包装，会抛裸 `sqlite3.Error`。边界需同时覆盖包装后的与裸的异常，或在存储层统一归一。
3. **`finish()` 失败语义要显式化。** “已领取、执行完成、结果落库失败”不能静默丢线程。取舍：
   - 先对 `finish` 做有界重试；
   - 仍失败则保留 `running` 记录（记录 `started_ns`），交由基于 lease 超时的回收处理，而非当场 requeue，避免与仍在执行的 worker 重复执行；
   - 重执行安全性依据：网关工具均为只读（NSDP/Jira 查询），重执行副作用小。
4. **`/healthz` 不要直接改语义。** 若它被用作 liveness probe，改为“worker 全死即非 200”会触发进程反复重启，放大故障。应拆分 liveness 与 readiness：
   - `/healthz` 保持 liveness（进程存活）；
   - 新增 `/readyz` 反映 `any(t.is_alive())` / 队列可消费性，未就绪返回非 200。
5. **worker 循环边界优先于“重建线程”。** 在 `_worker` 内对可恢复错误退避后继续即可，不需要重建线程的监督器；对致命错误 `stop_event.set()` 并记录，交由 readiness 暴露，避免空转。

## 3. 解决方案

### 3.1 存储层：保留错误可恢复性（`store.py`）

- 在 `_writing()`（及 `next_queued()` 直连事务路径）中区分并保留异常信息：
  - 新增/复用异常类型，例如 `RecoverableStorageError`（继承 `StorageError`）承载 `sqlite3.OperationalError`；
  - 致命的 schema/关闭/损坏错误维持 `StorageError`（或独立 `FatalStorageError`）。
- 将 `next_queued()` 的 `SELECT` 纳入同一错误归一逻辑，确保不再向 scheduler 泄漏裸 `sqlite3.Error`。
- 顺带收口 `next_queued()` 的事务边界：当前 `with self._lock, self._db:` 内又调用 `claim()` 再次进入 RLock 与 `with self._db:`（`store.py:224`、`:230`、`:167`），事务嵌套 commit 边界含糊；重构为“选行 + claim”单一明确事务。

### 3.2 调度器：worker 异常边界（`scheduler.py`）

- `_worker()` 循环外层捕获：
  - 可恢复存储异常：`LOG.warning`（不打印负载内容）+ 有界指数退避（`stop_event.wait(backoff)`），退避设上限（如 0.05s → 1s），循环继续；
  - 致命存储异常：`LOG.exception` + `stop_event.set()`，停止该 worker 并让 readiness 暴露。
- 抽出一个 `_finish(...)` helper 做有界重试，替换 `:72`、`:93`、`:104`、`:113`、`:119` 五处裸 `store.finish` 调用；重试耗尽后保留 `running` 记录并记录错误日志，交给 lease 回收。
- `notify_cancel`、`cancel_requested`、`_timings` 等处不改变语义，仅确保异常不越过 worker 边界。

### 3.3 运行期 `running` 回收（`store.py` / 后台线程）

- 新增基于 `started_ns` 的 lease 超时回收：后台 sweeper（或 `recover_interrupted` 运行期版本）将超过阈值（例如 `deadline_seconds` 的若干倍或固定上限）仍为 `running` 的任务按 `backend_unavailable` 处理为 `failed`（可被 submit 重排队），或按需 requeue。
- 阈值需大于最长合法执行时间，避免误伤长任务；本期先实现“标记 failed 以便重提”，不自动重执行，降低“重复执行”风险。
- `recover_interrupted()` 的启动语义保持不变（启动时 `queued/running` → `failed/backend_unavailable`）。

### 3.4 readiness（`api.py` / `scheduler.py`）

- `ExecutionScheduler` 暴露 `healthy()` / `alive_workers()`（读取 `_threads[*].is_alive()`）。
- 新增 `/readyz`：worker 全死或调度器已停时返回非 200（如 503 `not_ready`）；`/healthz` 维持现状。
- `GatewayApp` 注入 scheduler 后可查询该状态；`scheduler` 为 `None`（只读任务查询进程）时 readiness 语义需明确（默认 ready 或按部署区分）。

## 4. 测试计划

- **故障后继续执行（核心）**：对 `next_queued()` 注入一次 `sqlite3.OperationalError`（注意要能触发裸异常路径，而不仅是 `StorageError`），断言：
  - worker 不退出；
  - 后续正常提交的任务仍能 `succeeded`。
- **`finish` 落库失败**：注入一次 `finish` 异常，断言 worker 存活、任务进入可恢复的 `running`（或重试后成功），并被后续 lease 回收处理。
- **readiness**：模拟 worker 全部退出后 `/readyz` 返回非 200，`/healthz` 仍 200。
- **回归**：现有 `llm-gateway/tests/test_service_scheduler.py`、`test_store.py`、`test_api.py` 全绿；新增用例分别落在对应测试文件。
- 按 AGENTS.md：实现前先划分任务，逐任务提交；每次 commit 前运行全部测试（含 integration）。

## 5. 非目标 / 暂不做

- 不引入进程级 supervisor 或自动重启 gateway 进程。
- 不改变 `CONTRACT_REMOTE_INFERENCE.md` 的状态机与对外语义（仅内部处理韧性增强）。
- 不做自动重执行（只做卡住任务的回收为可重提状态），除非后续评审确认重执行可接受。
- 不改 `recover_interrupted()` 启动行为。

## 6. 验收标准

1. 单次可恢复存储异常不再使 worker 退出，后续任务可正常完成。
2. `finish` 异常不再穿透 `_execute()`；卡住任务有明确回收路径。
3. `/readyz` 能反映 worker 全死的实际状态，`/healthz` 语义不变。
4. 全部测试通过（含 integration），ruff / pyright 通过。

## 7. 实施记录（2026-12-18）

- 存储层：新增 `RecoverableStorageError`；`_writing()` 将 `sqlite3.OperationalError` 归一为可恢复错误，其余 `sqlite3.Error` 为致命错误；`next_queued()` 的查询与 claim 合并进单一 `_writing()` 事务；新增 `recover_stale_running(lease_seconds=...)`，超过租期的 `running` 标记为 `failed/backend_unavailable`。
- 调度器：`_worker()` 对可恢复错误做 0.05s→1s 有界指数退避，对致命错误记录日志并停止 worker；新增 `_finish()` 对落库做 3 次有界重试，耗尽后保留 `running` 交租期回收；`alive_workers()` / `healthy()` 暴露 worker 存活状态。
- 运行期：`serve` 新增 `--running-lease-seconds`（默认 1800s），现有 600s sweeper 每轮先回收过期 `running` 任务。
- readiness：新增 `/readyz`，worker 全死或调度器停止返回 503；`/healthz` 维持 liveness 语义；只读任务查询进程（无 scheduler）视为 ready。
- 验证：`llm-gateway` 110 项单测通过（skip 5），ruff / pyright 通过，smoke 14 项通过。新增故障注入用例覆盖 `next_queued` 瞬时失败后任务仍完成、`finish` 重试成功、`finish` 重试耗尽保留 `running` 并可被租期回收、致命错误停止 worker、`/readyz` 随 worker 存活变化。
