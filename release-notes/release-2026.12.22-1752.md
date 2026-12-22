# release-2026.12.22-1752

- 仓库 tag：`release-2026.12.22-1752`
- 时间：2026-12-22T17:52:08+08:00
- Commit：`442cb1b`
- 上一仓库 tag：`release-2026.12.21-2043`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.7 | 否 |
| advisor | 0.1.23 | 否 |
| auth | 0.1.12 | 否 |
| bot | 0.1.20 | 是（0.1.19 → 0.1.20） |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.9 | 否 |
| prompt-studio | 0.1.11 | 否 |
| shared（meeting-shared） | 0.1.1 | 否 |
| stt-server | 0.1.3 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.21-2043..HEAD` 的改动（3 个提交，T78–T80）。

### 修复

- **T80 自动模式会议列表误显示「你不是组织者」**（bot）：此前把所有组织者行都附上 watcher 的全局 reason，导致未开始的本人会议出现「你是组织者 / 自动模式：你不是组织者」矛盾。现改为未开始行显示「会议还未开始，开始后将自动上线」，仅进行中行显示 watcher 原因，已结束行不显示自动模式原因。
- **T78 prod-stop 活跃会话判定失效**（scripts）：`scripts/prod-stop.py` 仍按 v1 `phase in ('recording','draining')` 判定，状态机 v2 已改为 `running` 并新增 `waiting/paused`。现改为「非 `ended` 即活跃」。
- **T79 官网统一为「会参谋」**（official-site）：去掉「飞书会议 AI 助理」字样，共 3 处（首屏 eyebrow、meta description、复用首屏文案）。

### 测试 / 文档

- `bot` 新增/扩展自动模式回归测试；`scripts/test_prod_stop.py` 覆盖新判定。
- 同步 `docs/DEPLOYMENT.md`、`docs/PROD_MODEL_SWITCH.md`、`docs/plans/AUTO_ONLINE.md`、`TODO.md`。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v18）。
- 无契约变更、无新增配置。
- 仅 bot 需重新部署；`official-site` 静态文件需重新发布（生产待执行）。
- 停机保护修复仅影响 server 运维脚本，不需要服务端重新部署。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.21-2043`。

## 本地验证

- 9 个模块 `ruff` + `pyright` + `unittest`，`scripts` 单测，`bash scripts/test-smoke.sh`，以及完整 `integrations` 全量（结果见打标交接摘要）。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
