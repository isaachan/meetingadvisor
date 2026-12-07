# release-2026.12.07-1639

- 仓库 tag：`release-2026.12.07-1639`
- 时间：2026-12-07T16:39:07+08:00
- Commit：`6773302`
- 上一仓库 tag：`release-2026.12.07-1121`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.4 | 否 |
| advisor | 0.1.13 | 否 |
| auth | 0.1.5 | 否 |
| bot | 0.1.8 | 是（0.1.7 → 0.1.8） |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.5 | 否 |
| prompt-studio | 0.1.8 | 否 |
| shared（meeting-shared） | 0.1.0 | 否 |
| stt-server | 0.1.2 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.07-1121..HEAD` 的改动（3 个提交）。

### 新功能 / 修复

- bot：会议列表按钮按组织者角色门控——仅组织者可见相应操作按钮。
- bot：渲染内网 `http` 凭证链接（修正内网链接无法点击/渲染的问题）；含 `bot/tests/test_service.py` 与 `integrations/test_bot_dialogue.py` 覆盖。

### 文档

- TODO 记录并重编号凭证链接修复为 T36。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v15）。
- 无配置变更；仅 bot 行为变化，需重新部署 bot。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.07-1121`。

## 本地验证

- 测试命令：见 `.agents/skills/release-tag/SKILL.md` 第 5 步（各模块 `ruff` + `pyright` + `unittest`，以及 `integrations` 集成测试与 `scripts` 单测；`gui`、`recorder` 不在本仓）。
- 结果：见本次打标交接摘要，以实际执行结果为准。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
