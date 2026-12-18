# 等待会议绑定与误入会议切换

2026-12-18，T75。用户确认的方案：session 先 waiting，绑定所选会议后才 running；进入其他会议时提示并等待选择，禁止将其他会议的音频记入所选会议。

## 任务与验收

- T75.1：持久化 waiting、首次激活时间与等待截止；实例唯一、claim、恢复、订阅、GUI/API、ingest、supervisor 完整支持。等待不跑模型、不计 900 秒空闲；首次激活开始计时，paused 不冻结。日历等待截止取权威 occurrence.end + 30 分钟，与可上线窗口一致；仅取消等待尝试，不推断会议结束。即时会议已有可靠 VC 绑定可直接 running。旧会话不追溯改 phase。
- T75.2：observer 保留活跃会议全集，识别 X/Y 不一致，持久化去重通知；目标绑定成功原子激活；多候选/多设备未知不猜测。不扩展 T74 的采集电脑身份研究。
- T75.3：bot 三选一卡片（改为服务 Y、继续等待 X、取消）；自然语言对应同一操作；服务端校验 owner、waiting、源/目标场次，预检 Y 后切换，幂等重放且不复活旧 session。结果准确区分等待/服务/失败。旧卡片不操作已激活 session。
- T75.4：端到端回归、状态/协议/客户端兼容说明、完整 integration。客户端仓库另行检查，服务端 waiting 不下发采集参数，旧流无法越过 ingest 门禁。

每个任务完成后模块 ruff/pyright/单测与 smoke 通过后提交；最终 full integration。无部署、无 push，不访问生产写接口。

## 状态与交互

`创建 → waiting → running ⇄ paused → draining → ended`；waiting 可取消、因可靠目标会议 ended、或等待窗口过期进入 draining。waiting 的 mismatch/unknown 是诊断原因，不是新增 phase。waiting 保持单人占位且不支持新订阅；running/paused 订阅语义不变。

进入 Y 而未在 X：通知“会议不一致，尚未开始服务”，列出 X/Y 标题及会议号。用户点击“改为服务 Y”即授权，无二次确认；新建独立 Y session，不继承 X 的订阅/转录/模型上下文。预检或创建失败保留 X；旧会话结束与目标会话创建在同一事务提交，提交后的通知中断按 effect 恢复结果。继续等待后相同状态不重复通知。

## 回归矩阵

提前 30 分钟等待不被 120/900 秒结束；X/Y 不一致、Y 结束不影响 X；改进 X 后绑定与采集；窗口过期/restart 不延长；waiting 上传拒绝且不产生 STT/字幕/job；正常/监督模式唯一与占位；绑定/切换/取消竞争及旧卡片；切换准入失败/目标已结束/重复执行；GUI 等待后获得 running 采集参数；既有暂停、恢复、会议结束与 drain deadline。


## 实施记录

T75.1 已完成：schema v17、waiting 生命周期、唯一性/恢复、GUI/API 门禁、激活起算空闲、排期窗口截止；统计以激活后的实际音频为准。T75.2 已完成：完整活跃会议识别不一致、持久化去重、目标激活。T75.3 将切换收敛为原子事务：预检成功后旧 waiting 排空结束与新会话创建一起提交，创建冲突全部回滚；因此无需让用户承受“旧已停、新未建”的中间失败状态。重构检查：复用 SessionCreator 和正常/监督模式准入，通过独立 WaitingSessionUseCase 编排，事务与 effect 保留在 store；未扩大 T74 范围。


## 最终状态图

```mermaid
stateDiagram-v2
    [*] --> waiting: 日历场次通过准入
    [*] --> running: 即时会议已证明在会
    waiting --> waiting: 无目标 / 未知 / 误入其他会议并提示选择
    waiting --> running: 目标场次绑定且确认 owner 在会
    waiting --> draining: 取消 / 可靠目标 ended / 等待窗口过期
    running --> paused: 确认 owner 离会
    paused --> running: 确认同一 owner 回会
    running --> draining: 手动结束 / 会议结束 / 无音频超时
    paused --> draining: 手动结束 / 会议结束 / 无音频超时
    draining --> ended: 排空完成或总截止到达
    ended --> [*]
```

waiting 不计无音频超时；首次 running 写 activated_at，后续暂停/恢复不重置。切换是结束源 waiting 并创建目标独立 session，不是修改 meeting_no。空 waiting 的 draining→ended 可在同一事务完成。

## 交付边界

本地完成并提交，不部署、不推送。数据库 v16→v17 自动迁移新增字段与索引，历史 phase 保留；回滚使用升级前数据库备份。旧版客户端等待期过滤未知 waiting 行，绑定后自动发现 running 并开录；服务端始终拒收等待期间音频，无需本轮客户端发版。历史已 running 但未绑定的会话不追溯转换，可由用户结束后重新上线。T74 的多设备/采集电脑身份问题仍维持未知，不宣称本修复已解决。

“当前状态”额外返回当前绑定候选与等待截止，支持找回错过的切换卡片。通知与用户新选择交错时，以 revision 守卫保留更新的用户快照。


## 验收结果（2026-12-18，本地）

- Advisor 443 项，Bot 141 项，admin-site 58 项单测通过；对应 Ruff/Pyright 与新集成用例单独 Pyright 通过。
- smoke：14/14，8.21 秒。full integration：60/60，50.03 秒（包含两条新增真实跨模块链路）。报告：`test-results/integration/20261218-160854-598cacf-0b0632`。
- 复现路径验收：waiting 拒绝推流且 STT 无输入；Y 结束不终结 X；进入 X 后绑定成功；选择 Y 后旧 X ended、独立 Y running；持续静音上传仍由 Y 的结束观测关闭流并释放占位。
- T75.1–T75.4 均完成。未推送、未部署、未修改生产/官网环境。
