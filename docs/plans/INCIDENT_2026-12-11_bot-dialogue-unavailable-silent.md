# 事故诊断 · 会参谋 Bot 回复“对话服务暂时不可用”且日志无记录（模型调用瞬时失败，失败原因被丢弃）

- **日期**：2026-12-11 19:33:19–19:33:40 报告；同日 14:21:44 有一次相同失败
- **环境**：prod（`10.112.238.232`，`deployed-commit` = `a0209ee`，`release-2026.12.11-1304`，bot 0.1.13）。14:21 那次发生在上一个版本（`ab09720`，bot 0.1.12）上。
- **受影响范围**：故障窗口内的所有文字消息；报告人为私聊用户。
- **症状**：用户在私聊里发文字，Bot 只回一条纯文本：

  > 会参谋
  > 对话服务暂时不可用，请稍后重试。

  `data/prod/logs/bot.log` 里没有任何对应的错误或告警。
- **状态**：已定位并完成本地修复（§5 已实施，见 TODO T59），待部署验证。prod 只读，诊断阶段未改代码、配置、数据和服务状态。

## 1. 结论（根因）

**直接原因**：Bot 处理文字消息时先调用对话模型做意图识别（`DirectModel.plan`）。这两次调用没有拿到合法结果，`process_once` 捕获 `ModelUnavailable` 后回复固定话术。这是瞬时故障：同样的请求在 19:36:34 成功，诊断期间回放 24 次全部成功。当时具体是超时、HTTP 5xx 还是响应不合法，现有数据无法判断（§3.7）。

**日志为空的原因**：代码丢弃了失败原因，并且这个分支不记日志。

| # | 问题 | 位置 |
|---|---|---|
| 1 | HTTP 错误、超时、连接失败、JSON 解析失败全部被转成同一句 `ModelUnavailable`，并用 `from None` 丢弃原始异常 | `bot/src/bot/model.py:169-172` |
| 2 | `except ModelUnavailable` 分支没有任何日志 | `bot/src/bot/service.py:255-259` |
| 3 | 发完报错话术后任务被标成 `done`，`error` 列为空 | `bot/src/bot/service.py:283-298` |
| 4 | 对瞬时失败不重试，一次失败即回复用户 | `bot/src/bot/service.py:215` |

同一个函数里的 `except Exception` 分支会打 `LOG.exception` 并写入 `error="processing_failed"`（`service.py:278-280`），所以只有模型失败这一类不留痕迹。

名词说明：

- **意图识别**：Bot 把每条文字交给对话模型，由模型通过 `route_bot` 工具调用判定意图（会议列表、上线、范围外等），程序校验后再执行。模型不执行任何操作。
- **任务（task）**：每条用户消息或按钮点击在对话库 `tasks` 表里记一行，由单个 worker 顺序处理。
- **`ModelUnavailable`**：模型调用没有拿到合法意图时抛出的异常。

## 2. 时间线（2026-12-11，北京时间）

数据来源：`git reflog`、systemd、`data/prod/logs/bot.log`、对话库 `data/prod/bot/dialogue.sqlite3` 的只读副本。

| 时间 | 事件 | 结果 |
|---|---|---|
| 18:31:56 | prod 工作区切到 `release-2026.12.11-1304`（`a0209ee`） | — |
| 18:33:19–18:33:27 | 六个服务重启；bot 0.1.13 启动，18:33:26 连上飞书长连接 | 正常 |
| 18:46 | `scripts/prod.env` 被修改；18:47 stt-server 重启 | 与本案无关（§3.3） |
| 19:33:19 | 用户发「hi」 | 回复“对话服务暂时不可用” |
| 19:33:40 | 重发「hi」 | 同样回复 |
| 19:36:34 | 第三次发「hi」 | 正常，判定为范围外 |
| 19:36–19:52 | 只读诊断，回放 24 次真实模型请求 | 全部成功 |

## 3. 证据

### 3.1 任务表：失败集中在两个时间点

`tasks` 表只保留最近 24 小时。窗口内共 16 条文字任务，其中 3 条走了模型失败分支。14:00 以后的 9 条如下：

| 时间 | 用户消息 | 模型调用 |
|---|---|---|
| 14:01:56 | 「hi」 | 成功 |
| 14:21:22 | 「上线 <会议号>」 | 成功 |
| 14:21:44 | 「会议列表」 | **失败** |
| 14:56:47 | 「hi」 | 成功 |
| 15:31:43 | 「会议列表」 | 成功 |
| 15:32:06 | 「我是supervisor，上线 <会议号>」 | 成功 |
| 19:33:19 | 「hi」 | **失败** |
| 19:33:40 | 「hi」 | **失败** |
| 19:36:34 | 「hi」 | 成功 |

另有 05:09–13:59 的 7 条文字任务，模型调用均成功。

判定依据：成功的任务在发送前会写入 `model` 和 `prompt_version`（`service.py:236-241`、`:249-254`）。走 `ModelUnavailable` 分支的任务这两列是空字符串，`state='done'`，`error=''`。

需要区分：同一窗口内还有 3 条**按钮**任务（14:02:05、14:08:18、14:12:29）`model` 列也为空。按钮任务不调用模型，它们是 advisor 返回业务错误后走 `_finish_error` 的记录，与本案无关。

三次失败的共同点：

- 输入和上下文相同，结果不同（19:33 两次失败，19:36 同样的请求成功），所以不是输入触发的确定性协议问题。
- 19:33 的两次连续失败，约 3 分钟后恢复，失败与时间相关。
- 两次失败发生在两个版本上，而 `ab09720..a0209ee` 之间 `model.py` 没有改动，`service.py` 的改动也不在 `process_once` 里，所以与 18:33 的发布无关。

### 3.2 日志

- `bot.log` 自 18:33:26 起只有 4 行（启动、长连接 connected），之后没有任何输出。
- journald 里 bot 单元没有记录，因为输出已重定向到 `bot.log`。
- 代码上这个分支没有日志语句（§1 表第 2 项）。

### 3.3 服务与配置正常

- 六个服务都是 `active`，bot 的飞书长连接正常，消息有入库。
- bot 进程实际加载的配置（`/proc/<pid>/environ`）与 `scripts/prod.env` 当前内容一致：`BOT_LLM_BASE_URL=https://model.nioint.com/v1`、`BOT_LLM_MODEL=DeepSeek-V4.1-Flash`，API key 相同（比对，未输出）。`prod.env` 在 18:46 的修改不影响 bot。
- `bot serve` 启动时三项 `BOT_LLM_*` 必填，缺失会直接退出（`__main__.py:75-76`）。所以 `process_once` 里“model is not configured”那个分支（`service.py:210-211`）在生产环境不可达，排除“模型未配置”。

### 3.4 网络与代理

- 代理变量定义在 `scripts/prod.env:29-35`（服务器本地配置，不在仓库内）：`http_proxy` / `https_proxy` = `http://proxy.nioint.com:8080`，`no_proxy` = `localhost,127.0.0.1,::1,10.112.238.232`。`scripts/prod-run.sh:10` 只把本机和 `feishu.cn` 追加进 `no_proxy`，所以 **bot 访问模型 API 经过公司代理**。
- `model.nioint.com` 解析到 `10.131.188.117`。
- 经代理发 80 次不带鉴权的 `GET /v1/models`，全部 `401`（预期结果：未带 key），耗时 0.14–0.38s；直连 2 次，同样 `401`。诊断时代理和端点都正常。

### 3.5 回放：同样的请求全部成功

用 bot 进程完全相同的环境变量、同一份 `DirectModel` 客户端和提示词回放，请求体与 `plan()` 一致：

| 用例 | 次数 | 结果 |
|---|---|---|
| 「hi」，空历史、空快照（即 19:33 的请求） | 8 | 全部返回合法的 `route_bot` 调用 |
| 「会议列表」，空历史 | 4 | 全部合法 |
| 「会议列表」，带一轮「上线 <会议号>」历史（即 14:21:44 的请求形状） | 6 | 全部合法 |
| 其他（「请列出近期会议。」5 次、「上线 <会议号>」1 次） | 6 | 全部合法 |

24 次都是 HTTP 200，耗时 0.9–3.0s。其中 22 次走代理，2 次直连，都正常。故障没有复现。

### 3.6 旁证：同一模型服务当天有其它超时

llm-gateway 配置的供应商端点和模型与 bot 相同（`https://model.nioint.com/v1`，`DeepSeek-V4.1-Flash`）。`gateway.log` 当天有 4 条后端错误：

| 时间 | 错误码 | 耗时 |
|---|---|---|
| 11:58:25 | `execution_timeout` | 220s |
| 12:11:16 | `execution_timeout` | 220s |
| 13:35:56 | `output_invalid` | 82s |
| 15:36:42 | `execution_timeout` | 220s |

这说明该模型服务当天存在偶发的慢响应和无效输出。但 gateway 的任务形态不同（OpenCode 多轮执行），19:33 前后 gateway 也没有请求，所以这只是旁证，不能直接说明 19:33 的失败原因。

### 3.7 无法确定的部分

19:33 那两次请求的真实错误类型未知。可能是：

1. 超过 15s 超时（`--llm-timeout` 默认 15，`__main__.py:42`）；
2. 模型服务或代理返回 5xx；
3. 响应不合法（不是 JSON、没有 tool_call、没通过 `validate_intent`）。

两次失败任务的创建时间相隔 21s，与“首次 15s 超时，用户看到报错后立即重发，再次超时”的节奏吻合，但这只是推断。要确认需要模型平台侧的网关日志（19:33:19–19:33:55，模型 `DeepSeek-V4.1-Flash`）。

## 4. 影响评估

- **直接影响**：文字入口全部经过模型，故障窗口内任何文字（包括“会议列表”“上线”这类操作指令）都只能得到“暂时不可用”。
- **不受影响**：卡片按钮不调用模型；已展示的卡片和通知照常工作。
- **持续时间**：19:33 两次失败，19:36 恢复，量级是数十秒到几分钟。用户重发即可恢复。
- **频率**：最近 24 小时 16 条文字任务中失败 3 条。更早的无法回溯：任务 24 小时后删除（`runtime.py:148-151`），又没有日志。
- **安全与数据**：模型失败时程序不执行任何会议操作（`test_no_legacy_parser_when_model_unavailable` 断言 advisor 未被调用），无数据损坏，无安全影响。
- **运维**：这类失败目前完全不可观测，日志平台（OpenObserve）和运维台“下载会话日志”都查不到。

## 5. 修复方案

以下按 §5.6 分任务实施，已完成本地开发与测试；部署步骤见 §5.7。

### 5.1 目标

1. 模型调用失败时留下可诊断的记录：失败类型、HTTP 状态码、耗时、第几次尝试，写进 `bot.log`（进而进入 OpenObserve）和任务行。
2. 瞬时失败自动重试一次，减少用户看到“暂时不可用”的次数。
3. 不改变现有约束：模型不可用时不回退到规则解析，不触发任何会议操作。

### 5.2 `bot/src/bot/model.py`：保留失败原因

给 `ModelUnavailable` 增加结构化字段，`plan()` 按异常类型分类后再抛：

| `reason` | 触发条件 | `transient` |
|---|---|---|
| `http` | `HTTPError`，带 `status` | 408 / 425 / 429 / 5xx 为真，其余为假 |
| `timeout` | 超时 | 真 |
| `connection` | 其它 `URLError` / `OSError`（连接失败、代理拒绝、读响应中断） | 真 |
| `invalid_response` | 响应过大、JSON 解析失败、结构不符、`validate_intent` 校验失败 | 假 |

示意（未实施）：

```python
import time


class ModelUnavailable(Exception):
    def __init__(self, message="invalid model result", *, reason="invalid_response",
                 status=0, transient=False, elapsed=0.0):
        super().__init__(message)
        self.reason, self.status = reason, status
        self.transient, self.elapsed = transient, elapsed


def _unavailable(message, started, **fields):
    return ModelUnavailable(message, elapsed=time.monotonic() - started, **fields)
```

`plan()` 里把现在的一个 `except` 拆开：

```python
        started = time.monotonic()
        try:
            ...
            return validate_intent(value)
        except error.HTTPError as exc:
            exc.close()
            raise _unavailable(
                "model http error", started, reason="http", status=exc.code,
                transient=exc.code in (408, 425, 429) or exc.code >= 500,
            ) from None
        except error.URLError as exc:
            timed_out = isinstance(exc.reason, TimeoutError)
            raise _unavailable(
                "model timeout" if timed_out else "model connection failed", started,
                reason="timeout" if timed_out else "connection", transient=True,
            ) from None
        except TimeoutError:
            raise _unavailable("model timeout", started, reason="timeout", transient=True) from None
        except OSError:
            raise _unavailable("model connection failed", started, reason="connection", transient=True) from None
        except ModelUnavailable as exc:
            exc.elapsed = time.monotonic() - started
            raise
        except (ValueError, KeyError, IndexError, TypeError):
            raise _unavailable("invalid model response", started) from None
```

约束：只记录状态码和类型，不记录响应体、请求头和用户消息，与 `scripts/probe-bot-llm.py` 里 `DiagnosticOpener` 的做法一致。

### 5.3 `bot/src/bot/service.py`：记日志并落到任务行

```python
        except ModelUnavailable as exc:
            LOG.error(
                "bot model unavailable, user notified: task=%s reason=%s status=%s",
                task["task_id"], exc.reason, exc.status,
            )
            self._finish_error(
                task,
                plain("会参谋", "对话服务暂时不可用，请稍后重试。"),
                error="model_unavailable:" + exc.reason,
            )
```

- `_finish_error` 增加 `error=""` 参数，两次 `task_state` 都要带上。注意 `task_state` 每次都会用默认值覆盖 `prompt_version`、`model`、`error` 三列（`runtime.py:136-141`），只在其中一次传入会被下一次清空。
- 日志沿用现有的 JSON 行约定：`jsonlog` 不支持 `extra`，字段写在 message 里。
- 可选：`AdvisorApiError` 分支调用 `_finish_error` 时带上 `error=exc.code`，让业务错误的任务行也可查（例如 §3.1 那 3 条按钮任务）。

### 5.4 瞬时失败有界重试

```python
    MODEL_ATTEMPTS = 2

    def _plan(self, task, text, history, snapshot, now):
        for attempt in range(1, self.MODEL_ATTEMPTS + 1):
            try:
                return self.model.plan(text, history, snapshot, now=now)
            except ModelUnavailable as exc:
                LOG.warning(
                    "bot model call failed: task=%s attempt=%d reason=%s status=%s elapsed=%.1fs",
                    task["task_id"], attempt, exc.reason, exc.status, exc.elapsed,
                )
                if not exc.transient or attempt == self.MODEL_ATTEMPTS:
                    raise
                self._stop.wait(1)
```

- **范围**：只重试 `transient` 为真的失败。`invalid_response` 和 4xx 配置类错误直接报错。
- **次数**：最多 2 次尝试（首次加 1 次重试），间隔 1s。等待用 `self._stop.wait()`，停机时能立即退出。
- **代价**：模型服务不可用时，单条消息的最坏响应时间从约 15s 增加到约 31s。worker 是顺序处理，期间后续消息排队。
- **为什么只重试一次**：目前没有失败类型和故障窗口长度的数据。19:33 的两次失败相隔 21s，约 3 分钟后才成功，说明窗口至少有数十秒，立即重试一次未必能救回。参数应按 §5.3 的日志积累几天后再定。
- **备选（暂不采用）**：复用 `advisor_unreachable` 的做法，把任务改回 `pending` 延后重试（`service.py:261-266`，上限是任务 600s 有效期）。它能覆盖更长的故障窗口，但用户会长时间没有任何反馈。
- 用户看到的话术不变。

### 5.5 测试

`bot/tests/test_dialogue.py`（`DirectModelTests`，已有本地 `ThreadingHTTPServer` 桩）：

1. 桩返回 503：`reason == "http"`、`status == 503`、`transient` 为真。
2. 桩返回 401：`transient` 为假。
3. opener 抛超时：`reason == "timeout"`。
4. 桩返回 200 但内容不是 JSON：`reason == "invalid_response"`。
5. 现有 `validate_intent` 用例抛出的异常 `reason == "invalid_response"`。

`bot/tests/test_service.py`（`FakeModel` 需要支持“前 N 次抛异常、之后返回意图”）：

6. 扩展 `test_no_legacy_parser_when_model_unavailable`：有 error 日志且含 `reason`；advisor 未被调用；用户收到“暂时不可用”。
7. 任务行 `state == "done"`，`error` 以 `model_unavailable:` 开头。
8. 首次瞬时失败、第二次成功：用户收到正常回复，模型被调用 2 次。
9. 首次失败且 `transient` 为假：模型只调用 1 次。
10. 连续瞬时失败：模型调用 2 次后报错，有 2 条 warning 和 1 条 error。

### 5.6 任务拆分（每个任务一次 commit）

1. 文档：`TODO.md` 加一条引用本文档；本文档移入 `docs/plans/` 并落库。
2. bot：`model.py` 失败分类，测试 1–5。
3. bot：`service.py` 日志与任务行，测试 6–7。
4. bot：有界重试，测试 8–10；同步 `bot/README.md`。
5. 全量测试（含 integration）与 `ruff` / `pyright`。

### 5.7 部署与验证

prod 的 venv 是非 editable 安装，需要按常规流程重新部署 bot 才生效。

1. 部署后发一条文字，确认正常回复，任务行 `model` 有值。
2. 部署前在本地走查失败路径：`BOT_LLM_BASE_URL` 指向返回 503 的本地桩，确认先出现 2 条 warning、随后 1 条 error，用户收到“暂时不可用”。
3. 上线后在 `bot.log` / OpenObserve 里观察 `bot model call failed`，按 `reason` 统计主导类型。
4. 根据数据决定后续：`timeout` 为主，就把 `--llm-timeout` 做成环境变量并调大，或向模型平台反馈；5xx 为主，就向模型平台反馈并考虑更长的重试窗口。

### 5.8 风险与未决问题

| # | 事项 | 说明 |
|---|---|---|
| 1 | 真实失败类型未确认 | 需要模型平台的网关日志；§5.2、§5.3 上线后也能自行积累 |
| 2 | 重试参数缺数据 | 次数、间隔、是否延长重试窗口，都要等日志 |
| 3 | 15s 超时对推理模型偏紧 | 响应里带 reasoning 字段，负载高时可能超过 15s；是否调大待数据 |
| 4 | 重试加长最坏等待 | 模型服务不可用期间单条消息最坏约 31s；需要保护其它消息时可以加熔断 |
| 5 | 访问模型 API 经过代理 | `model.nioint.com` 不在 `no_proxy` 里，代理是额外的故障点。内网直连可达，回放直连也正常。是否加入 `no_proxy` 要结合代理的用途和网络安全要求评估 |
| 6 | 历史失败率不可回溯 | 任务 24 小时后删除，又没有日志；修复后由 OpenObserve（保留 60 天）提供历史 |
| 7 | 供应商侧根因 | gateway 当天有 4 次超时或无效输出，说明模型服务本身有波动，需要平台方跟进 |

## 6. 本次诊断做了什么

- 只读：日志、代码、systemd 状态、`/proc/<pid>/environ`（只比对配置项，未输出密钥）、对话库副本（查完已删）。
- 对模型端点发了 24 次真实请求（使用 bot 自己的 key 和客户端，只做意图识别，不触发任何 Bot 操作）和 82 次不带鉴权的 `GET /v1/models`。
- 没有修改任何代码、配置、数据或服务状态，没有提交。唯一落盘是本文档。

## 7. 范围说明

本文只覆盖“文字消息收到『对话服务暂时不可用』且日志为空”。advisor 侧的模型调用（llm-gateway）有自己的任务队列和错误记录，不在本文范围。
