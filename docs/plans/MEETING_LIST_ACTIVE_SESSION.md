# 会议列表按会参谋是否上线控制订阅入口（T68）

## 背景

非组织者在 Bot「会议列表」里，过去对任何近期会议都看到「订阅」。但订阅接口只接受已经存在
`running`/`paused` 正常会参谋会话的会议；如果负责人尚未开启会参谋，点击「订阅」后 advisor
返回 `not_found`，Bot 再回一条含糊的「未找到该会议或申请，可能已经结束。」

## 决策

把「当前场次是否已有正常会参谋会话」放进 `GET /meetings`，由 Bot 决定是否展示「订阅」。

- advisor `GET /meetings` 每场新增 `advisor_phase`：
  - `running` / `paused`：可订阅；
  - `draining`：正在停止，不可订阅；
  - `null`：尚未开启，不可订阅。
- 只统计正常模式会话，不统计 Supervisor 会话（Supervisor 不支持订阅）。
- 场次匹配优先使用完整 `instance_key`；跨账号日历事件 id 不一致时，回退到
  `meeting_no + occurrence start_ts`。
- Bot 会议列表：
  - 非组织者且 `advisor_phase` 为 `running`/`paused`：显示「会参谋：进行中／已暂停」和「订阅」；
  - 非组织者且 `advisor_phase` 为 `draining`：显示「会参谋：正在停止」，不显示按钮；
  - 非组织者且 `advisor_phase` 为 `null`：显示「会参谋：未上线」，不显示按钮；
  - 字段缺失（旧 advisor）：保留原有「订阅」按钮，避免滚动发布期间误伤。
- 组织者、本人已上线场次、本人已有订阅的展示逻辑保持不变。

## 验收

- advisor 单测：未开启时为 `null`，上线后为 `running`，跨账号实例键不一致时仍能按开始时间匹配。
- bot 单测：非组织者未开启时不显示「订阅」且文案为「会参谋：未上线」；开启后恢复「订阅」。
- 契约 `CONTRACT_ADVISOR_API` §3.0 补充字段与 additive 版本说明。
