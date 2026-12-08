# 凭据管理入口与页面（NSDP token / Jira PAT）

状态：已完成（2026-12-08 立项并实施）
关联：TODO T42、CONTRACT_AUTH、DEPLOYMENT

## 1. 背景与目标

NSDP token 与 Jira PAT 目前只能在“缺凭据/401”时被动拿到一次性提交链接：
advisor 返回 `authorization_required`，或 gateway 工具报缺凭据后由 outbox 私聊推送。
token 仍在有效期内时，用户没有主动更换（PAT 轮换、提前失效、填错）的入口。

目标：

- 用户可在飞书 Bot 中随时进入“凭据管理”：**常驻导航按钮 + 自然语言** 两种入口。
- 打开一张**合并页面**，同时管理 NSDP token 与 Jira PAT。
- 页面提供两项 token 的**申请/获取链接**，避免用户找不到。
- 不改变现有“缺凭据”被动提交流程；不新增健康状态展示；不做临期提醒；运维台不加入口。

## 2. 现状与复用点

- 凭据按 open_id 存于 auth：`credentials/nsdp/`、`credentials/jira/`（`auth/src/auth/store.py`）。
- 已有一次性提交通道：`POST /token-submissions/start` → `/nsdp/submit`、`/jira/submit`，
  state 10 分钟、提交时 `take()` 消费、token 不回显（`auth/src/auth/service.py`、`api.py`）。
- 重新提交本身就会覆盖旧记录（`NsdpCredentialStore.write`），无需迁移。
- Bot → advisor → auth 分层：Bot 不直连 auth；advisor 已有 `nsdp_submit_url` 等透传。
- 卡片支持 URL 按钮（`bot/src/bot/cards.py:_button` 的 `url` 分支），导航为 callback 按钮。

## 3. 方案

### 3.1 auth：合并管理页面

新增：

- `POST /credentials/manage/start`，body `{open_id}` → `{manage_url, expires_at}`。
  内部用 state 表签发一个 **`credentials:manage`** intent 的 state（复用同一 TTL 默认 600s）。
  `manage_url = <base_url>/credentials/manage?state=<state>`。
- `GET /credentials/manage?state=...&saved=` → 校验（`peek`，不消费）后渲染合并页面；
  非法/过期 → 现有无效页。
- `POST /credentials/manage?state=...`，表单字段 `provider`（nsdp|jira）与 `token`：
  校验 state（`peek`）与 provider，写入对应 store，返回 **303 重定向** 回
  `GET .../credentials/manage?state=...&saved=<provider>`（PRG，避免刷新重复提交）。

设计取舍：

- 管理 state **不消费**，10 分钟内可分别更新两项、可重复提交；它是一个短时 bearer 能力，
  只发给发起人私聊，且只用于“覆盖自己的 token”，不读取、不回显 token。
- 旧的 `/nsdp/submit`、`/jira/submit` 一次性通道保留不动，用于被动补交与 reminder。

页面（自包含 HTML/CSS，无外链资源）：

- 视觉参考 Skyview DESIGN.md：OKLCH 调色、hairline 边框、扁平卡片、6/8px 圆角、
  Anchor Cyan 主按钮、Inter/系统字体栈、light/dark（`prefers-color-scheme`）。
- 结构：标题 + 说明；两张卡片（NSDP token、Jira PAT），每张包含：
  - 一句话说明；
  - “申请/获取 token”外部链接：
    - NSDP：`https://nsdp.nioint.com/nsdp/access-tokens/`
    - Jira：`https://jira.nioint.com/secure/ViewProfile.jspa?selectedTab=com.atlassian.pats.pats-plugin:jira-user-personal-access-tokens`
  - 密码输入框 + 提交按钮；
  - 保存成功/失败的内联提示。
- 安全：`Cache-Control: no-store`、`Referrer-Policy: no-referrer`、`autocomplete=off`、
  不记录请求日志、token 永不回显。

### 3.2 advisor：签发 manage 链接

- `HttpAuthClient.credentials_manage_url(open_id)` → `POST /credentials/manage/start`。
- `AdvisorApi.credentials_manage_link(owner)` → `{'manage_url': ...}`；校验 owner 非空，
  auth 不可达 → `409 auth_unavailable`。
- 路由：`POST /credentials/manage-url`。

### 3.3 bot：入口

- `cards.navigation()` 增加「凭据管理」（callback，action=`credentials`）。
- `model.ACTIONS` 增加 `credentials`，prompt 增加“更新/更换 token、凭据管理、PAT”的识别；
  `TOPICS` 增加 `credentials`。
- `BotService._intent` / `_dispatch` 处理 `credentials` → `_credentials()`：
  调 `advisor.credentials_manage_url(actor)`，返回卡片：
  “凭据管理” + “打开下面的页面，可分别更新 NSDP token 与 Jira PAT，链接 10 分钟内有效。”
  + URL 按钮「打开凭据管理」+ 常驻导航。
- 卡片不放状态（本轮明确不做）。
- advisor 不可达时沿用现有 error/plain 处理。

### 3.4 部署 / 文档

- nginx 增加 `location = /credentials/manage` → `127.0.0.1:8381`（与 `/nsdp/submit` 同组）。
- 更新 `docs/DEPLOYMENT.md` 对外开放路径表与健康检查说明。
- 更新 `docs/contracts/CONTRACT_AUTH.md`：新增 manage 端点与页面；T42 引用。
- 本次只改本地代码与文档，Prod/官网服务器保持只读，不部署。

## 4. 实施拆分（各自 commit）

1. docs：TODO + 本方案。
2. auth：`/credentials/manage/start`、`GET/POST /credentials/manage`、页面渲染、单测。
3. advisor：auth client 方法、`POST /credentials/manage-url`、单测。
4. bot：导航、intent、`_credentials()`、单测。
5. integrations + 部署/契约文档；跑全量测试。

## 5. 测试计划

- auth：manage start 返回 URL；GET 渲染两表单与两条申请链接且不含 token；
  POST nsdp/jira 分别写入；同一 state 可分别提交两次；非法 state/provider/token 拒绝；
  不消费 state（TTL 内可再用）；token 永不回显。
- advisor：endpoint 透传 manage_url；owner 缺失 400；auth 不可达 409。
- bot：导航含「凭据管理」；action=credentials 返回含 URL 按钮的卡片；自然语言路由到 credentials；
  advisor 错误路径不被吞。
- integration：Bot 点击「凭据管理」→ 卡片含页面链接；用该链接 GET 页面并提交一项 token 成功。
- 各模块 `ruff check src tests`、`pyright`、`coverage run -m unittest discover -s tests`；
  最后 integration 全量。
