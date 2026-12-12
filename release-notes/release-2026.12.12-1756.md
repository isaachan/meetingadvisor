# release-2026.12.12-1756

- 仓库 tag：`release-2026.12.12-1756`
- 时间：2026-12-12T17:56:57+08:00
- Commit：`ce615d6`
- 上一仓库 tag：`release-2026.12.11-1304`

> 说明：原本地未推送的 `release-2026.12.11-1940`（T58）已合并进本次发布并删除其 tag/说明。

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.5 | 否 |
| advisor | 0.1.18 | 是（0.1.17 → 0.1.18） |
| auth | 0.1.10 | 是（0.1.8 → 0.1.10） |
| bot | 0.1.14 | 是（0.1.13 → 0.1.14） |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.7 | 否 |
| prompt-studio | 0.1.10 | 否 |
| shared（meeting-shared） | 0.1.0 | 否 |
| stt-server | 0.1.3 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.11-1304..HEAD` 的改动（18 个提交，T58–T63）。

### 新功能 / 重构

- **T63 A–E 简化交付流程**（bot/advisor/auth 联动）：按 A–E 示意图重做 Bot 交付流程——统一 OAuth/Jira 开通门与 A/D 兜底、B 授权中心及三项红绿灯、C 现有授权网页、E 聚合上线与订阅状态；保留会议列表、可靠回调与审批权限，支持确定性召唤状态。不做旧数据迁移。方案见 `docs/plans/BOT_DELIVERY_A_E.md`。
- **T61 原生卡片 demo**：`studies/feishu-card-layout` 提供独立 Python 程序发送 A1/A2 JSON 2.0 原生卡片（`--dry-run`、环境变量 secret、错误脱敏）。
- **T62 交付流程互动网站**：`studies/feishu-card-journey-site` 无后端互动原型（模拟数据，不接收真实 token），已私密发布。

### 修复

- **T60 「我的订阅」排除已结束会议（prod incident）**：`SubscriptionRepository.for_subscriber` 增加 `AND e.phase<>'ended'`，`GET /subscriptions` 只返回未结束会话上的订阅（`draining` 仍列出、可退订）。契约 `CONTRACT_ADVISOR_API` v2.20；诊断见 `INCIDENT_2026-12-11_my-subscriptions-lists-ended-sessions.md`。
- **T59 Bot 模型调用失败可观测与有界重试**：`ModelUnavailable` 携带 `reason/status/transient/elapsed` 并分类；service 记录日志并把 `model_unavailable:<reason>` 写入任务行；对 `transient` 失败有界重试一次（间隔 1s）；`AdvisorApiError` 任务行带 `error=code`。诊断见 `INCIDENT_2026-12-11_bot-dialogue-unavailable-silent.md`。
- **T58 凭据管理页异步保存与已配置提示**：`/credentials/manage` 改为 fetch 异步保存（保留另一项输入），`Accept: application/json` 返回 `{saved, configured}`，已配置项显示「✓ 已配置」徽标，token 不回显。契约 `CONTRACT_AUTH` v1.14。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v16）。
- 无新增环境变量/脚本参数变更。
- **T63 涉及 bot/advisor/auth 协同与契约变更，建议同批部署三服务**，并回归授权门、授权中心、上线与订阅路径。
- 契约更新：`CONTRACT_AUTH` v1.14、`CONTRACT_ADVISOR_API` v2.20。
- 未知/未部署的 A–E 旧卡片可继续按旧路径工作（不做旧数据迁移）。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.11-1304`。

## 本地验证

- 测试命令：见 `.agents/skills/release-tag/SKILL.md` 第 5 步（各模块 `ruff` + `pyright` + `unittest`，以及 `integrations` 集成测试与 `scripts` 单测；`gui`、`recorder` 不在本仓）。
- `studies/` 下原型（T61/T62）按 AGENTS 约定为研究目的，未纳入发布全量测试。
- 结果：见本次打标交接摘要，以实际执行结果为准。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
