# release-2026.12.21-2043

- 仓库 tag：`release-2026.12.21-2043`
- 时间：2026-12-21T20:43:30+08:00
- Commit：`7b1322a`
- 上一仓库 tag：`release-2026.12.18-1626`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.7 | 是（0.1.6 → 0.1.7） |
| advisor | 0.1.23 | 是（0.1.22 → 0.1.23） |
| auth | 0.1.12 | 否 |
| bot | 0.1.19 | 是（0.1.18 → 0.1.19） |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.9 | 是（0.1.8 → 0.1.9） |
| prompt-studio | 0.1.11 | 否 |
| shared（meeting-shared） | 0.1.1 | 否 |
| stt-server | 0.1.3 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.18-1626..HEAD` 的改动（30 个提交，T77 主体 + T54）。

### 新功能

- **T77 进入飞书会议自动上线（手动/自动双模式，互斥）**（advisor/bot/admin-site）：
  - T77.1 自动激活偏好与审计持久化；**schema v17 → v18**，历史会话回填 `activation=manual`。
  - T77.2 抽取共享 VC 在场探测传输与证据解析（`vc_presence.py`）。
  - T77.3 经验证的自动建会与原子模式门；自动建会（含显式重开）须先证明在会并绑定目标 VC，直接 `running`。
  - T77.4 单一共享 watcher 发现并激活会议；共享调度器隔离单个用户失败。
  - T77.5 自动切会前确认，再结束来源会话。
  - T77.6 暴露自动状态与持久的模式/重启控制。
  - T77.7 Bot 排他自动模式控制与会议状态卡片（自动模式禁用全部 supervisor 用户能力）。
  - T77.9 Admin 暴露自动激活审计；契约 **v2.25 §14** 自动上线控制面。
  - T77.10 端到端自动激活验证，保留 paused 来源。
  - 约束：有未结束会话时禁止修改模式；默认手动；`activation` 字段追加到会话来源/GUI/owner/Admin 响应。
- **T54 llm-gateway 韧性**：
  - T54.1 保留可恢复存储错误，回收 stale `running` 任务（超过 `--running-lease-seconds` 默认 1800s 标记 `failed(backend_unavailable)`）。
  - T54.2 worker 异常边界与重试收尾。
  - T54.3 新增 `GET /readyz`（worker 全死/调度器停止返回 503），与现有 `/healthz` 区分。

### 修复

- Advisor 共享自动调度器按用户隔离失败，避免单用户错误影响其他自动上线。
- Bot 自动模式边界与状态卡片一致性（见 T77.7）。

### 测试 / 文档 / 流程

- 新增测试：`advisor`（auto_creation/auto_online/auto_online_store/vc_presence）、`bot`（auto_online）、`integrations/test_auto_online.py`；扩展 llm-gateway（api/scheduler/store）。
- `AGENTS.md` 新增「客户端变更约束」：涉及客户端的改动只提交书面需求（变更点、接口约定、验收标准），不直接改客户端代码。
- TODO 归档至 `docs/HISTORICAL_TODO_2026_12_18.md`；新增 `docs/plans/AUTO_ONLINE.md`；更新 `REQUIREMENTS`、`STATE_MACHINES`、`SERVICE_STATE_MACHINES_V2`、`LOCAL_TESTING`、llm-gateway README。
- T77 现场验收记录：真实视频/即时会议样本、VC 权限边界、Rooms 个人会议室暂不支持、独立投屏未测。

## 升级与迁移

- **数据库 schema v17 → v18**（advisor）：启动自动迁移，历史会话回填 `activation=manual`；升级前备份 `adviser.sqlite3`，回滚不可逆。
- 契约变更：`CONTRACT_ADVISOR_API` **v2.25**（§14 自动上线控制面、`activation` 字段）。
- llm-gateway 新增只读探针 `GET /readyz`；无新增必填配置，限制参数均有默认值。
- **需配套部署 advisor 0.1.23 + bot 0.1.19 + admin-site 0.1.7 + llm-gateway 0.1.9**。
- **客户端改动不在本仓**：自动会话本机在会时退避重连与本地提示需转交 client 仓（`isaachan/meetingadvisor-client`）按书面需求实现；多设备限制为 T77 known issue。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.18-1626`；schema 回滚不可逆，需先备份数据库。

## 本地验证

- 9 个模块 `ruff` + `pyright` + `unittest`，`scripts` 单测，`bash scripts/test-smoke.sh`，以及完整 `integrations` 全量（结果见打标交接摘要）。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
