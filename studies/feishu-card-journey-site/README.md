# 会参谋飞书交付流程互动网站

T62：将讨论中的卡片流程做成可操作的静态网站，明确区分「飞书卡片」「普通网页」「飞书原生确认弹窗」。无后端、无真实 OAuth、无真实消息发送，不接受真实 token；状态只保留在当前网页内。

## 本地运行

在仓库根目录运行：

```bash
python3 -m http.server 8766 --bind 127.0.0.1 --directory studies/feishu-card-journey-site
```

打开 <http://127.0.0.1:8766>。脚本使用浏览器模块，需通过 HTTP 打开。

## 体验流程

- 首次开启：A1 → 飞书授权网页 → 手动返回 → 选择会议 → Jira 凭据网页 → 返回 → 开启会话 → 模拟客户端连接 → 模拟声音接入。NSDP 可选，开启前不检查客户端。
- 订阅：王芳完成飞书授权、申请订阅；切换为负责人李明审批，再切回王芳接收后续新建议。不要求订阅者提交 Jira/NSDP token，也不补发历史。
- 会中召唤：推送多条示例建议后，通过底部原生菜单「当前状态」或输入「状态」发送新控制卡。
- 异常：模拟断连、旧卡失效、网页链接过期、审批超时。旧会话／旧申请的操作不会作用于新的对象。
- 停止：点击停止后展示原生确认弹窗；确认后结束本场服务及订阅，飞书会议继续。
- A3 紧凑列表：操作按钮与会议名称同一行；负责人显示「上线／下线」，参会者显示「订阅／退订」，等待审批时显示「申请中」。上下线、审批、退订及撤销订阅后，未过期的 A3 卡片同步更新；下线仍需确认。

左侧为原型控制台，模拟服务器或其他设备发生的变化，不属于飞书产品界面。所有名字、会议、建议均为示例。页面标签只说明产品中对应的界面类型，外观仍需用真实飞书卡片 demo 验收。

## 检查

Node.js 18+：

```bash
node --check studies/feishu-card-journey-site/app.mjs
node --check studies/feishu-card-journey-site/model.mjs
node --test studies/feishu-card-journey-site/model.test.mjs
```

测试验证主流程、权限、审批与新回答边界、断连恢复、停止确认、召唤新卡及过期／旧对象的行为。

## 私密发布

Sites project id：`appgprj_6b1c0b21faf48191b31ad781be0cf6af`。发布目录是独立的 `work/feishu-card-site-publish`，只复制本目录的 `index.html`、`styles.css`、`app.mjs`、`model.mjs` 到其 `dist/`，不包含真实配置或原仓库其他文件。

发布地址由 Sites 成功部署结果确认，默认只对站点所有者开放。

已私密发布：<https://meeting-adviser-card-playground.sassy-jay-9916.chatgpt.site>。

验证记录：15 项网站流程测试、模块语法检查通过。原版本曾通过 Python 全量 1074 项（含 integration，7 项按环境跳过），本次 study 调整按仓库例外仅运行网站相关检查。当前浏览器预览通道不可用，尚未完成真实浏览器中的视觉和点击验收。
