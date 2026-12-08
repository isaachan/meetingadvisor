# release-2026.12.08-0856

- 仓库 tag：`release-2026.12.08-0856`
- 时间：2026-12-08T08:56:38+08:00
- Commit：`c55a20d`
- 上一仓库 tag：`release-2026.12.07-1713`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.5 | 是（0.1.4 → 0.1.5） |
| advisor | 0.1.14 | 是（0.1.13 → 0.1.14） |
| auth | 0.1.5 | 否 |
| bot | 0.1.10 | 是（0.1.9 → 0.1.10） |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.5 | 否 |
| prompt-studio | 0.1.8 | 否 |
| shared（meeting-shared） | 0.1.0 | 否 |
| stt-server | 0.1.2 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.07-1713..HEAD` 的改动（18 个提交，T39 Supervisor 会话隔离）。

### 新功能

- advisor：引入 Supervisor 会话模式与隔离边界——新增 `is_supervisor_session` 维度，模式化 API/持久化查询；显式 supervisor 准入与创建用例；创建优先级按会话模式生效（supervisor 会话跳过单人 claim 规则，绑定/实例/VC 匹配只作用于本人 supervisor 会话）。
- advisor：会议身份判定拆分为数据驱动（新增 `meeting_identity.py`）；抽取共享的 `session_creation.py`；reschedule 后复用 supervisor 会话并跟随新 occurrence；显式会议号优先于过期快照目标；owner 通知携带会话模式，结束校验按模式对称。
- advisor：Supervisor 会话不计入正式指标（outbox/metrics 过滤 `is_supervisor_session=0`）。
- bot：Supervisor 模式对话与持久化操作、模式感知的会议操作 UI；owner 通知携带模式；新增 `supervisor_mode.py` 与提示词更新。
- admin-site：会话列表新增「会话模式」筛选（全部 / 正常会议 / Supervisor），Supervisor 会话行加标签。

### 修复（T39.4 真实模型路由验收）

- bot：修正 Supervisor 意图判定——「会议标题/会议号/历史里出现 Supervisor 字样」不再触发 supervisor 模式；仅用户在本条消息中明确以 supervisor 身份/模式上线才走 `supervisor_join`。
- 真实模型验收（2026-12-08，`DeepSeek-V4.1-Flash`）：首次 16 条中 15 条符合，「上线 Supervisor 复盘会，会议号 …」被误路由为 `supervisor_join`；补充提示词规则并把该用例升为 strict 明确用例后，连续两次 16/16 通过。更换模型或提示词后需重跑 `scripts/probe-bot-llm.py --routing`。

### 测试 / 文档

- 新增 `advisor/tests/test_session_modes.py`、`test_module_boundaries.py`、`integrations/test_session_modes.py`、`scripts/test_probe_bot_llm.py`；更新迁移与 schema 快照（`schema_versions.json`）。
- 新增 `docs/plans/SUPERVISOR_SESSION_ISOLATION.md`；更新架构/领域模型/状态机/契约/部署/公开统计等文档；`docs/DEPLOYMENT.md` 记录真实模型路由验收结果。
- `scripts/probe-bot-llm.py` 的 `--routing` 覆盖 16 条路由用例（含会议标题含 Supervisor 字样）。

## 升级与迁移

- **数据库 schema v15 → v16**：`sessions` 新增 `is_supervisor_session` 列（默认 0）；重建唯一索引，按模式区分（普通会话全局唯一，supervisor 会话按 `owner_open_id` 作用域唯一）。启动时自动迁移，历史数据全部视为普通会话（含活跃 claim）。
- 无新增环境变量；Supervisor 准入沿用既有 `supervisor_grants`（管理员按登录名授权）。
- 需同时部署 advisor、bot、admin-site，保持契约一致。
- 上线前建议按 `docs/DEPLOYMENT.md` 运行真实模型路由探针并记录结果。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行（注意 schema v16 自动迁移与真实模型路由验收）。
- 回滚点：上一仓库 tag `release-2026.12.07-1713`。

## 本地验证

- 测试命令：见 `.agents/skills/release-tag/SKILL.md` 第 5 步（各模块 `ruff` + `pyright` + `unittest`，以及 `integrations` 集成测试与 `scripts` 单测；`gui`、`recorder` 不在本仓）。
- 结果：见本次打标交接摘要，以实际执行结果为准。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
