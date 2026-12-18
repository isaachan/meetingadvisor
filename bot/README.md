# 会参谋 Bot

飞书里的会议控制与通知入口：自然语言由独立 LLM API 理解；会议列表、上线、审批、状态和授权等需要点击的流程使用 schema 2.0 交互卡片，其余状态更新与结果通知以纯文本消息发送。Bot 只处理原有会议控制与订阅业务，不提供通用聊天、会议内容问答、Jira 或版本计划查询。

## 用户使用

交付流程统一为 A–E：

- **A · 未开通入口**：缺 OAuth 或 Jira 时，无论普通消息说什么，都显示业务价值介绍、[客户端 HTTP 下载入口](http://meetingadvisor.nioint.com/#download)、组织者需要 Windows/macOS 客户端（不支持移动设备）的说明、「开通会参谋」和 OAuth/Jira/NSDP 三项状态。不会调用模型或执行原上线请求。
- **B · 授权中心**：点击开通后，三个等宽按钮分别打开飞书 OAuth、Jira、NSDP（可选）；按钮左侧红／绿灯标识未开通／已开通。Jira/NSDP 分别打开独立凭据管理页面，每条短期链接只允许更新对应项。保存后返回飞书点「继续」；重新检查 OAuth＋Jira，齐备进入 D，否则重新展示 B 并签发新链接。旧链接 10 分钟后失效，重新打开授权中心即可。
- **D · 已开通首页**：OAuth＋Jira 齐备、没有明确指令时显示同一业务价值介绍，以及「只需2步，开启会参谋：1. 打开 MeetingAdvisor 客户端；2. 在会议列表中选择“上线”。请在会议【开始时间前30分钟】内开启会参谋；即时会议请先进入飞书会议。」，随后是平台说明、HTTP 下载链接和「会议列表」「当前状态」「授权中心」三个入口。NSDP 缺失不阻断；订阅者也统一经过 OAuth＋Jira 开通门。模型不可用时回到 D，仍能点击操作。
- **会议列表**：一张卡片每页展示 5 场会议，会议旁显示「上线／下线」「订阅／退订」，申请中可撤回。非组织者会议只有在会参谋已上线（`advisor_phase` 为 running/paused）时才出现「订阅」；未上线显示「会参谋：未上线」，正在停止显示「会参谋：正在停止」，避免点击后才报错。展示标题先清理首尾空白、归一换行并转义 Markdown，再加粗；不修改原始数据。上下线／订阅仍绑定具体场次，由服务端复核权限和状态。下线需确认，不结束飞书会议。
- **E · 当前状态**：同时展示本人上线的正常会议、其订阅者与审批按钮，以及本人订阅的会议、负责人和审批结果。可下线、同意／拒绝、撤销、退订；标记查询时间，可刷新。每次召唤新卡片都发到聊天底部。

精确发送「状态／当前状态」「会议列表」「授权中心」不依赖模型；缺必需凭据的文字消息仍回 A。已展示卡片及原生菜单的当前状态、下线、退订和审批操作不被 Jira 缺失阻断。其余明确自然语言指令仍由独立模型理解，候选场次保留 10 分钟，过期目标需重新选择。批准订阅后仅接收新建议，不补发历史。Supervisor 仍是独立的显式模式，不加入普通会议／订阅列表。

暂停／恢复、已停止、操作及订阅结果以纯文本主动通知；会议建议继续用受限 Markdown 卡片展示。

## 运行配置

```bash
pip install -e '.[dev]'
export BOT_APP_ID='cli_...'
export BOT_APP_SECRET='...'
# 使用支持 tools/tool_calls 的 Chat Completions 供应商，独立于 llm-gateway/OpenCode：
export BOT_LLM_BASE_URL='https://your-provider.example/v1'
export BOT_LLM_MODEL='your-tool-calling-model'
export BOT_LLM_API_KEY='...'
bot serve --advisor-url http://127.0.0.1:8380 --database ../data/bot/dialogue.sqlite3
```

`BOT_LLM_BASE_URL` 是 API 根路径，客户端追加 `/chat/completions`。生产使用 HTTPS；本地桩允许 loopback HTTP。模型凭据不会从 OpenCode auth.json 继承。

可选：`BOT_DATABASE`、`BOT_PROMPT_FILE`；CLI 可调整 `--llm-timeout`（默认 15 秒）和 `--context-seconds`（默认 7200，最大 7200）。数据库父目录需 700、文件 600，单个数据库只运行一个 Bot 进程。正常停止会等待 worker 退出，重启恢复未完成的任务。

`BOT_RICH_TEXT`／`--rich-text` 默认开启，控制普通听会 reply 的 Markdown 渲染；交互控制卡片始终保留按钮。仍支持 `JIRA_URL`、`JIRA_PROJECT_KEYS` 的白名单工单链接渲染。

飞书自建应用需启用机器人、IM 发送权限、`im.message.receive_v1` 和 `application.bot.menu_v6` 长连接事件，以及**回调配置 → 卡片回传交互 → 长连接**。原生机器人菜单配置三个事件型按钮：会议列表（event key `meetings`）、当前状态（`status`）、授权中心（`credentials`）；菜单回调只入队，不等待网络和模型。配置后发布新版本。技术依据见 [卡片回调 study](../studies/feishu-card-callback/README.md)。同一应用避免同时运行验证探针和生产 Bot。

## 可靠性与测试

业务状态、可恢复操作和关键事件通知由 advisor 持久化；Bot 独立保存对话与卡片状态。通知不参与会议排空，暂停／停止不会误取消关键通知。明确拒收可重试，网络结果未知记为 `uncertain`，保留审计，不盲目重发。

对话模型调用遇到瞬时失败（超时、连接失败、HTTP 408/425/429/5xx）会自动重试一次，间隔 1 秒；仍失败时回到首页 D，并写入 `model_unavailable:<reason>` 任务行，`bot.log` 记录 `reason`/`status`。配置类错误（其它 4xx、响应不合法）不重试。

`bot.log` 另以 INFO 记录用户文本、菜单/按钮选择、Bot 回复和会议写操作：用户行带 `actor`/`message_id`/`event_id`，写操作行带 `action`/`meeting_no`/`target`/`instance_key`/`session_id`/`request_no`/`operation_id`。会议密码与链接中的 `pwd=` 替换为 `***`，授权链接、按钮 URL、token 和凭据不写日志。字段与查询示例见 [日志平台](../docs/plans/LOGGING.md#32-bot-对话按钮与会议操作t73)。

```bash
ruff check src tests
pyright
python -m unittest discover -s tests -v
# 仓库根目录：
python -m unittest discover -s integrations -v
```

完整职责、状态、数据保留与验收说明见 [Bot 对话设计](../docs/plans/BOT_DIALOGUE.md)。

交付流程见 [T63](../docs/plans/BOT_DELIVERY_A_E.md)。Jira/NSDP 拆页见 [T64](../docs/plans/CREDENTIALS_PROVIDER_PAGES.md)：auth 0.1.11、advisor 0.1.19、bot 0.1.15、prompt-studio 0.1.11 配套发布；无需新增环境变量、反代配置或 token 数据迁移，旧合并页链接需回飞书重新获取。
