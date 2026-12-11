# 事故诊断 · 会议列表报“未在日历中找到这场会议”（主日历不在日历列表第一页）

- **日期**：2026-12-10 18:36–19:08 首次出现；2026-12-11 10:18 复现并定位
- **环境**：prod（`10.112.238.232`，`deployed-commit` = `ab09720`，`release-2026.12.10-1206`）
- **受影响用户**：Ling HUANG 黄灵（`ou_3c26d0b5dddd352b5a168c875b4014ab`）
- **症状**：用户已登记 NSDP token 和 Jira PAT，但在会参谋 Bot 里说“会议列表”等任何需要拉会议列表的话，都只收到纯文本：

  > 操作未完成
  > 未在日历中找到这场会议。如果是即时会议，请先进入飞书会议。

- **状态**：已定位并修复（T56，2026-12-11）；prod 只读，诊断阶段未改代码/配置/数据，修复经本地测试后随常规部署上线。

## 1. 结论（根因）

既不是凭据问题，也不是“没找到某场会议”，而是 **advisor 没能在她的日历列表里找到她自己的主日历**。

advisor 拉会议列表分两步：

1. 调飞书 `GET /open-apis/calendar/v4/calendars` 拉用户的**日历列表**，从中选出她的主日历；
2. 读主日历上的日程，再筛出带飞书会议链接的会议。

第 1 步在 `advisor/src/advisor/calendar.py:423-436`（`_window_events`），有两个缺陷：

- **只读一页**：请求带 `page_size=50`，不看 `has_more` / `page_token`。
- **取“第一条 `type=primary` 的日历”**，不区分自己的主日历和订阅的别人的主日历。

Ling 能看到的日历有 261 个，她自己的主日历只有 1 个，其余绝大多数是 Exchange 关联日历和别人主日历的只读忙闲订阅。advisor 实际拿到的第一页是 128 条 Exchange 日历，没有一条 `primary`，于是代码在 `calendar.py:436` 抛 `CalendarError('meeting_not_found')`。在 `GET /meetings` 这条路径上，这个错误码只可能来自这一行。

Bot 再把这个错误码固定翻译成“未在日历中找到这场会议…”（`bot/src/bot/service.py:45`，`_error_view` 在 `:653-657`），所以用户看到的话术和真实原因对不上。

归纳起来是三个问题：

| # | 问题 | 位置 |
|---|---|---|
| 1 | 选日历的规则不对：只读一页，且不区分“自己的”和“订阅的” | `advisor/src/advisor/calendar.py:423-436` |
| 2 | 错误码复用：“找不到主日历”被报成 `meeting_not_found` | 同上 `:436` |
| 3 | 没有日志：这个分支不打日志，advisor 只留下一句 `calendar read failed` | `advisor/src/advisor/api.py:217` |

名词说明：

- **日历 vs 会议**：被邀请的会议只增加日程条数，不增加日历。这次是“日历”太多，不是“会议”太多。
- **主日历**：用户自己的那本飞书日历。订阅的别人的主日历在接口里也是 `type=primary`，但 `role` 不是 `owner`。
- **Exchange 日历**：Exchange 是微软的企业邮箱和日历系统（Outlook 背后的服务）。飞书关联 Exchange 账号后，Outlook 里的日历会出现在飞书日历列表里，类型标为 `exchange`，只读。

## 2. 时间线（2026-12-10，北京时间）

数据来源：advisor.log.1 与 Bot 对话库 `data/prod/bot/dialogue.sqlite3`（tasks / cards 表，只读副本）。

| 时间 | 用户操作 | 结果 |
|---|---|---|
| 18:31:24 | 登录会参谋客户端 | 正常 |
| 18:36:31 | 「列举明天的会议」 | 18:36:38 报错 |
| 18:37:17 | 「请帮我列举2026/12/11日全天的会议安排」 | 18:37:24 报错 |
| 18:43:03 | 重新登录客户端（飞书授权回调重写 token） | 正常 |
| 18:43:26 | 「会议列表」 | 18:43:29 报错 |
| 18:45:03 | 「Hi」 | 范围外卡片，非报错 |
| 18:45:08 | 点「凭据管理」→「打开凭据管理」 | 正常；18:46 保存 NSDP token，18:47 保存 Jira PAT |
| 18:48:48 | 点「会议列表」 | 18:48:50 报错 |
| 18:49:06 | 点「会议列表」 | 18:49:08 报错 |
| 18:49:13 | 点「我的订阅」 | 正常 |
| 19:05:18 | 点击已过期卡片上的按钮 | 返回帮助卡片 |
| 19:05:26 | 「huiyliebiao」 | 19:05:29 报错 |
| 19:05:42 | 「会议列表」 | 19:05:47 报错 |
| 19:06:03 | 「hi」 | 范围外卡片，非报错 |
| 19:06:12 | 点「凭据管理」 | 正常 |
| 19:06:43 | 点「当前状态」 | 正常 |
| 19:06:50 | 点「会议列表」 | 19:06:53 报错 |
| 19:06:58 | 点「凭据管理」 | 正常 |
| 19:07:04 | 点「会议列表」 | 19:07:07 报错 |
| 19:08:32 | 「会议列表」 | 19:08:36 报错 |

10 次报错与 10 个拉会议列表的任务一一对应。

关于用户报告里的“说 hi 也报错”：两次 hi（18:45、19:06）实际返回的是范围外卡片“我可以帮你管理会参谋会议和订阅，并解释这些功能的使用方式。”，这两个时间点 advisor 没有任何 `/meetings` 调用。

## 3. 证据

### 3.1 日志

`data/prod/logs/advisor.log.1` 第 6636–6691 行，共 10 条，内容完全相同：

```
api error GET /meetings?owner_open_id=ou_3c26d0b5dddd352b5a168c875b4014ab -> 409 meeting_not_found calendar read failed
```

- 现存全部 advisor 日志（2026-11-17 起）里，`/meetings` 上出现 `meeting_not_found` 的只有她一位；其他用户在这个接口上只出现过 `authorization_required` / `auth_unavailable`。
- 12-10 当天其他用户的 `GET /meetings -> 200` 共 20 次。
- 同一时段 `advisor.calendar` 这个 logger 没有任何输出：`calendar.py:436` 的分支不打日志。

### 3.2 凭据正常

- 飞书 token：`state=ready`，scopes 与其他 8 位用户完全一致（`calendar:calendar:read`、`calendar:calendar.event:read`、`docx:document:readonly`、`offline_access`、`vc:meeting.meetingevent:read`、`wiki:node:read`）。
- NSDP token 18:46 写入、Jira PAT 18:47 写入，都是通过新的合并凭据页完成的。
- `api.list_meetings` 的凭据门（`api.py:206-213`）在她这里是通过的，否则错误码会是 `authorization_required`。

### 3.3 复现（2026-12-11 10:18）

经确认后，用她的身份调了一次 advisor `GET /meetings`：

```
http_status=409  {"error": {"code": "meeting_not_found", "message": "calendar read failed"}}
```

随后用刷新后的 token 直接拉飞书日历列表（只读 GET），结果如下。

**按 advisor 的请求方式（`page_size=50`，只看第一页）**

| 项 | 值 |
|---|---|
| `code` / `msg` | `0` / `success` |
| 第一页条数 | 128（飞书没有按 50 严格返回） |
| `has_more` | `true`（带 `page_token`） |
| 第一页类型分布 | 125 条 `exchange` + 只读忙闲；3 条 `exchange` + `owner` |
| 第一页里的 `primary` | 0 条 |

**继续按 `page_token` 翻页（共翻 10 页）**

| 项 | 值 |
|---|---|
| 各页条数 | 128 / 159 / 164 / 155 / 161 / 161 / 167 / 171 / 175 / 173，合计 1614 |
| 第 10 页后 | 仍然 `has_more=true` |
| 条目重复 | `primary` 类日历 id 出现 169 次，只有 88 个不同 |
| 第一条 `primary`（别人的） | 第 2 页，全局下标 155 |
| 她自己的主日历 | 10 页内没有出现 |

**`page_size=1000`（接口允许的最大值）**

| 项 | 值 |
|---|---|
| 页数 / 条数 | 1 页 261 条，`has_more=false` |
| `exchange`，只读忙闲 | 125 |
| `exchange`，`role=owner` | 3 |
| `primary`，`role=free_busy_reader`（别人的主日历） | 129 |
| `primary`，`role=owner`（她自己的主日历） | 1，位于下标 40（从 0 计） |
| `shared` | 3（1 个自建、2 个订阅） |
| 列表里第一条 `primary` | 下标 4，是别人的主日历（只读忙闲） |

### 3.4 飞书接口的文档语义

“查询日历列表”接口（`GET /open-apis/calendar/v4/calendars`）：

- 是分页接口，文档要求先用 `page_token` 翻页查询已有日历列表。
- `page_size` 取值范围 50–1000，默认 500；实际返回条数可能少于该值，是否还有更多以 `has_more` 为准。
- `type` 取值：`unknown` / `primary` / `shared` / `google` / `resource` / `exchange`。

### 3.5 为什么其他人正常

其他用户的日历总数少，第一页里就有自己的主日历，而且通常排在最前，所以现有规则碰巧是对的。Ling 的日历列表构成特殊，上面三个缺陷才同时暴露。

## 4. 影响评估

- **直接影响**：Ling 无法使用会议列表，因此无法从列表上线。
- **连带影响**：上线的日历校验 `validate()` 走同一个 `_window_events`（`calendar.py:235`），所以她按会议号直接上线也会失败；而且 `session_creation.py:41-44` 会把 `meeting_not_found` 当成“日历里没有这场会”，先走即时会议兜底（多调 VC 接口），最后仍报 `meeting_not_found`。
- **不受影响**：当前状态、我的订阅、凭据管理、订阅申请（订阅按已建立的会话匹配，不读日历）。
- **范围**：有日志以来只观测到她一位。但第 1 个缺陷对任何“日历较多”的用户都成立，只是其他人恰好没触发。
- **潜在风险（未观测到，代码上存在）**：现有规则取“第一条 `primary`”。如果某用户订阅了别人的主日历且排在自己的主日历前面，advisor 会去读别人的日历：列表是别人的会，`is_organizer` 全部为否，上线校验也必然失败。
- 无数据损坏，无安全影响。

## 5. 修复方案

### 5.1 目标

1. 能可靠地选出用户自己的主日历，不受日历总数和排序影响。
2. “找不到主日历”不再报成 `meeting_not_found`，用户看到准确的话术。
3. 这条路径留下可诊断的日志。

### 5.2 advisor：选主日历

`advisor/src/advisor/calendar.py`，把 `_window_events` 里选日历的部分抽成独立方法，`_window_events` 开头改为调用它。要点：

- 请求 `page_size=1000`。依据是实测：`page_size=50` 翻页时条目大量重复，翻了 10 页都没翻到她的主日历；`page_size=1000` 一次就返回了完整列表。
- 只认 `type == 'primary'` 且 `role == 'owner'` 且未 `is_deleted` 的条目。
- `has_more` 为真时继续翻页，设页数上限，防止接口异常时无限循环。
- 找到和找不到都打日志，带上页数、条数、类型分布。

示意（未实施）：

```python
CALENDARS_PAGE_SIZE = 1000
CALENDARS_PAGE_CAP = 5


def _primary_calendar_id(self, owner_open_id):
    query = {'page_size': CALENDARS_PAGE_SIZE}
    pages, seen, types = 0, 0, {}
    while pages < CALENDARS_PAGE_CAP:
        data = self._data(CALENDARS_PATH, query, owner_open_id)
        items = data.get('calendar_list') if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise CalendarError('auth_unavailable')
        pages += 1
        for item in items:
            if not isinstance(item, dict):
                continue
            kind = item.get('type') if isinstance(item.get('type'), str) else 'unknown'
            types[kind] = types.get(kind, 0) + 1
            seen += 1
            candidate = item.get('calendar_id')
            if (kind == 'primary' and item.get('role') == 'owner'
                    and not item.get('is_deleted')
                    and isinstance(candidate, str) and ID_TEXT.fullmatch(candidate)):
                LOG.info('primary calendar resolved: owner=%s pages=%d calendars=%d types=%s',
                         owner_open_id, pages, seen, types)
                return candidate
        token = data.get('page_token')
        if not data.get('has_more') or not isinstance(token, str) or not token:
            break
        query = {'page_size': CALENDARS_PAGE_SIZE, 'page_token': token}
    LOG.warning('primary calendar not found: owner=%s pages=%d calendars=%d types=%s',
                owner_open_id, pages, seen, types)
    raise CalendarError('calendar_not_found')
```

翻页出现重复条目没有关系：重复扫描不改变结果，页数上限保证会停下来。

### 5.3 advisor：错误码

- 新增 `calendar_not_found`，表示“没有找到该用户自己的主日历”。它是确定性的账号状态，不是“稍后重试”能解决的，所以不复用 `auth_unavailable`。
- `api.list_meetings`（`api.py:216-217`）原样透传 `exc.code`，不用改。
- `session_creation.create`（`session_creation.py:41-44`）只对 `meeting_not_found` / `outside_window` 走即时会议兜底，新码会直接以 `409` 抛出，不再多调 VC 接口，代码不用改；需要补测试把这个行为固定下来。
- `errors.py:52` 的注释补上新码。
- `docs/contracts/CONTRACT_ADVISOR_API.md` 错误码表加一行，并写版本说明。

### 5.4 bot：话术

`bot/src/bot/service.py` 的 `ERRORS` 增加一项，否则会落到通用兜底文案“操作失败，请刷新状态后重试。”：

```python
"calendar_not_found": "没有找到你的飞书主日历，暂时无法读取会议列表。"
                      "请确认飞书日历可以正常打开后重试；如果仍然失败，请联系管理员。",
```

### 5.5 测试

`advisor/tests/test_calendar.py`（`FakeHTTP` 已支持按请求返回不同内容，可用 `req.full_url` 区分页）：

1. 第一页里别人的主日历（`primary` + `free_busy_reader`）和 Exchange 日历排在前面，自己的主日历在同一页靠后，选出自己的。
2. 第一页没有自己的主日历，`has_more=true`，第二次请求带上 `page_token`，在第二页找到。
3. 列表里只有别人的主日历和 Exchange 日历，抛 `calendar_not_found` 而不是 `meeting_not_found`，并有 warning 日志。
4. 接口一直返回同一个 `page_token`，到页数上限后停止，抛 `calendar_not_found`。
5. 按 Ling 的真实形状做一组 fixture：前 128 条是 `exchange`，自己的主日历在后面。

`advisor/tests/test_api.py`：

6. `GET /meetings` 遇到 `calendar_not_found`，返回 `409` 且错误码为 `calendar_not_found`。
7. 上线遇到 `calendar_not_found`，返回 `409` 且不调用 `validate_live`。

`bot/tests/test_service.py`：

8. `ERRORS` 含 `calendar_not_found`，`_error_view` 返回对应文案。

### 5.6 任务拆分（每个任务一次 commit）

1. 文档：`TODO.md` 加一条引用本文档；本文档落库。
2. advisor：`_primary_calendar_id`、新错误码、测试 1–7。
3. bot：`ERRORS` 新条目、测试 8。
4. 契约：`CONTRACT_ADVISOR_API.md` 错误码表。
5. 全量测试（含 integration）与 `ruff` / `pyright`。

### 5.7 部署与验证

prod 的 venv 是非 editable 安装，改完要按现有流程重新部署 advisor 和 bot 才生效。

1. 部署后调 `GET /meetings?owner_open_id=ou_3c26d0b5dddd352b5a168c875b4014ab`，预期 `200`。
2. 看 advisor.log 的 `primary calendar resolved` 一行：页数为 1、日历数为 261 左右，`calendar_id` 是她自己的主日历（`feishu.cn_5nZLgdKQyJHR1Hwz0kcsSa@group.calendar.feishu.cn`）。
3. 请 Ling 再发一次“会议列表”。
4. 回归：任选一位日历较少的用户，会议列表与修复前一致。
5. 上线后观察 `primary calendar not found` warning，确认是否还有其他用户受影响。

### 5.8 风险与未决问题

| # | 事项 | 说明 |
|---|---|---|
| 1 | 她的飞书会议日程在哪个日历 | 会参谋只读主日历。她还拥有 3 个 Exchange 日历；如果带会议链接的日程建在 Exchange 日历上，修好选日历后列表仍可能为空。这需要再只读拉一次她的主日历日程来确认。 |
| 2 | `role == 'owner'` 的依据 | 本次实测她的主日历是 `role=owner`，既有测试 fixture 也是这个形状。实现时建议再用一个真实账号复核。 |
| 3 | 响应体大小上限 | `_request` 只读 256 KiB（`MAX_RESPONSE_BYTES`），超出会被截断并报 `auth_unavailable`。Ling 的 261 条可以完整解析。日历接近 1000 个的用户可能超限。可选加固：超限时自动改用小页并翻页。 |
| 4 | 其他受影响用户 | 现有日志无法识别（这个分支没有日志）。上线后靠新日志观察。 |
| 5 | 日程列表分页 | 同一文件里读日程用 `page_size=250` 且不翻页（`calendar.py:438-440`），是同类隐患，本次未处理。 |
| 6 | 是否要支持 Exchange 日历 | 属于产品范围问题。当前会参谋只认主日历。 |
| 7 | 这么多 Exchange 日历的来源 | 是她手动订阅还是 Exchange 集成自动带入，从数据上判断不了，需要问 IT 或本人。 |

## 6. 本次诊断做了什么

- 只读：日志、代码、nginx 与 systemd 配置、数据库副本（查完已删）。
- 经确认的写副作用只有一次：10:18 那次 `GET /meetings` 触发了她的飞书 token 刷新（凭据记录已确认健康，refresh 有效期顺延到 2026-12-18 10:18）。
- 额外调了 11 次飞书日历列表（`page_size=50` 翻页 10 次，`page_size=1000` 1 次），都是只读 GET。
- 没有修改任何代码、配置或服务状态。

## 7. 范围说明

本文只覆盖“会议列表报 `meeting_not_found`”。次日报告的另一个问题（“需要完成授权”卡片打开的是只有 Jira 输入框的旧页面）是独立问题，见 `INCIDENT_2026-12-11_passive-credential-link-legacy-page.md`。
