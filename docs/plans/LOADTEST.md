# LOADTEST · 会参谋性能压测（brief）

状态：立项（2026-12-09）。完整方案见模块自述 [loadtest/README.md](../../loadtest/README.md)。

**目标**：外部用户正式邀请前，评估当前硬件能稳定支撑多少并发会议。验收基线 = **10 场并发会议**，SLO：决策 `end_to_end_ms p95 ≤ 30s`、STT `final p95 ≤ 2s`，另有 40% 余量要求。

**做法要点**：

- bench VM（同 OS/STT/LLM）复刻，Prod/官网只读不参与；VM 规格可改，除报容量外还给**最小可用规格**建议。
- 完全不碰飞书/OAuth：假 auth + 假日历批量建会话、铸流令牌；真实会议只在功能测试里跑。
- 两轮后端：`fake`（纯硬件曲线）+ 真实模型（SLO 验收）。
- 音频回放复用 client 的 `SourceUplink` 保真；mic 用中途加/删第二路模拟突发。
- 分阶段：P0 单场画像 → P1 组件隔离 → P2 全链路阶梯(1..20 场) → P3 规格收敛 → P4 mic 突发 → P5 长稳/超载。

**关键预判**：默认 `stt-server --max-sessions=8`、`llm-gateway --workers=4` 会先于硬件成为瓶颈（稳态 10 路、峰值 1 job/s），需在测试期上调后分别测出"配置上限"与"硬件上限"。模型为远端 API，容量结论须单列该外部依赖。

**素材位置**：真实会议 `loopback.wav` 在 organizer 机器上（macOS `~/Library/Application Support/gui/recorder/audio/`、Windows `%LOCALAPPDATA%\gui\recorder\audio\`），GUI 每场覆盖同名文件，需会后拷出留存，凑 ≥10 段。
