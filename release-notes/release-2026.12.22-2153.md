# release-2026.12.22-2153

- 仓库 tag：`release-2026.12.22-2153`
- 时间：2026-12-22T21:53:41+08:00
- Commit：`137f3f0`
- 上一仓库 tag：`release-2026.12.22-1752`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.7 | 否 |
| advisor | 0.1.24 | 是（0.1.23 → 0.1.24） |
| auth | 0.1.12 | 否 |
| bot | 0.1.20 | 否 |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.9 | 否 |
| prompt-studio | 0.1.11 | 否 |
| shared（meeting-shared） | 0.1.1 | 否 |
| stt-server | 0.1.3 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.22-1752..HEAD` 的改动（4 个提交，T81 服务端部分）。

### 新功能

- **T81 桌面通知流（服务端）**（advisor）：新增 `GET /gui/notifications`（§8.7，Bearer `device_token`，additive，仅 owner 设备）——从 `outbox` reply 事实行与 `bot_notifications` 动态投影 owner 自己的通知，服务端统一渲染纯文本，游标分页 + 60s 过期不弹 / 10 分钟保留窗口；旧客户端忽略新端点。飞书 bot 消息保留为会后持久记录。
- 新增 `advisor/src/advisor/desktop_feed.py`；契约 `CONTRACT_ADVISOR_API` **v2.26**；方案与接口见 `docs/plans/desktop-notify/SERVER.md`。

### 测试 / 文档

- 新增 `advisor/tests/test_desktop_feed.py`、`integrations/test_desktop_notifications.py`；扩展 `test_gui_face.py`、`test_smoke.py`、`test_bed.py`。
- **T81 客户端需求文档已就绪**：`docs/plans/desktop-notify/CLIENT.md`（macOS 先行、5–10s 轮询、60s 过期不弹/10 分钟保留等验收标准），待客户端团队/Agent 在 `isaachan/meetingadvisor-client` 实现；本仓不含客户端代码。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v18）。
- 无配置变更；新增端点需 advisor 重新部署后生效（`/gui/notifications` 与现有 GUI 鉴权共用，需确认反代覆盖 `/gui/`）。
- 契约变更：`CONTRACT_ADVISOR_API` **v2.26**（additive，旧客户端不受影响）。
- 仅 advisor 需部署；客户端弹窗能力待 client 仓发布。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.22-1752`。

## 本地验证

- 9 个模块 `ruff` + `pyright` + `unittest`，`scripts` 单测，`bash scripts/test-smoke.sh`，以及完整 `integrations` 全量（结果见打标交接摘要）。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
