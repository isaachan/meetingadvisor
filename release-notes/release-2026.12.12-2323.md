# release-2026.12.12-2323

- 仓库 tag：`release-2026.12.12-2323`
- 时间：2026-12-12T23:23:41+08:00
- Commit：`825c014`
- 上一仓库 tag：`release-2026.12.12-1959`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.5 | 否 |
| advisor | 0.1.20 | 是（0.1.19 → 0.1.20） |
| auth | 0.1.11 | 否 |
| bot | 0.1.17 | 是（0.1.16 → 0.1.17） |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.7 | 否 |
| prompt-studio | 0.1.11 | 否 |
| shared（meeting-shared） | 0.1.0 | 否 |
| stt-server | 0.1.3 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.12-1959..HEAD` 的改动（2 个提交，T67–T68）。

### 新功能 / 修复

- **T67 上线会议号空格识别与文案修正**（bot）：识别「上线 123 456 789」这类数字间带空格的会议号；模型输入、原文校验与会议引用解析统一折叠数字间空白。`outside_window` 文案改为「请在会议【开始时间前30分钟】内开启会参谋；即时会议请先进入飞书会议。」，D 首页两步说明后追加同一句；同步提示词与 bot README。
- **T68 会议列表按会参谋是否上线控制订阅入口**（bot/advisor）：非组织者会议仅当存在正常模式 `running`/`paused` 会参谋会话时显示「订阅」，未上线显示「会参谋：未上线」，正在停止显示「会参谋：正在停止」并隐藏按钮，避免点击后收到含糊的 `not_found`。`GET /meetings` 新增 additive 字段 `advisor_phase`（仅正常模式会话，优先按实例键、跨账号事件 id 不同时回退会议号+开始时间匹配）；旧 advisor 缺字段时 Bot 保留原订阅入口。方案见 `docs/plans/MEETING_LIST_ACTIVE_SESSION.md`。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v16）。
- 无新增环境变量/配置。
- **T68 需配套发布 advisor 0.1.20 与 bot 0.1.17**；`GET /meetings` 的 `advisor_phase` 为 additive 字段，bot 对旧 advisor 向后兼容（缺字段时保留原订阅入口）。
- 契约更新：`CONTRACT_ADVISOR_API` v2.23。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.12-1959`。

## 本地验证

- 按本轮要求**未运行 integration 测试**。
- 已运行各模块 `ruff` + `pyright` + `unittest` 与 `scripts` 单测（结果见打标交接摘要）。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
