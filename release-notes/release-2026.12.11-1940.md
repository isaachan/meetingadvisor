# release-2026.12.11-1940

- 仓库 tag：`release-2026.12.11-1940`
- 时间：2026-12-11T19:40:14+08:00
- Commit：`808a113`
- 上一仓库 tag：`release-2026.12.11-1304`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.5 | 否 |
| advisor | 0.1.17 | 否 |
| auth | 0.1.9 | 是（0.1.8 → 0.1.9） |
| bot | 0.1.13 | 否 |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.7 | 否 |
| prompt-studio | 0.1.10 | 否 |
| shared（meeting-shared） | 0.1.0 | 否 |
| stt-server | 0.1.3 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.11-1304..HEAD` 的改动（1 个提交，T58）。

### 修复

- **T58 凭据管理页异步保存与已配置提示**：`/credentials/manage` 两个表单保存时原为整页刷新，用户填好两项后保存其一会导致另一项输入丢失，且已保存凭据无提示。现改为 fetch 异步保存（不刷新页面，仅清空本次提交的输入框、保留另一项）；服务端对 `Accept: application/json` 返回 `{saved, configured}`，其余请求维持 303 PRG 兼容；GET 渲染时只读布尔状态，已配置项显示「✓ 已配置」徽标，输入框占位符改为圆点，token 仍不回显。
- 同步 `CONTRACT_AUTH` v1.14 §10 与 auth 单测。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v16）。
- 无新增环境变量/配置；仅 auth 页面交互与契约更新，需重新部署 auth。
- 契约更新为 `CONTRACT_AUTH` v1.14（`/credentials/manage` JSON 响应）。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.11-1304`。

## 本地验证

- 测试命令：见 `.agents/skills/release-tag/SKILL.md` 第 5 步（各模块 `ruff` + `pyright` + `unittest`，以及 `integrations` 集成测试与 `scripts` 单测；`gui`、`recorder` 不在本仓）。
- 结果：见本次打标交接摘要，以实际执行结果为准。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
