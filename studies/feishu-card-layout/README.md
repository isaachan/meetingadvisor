# A1 / A2 飞书原生卡片样式 demo

目的：把交互草图中的 A1、A2 真正发送到飞书，验证标题、说明、分隔线、整行按钮和并排按钮的实际效果。采用 **JSON 2.0 原生卡片**，不是图片、HTML 或网页截图。实际字体、颜色、间距及多端布局以飞书客户端为准。

- **A1**：欢迎与目标选择，包括开启、订阅、查看状态、连接与设置。
- **A2**：飞书授权引导，包括授权、刷新状态、查看使用入口。

这是样式 demo。所有按钮都只打开飞书官方按钮组件文档，卡片底部也有提示。A2 不发起真实 OAuth；刷新按钮不查询状态；不接入会议业务、不监听回调、不修改已有 Bot 的运行状态。每次运行只发送一张新卡。

## 前置配置

使用企业自建应用，启用机器人能力并发布版本。授予 `im:message:send_as_bot`（以应用身份发消息）权限，接收人须在应用可用范围内。

接收人的 `open_id` 必须属于**本次 App ID**，不同应用下同一人的 `ou_...` 不能混用。本 demo 无需配置卡片回调或长连接，也无需停止已有 Bot。

## 发送卡片

仅依赖 Python 3.11+ 标准库，无需安装包。在仓库根目录运行：

```bash
python3 studies/feishu-card-layout/demo.py \
  --app-id cli_xxxxxx \
  --app-secret '你的 App Secret' \
  --open-id ou_xxxxxx \
  --card-id A1
```

发送 A2 只需把最后一个参数改为 `--card-id A2`。

也支持通过环境变量提供 secret，避免它出现在命令参数中：

```bash
export FEISHU_APP_SECRET='你的 App Secret'
python3 studies/feishu-card-layout/demo.py \
  --app-id cli_xxxxxx --open-id ou_xxxxxx --card-id A2
```

成功时输出 `card_id`、`message_id` 和 `status: sent`。App Secret、tenant access token 不打印、不落盘。

不联网预览 JSON，无需提供凭据：

```bash
python3 studies/feishu-card-layout/demo.py --card-id A1 --dry-run
python3 studies/feishu-card-layout/demo.py --card-id A2 --dry-run
```

## 走查与失败处理

在飞书桌面端、手机端分别检查：主按钮是否整行展示，次按钮是否并排，说明是否完整，点击是否打开文档。重点比较原生卡片的实际间距与草图；本 demo 不模拟卡片自动更新。

若失败，程序输出 HTTP 状态码、飞书错误码及脱敏后的错误说明，退出码为 1；参数错误为 2。优先检查 App ID/Secret、发消息权限及发布状态、应用可用范围、open_id 是否属于该应用。

网络超时后不自动重发，因为消息可能已送达。先在客户端查看再决定是否重跑。

## 离线测试

```bash
python3 -m unittest discover -s studies/feishu-card-layout -v
```

测试用替代 HTTP 响应验证认证、实际请求封装、错误处理和 dry-run 不联网；不向真实用户发送消息。尚需提供应用凭据后，在真实飞书客户端验收呈现效果。

## 官方依据

- [卡片 JSON 2.0 结构](https://open.feishu.cn/document/feishu-cards/card-json-v2-structure)
- [按钮组件：宽度、样式、打开链接](https://open.feishu.cn/document/feishu-cards/card-json-v2-components/interactive-components/button)
- [发送消息：open_id / interactive / content](https://open.feishu.cn/document/server-docs/im-v1/message/create)
- [企业自建应用 tenant_access_token](https://open.feishu.cn/document/server-docs/authentication-management/access-token/tenant_access_token_internal)
