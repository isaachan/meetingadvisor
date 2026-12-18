# participant_list 权限探针（2026-12-18）

目标：验证 `GET /open-apis/vc/v1/participant_list` 在现有用户权限、新增权限、会议管理员及应用身份下的访问结果；顺带观察同一账号用电脑和手机入会时的 `device` 记录。

2026-12-18 用户提供的实测：仅 `vc:meeting.meetingevent:read` 返回 `99991679`；个人测试应用实际授予 `vc:meeting.meetingevent:read` + `vc:room:readonly` 后，接口成功返回一条 MAC 记录。同一账号手机入会后返回同一用户的 MAC 与 IPHONE 两条记录，离会时间均为 `-`。这证明该账号／应用／会议组合可读取设备记录；尚未单独验证后台管理员要求，也未验证 `meetings/{id}.participants` 的多设备形态。

脚本：`probe_participant_list.py`，仅标准库。复用本目录 PKCE 登录，token / refresh token 不落盘；只读取会议数据，不修改应用权限、会议或服务。用户身份默认请求 `vc:meeting.meetingevent:read`；不会自动追加管理权限。

接口字段与凭据类型可对照[官方 SDK 请求定义](https://github.com/larksuite/oapi-sdk-python/blob/v2_main/lark_oapi/api/vc/v1/model/get_participant_list_request.py)、[参会明细字段](https://github.com/larksuite/oapi-sdk-python/blob/v2_main/lark_oapi/api/vc/v1/model/participant.py)。[官方管理数据资源说明](https://open.larkoffice.com/document/uAjLw4CM/ukTMukTMukTM/reference/vc-v1/meeting-room-data/resource-introduction)另有会议管理后台权限要求。是否缺 scope、是否还要求管理员，必须分别验证。

## 最快运行

先在测试应用登记 OAuth 回调 `http://127.0.0.1:8767/callback`；已有 `local.env` 可继续使用。用测试账号参加一场会议，运行：

```bash
source studies/meeting-events/local.env
python3 studies/meeting-events/probe_participant_list.py 123456789 --label ordinary-baseline
```

将示例会议号替换成真实会议号。终端给出登录链接，用这次要验证的账号授权。默认通过 `user_active_meeting` → `meetings/{id}` 找真实开始时间，再请求目标接口。若辅助查询失败，输出的 `target_called=false` 表明**尚未验证目标接口**。

可直接给真实会议开始时间，完全绕开这两个辅助接口：

```bash
python3 studies/meeting-events/probe_participant_list.py 123456789 \
  --start-time 1797552000 --label ordinary-baseline
```

开始时间是 **Unix 秒**，示例值须替换成实际会议开始时间，不能随便使用当前时间或日程计划时间。进行中会议默认结束时间为请求前的当前时间；该接口 `meeting_status=1` 表示进行中，`2` 表示已结束，**与 meetings 详情的状态枚举不同**。时间跨度不得超过一天。

已结束的会议显式传入两端时间：

```bash
python3 studies/meeting-events/probe_participant_list.py 123456789 \
  --status ended --start-time 1797552000 --end-time 1797555600
```

## 权限对照

后台开通与本次 OAuth 授权是两步。实际跑通的命令为：

```bash
.venv-local/bin/python studies/meeting-events/probe_participant_list.py 123456789 \
  --scope vc:meeting.meetingevent:read --scope vc:room:readonly
```

确认 `granted_scopes` 包含两项；不传 `--scope` 时，原权限探针仍只申请 baseline。文档中的历史 scope 说明与不同应用控制台的可申请情况可能不同，不能只根据 API 错误里的候选项断言一定可新增申请。

对同一场会议保留准确的查询时间，按以下顺序对照；探针不自动修改应用权限或管理员角色。

| 组 | 身份与授权 | 要回答的问题 |
|---|---|---|
| A | 普通用户，默认 scope | advisor 现有用户权限是否足够？ |
| B | 同一普通用户，开通 API 拒绝信息提示的 scope 并重新授权 | 补 scope 后是否仍被资源／后台权限拒绝？ |
| C | 具备视频会议管理权限的账号，与 B 相同实际 scope | 保持 scope 一致时，管理员身份是否改变结果？ |
| D（可选） | tenant 身份，应用当前有效权限 | 当前应用身份是否可以访问？ |

用户 OAuth 可重复传 `--scope`，例如按 API 实际提示测试候选权限：

```bash
python3 studies/meeting-events/probe_participant_list.py 123456789 \
  --start-time 1797552000 --label ordinary-extra-scope \
  --scope vc:meeting.meetingevent:read --scope vc:rooms.room.detailinfo:read
```

上面的额外 scope 是待验证候选，不是已确认要求；若应用后台不能申请，记录实际返回并使用后台当前提供的权限标识。先由应用管理员按正常流程开通／发布，再运行 OAuth。传入 `--scope` 同时用于授权链接和换 token 请求。输出区分 `requested_scopes` 与 **OAuth 实际返回的 `granted_scopes`**：如果实际 scope 比请求多，就不能用本次成功断言最小权限；只有 A/B 实际授予范围可对照，才有意义。历史授权可能使实验不纯。

应用身份：

```bash
python3 studies/meeting-events/probe_participant_list.py 123456789 \
  --identity tenant --start-time 1797552000 --label tenant-current-scopes
```

它使用 `BOT_APP_ID` / `BOT_APP_SECRET` 获取应用 token，也可以提供 `FEISHU_TENANT_ACCESS_TOKEN`。应用 scope 由后台决定，不支持用 `--scope` 缩减权限。

用户身份也接受 `FEISHU_USER_ACCESS_TOKEN` 跳过登录；提供外部 token 时不需要应用凭据，但实际 scope 记为未知，且不能同时用 `--scope` 冒充更改 token 权限。需要做 OAuth 对照时，先 `unset FEISHU_USER_ACCESS_TOKEN`。`--label` 只是人工实验标签，程序不会核实该账号是否管理员。

## 输出与判读

### 换 token 时出现 URLError

这发生在 OAuth 阶段，尚未请求 `participant_list`，不能据此判断 API 权限。探针会显示底层异常类型；证书错误会额外显示 `verify_code / verify_message`。

2026-12-18 本机复现：默认 `python3`（Python.org 3.11）访问飞书时报 `SSLCertVerificationError: self-signed certificate in certificate chain`；项目 `.venv-local/bin/python` 的 CA 信任库可正常验证同一域名。遇到相同原因，先使用项目解释器重跑并重新完成 OAuth：

```bash
source studies/meeting-events/local.env
.venv-local/bin/python studies/meeting-events/probe_participant_list.py 123456789
```

若该解释器仍报证书错误，需检查它的可信 CA 配置（或将 `SSL_CERT_FILE` 指向组织提供的可信证书包）。这里不关闭 TLS 校验，也不自动重试可能已经消费授权码的换 token 请求。

### JSON 结果

标准输出为逐行 JSON，错误也保留结构：

- `context`：身份、实验标签、请求／实际 scope；不输出凭据。
- `request`：目标路径和真实查询参数。
- `participant_list`：HTTP 状态、API code、页码、参会记录中的 `user_id / device / app_version / join_time / leave_time`。同一用户的多条记录不去重。
- `error`：接口、HTTP 状态、完整 JSON 错误（保留 `permission_violations` 等细节）及 `target_called`。非 JSON、网络故障、参数错误、会议不存在等不能作为权限要求的证明。
- `verdict`：是否完整翻页、当前组合是否访问成功。默认最多 20 页，达到上限返回不完整结果；用 `--max-pages` 调整。

`99991672 / 99991679` 归类为 scope／身份拒绝，仍需看响应中的具体提示；`121005` 只说明管理／资源权限被拒，不能仅凭它断言某个具体 scope 缺失。成功只证明**该账号 + 当前实际授权 + 该会议**这个组合可访问，不证明最小权限。`code=0` 加空列表也不能证明设备字段一定返回。

`--dump` 额外输出目标接口的完整成功响应，可能包含 IP、邮箱、电话等。默认仅打印上述设备相关字段；可用 `--user-id ou_xxx` 筛选实验账号（始终 `user_id_type=open_id`，不额外申请员工 ID 权限）。脚本不会自动写诊断文件。

访问成功后，让同一账号电脑与手机同时在线，用相同命令再次采样；比较 `user_id`、`device`、入离会时间，分别观察“双端在线”和“其中一端退出”。这只能验证此接口的记录形态，不能据此推断 `meetings/{id}.participants` 也按设备返回。

## 双接口对照：advisor 是否误判多设备

使用新脚本 `probe_multi_device.py`。请使用项目 `.venv-local/bin/python`（需要导入仓库当前 advisor 判断函数），保持同一账号的电脑和手机均在会，然后执行，替换真实会议号：

```bash
.venv-local/bin/python studies/meeting-events/probe_multi_device.py 278083329
```

此脚本默认一次 OAuth 同时请求 `vc:meeting.meetingevent:read` 与 `vc:room:readonly`，不需要反复授权。若设置了 `FEISHU_USER_ACCESS_TOKEN` 则复用它，实际 scope 记为未知。按终端提示完成三阶段，每次等设备状态稳定后按回车：

1. `both_online`：电脑和手机都保持在会。
2. `phone_left`：仅手机退出会议，电脑保持在线。
3. `phone_rejoined`：手机用同一账号重新加入，电脑保持在线。

每阶段默认采样两次，间隔 3 秒；`--samples` 与 `--interval` 可调整。会议 ID 在实验开始时绑定，后续不切换到同号新会议。每次采样按顺序读取两个接口（不是原子快照），输出相同 `experiment_phase / sample / meeting_id` 便于配对：

- `meeting_details`：`meetings/{id}?with_participants=true&user_id_type=open_id` 的参会列表，以及 `advisor_presence`。直接调用当前 `FeishuMeetingObserver._presence_evidence`，不会用设备接口的记录数代替在会判断。
- `participant_list`：设备明细。退出手机后可能仍保留历史设备记录，应对照 `leave_time`，不能只看记录数。

`binding.owner_ids` 来自授权用户的 `user_info`，包含接口实际返回的 open_id / user_id / union_id。输出保留各接口原有 ID，便于发现 ID 类型差异，不会把设备接口的短 ID 强行当作 open_id。

若双端在线时 `advisor_presence.owner_match_count=2` 且 `presence_reason=owner_multiple_matches`，就复现了当前 advisor 的重复匹配问题；若匹配一条且 `owner_presence=present`，则本次样本没有触发该问题。`owner_not_found` 需先核对 ID，不能归因于多设备。`participants` 缺失或接口失败也不构成离会证据。

脚本不会修改运行中的 advisor 会话；它只对真实响应运行现有纯判断函数。即使判断为 `unknown`，也不能据此宣称生产会话已暂停。`--dump` 可打印完整响应；实验不自动写文件。

退出码：0 = 完整访问成功（允许空列表）；1 = 请求失败／结果不完整；2 = 参数错误；130 = 手动中断。

离线检查：

```bash
.venv-local/bin/python -m unittest discover -s studies/meeting-events -p 'test_*.py'
```
