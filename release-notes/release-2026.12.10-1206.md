# release-2026.12.10-1206

- 仓库 tag：`release-2026.12.10-1206`
- 时间：2026-12-10T12:06:01+08:00
- Commit：`1e71aa0`
- 上一仓库 tag：`release-2026.12.08-1838`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.5 | 否 |
| advisor | 0.1.16 | 是（0.1.15 → 0.1.16） |
| auth | 0.1.7 | 是（0.1.6 → 0.1.7） |
| bot | 0.1.12 | 是（0.1.11 → 0.1.12） |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.7 | 是（0.1.6 → 0.1.7） |
| prompt-studio | 0.1.9 | 是（0.1.8 → 0.1.9） |
| shared（meeting-shared） | 0.1.0 | 否 |
| stt-server | 0.1.3 | 是（0.1.2 → 0.1.3） |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.08-1838..HEAD` 的改动（8 个提交，T44–T51）。

### 修复 / 变更

- **T51 bot**：用户可见文案统一为「上线 / 连接」——`入会 → 上线`、`入会成功 → 上线成功`、`客户端采集连接已建立 → 客户端已连接`、`等待客户端开始采集 → 等待客户端连接`；对话提示词与 README 同步。
- **T50 official-site**：澄清 Windows 系统托盘相关措辞。
- **T49 llm-gateway**：提示词补充车型代码与版本示例，提升 NSDP/版本查询理解。
- **T48 advisor**：音频断线续传诊断——握手被拒时记录 `resume`、`first_sequence` 与已读取的持久化 ACK（未读取时为 `None`），不改变校验行为。
- **T46 stt-server**：容忍过短的识别分段，避免丢弃过短句段；同步更新 `CONTRACT_STT_STREAM`。
- **T44 prompt-studio**：轮询恢复后自动清除瞬时错误横幅。
- **术语统一**：README、契约、集成测试与 auth 成功页统一为「会参谋客户端/上线/连接」。
- 修复 `scripts` 中一处 typo；`fetch-tag.sh` 调整。

### 文档

- **T45 loadtest**：新增 `loadtest/README.md`、`loadtest/scripts/README.md` 与 `docs/plans/LOADTEST.md`（性能压测方案；脚本/代码仍待实现）。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v16）。
- 无新增环境变量/配置。
- 行为和文案变更涉及 advisor、auth、bot、llm-gateway、prompt-studio、stt-server，建议整批部署保持契约一致。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.08-1838`。

## 本地验证

- 测试命令：见 `.agents/skills/release-tag/SKILL.md` 第 5 步（各模块 `ruff` + `pyright` + `unittest`，以及 `integrations` 集成测试与 `scripts` 单测；`gui`、`recorder` 不在本仓）。
- 结果：见本次打标交接摘要，以实际执行结果为准。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
