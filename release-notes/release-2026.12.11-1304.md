# release-2026.12.11-1304

- 仓库 tag：`release-2026.12.11-1304`
- 时间：2026-12-11T13:04:27+08:00
- Commit：`33e506a`
- 上一仓库 tag：`release-2026.12.10-1705`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.5 | 否 |
| advisor | 0.1.17 | 是（0.1.16 → 0.1.17） |
| auth | 0.1.8 | 是（0.1.7 → 0.1.8） |
| bot | 0.1.13 | 是（0.1.12 → 0.1.13） |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.7 | 否 |
| prompt-studio | 0.1.10 | 是（0.1.9 → 0.1.10） |
| shared（meeting-shared） | 0.1.0 | 否 |
| stt-server | 0.1.3 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.10-1705..HEAD` 的改动（12 个提交，T56–T57 + scripts）。

### 修复

- **T56 主日历解析（prod incident）**：`_window_events` 之前只读第一页（`page_size=50`）且取第一条 `type=primary` 不区分归属，用户日历多页时找不到自己主日历并误报 `meeting_not_found`。现抽出 `_primary_calendar_id`，`page_size=1000` 配合 `has_more`/`page_token` 翻页（上限 5 页），仅认 `type=primary && role=owner && !is_deleted`；新增错误码 `calendar_not_found`（不再复用 `meeting_not_found`，上线不再触发即时会议 VC 兜底），bot 补对应话术，契约错误码表更新。

### 重构（T57 凭据）

- 移除旧的一次性 token 提交页面与接口：auth 删除 `POST /token-submissions/start`、`GET/POST /nsdp/submit`、`GET/POST /jira/submit` 及相关表单/服务方法；被动补交统一走合并页 `/credentials/manage`。
- advisor 的 `_get_personal_token` 不再签发一次性链接，入会门与会中提醒改签 `manage_url`；bot 授权卡片改为「打开凭据管理」并复用同一链接。
- prompt-studio 与 integration 测试床改走合并页；nginx 删除两条旧 location；同步 `CONTRACT_AUTH` v1.13、`CONTRACT_ADVISOR_API` v2.19 与部署文档。
- 删除历史方案文档 `CREDENTIALS_MANAGE_PAGE.md`、`OAUTH_CALLBACK_PUBLIC_EXPOSURE.md`（引用已清理）；新增两份事故记录：
  `INCIDENT_2026-12-10_calendar-primary-not-on-first-page.md`、`INCIDENT_2026-12-11_passive-credential-link-legacy-page.md`。

### scripts

- 新增 `STT_MAX_SESSIONS` 环境变量（默认 `8`），`prod-run.sh` / `local-up.sh` 以 `${STT_MAX_SESSIONS:-8}` 传入 `--max-sessions`；`prod.env.example` / `local.env.example` 补充说明。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v16）。
- **必须同批部署 auth、advisor、bot、prompt-studio**：旧的一次性 token 提交接口已删除，不保留兼容入口。
- **nginx**：删除 `/nsdp/submit`、`/jira/submit` 旧 location；保留并确认 `/credentials/manage` 透传。
- 新增错误码 `calendar_not_found`；客户端/机器人按新契约处理。
- 可选环境变量 `STT_MAX_SESSIONS`（默认 8）。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行（注意同批部署与 nginx 变更）。
- 回滚点：上一仓库 tag `release-2026.12.10-1705`。

## 本地验证

- 测试命令：见 `.agents/skills/release-tag/SKILL.md` 第 5 步（各模块 `ruff` + `pyright` + `unittest`，以及 `integrations` 集成测试与 `scripts` 单测；`gui`、`recorder` 不在本仓）。
- 结果：见本次打标交接摘要，以实际执行结果为准。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
