# release-2026.12.08-1838

- 仓库 tag：`release-2026.12.08-1838`
- 时间：2026-12-08T18:38:18+08:00
- Commit：`6547631`
- 上一仓库 tag：`release-2026.12.08-0856`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.5 | 否 |
| advisor | 0.1.15 | 是（0.1.14 → 0.1.15） |
| auth | 0.1.6 | 是（0.1.5 → 0.1.6） |
| bot | 0.1.11 | 是（0.1.10 → 0.1.11） |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.6 | 是（0.1.5 → 0.1.6） |
| prompt-studio | 0.1.8 | 否 |
| shared（meeting-shared） | 0.1.0 | 否 |
| stt-server | 0.1.2 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.08-0856..HEAD` 的改动（9 个提交，T40–T43）。

### 新功能

- **T42 凭据管理入口与合并页面**：Bot 新增常驻导航「凭据管理」与自然语言入口，打开由 auth 提供的合并页面（Skyview 风格），可同时更新 NSDP token 与 Jira PAT，并附各自申请链接。auth 新增 `POST /credentials/manage/start`、`GET/POST /credentials/manage`（manage state 短时有效、TTL 内可分别提交、可重复覆盖、token 不回显）；advisor 新增 `POST /credentials/manage-url` 透传；bot 新增导航按钮、`credentials` intent 与卡片；`scripts/prod-up.sh` 的 nginx 暴露 `/credentials/manage`。
- **T43 首次授权前自我介绍**：OAuth 未完成时，授权卡片以「开始使用会参谋」为标题，正文前置自我介绍，强调仅支持 laptop（macOS / Windows 桌面端）、不支持手机、参会者无需客户端；重复遇到缺 OAuth 时重复展示，不做持久标记（新增 `bot/src/bot/onboarding.py`）。
- **T41 NSDP 凭据可选**：普通／Supervisor 新建或复用会话只检查飞书与 Jira；Gateway 将未提交的 NSDP 凭据视为正常降级、跳过查询且不发授权提醒；已有凭据遇 401 仍保留原提醒。同步成功页与契约。
- **T40.1 官网演示更新**：`official-site` 演示改为三组可分步场景（上线并收到建议 / 申请与审批订阅 / 结束使用），使用当前按钮文案并区分交互卡片与纯文本结果。

### 文档

- 新增 `docs/plans/CREDENTIALS_MANAGE_PAGE.md`、`docs/plans/UNCLE_BOB_REVIEW_2026-12-08.md`；更新架构/需求/契约/部署、NSDP 相关计划文档；`AGENTS.md` 流程措辞调整。
- 更新 `official-site` 演示与 README。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v16）。
- **auth 路由**：`prod-up.sh` 已为 nginx 增加 `/credentials/manage` 透传；手工部署需同步反代配置。
- NSDP token 不再作为建会话的前置条件（可选）；如需版本计划能力仍鼓励提交。
- 需同时部署 auth、advisor、bot、llm-gateway（及官网）；无新增环境变量。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行（注意 auth 新增 `/credentials/manage` 反代）。
- 回滚点：上一仓库 tag `release-2026.12.08-0856`。

## 本地验证

- 按用户要求本次未运行测试（`ruff`/`pyright`/`unittest`/`integrations`/`scripts` 均跳过）。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
