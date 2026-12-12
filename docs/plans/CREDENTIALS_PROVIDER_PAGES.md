# T64 · Jira / NSDP token 管理拆页

## 范围与任务划分

一个交付任务，以下步骤全部完成后统一提交：

1. auth：复用单表单模板，按 provider 分别签发随机 state，绑定 open_id、provider、10 分钟 TTL；GET、POST 都验证绑定，禁止跨 provider 写入。不迁移 token 数据。
2. 调用方：授权中心返回 `jira_manage_url` / `nsdp_manage_url`；缺 Jira、NSDP/Jira 重新授权通知、主动管理接口、prompt-studio 和集成测试床全部显式指定 provider。
3. 契约与验收：更新接口说明；验证独立显示、重复保存、相互隔离、用户隔离、错误/过期/篡改拒绝、token 不回显及真实服务集成。运行所有本地测试（包括 integration），检查重构必要性后提交。

## 接口与交互

- `POST /credentials/manage/start` 请求 `{open_id, provider}`，provider 必填 `jira|nsdp`；返回 `{manage_url,state,expires_at}`。state intent 为 `credentials:manage:<provider>`。
- 页面仍使用 `/credentials/manage?state=…&provider=jira|nsdp`，反代不变；只展示对应标题、申请链接、配置状态、密码输入与保存按钮，NSDP 标注可选。
- 保存只覆盖 state 绑定的用户和 provider；同时校验 URL provider 与表单 provider，不能通过修改任一参数切换。页面/JSON 只返回目标 provider 的配置布尔值，不回显 token。
- 保留 fetch 保存、无 JS 时 303 PRG、10 分钟内重复更新。保存后提示返回飞书授权中心点击「继续」，两个链接独立。
- `POST /credentials/manage-url` 同样新增必填 provider；OAuth、Jira 必需和 NSDP 可选的 Bot 门控不变。
- 不兼容旧合并页 state；可回飞书重新打开授权中心。auth、advisor、bot、prompt-studio 配套更新；不新增环境变量、反代路径或飞书权限。本地实现，不操作 Prod / 官网。

## 完成记录

已实现：auth 0.1.11、advisor 0.1.19、bot 0.1.15、prompt-studio 0.1.11。

- Jira / NSDP 各一张单表单网页；服务器验证 state 的用户与 provider 绑定，GET / POST 和 JSON 错误都不回显 token。保留异步保存、无 JS 时 PRG、10 分钟重复更新和返回飞书提示。
- B 使用两个独立链接；上线缺 Jira、NSDP/Jira 会中提醒、主动管理接口、prompt-studio 与测试床已同步。已有 token 文件、OAuth 流程、NSDP 可选门控不变，不新增部署配置。
- 已检查重构必要性：两个页面共用一个模板和保存流程；删除 Bot 的旧 fragment 拼接函数，无需进一步抽象或扩大重构范围。
- 全量执行 15 组 Python 测试（T64 单独变更共 1094 项；实际工作区另含 T65 的 1 项 Bot 用例，共 1095 项），以及 2 组前端测试共 19 项。除下述 Gateway 时序用例外无失败；包含全部 52 项 integration（2 项按既有环境条件跳过）。auth 最终 71 项、advisor 394 项、prompt-studio 129 项通过；Bot 在排除并行 T65 修改的临时副本中单独运行 109 项全部通过。相关模块 Ruff、Pyright、页面 JavaScript 语法检查与 diff 检查通过。
- **全量测试限制**：未改动的 Gateway `test_timeout_keeps_completed_stages_and_failed_stage` 在本机的 1 秒期限内无法稳定进入 `decision_wait`。Python 3.14 首次进程启动 1051ms、单独复跑 1032ms；Python 3.11 独立模块环境最后复跑启动 941ms，完成前置阶段后仍超过期限。Gateway 全部 101 项已执行并复跑，最后结果为 1 项失败、5 项环境跳过；没有修改 Gateway 或放宽期限。首次另有 `test_timeout_records_inflight_tool_and_child_stderr` 失败，随后复跑通过。日志与汇总保存在本地 `/tmp/t64-full-suite/`，auth 最终日志 `/tmp/t64-auth-final.log`、隔离 Bot 日志 `/tmp/t64-bot-isolated.log`。
- 未部署，未发送真实飞书消息，未操作 Prod / 官网。T65 卡片有效期及交互示意图等并行修改不纳入本次提交。
