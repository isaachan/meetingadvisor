# 问题诊断与修复方案 · “需要完成授权”卡片打开的是只有 Jira 输入框的旧页面

- **日期**：2026-12-11 09:38–09:41
- **环境**：prod（`10.112.238.232`，`deployed-commit` = `ab09720`，`release-2026.12.10-1206`）
- **涉及用户**：Jessie LI 李静（`ou_91833dc85cb10f9570900bdd5c12269a`）
- **现象**：用户上线时缺 Jira PAT，点卡片上的链接后打开的页面只有一个 Jira token 输入框，而不是同时有 NSDP 和 Jira 两个输入框的新凭据管理页。
- **状态**：已定位，**不是故障**，行为符合 T42 当时的设计。部署、nginx、代码都是新版，没有旧代码或缓存问题。
- **决定（2026-12-11）**：修复。被动补交统一到合并页，旧的一次性页面和对应接口**彻底删除**，不保留兼容入口。**已于 2026-12-11 实施完成**（T57），方案与实施拆分见 §5。

## 1. 结论

修复前，系统里并存着两条补交凭据的路径，打开的是两张不同的页面：

| 路径 | 触发方式 | 链接 | 页面 |
|---|---|---|---|
| 主动更新（T42 新增） | Bot 常驻导航「凭据管理」，或说“更新凭据” | `/credentials/manage?state=…` | 合并页，NSDP token 和 Jira PAT 两个输入框 |
| 被动补交（T42 之前就有） | 上线时缺凭据，或会中查询报缺凭据 / 401 | `/jira/submit?state=…`、`/nsdp/submit?state=…` | 一次性页面，只有一个输入框 |

Jessie 当时走的是第二条。她点的是「需要完成授权」卡片上的「提交 Jira 凭据」，不是「打开凭据管理」；12-11 当天发给她的卡片里没有任何一张是凭据管理卡片。一次性页面本来就只有 Jira PAT 输入框，所以她看到的是当时的预期结果。

这是 T42 当时有意保留的：

- `TODO.md` T42：“保留现有被动补交一次性链接”。
- 已删除的 `CREDENTIALS_MANAGE_PAGE.md`（T42 方案，随 T57 删除）：当时写明“不改变现有‘缺凭据’被动提交流程”，且“旧的 `/nsdp/submit`、`/jira/submit` 一次性通道保留不动，用于被动补交与 reminder”。
- `docs/contracts/CONTRACT_AUTH.md` §10：“与 §8/§9 的一次性提交通道并存：后者仍用于缺凭据/401 时的被动补交”。

问题在于：对用户来说，“补交凭据”和“凭据管理”是同一件事，却会看到两张风格和内容都不一样的页面，容易以为是旧版本。

## 2. 时间线（2026-12-11，北京时间）

数据来源：advisor.log、Bot 对话库（tasks / cards）、advisor 库（`bot_operations` / `bot_notifications`）、admin-site.log，均为只读副本。

| 时间 | 事件 |
|---|---|
| 09:38:33 | 发「会议列表」，正常返回列表 |
| 09:38:40 | 在 “NT3.x DMT meeting”（会议号 259203978）上点「上线」 |
| 09:38:41 | 上线被拒：`authorization_required`，缺 Jira。收到卡片「需要完成授权」，按钮是「提交 Jira 凭据」（指向 `/jira/submit?state=…`）和「检查并继续」 |
| 09:38:55 | 打开一次性 Jira 页面 |
| 09:39:16 | 点「检查并继续」，仍未提交，再次被拒 |
| 09:39:17 | 收到第二张「需要完成授权」卡片，带新的一次性链接 |
| 09:39:23 / 09:39:26 / 09:39:27 / 09:40:40 | 又打开了 4 次页面 |
| 09:40 | Jira PAT 写入（凭据文件修改时间） |
| 09:40:48 | 点「检查并继续」，成功；09:40:49 建立会话，09:40:50 收到「上线成功」 |
| 09:55:49 | 会话因长时间没有收到音频自动结束 |

“打开页面”的时间点来自 admin-site.log，是推断：auth 的表单页没有 favicon 声明，浏览器会自动请求 `/favicon.ico`，这个请求落到运维台并被重定向到 `/login`，于是每次打开页面留下一对 `GET /favicon.ico -> 302` 和 `GET /login -> 302`。时间和操作顺序吻合。

## 3. 证据

### 3.1 用户点的是「提交 Jira 凭据」

Bot 对话库里她 12-11 的卡片：

| 时间 | 标题 | 按钮 |
|---|---|---|
| 09:38:35 | 会议列表 | 下一页、刷新列表、当前状态、我的订阅、凭据管理 |
| 09:38:41 | 需要完成授权 | **提交 Jira 凭据**（`/jira/submit?state=…`）、检查并继续 |
| 09:39:17 | 需要完成授权 | **提交 Jira 凭据**（新的一次性链接）、检查并继续 |
| 09:40:50 | 上线成功 | 导航按钮 |

没有「打开凭据管理」的卡片。advisor 库里两次被拒的操作（`421abe60…`、`4a16def0…`），返回的 `missing_credentials` 都只有 Jira 一项，带 `submit_url`。

### 3.2 部署、反代、代码都是新版

- 运行中的 auth / bot / advisor 都是 `ab09720`；12-10 21:43 服务器重启后自动拉起。
- venv 里安装的包与源码逐文件比对一致（auth、bot、advisor）。
- nginx 有 `location = /credentials/manage { proxy_pass http://127.0.0.1:8381; }`。
- 用无效 state 探测 `/credentials/manage`，返回 auth 的“链接无效”页（400），说明路由到了 auth，而不是落到运维台。
- 合并页确实在被使用：12-10 18:45 Ling HUANG 通过「打开凭据管理」在 18:46 和 18:47 先后存了 NSDP token 和 Jira PAT。

### 3.3 修复前两条路径的代码位置

| 组件 | 被动补交（一次性，将删除） | 主动更新（合并页，保留） |
|---|---|---|
| auth 签发 | `POST /token-submissions/start`（`auth/src/auth/service.py:237-244`、`:280-285`） | `POST /credentials/manage/start`（`service.py:317-324`） |
| auth 页面 | `/jira/submit`、`/nsdp/submit`（`auth/src/auth/api.py:29-50`、`:291-301`） | `/credentials/manage`（`api.py:58-152`、`:302-312`） |
| advisor | 入会门 `_gate_join_credentials`（`advisor/src/advisor/session_creation.py:115-135`）；会中提醒（`advisor/src/advisor/nsdp.py:22-46`） | `credentials_manage_link`（`advisor/src/advisor/api.py:219-227`） |
| bot | `_error_view`，按钮「提交 Jira 凭据」（`bot/src/bot/service.py:653-692`） | `_credentials`，按钮「打开凭据管理」（`service.py:420-426`） |

## 4. 影响评估

- 功能上没有问题：流程走通了，Jessie 在 09:40 成功上线。
- 体验问题：同一件事有两张页面，用户分不清，容易报成故障。
- 每次被拒都会签发一个新的一次性链接并发一张新卡片。Jessie 在不到两分钟里打开了 5 次页面。

## 5. 修复方案

### 5.1 决定与目标

被动补交统一走合并页，旧的一次性页面及其接口全部删除。修复后只剩一条提交通道：`POST /credentials/manage/start` 签发链接，`GET/POST /credentials/manage` 展示和提交。

修复后的用户视角：

| 场景 | 修复前 | 修复后 |
|---|---|---|
| 上线时缺 Jira PAT | 卡片「提交 Jira 凭据」→ 只有一个输入框的一次性页面 | 卡片「打开凭据管理」→ 合并页 |
| 上线时同时缺飞书授权和 Jira PAT | 「授权飞书」+「提交 Jira 凭据」 | 「授权飞书」+「打开凭据管理」 |
| 会中查询报缺凭据 / 401 | 私聊里是一次性提交链接 | 私聊里是合并页链接 |
| 主动点「凭据管理」 | 合并页 | 不变 |

### 5.2 改动清单

**auth：删除一次性通道**

删除：

| 内容 | 位置 |
|---|---|
| `POST /token-submissions/start` | `auth/src/auth/api.py:372-385` |
| `GET` 和 `POST /nsdp/submit`、`/jira/submit` | `api.py:291-301`、`:419-434` |
| 一次性页面常量 `_TOKEN_FORM_PAGE`、`_TOKEN_SAVED_PAGE`、`_TOKEN_INVALID_PAGE`、`_JIRA_FORM_PAGE`、`_JIRA_SAVED_PAGE` | `api.py:39-52` |
| 单字段表单读取 `_read_form_token` | `api.py:223-241` |
| `nsdp_submission_start`、`nsdp_peek`、`nsdp_submit`、`jira_submission_start`、`jira_peek`、`jira_submit` | `auth/src/auth/service.py:237-262`、`:280-302` |
| 常量 `NSDP_SUBMIT_PATH`、`NSDP_INTENT` | `auth/src/auth/constants.py:8-9` |

保留不动：

- 内部读取接口 `GET /credentials/{open_id}/token?provider=nsdp|jira` 和失效接口 `POST /credentials/{open_id}/invalidate`。gateway 的查询工具和 advisor 都在用，与提交入口无关。
- 凭据存储 `credentials/nsdp/`、`credentials/jira/`，文件格式不变，不需要迁移。
- 合并页本身。

`pending_states.json` 里残留的旧 intent state 会在 10 分钟内按 TTL 自动清理，不需要处理。

**advisor**

- `advisor/src/advisor/auth_client.py`：删除 `nsdp_submit_url`、`jira_submit_url`（`:70-78`）。`_get_personal_token`（`:96-112`）遇到凭据缺失时不再签发链接，直接抛 `AuthorizationRequired(provider=…)`。
- `advisor/src/advisor/session_creation.py:115-135`（入会门）：Jira 缺失时调用已有的 `auth.credentials_manage_url(owner)`，`missing_credentials` 的 Jira 项写 `manage_url`，不再有 `submit_url`。签发失败时返回 `409 auth_unavailable`，与现状一致。
- `advisor/src/advisor/nsdp.py:22-46`（会中提醒）：私聊里的链接改为合并页链接，文案改为“请打开凭据管理页面更新凭据（10 分钟内有效）”。
- 飞书 OAuth 授权链接（`authorize_url`）不变。

**bot**

- `bot/src/bot/service.py:653-692`（`_error_view`）：NSDP / Jira 项使用 `manage_url`，按钮文案「打开凭据管理」。删除 `submit_url` 分支和「提交NSDP凭据」「提交 Jira 凭据」两个文案（`:660-661`）。
- 卡片正文改为“请打开凭据管理页面提交缺失的凭据，然后点击「检查并继续」。”
- 多项凭据指向同一个合并页链接时，按钮去重。

**prompt-studio**

- `prompt-studio/src/prompt_studio/clients.py:101-112`（`submit_provider_token`）：改用 `POST /credentials/manage/start` 取 state，再 `POST /credentials/manage?state=…`（表单字段 `provider` + `token`）。成功判定沿用页面里的“已保存”。
- `prompt-studio/src/prompt_studio/replay.py:254`：错误信息里的链接改读 `manage_url`。

**nginx 与部署脚本**

- `scripts/prod-up.sh:65-66`：删除 `/nsdp/submit`、`/jira/submit` 两个 location。prod 的 nginx 配置由这个脚本生成，部署时自动生效。
- `docs/DEPLOYMENT.md:37`、`:82`、`:132`：去掉这两个路径。

**契约与文档**

- `docs/contracts/CONTRACT_AUTH.md` 升 v1.13：删除 §8.1 的 `POST /token-submissions/start`、§8.2 的一次性表单、§9 里的一次性链接描述。§8 / §9 的内部读取与失效接口、存储格式、红线保留。§10 改为“合并页是唯一的提交入口，主动更新与被动补交都走它”，删除“与一次性通道并存”那一条。
- `docs/contracts/CONTRACT_ADVISOR_API.md` 升 v2.18：`:53`、`:79` 两处的 `submit_url` 改为 `manage_url`，“一次性”改为“10 分钟内可重复提交”。
- `TODO.md` 新增一条任务引用本文档。T42 条目保留；`CREDENTIALS_MANAGE_PAGE.md` 与 `OAUTH_CALLBACK_PUBLIC_EXPOSURE.md` 已随 T57 删除。

### 5.3 安全性

合并页的 state 在 10 分钟内可重复使用，但只发给负责人私聊，绑定 `open_id`，只能覆盖本人的凭据，不读取、不回显 token。一次性链接在未使用前同样是 bearer 链接，两者风险相当；T42 已经为主动入口接受过这个模型。

### 5.4 测试

删除或改写现有用例：

- `auth/tests/test_nsdp.py`：一次性通道的用例随通道删除（`test_full_submission_flow`、`test_state_is_one_shot_and_replay_shows_invalid`、`test_unknown_state_shows_invalid_page`、`test_invalid_token_format_rejected`、`test_provider_validation`、`test_jira_submission_isolated_and_one_shot`、`test_state_ttl_expiry`）。保留读取与失效的用例（`test_read_without_submission_is_not_authorized`、`test_invalidate_deletes_and_is_idempotent`、`test_feishu_read_still_works_without_provider_param`），其中如果借一次性通道造数据，改用合并页。具体以实现时的文件内容为准。
- `auth/tests/test_manage.py` 已覆盖两项凭据都能保存、格式校验、provider 校验；补一条合并页 state 的 TTL 过期用例，接替被删的 `test_state_ttl_expiry`。
- `advisor/tests/test_api.py`（约 394、417 行）、`advisor/tests/test_supervisor.py`（约 104 行）、`advisor/tests/fakes.py`（约 53 行）：stub 里的 `submit_url` / `jira_submit_url` 改为 `credentials_manage_url`。
- `bot/tests/test_service.py`（约 536–580 行）：期望改为「打开凭据管理」和 `manage_url`。
- `prompt-studio/tests/test_clients.py`（约 46–50、103 行）：stub 改为合并页接口。
- `integrations/test_bed.py`：`TestBed.token_submit`（`:455-472`）改走合并页。它是测试床给用户预置 NSDP / Jira token 的入口（`:397-398`），必须先改，否则 auth 删除接口后整个测试床起不来。
- `integrations/test_m1_s6_nsdp.py`：期望改为「打开凭据管理」和 `/credentials/manage`。

新增：

1. auth：`/token-submissions/start`、`/nsdp/submit`、`/jira/submit` 都返回 404。
2. advisor：入会缺 Jira 时，Jira 项含 `manage_url`、不含 `submit_url`；合并页链接签发失败时返回 `409 auth_unavailable`；会中提醒的私聊含合并页链接。
3. bot：缺 Jira 的卡片是「打开凭据管理」+「检查并继续」；同时缺飞书时是「授权飞书」+「打开凭据管理」+「检查并继续」。
4. integration：上线缺 Jira，点「打开凭据管理」打开合并页提交，再点「检查并继续」上线成功。可以扩展 `integrations/test_credentials_manage.py`。
5. `integrations/test_deploy_scripts.py`：补断言，渲染出的 nginx 配置含 `/credentials/manage`、不含 `/nsdp/submit` 和 `/jira/submit`。

### 5.5 任务拆分（每个任务一次 commit）

顺序有依赖，前面的 commit 要保持全量测试通过：

1. 文档：`TODO.md` 加一条引用本文档；本文档落库。
2. prompt-studio 和测试床：`submit_provider_token` 与 `TestBed.token_submit` 改走合并页。合并页现在就存在，这一步改完全绿。
3. advisor 和 bot：入会门、会中提醒、`_error_view`，连同相关单测和 integration 用例。这两个模块必须在同一个 commit：advisor 只发 `manage_url` 之后，旧 bot 不会显示链接，分开提交会让 integration 用例变红。
4. auth：删除一次性通道，清理 `auth/tests/test_nsdp.py`，补 404 用例。到这一步已经没有调用方。
5. nginx、部署文档、契约：`scripts/prod-up.sh`、`DEPLOYMENT.md`、`CONTRACT_AUTH.md`、`CONTRACT_ADVISOR_API.md`，以及 `test_deploy_scripts.py` 的新断言。
6. 全量测试（含 integration）与 `ruff` / `pyright`；涉及模块的版本号按现有发布流程递增（auth、advisor、bot、prompt-studio）。

### 5.6 部署与验证

部署要求：

- auth、advisor、bot、prompt-studio **必须同一批次上线**。不要分批：advisor 只发 `manage_url` 后旧 bot 不显示链接；auth 删掉接口后旧 advisor 签发链接会失败并报 `auth_unavailable`。现有 prod-up 是整仓库一次部署，满足这个要求。
- 部署瞬间已经发出去的一次性链接会失效，窗口最长 10 分钟。nginx 路由删除后，这类旧链接会落到运维台并被重定向到登录页。建议选没有用户正在补交凭据的时段部署；受影响的人回到 Bot 重新点一次「检查并继续」，就会拿到合并页链接。

验证：

1. 用一个没有 Jira PAT 的账号点「上线」，卡片是「需要完成授权」，按钮为「打开凭据管理」+「检查并继续」，链接是 `/credentials/manage?state=…`。
2. 打开链接是合并页，提交 Jira PAT 后回 Bot 点「检查并继续」，上线成功。
3. 会中让 Jira 查询报缺凭据，收到的私聊里是合并页链接。
4. 在 Bot 里主动点「凭据管理」，行为不变。
5. 访问 `/jira/submit?state=x`、`/nsdp/submit?state=x` 不再到达 auth；`POST /token-submissions/start` 返回 404。

### 5.7 风险

| # | 事项 | 说明 |
|---|---|---|
| 1 | 部署批次 | 四个模块必须同批上线，见 §5.6。 |
| 2 | 部署瞬间在途的一次性链接 | 最长 10 分钟的窗口，见 §5.6。 |
| 3 | 合并页不指示缺哪一项 | 可选增强：链接带 `missing=jira`，页面高亮对应卡片并写明“上线需要 Jira PAT”。不做也不影响流程。 |
| 4 | 命名已经不准确 | advisor 的 `NsdpService` / `nsdp.py` 同时负责 NSDP 和 Jira 提醒。改名是额外重构，本次不建议顺带做。 |
| 5 | 历史文档 | T42 的 `CREDENTIALS_MANAGE_PAGE.md` 与 `OAUTH_CALLBACK_PUBLIC_EXPOSURE.md` 已随 T57 删除；release-notes 中的历史引用保留不动。 |

## 6. 附带观察

- auth 的表单页和合并页都没有声明 favicon，每次打开都会让浏览器请求 `/favicon.ico`，在 admin-site.log 里留下一对重定向日志。无功能影响，可以给合并页加一个空 favicon 声明来消除。
- Jessie 在 12-08 09:57 上线时缺的是 NSDP 和 Jira 两项；她 12-09 补了 NSDP，Jira 到 12-11 才补。入会只检查飞书和 Jira（CONTRACT_ADVISOR_API v2.17），所以 12-11 只提示了 Jira。

## 7. 本次诊断做了什么

只读：日志、代码、nginx 与 systemd 配置、数据库副本（查完已删）。额外只做了一次无副作用的探测：用无效 state 请求 `/credentials/manage`、`/jira/submit`、`/nsdp/submit`，均返回“链接无效”。没有修改任何代码、配置或服务状态。

## 8. 范围说明

本文只覆盖凭据页面的问题。前一天的“会议列表报 `meeting_not_found`”是独立问题，见 `INCIDENT_2026-12-10_calendar-primary-not-on-first-page.md`。
