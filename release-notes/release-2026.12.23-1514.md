# release-2026.12.23-1514

- 仓库 tag：`release-2026.12.23-1514`
- 时间：2026-12-23T15:14:10+08:00
- Commit：`7384f51`
- 上一仓库 tag：`release-2026.12.22-2153`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.7 | 否 |
| advisor | 0.1.25 | 是（0.1.24 → 0.1.25） |
| auth | 0.1.12 | 否 |
| bot | 0.1.21 | 是（0.1.20 → 0.1.21） |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.9 | 否 |
| prompt-studio | 0.1.11 | 否 |
| shared（meeting-shared） | 0.1.1 | 否 |
| stt-server | 0.1.3 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.22-2153..HEAD` 的改动（1 个提交，T82）。

### 修复

- **T82 自动上线通知去掉「采集」字样**：客户端弹窗与 Bot 通知统一改为「客户端连接后开始服务」，与既有状态文案一致；涉及 `advisor/src/advisor/desktop_feed.py`、`bot/src/bot/auto_online.py`。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v18）。
- 无契约变更、无配置变更。
- 仅文案变化：需重新部署 advisor 0.1.25 与 bot 0.1.21 生效。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.22-2153`。

## 本地验证

- 9 个模块 `ruff` + `pyright` + `unittest`，`scripts` 单测，`bash scripts/test-smoke.sh`，以及完整 `integrations` 全量（结果见打标交接摘要）。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
