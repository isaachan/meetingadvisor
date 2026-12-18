# release-2026.12.18-1626

- 仓库 tag：`release-2026.12.18-1626`
- 时间：2026-12-18T16:26:33+08:00
- Commit：`362d8da`
- 上一仓库 tag：`release-2026.12.15-2037`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.6 | 是（0.1.5 → 0.1.6） |
| advisor | 0.1.22 | 是（0.1.21 → 0.1.22） |
| auth | 0.1.12 | 是（0.1.11 → 0.1.12） |
| bot | 0.1.18 | 是（0.1.17 → 0.1.18） |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.8 | 是（0.1.7 → 0.1.8） |
| prompt-studio | 0.1.11 | 否 |
| shared（meeting-shared） | 0.1.1 | 是（0.1.0 → 0.1.1） |
| stt-server | 0.1.3 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.15-2037..HEAD` 的改动（30 个提交，T71–T73、T75，T74 研究未完成）。

### 新功能

- **T75 等待会议绑定与误入会议切换**（advisor/bot/admin-site）：
  - T75.1 waiting 生命周期与采集门禁：日历建会返回 `phase=waiting`、`recorder_command_args=null`、`waiting_deadline_at`；**schema v16 → v17**；首次激活计时、权威日历窗口截止与恢复；waiting 不接受新订阅，可取消、恢复与查询；错误/未知观测不激活。
  - T75.2 活跃会议不一致识别与持久化通知去重。
  - T75.3 Bot 三选一卡片/自然语言、旧卡片校验、原子切换/占位与 effect 重放。
  - T75.4 当前状态恢复操作入口、契约同步与端到端验收；admin-site 允许结束 `waiting` 会话。
- **T73 Bot 对话/按钮/会议操作日志**（bot）：prod `bot.log` 新增 INFO 级可检索记录——用户文本/菜单/卡片按钮（action、arguments、卡片与事件 id、重复点击与拒绝原因）、Bot 回复（标题/正文/会议条目/页脚）、会议写操作（action、会议号、可见目标标题、instance_key、session_id 等），不记录凭据。
- **T71 Integration 测试提速与降脆弱**（工具链/CI）：
  - 新增 `<20s` 黄金链路 `integrations/test_smoke.py` 与 `scripts/test-smoke.sh`；`scripts/test-integration.py` 提供带计时/有界并行的 runner 与报告。
  - 端口 0 + ready 文件（`shared/src/meeting_shared/ready.py`，auth/advisor/llm-gateway 支持 `--ready-file`）、去固定 sleep 改用持久事实、可选 fast bed profile。
  - advisor `serve` 新增 `--poll-interval`（默认 0.5s）。
  - CI 采用分层 smoke 门禁并上传报告；`AGENTS.md` 流程更新为「提交前模块检查 + smoke，push/PR/发版前 full integration」。

### 修复

- **T72 Bot 上下文更新导致上线请求静默丢失**（bot）：业务通知 revision 递增与下一条指令交错时，原子检查是否被新按钮/菜单取代并重读上下文，最多解析 3 次；耗尽后明确回复且不执行操作；保留按钮/菜单取消旧指令行为，无 schema 变更。
- **T75 绑定/切换相关修复**：会议绑定与活跃会议不一致检测、持久化与切换一致性（见上）。
- **Integration 稳定性**：修复 `m1_s2` 重复回复误判、TestBed 生命周期与执行边界、`user_says` 按 message_id/delivery_id 精确匹配与超时诊断。

### 测试 / 文档

- 新增/扩展测试：`advisor`（waiting 生命周期/切换/CLI/迁移）、`bot`（observability、waiting binding）、`shared`（ready）、`integrations`（smoke、waiting binding、fake IM bus）。
- **T74（未完成）** 多设备参会与采集电脑/目标会议绑定研究：新增 `studies/meeting-events` 权限探针与双接口对照探针、`PARTICIPANT_LIST.md`。
- 文档：`DOMAIN_MODEL_V2`、`REQUIREMENTS`、`SERVICE_STATE_MACHINES_V2`、`STATE_MACHINES`、`LOGGING`、`DEPLOYMENT`、契约 `CONTRACT_ADVISOR_API` v2.24 / `CONTRACT_RECORDER_STREAM` v1.3、计划 `WAITING_MEETING_BINDING.md`、`INTEGRATION_TEST_SPEED_AND_STABILITY.md`。

## 升级与迁移

- **数据库 schema v16 → v17**（advisor）：启动自动迁移；升级前备份 `adviser.sqlite3`，回滚不可逆，需靠备份恢复。
- 契约变更：`CONTRACT_ADVISOR_API` v2.24（waiting/采集门禁）、`CONTRACT_RECORDER_STREAM` v1.3（`session_waiting`）。
- 新增可选启动参数：advisor `--poll-interval`、`--ready-file`；auth/llm-gateway `--ready-file`（测试/部署可用，均有默认值）。
- **需配套部署 advisor 0.1.22 + bot 0.1.18 + admin-site 0.1.6 + auth 0.1.12 + llm-gateway 0.1.8 + shared 0.1.1**；`gui`/`recorder` 需客户端侧同步支持 waiting（见 client 仓）。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.15-2037`；schema 回滚不可逆，需先备份数据库。

## 本地验证

- 9 个模块 `ruff` + `pyright` + `unittest`，`scripts` 单测，`bash scripts/test-smoke.sh`，以及完整 `integrations` 全量（结果见打标交接摘要）。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
