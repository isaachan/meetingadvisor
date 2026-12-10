# release-2026.12.10-1705

- 仓库 tag：`release-2026.12.10-1705`
- 时间：2026-12-10T17:05:09+08:00
- Commit：`4fb8ac9`
- 上一仓库 tag：`release-2026.12.10-1206`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.5 | 否 |
| advisor | 0.1.16 | 否 |
| auth | 0.1.7 | 否 |
| bot | 0.1.12 | 否 |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.7 | 否 |
| prompt-studio | 0.1.9 | 否 |
| shared（meeting-shared） | 0.1.0 | 否 |
| stt-server | 0.1.3 | 否 |

> 本次仅 `official-site`（静态官网）与文档变更，无 Python 模块版本变更。

## 变更

本 tag 覆盖 `release-2026.12.10-1206..HEAD` 的改动（6 个提交，T52–T54）。

### 新功能 / 修复

- **T53 官网 FAQ**：新增「常见问题」区块与导航入口，覆盖会参谋是什么、谁需安装客户端、支持平台、macOS 自动更新失败处理（App Translocation / `xattr` 处理）、是否录音/字幕、订阅申请与审批、停止与退订、上线后为何暂无建议、需要哪些授权等 9 个问题。
- **T53.1–53.3**：澄清支持平台（macOS / Windows，不支持移动端）；补充 macOS 自动更新 FAQ；收敛更新相关措辞。
- **T52**：官网功能文案统一使用「连接」（桌面端连接）。
- 章节编号相应调整（FAQ 为 04，软件下载为 05）。

### 文档

- 新增 `docs/plans/LLM_GATEWAY_WORKER_RESILIENCE.md`（T54：llm-gateway worker 存储错误韧性方案，待实现）。
- 更新 `official-site/README.md`、`TODO.md`。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v16）。
- 无模块版本/配置变更；仅官网内容与文档更新。
- 部署时按 `docs/DEPLOYMENT.md` 刷新官网即可。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行（含官网更新）。
- 回滚点：上一仓库 tag `release-2026.12.10-1206`。

## 本地验证

- 测试命令：见 `.agents/skills/release-tag/SKILL.md` 第 5 步（各模块 `ruff` + `pyright` + `unittest`，以及 `integrations` 集成测试与 `scripts` 单测；`gui`、`recorder` 不在本仓），并对 `official-site/site.js` 运行 `node --check`。
- 结果：见本次打标交接摘要，以实际执行结果为准。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
