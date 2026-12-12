# release-2026.12.12-1901

- 仓库 tag：`release-2026.12.12-1901`
- 时间：2026-12-12T19:01:08+08:00
- Commit：`240404c`
- 上一仓库 tag：`release-2026.12.12-1756`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.5 | 否 |
| advisor | 0.1.19 | 是（0.1.18 → 0.1.19） |
| auth | 0.1.11 | 是（0.1.10 → 0.1.11） |
| bot | 0.1.15 | 是（0.1.14 → 0.1.15） |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.7 | 否 |
| prompt-studio | 0.1.11 | 是（0.1.10 → 0.1.11） |
| shared（meeting-shared） | 0.1.0 | 否 |
| stt-server | 0.1.3 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.12-1756..HEAD` 的改动（2 个提交，T64–T65）。

### 新功能 / 变更

- **T64 Jira / NSDP token 管理拆页**：`/credentials/manage` 拆分为按 provider 区分的独立页面（同一路径，`provider=nsdp` / `provider=jira`），短期链接绑定 provider、只能更新绑定项；同步 Bot、被动补交、prompt-studio 与测试床；**保留公共路径、无需新增反代 location**。方案见 `docs/plans/CREDENTIALS_PROVIDER_PAGES.md`。
- **T65 Bot 交互卡片有效期 10 分钟 → 2 小时**：`DialogueStore.save_card` 默认 `ttl` 由 600 改为 7200 秒（调用处未传 `ttl`，全局生效）；24 小时兜底清理窗口不变。仅常量变更，无需迁移。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v16）。
- 无新增环境变量；`/credentials/manage` 路径不变，无需新增 nginx location。
- **T64 需配套发布 auth 0.1.11、advisor 0.1.19、bot 0.1.15、prompt-studio 0.1.11**；不迁移 token 数据，旧的合并页短时链接需重新获取。
- 契约更新：`CONTRACT_AUTH`、`CONTRACT_ADVISOR_API`。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.12-1756`。

## 本地验证

- 测试命令：见 `.agents/skills/release-tag/SKILL.md` 第 5 步（各模块 `ruff` + `pyright` + `unittest`，以及 `integrations` 集成测试与 `scripts` 单测；`gui`、`recorder` 不在本仓）。
- 结果：见本次打标交接摘要，以实际执行结果为准。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
