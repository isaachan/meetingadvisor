# integrations · 方案 C 集成测试床

阶段 3（M1）在这里搭：进程级拉起 advisor / bot / auth / stt-server / llm-gateway（假模型后端），
假飞书 IM 总线（模拟小A/小B 会话、事件重放）、假 OAuth（跳过浏览器直接发码）。

约定：只依赖六个模块的**公开包接口与书面契约**（不导入彼此源码）；跨模块链路用例放本目录，
模块内用例放各自 `tests/`。在仓库根目录运行：

```bash
python -m unittest discover -s integrations -v
```

`FakeImBus.user_says()` 按本次入站消息 ID 匹配普通回复，并按操作通知的
`delivery_id` 匹配最终结果；“正在处理”不视为完成，迟到的其他请求结果也不会命中。
超时直接抛出断言，包含本次 task、operation、notification 状态与已观察到的消息标识／标题，
同时写入可选的 `INTEGRATION_BED_TRACE`，不再返回空字符串或临时 ack。
`test_fake_im_bus.py` 验证匹配与诊断，`test_sm_states.py` 控制结束通知与下一条上线指令
的交错时序，防止对话 revision 变化造成请求静默丢失（T72）。


`test_waiting_binding.py`（T75）用真实 Bot、HTTP API、SessionSupervisor 与 ingest，控制飞书只读响应和 STT 边界：验证选 X/进入 Y 时拒绝推流且无字幕/模型输入、继续等待后进入 X 正常绑定、Y 结束不结束 X，以及显式切换 Y 创建独立上下文和 claim。持续上传静音时，已绑定 Y 的结束观测仍关闭流并释放占位。该用例纳入 full；smoke 保持快速黄金链路。
