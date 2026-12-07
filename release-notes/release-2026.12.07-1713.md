# release-2026.12.07-1713

- 仓库 tag：`release-2026.12.07-1713`
- 时间：2026-12-07T17:13:39+08:00
- Commit：`73fcf86`
- 上一仓库 tag：`release-2026.12.07-1639`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.4 | 否 |
| advisor | 0.1.13 | 否 |
| auth | 0.1.5 | 否 |
| bot | 0.1.9 | 是（0.1.8 → 0.1.9） |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.5 | 否 |
| prompt-studio | 0.1.8 | 否 |
| shared（meeting-shared） | 0.1.0 | 否 |
| stt-server | 0.1.2 | 否 |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.07-1639..HEAD` 的改动（2 个提交）。

### 修复

- bot：NSDP 凭证按钮文案调整为「提交NSDP凭据」。
- bot：授权卡片隐藏导航按钮（完成授权后点击「检查并继续」继续）；含 `bot/tests/test_service.py` 与 `integrations/test_m1_s6_nsdp.py` 覆盖。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v15）。
- 无配置变更；仅 bot 文案/交互变化，需重新部署 bot。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.07-1639`。

## 本地验证

- 按用户要求本次未运行测试（`ruff`/`pyright`/`unittest`/`integrations`/`scripts` 均跳过）。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
