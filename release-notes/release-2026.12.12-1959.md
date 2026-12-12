# release-2026.12.12-1959

- 仓库 tag：`release-2026.12.12-1959`
- 时间：2026-12-12T19:59:50+08:00
- Commit：`3ddbd07`
- 上一仓库 tag：`release-2026.12.12-1901`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.5 | 否 |
| advisor | 0.1.19 | 否 |
| auth | 0.1.11 | 否 |
| bot | 0.1.16 | 是（0.1.15 → 0.1.16） |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.7 | 否 |
| prompt-studio | 0.1.11 | 否 |
| shared（meeting-shared） | 0.1.0 | 否 |
| stt-server | 0.1.3 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.12-1901..HEAD` 的改动（1 个提交，T66）。

### 修复

- **T66 A/D 卡片文案与会议标题排版修正**：A/D 卡片统一业务价值、平台说明与下载链接 `http://meetingadvisor.nioint.com/#download`，移除旧说明中的粗体标记；D 使用确认过的两步介绍、标点与顺序，A 不显示步骤。
- 普通／Supervisor 会议列表标题展示前清理首尾空白、归一回车换行，再转义并加粗；原始标题与操作绑定不变，状态消息复用同一清理函数。
- 同步 `bot/README.md`、`docs/plans/BOT_DIALOGUE.md` 与 bot 单测。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v16）。
- 无新增环境变量/配置；仅 bot 文案与标题展示变化，需重新部署 bot。
- 未做真实飞书客户端走查（本地完成，未部署）。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.12-1901`。

## 本地验证

- 测试命令：见 `.agents/skills/release-tag/SKILL.md` 第 5 步（各模块 `ruff` + `pyright` + `unittest`，以及 `integrations` 集成测试与 `scripts` 单测；`gui`、`recorder` 不在本仓）。
- 结果：见本次打标交接摘要，以实际执行结果为准。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
