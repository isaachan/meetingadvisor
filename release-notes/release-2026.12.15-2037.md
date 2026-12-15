# release-2026.12.15-2037

- 仓库 tag：`release-2026.12.15-2037`
- 时间：2026-12-15T20:37:09+08:00
- Commit：`7ad6984`
- 上一仓库 tag：`release-2026.12.14-2327`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.5 | 否 |
| advisor | 0.1.21 | 是（0.1.20 → 0.1.21） |
| auth | 0.1.11 | 否 |
| bot | 0.1.17 | 否 |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.7 | 否 |
| prompt-studio | 0.1.11 | 否 |
| shared（meeting-shared） | 0.1.0 | 否 |
| stt-server | 0.1.3 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.14-2327..HEAD` 的改动（1 个提交，T70）。

### 修复

- **T70 会议绑定与状态观测诊断**（advisor）：为会议绑定与状态观测补齐诊断日志——覆盖候选为空、会议号／开会时间不符、owner 参会人匹配失败、多候选、查询预算耗尽、绑定冲突、授权／接口异常等原因与上下文，并记录绑定成功与观测恢复。相同结果每 300 秒汇总，证据变化立即记录；摘要与缓存有界，不记录凭据与完整响应。保持现有绑定与状态迁移规则不变。排障说明见 `docs/plans/LOGGING.md#31-会议绑定状态观测排障t70`。
- 新增 14 项诊断回归测试，同步 `meeting_observer` / `store` 诊断上下文。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v16）。
- 无新增环境变量/配置；仅 advisor 需重新部署。
- 日志量有界（同类结果 300 秒汇总），不包含凭据与完整响应。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.14-2327`。

## 本地验证

- 按本轮要求**未重复运行测试**（用户说明测试已跑过：含 integration 的全量 Python 1118 项、7 项按环境跳过，advisor Ruff/Pyright 通过）。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
