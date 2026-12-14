# release-2026.12.14-2327

- 仓库 tag：`release-2026.12.14-2327`
- 时间：2026-12-14T23:27:00+08:00
- Commit：`217ba59`
- 上一仓库 tag：`release-2026.12.12-2323`

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| admin-site | 0.1.5 | 否 |
| advisor | 0.1.20 | 否 |
| auth | 0.1.11 | 否 |
| bot | 0.1.17 | 否 |
| harness | 0.1.0 | 否 |
| llm-gateway | 0.1.7 | 否 |
| prompt-studio | 0.1.11 | 否 |
| shared（meeting-shared） | 0.1.0 | 否 |
| stt-server | 0.1.3 | 否（仅测试文件改动） |

> `gui`、`recorder` 在独立仓 `isaachan/meetingadvisor-client` 维护，不在本仓。

## 变更

本 tag 覆盖 `release-2026.12.12-2323..HEAD` 的改动（3 个提交，T69 + stt-server 测试修复）。无生产代码（`src/`）改动，模块版本均不变。

### 新功能

- **T69 官网 macOS 双安装包下载区**：客户端改为同版本发布 macOS 13+ 标准包与 macOS 12 Monterey 兼容包。官网下载区由 macOS / Windows 两卡改为三卡；`site.js` 与 `stats/downloads.json` 新增 `macos12-arm64` 资产映射，Monterey 资产前缀按实际发布使用 `MeetingAdvisorMonterey-macos-arm64-`；`fetch_download_stats.py` 汇总三安装包下载数并分别选取直链；缺失资产仍单卡回退 release 页面。同步 FAQ、下载引导、官网 README 与下载统计方案。

### 修复

- **T69 资产前缀修正**：Monterey 资产匹配改为实际发布前缀 `MeetingAdvisorMonterey-macos-arm64-`，同步下载统计脚本、测试与文档。

### 测试 / 文档

- **stt-server 测试稳定性**：`test_auth.py` / `test_service.py` 保持 auth test server task 强引用并 await 关闭，避免测试挂起/告警；仅测试文件改动，`stt-server/src` 未变。
- 更新 `docs/DEPLOYMENT.md`、`docs/plans/DOWNLOAD_STATS.md`、`official-site/README.md`、`TODO.md`。

## 升级与迁移

- 无数据库 schema 变更（advisor 仍为 v16）。
- 无新增环境变量/配置；无服务端组件需要重新部署。
- 官网需重新发布静态文件（`official-site/`），生产部署待执行。

## 部署与回滚

- 本 tag 只完成打标，不包含生产部署。
- 部署前需在 server 确认 CI 绿，再按 `docs/DEPLOYMENT.md` §7.2 手动执行。
- 回滚点：上一仓库 tag `release-2026.12.12-2323`。

## 本地验证

- 按本轮要求**未运行 integration 测试**。
- 已运行与本次改动相关的部分测试：`scripts` 单测、stt-server（`ruff` + `pyright` + `unittest`）、`node --check official-site/site.js`（结果见打标交接摘要）。
- CI 未作为打 tag 门槛；部署前需在 server 确认 CI 绿。
