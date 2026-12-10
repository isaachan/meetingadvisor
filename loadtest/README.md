# loadtest — 会参谋性能压测

状态：方案文档（v0.1，2026-12-09 立项）。**本目录当前只含文档，脚本与代码待后续实现。**
目标：外部用户正式邀请前，评估"当前硬件能稳定支撑多少并发会议"，并给出最小可用 VM 规格与生产配置建议。

本模块自包含压测相关的设计、脚本与结果（脚本实现后续落地于此）。根 `TODO.md` 与 `docs/plans/LOADTEST.md` 只保留简要索引。

---

## 1. 目标与验收口径

- **目标并发 = 10 场同时在开、正在被辅助的会议**（不是 IM 在线账号数）。
- **SLO**：
  - 决策 `end_to_end_ms` p95 ≤ **30s**（advisor 提交 → 收到终态）。
  - STT `final` 延迟 p95 ≤ **2s**（定义见 §4，需剔除端点静音的算法等待）。
  - 丢 final / 丢帧 = 0；任务失败率、`uncertain` 堆积 = 0；长稳态无内存泄漏。
- **余量**：通过线取 **40% 余量**，即在约 14 场等效负载下仍不破 SLO，才判定 10 场"安全"。
- **产出**：①10 场下的稳态与 mic 突发曲线；②最小可用 VM 规格（vCPU/RAM）建议；③`--workers` / `--max-sessions` / queue 等生产配置建议；④对外邀请的并发峰值建议。

## 2. 设计原则

1. **不碰生产**：Prod（`10.112.238.232`）与官网（`10.114.64.190`）只读，压测在**同 OS / 同 STT 模型 / 同 LLM 的 bench VM** 上进行；VM 规格可随时改（用于规格扫描）。
2. **完全不碰飞书/OAuth**：压测链路用**假 auth + 假日历**在 bench 上批量建会话、铸流令牌；不连真实飞书、不走真实 OAuth。真实会议只在独立的功能测试里跑，**load test 不碰**。
3. **两轮后端**：纯硬件用 `fake` 模型后端（确定性、去远端抖动）；SLO 验收用真实 `opencode` 后端（含远端模型延迟）。
4. **协议保真**：音频回放复用 client 的 `recorder.uplink.SourceUplink`，保证 `start/gap/stream_end`、`<I seq>+pcm`、ack/resume、批量发送语义与真实采集一致。
5. **素材脱敏**：只用本机已留存的真实会议 `loopback.wav`，不外传、不入库、不归档到生产。

## 3. 负载模型与疑似瓶颈

每场活跃会议（默认 mic 关）的成本：

- **音频**：1 路 loopback（`<source_id>.wav`，16-bit PCM / 16 kHz / mono），约 32 KB/s；mic 开启时临时再加 1 路 → 每场 2 路。
- **STT**：每路一个 WS 会话 = 一个 STT 会话。**稳态 10 场 = 10 会话；mic 全开最坏 = 20 会话**。当前 `stt-server --max-sessions` 默认 **8**（`stt-server/src/stt_server/__main__.py:30`），必须先调到 ≥ 24–32，否则稳态 10 路就假性失败，不能算硬件结论。RTF 参考：streaming ≈0.1、FireRed ≈0.17（`stt-server/README.md`）。
- **决策节奏**：每会话一个监督线程（`poll_interval=0.5s`），串行单 worker，最快约 `reply_interval_seconds=10s` 一次（`advisor/src/advisor/settings.py:15-17`）。峰值需求 ≈ 10 场 ÷ 10s = **1 job/s**。
- **LLM**：模型是**远端 API**（如 `nio/DeepSeek-V4.1-Flash`、`zai-coding-plan/glm-5.3`），本地只跑 OpenCode `node` 编排进程。`llm-gateway --workers` 默认 **4**、queue 64、deadline 120s（`llm-gateway/src/llm_gateway/__main__.py:32-33`）。
  - **吞吐 = workers / p95 单次延迟**；要求 `workers ≳ 峰值job率 × p95延迟 / 目标利用率`。例：0.67 job/s × 15s / 0.7 ≈ **15** → 默认 4 大概率远远不够。
- **advisor / ingest / SQLite**：线程数随会话线性增长，写轻；10 场量级预计很轻，但仍需 P1 验证无争用放大。

**预测的约束排序（待实测验证）**：`gateway workers × 远端延迟` > `gateway 内存（workers × node 进程树 RSS）` > `STT CPU` > `advisor/SQLite`。方案必须把"硬件上限"与"配置/远端上限"分开报，避免把 `--max-sessions=8` / `--workers=4` 误当硬件天花板。

## 4. SLO 定义细则

- `end_to_end_ms`：取 advisor 侧端到端，分 fake / 真模型两个口径；**真模型口径才算最终验收**。
- `final ≤ 2s`：定义为"**段关闭 → final 落库/下发**"的时延。
  - **剔除端点静音的算法等待**：streaming 端点检测 `rule2_min_trailing_silence=1.2s`、FireRed VAD `min_silence=0.5s`（`stt-server/src/stt_server/session.py`）。这部分是算法参数而非负载，若混入会把算法延迟误判为过载。
  - 负载真正冲击的是"段关闭后解码是否积压"，因此该口径才能定位 STT 饱和点。
- workers 定标：`workers ≈ ceil(峰值job率 × p95延迟 / 0.7)`，按实测分布取整并留余量。

## 5. 音频素材

- **格式**：16-bit PCM、16 kHz、mono（`loopback.wav` / `mic.wav`）。
- **本地位置**（由 client 代码确认）：
  - macOS GUI：`~/Library/Application Support/gui/recorder/audio/loopback.wav`（同目录 `mic.wav`、`events.jsonl`）。
  - Windows GUI：`%LOCALAPPDATA%\gui\recorder\audio\loopback.wav`。
  - dev/generic：`~/.local/state/gui/recorder/audio/loopback.wav`。
  - recorder CLI（`real`）：`./data/recorder/audio/<session>/loopback.wav`。
- **覆盖坑**：GUI 的 `out_root` 不含 session 子目录（`gui/src/gui/capture.py:66`、`gui/src/gui/platforms/macos.py:24`），**每场会议覆盖同名 wav**，本机只留最近一场。收集方法：每场真实会议后把 wav 拷出并按会议号留存；或从多个 organizer 机器收集。
- **需要 ≥10 段不同会议**的 loopback.wav，避免 NSDP 60 分钟缓存、OpenCode seed、STT 模型热缓存等让多路"看起来更便宜"。素材不入 Git；放在 bench 机的 `loadtest/data/`（见脚本清单）或独立存储，仅做本地回放。

## 6. 负载发生器设计（待实现）

复用点（client 代码）：

- `recorder/src/recorder/uplink.py::SourceUplink`：直接驱动 WS，保真 ack/resume/批量发送。
- `recorder/src/recorder/audio/frames.py::AudioFrame`：合成帧结构。
- `recorder/src/recorder/audio/session.py`：wav 留存格式参照。
- 服务端 `stt-server/src/stt_server/service.py`（`--max-sessions`）、`advisor/src/advisor/ingest.py`（每源一连接）、`llm-gateway/src/llm_gateway/scheduler.py`（worker 池）。

模块结构（`loadtest/`，后续实现，独立 pyproject/venv，遵循模块独立原则）：

```
loadtest/
├── README.md            # 本方案
├── pyproject.toml       # （待建）独立依赖
├── data/                # （本地，不入 Git）≥10 段 loopback.wav + 会话清单
├── scripts/             # （待建）见 §12 脚本清单
└── reports/             # （本地）跑测报告与原始采样
```

要点：

- **建会话**：用假 auth + 假日历，批量铸造 M 个 organizer 会话 + 流令牌（沿用 `integrations/test_bed.py` 的假 OAuth/日历思路），不走真实飞书。
- **回放**：用 `SourceUplink` 按 **1x 实时**推流；每会话一路 loopback。
- **mic 突发**：会议中途对指定会话 `start` 一个额外 `SourceUplink(source_id='mic')`，随后 `stream_end`，真实触发第二个 STT 会话的建立/拆除。
- **闭环**：假 bot 拉取并回写 outbox，保证决策链路完整。
- **后端切换**：`fake` / 真实模型两档。

## 7. 测试矩阵

**P0 · 单用户基线画像**（1 场，真实音频，真实模型）
测出每场会议的成本向量：各进程 CPU/RSS、网络、`decision_wait_ms`/`end_to_end_ms`/`tool_ms` 分布——后续折算的系数。

**P1 · 组件隔离压测**
- STT：并发 N 路阶梯回放，测 RTF 退化、CPU 饱和、解码积压、丢帧；用 `final≤2s` 找饱和点。
- Ingest：N 路实时推流，测 advisor ingest 线程 CPU、PCM 转换、ACK/落库、断线缓冲。
- Gateway/LLM：直打 `/v1/inference-jobs`，N 并发（fake + 真模型），测吞吐、p95、`queue_ms`、每 node 进程树 RSS 峰值、失败率。
- Advisor：批量会话空转/半载，测 SQLite 争用、线程数、poll 开销。

**P2 · 全链路阶梯**（合成 M 场）：M ∈ {1,4,8,10,12,16,20}，每档保持 10–15 分钟。
- P2a 纯硬件（fake 后端，`--max-sessions`/`--workers` 先调到远高于预期）。
- P2b 真后端（定 workers、验 SLO）。

**P3 · 最小规格收敛**（利用 VM 可改）：用 P0/P2 系数算 M=10(+40%) 的最小规格，再**向下扫** vCPU ∈ {4,8,12,16}、RAM ∈ {8,16,32}，确认仍达标的档位，给推荐规格与安全边界。

**P4 · mic 突发**：稳态 10 场下，k ∈ {3,6,10} 场临时开 mic（→13/16/20 路 STT），每轮 5 分钟，验 SLO 不破、final 不飙、无 `too_many_sessions`。

**P5 · 长稳 + 超载降级**：推荐规格 + 10 场跑 2–4h（查 RSS/FD/SQLite/日志增长、延迟漂移、outbox 积压）；再灌到 15 场验证降级不崩、不脏写、可诊断、自愈。

## 8. 指标采集与报告

- 进程级：`pidstat`/`mpstat`/`vmstat` 每 1–2s 按 PID 采样各服务 CPU/RSS/线程数/FD。
- 业务级：复用已落库的 gateway `timings`（`end_to_end_ms`、`queue_ms`、`decision_wait_ms`、`tool_ms`、`peak_rss_kb`，见 `docs/plans/LLM_GATEWAY_PERFORMANCE_MEASUREMENT.md`）与 advisor job timings。
- STT：复用 `scripts/measure-stt.py` 的思路（会话数/CPU/RTF）。
- 正确性：抽检 transcript 完整度、决策成功率、outbox 状态机（无 `uncertain` 堆积）。
- 报告：一张**规格 × 容量表**（vCPU/RAM × 可稳定会议数，标注 SLO 达标线与 40% 余量边界）+ 各阶段曲线 + 配置建议。

## 9. 建议的测试期配置基线（仅 bench，不改生产）

- `stt-server --max-sessions` ≥ 24–32（覆盖 20 路最坏 + 余量）。
- `llm-gateway --workers`：由 P2b 实测按 `workers ≈ 峰值job率 × p95延迟 / 0.7` 定，预期显著 > 4；同步观察内存。
- gateway `--queue` 适当放大，但**不靠队列消化需求**（否则 `end_to_end` 冲穿 30s）。
- 其余用生产默认，保证结论可迁移。

## 10. 硬约束与风险

- **Prod/官网只读**：压测必须在 bench VM 复刻环境；若坚持在 Prod，需明确例外并承担写入/起停风险——按现行规范不推荐。
- **模型是远端**：容量结论含"远端模型延迟/配额"这一外部依赖，报告须单列；远端抖动时用 fake 口径对照。
- **VM 规格扫描成本**：P3 多档位会成倍增加机时，建议先用大方 VM 求系数，再收敛验证。
- **素材覆盖坑**：见 §5，收集前先确认已拷出，否则会只剩 1 段。

## 11. 里程碑

1. 建 `loadtest/` 骨架 + 脚本（独立 venv）——下一轮。
2. 采集 ≥10 段 wav、准备 bench 假 auth/日历栈。
3. P0–P2 出系统拐点与每场成本系数。
4. P3 定最小规格；P4/P5 验突发与长稳。
5. 出报告、给生产配置与邀请建议。

## 12. 计划脚本清单（本轮不实现，仅登记）

- `scripts/seed_sessions.py`：假 auth/日历批量建 M 会话 + 铸流令牌。
- `scripts/replay_meetings.py`：用 `SourceUplink` 按 1x 回放 wav，支持 mic 突发编排。
- `scripts/run_matrix.py`：阶梯/规格编排（起停、保压、切后端）。
- `scripts/sample_resources.sh`：按 PID 采样 CPU/RSS/线程/FD。
- `scripts/collect_timings.py`：导出并聚合 gateway/advisor timings（p50/p95）。
- `scripts/report.py`：生成规格 × 容量表与 SLO 达标判定。
- `scripts/fake_stack_up.sh` / `fake_stack_down.sh`：bench 假 auth/假日历/假 bot 起停。
