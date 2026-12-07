#!/usr/bin/env python3
"""Disposable Bot LLM probes; read exported env, need only Python stdlib.

Usage:
  python3 scripts/probe-bot-llm.py             # connectivity + intent protocol, one request
  python3 scripts/probe-bot-llm.py --routing   # supervisor-mode routing acceptance, one per case

Exit codes: 0 = passed, 1 = request/protocol failure or a strict routing case failed,
2 = invalid configuration, 3 = routing finished but an ambiguous case deviated.
Each case sends one real model request (provider charges may apply); no Bot action runs.
"""

import argparse
import os
import socket
import ssl
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib import error, request
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot" / "src"))
from bot.model import DirectModel, ModelUnavailable


class DiagnosticOpener:
    """Keep useful transport diagnostics without logging headers or response bodies."""

    def __init__(self):
        self.opener = request.build_opener()
        self.failure = ""

    def open(self, req, *, timeout):
        try:
            return self.opener.open(req, timeout=timeout)
        except error.HTTPError as exc:
            hints = {
                400: "检查模型是否支持 tools、temperature 和 max_tokens 参数。",
                401: "检查 BOT_LLM_API_KEY 是否正确、有效。",
                403: "检查 API key 的模型访问权限或供应商访问限制。",
                404: "检查 BOT_LLM_BASE_URL 的 API 根路径及 BOT_LLM_MODEL。",
                429: "检查额度或限流状态。",
            }
            self.failure = f"HTTP {exc.code}：" + hints.get(
                exc.code, "检查模型服务状态及供应商日志。"
            )
            exc.close()
            raise
        except (error.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (TimeoutError, socket.timeout)):
                self.failure = "请求超时；检查网络、代理或模型响应速度。"
            elif isinstance(reason, ssl.SSLError):
                self.failure = "TLS 连接失败；检查证书、代理和 API 地址。"
            else:
                self.failure = "连接失败；检查 API 地址、DNS、网络和代理设置。"
            raise


SUPERVISOR_CONTEXT = [
    {"role": "user", "content": "以 supervisor 身份上线 111111111"},
    {"role": "assistant", "content": "已以 Supervisor 模式入会。"},
]
NORMAL_CONTEXT = [
    {"role": "user", "content": "上线 111111111"},
    {"role": "assistant", "content": "已入会。"},
]
SUPERVISOR_SNAPSHOT = {"items": [
    {"id": "occ-123456789", "label": "周会", "allowed": ["supervisor_join"],
     "arguments": {"supervisor_join": {"meeting_no": "123456789",
                                       "instance_key": "occ-123456789"}}}]}

ROUTING_CASES = [
    {"text": "上线 123456789", "expect": "join", "strict": True},
    {"text": "会议列表", "expect": "meetings", "strict": True},
    {"text": "以 supervisor 身份上线这个会议，会议号码是 123456789",
     "expect": "supervisor_join", "strict": True},
    {"text": "以 Supervisor 身份上线 https://vc.feishu.cn/j/123456789",
     "expect": "supervisor_join", "strict": True},
    {"text": "上线 987654321", "history": SUPERVISOR_CONTEXT, "expect": "join", "strict": True},
    {"text": "以 supervisor 身份上线 987654321", "history": NORMAL_CONTEXT,
     "expect": "supervisor_join", "strict": True},
    {"text": "上线会议 123456789", "snapshot": SUPERVISOR_SNAPSHOT, "expect": "join",
     "strict": True},
    {"text": "查看 Supervisor 会话", "expect": "supervisor_status", "strict": True},
    {"text": "停止 supervisor 会参谋 123456789", "expect": "supervisor_end", "strict": True},
    {"text": "结束 123456789 的会参谋", "expect": "end", "strict": True},
    {"text": "我是 supervisor，上线 123456789", "expect": "supervisor_join", "strict": False},
    {"text": "用小C身份加入 123456789", "expect": "supervisor_join", "strict": False},
    {"text": "以监督体验模式上线 123456789", "expect": "supervisor_join", "strict": False},
    {"text": "上线 Supervisor 复盘会，会议号 123456789", "expect": "join", "strict": False},
    {"text": "普通上线 123456789，不要用 supervisor", "expect": "join", "strict": False},
    {"text": "上线会议", "expect": "join", "strict": False},
]


def evaluate(case, action):
    if action == case["expect"]:
        return "PASS"
    return "FAIL" if case["strict"] else "REVIEW"


def run_routing(model, opener, cases=ROUTING_CASES, out=print):
    now = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
    started = time.monotonic()
    failures = reviews = 0
    for case in cases:
        try:
            intent = model.plan(case["text"], case.get("history", []),
                                case.get("snapshot"), now=now)
            action, detail = intent.action, ""
        except ModelUnavailable:
            action, detail = "<unavailable>", opener.failure or "响应未通过意图协议校验"
        verdict = evaluate(case, action)
        failures += verdict == "FAIL"
        reviews += verdict == "REVIEW"
        out(f"{verdict:<6} expect={case['expect']:<17} got={action:<17} {case['text']}"
            + (f"  # {detail}" if detail else ""))
    out(f"路由验收完成：{len(cases)} 条，FAIL {failures}，REVIEW {reviews}"
        f"（{time.monotonic() - started:.1f}s）。REVIEW 为含糊表达，请人工确认是否可接受。")
    return 1 if failures else 3 if reviews else 0


def build_model():
    names = ("BOT_LLM_BASE_URL", "BOT_LLM_MODEL", "BOT_LLM_API_KEY")
    missing = [name for name in names if not os.environ.get(name, "").strip()]
    if missing:
        print("FAIL：缺少环境变量 " + ", ".join(missing), file=sys.stderr)
        print(
            "请先 export，或用 set -a; source <配置文件>; set +a 加载。",
            file=sys.stderr,
        )
        return None, 2
    opener = DiagnosticOpener()
    try:
        model = DirectModel(
            *(os.environ[name] for name in names),
            prompt_path=os.environ.get("BOT_PROMPT_FILE") or None,
            opener=opener,
        )
    except (ValueError, OSError):
        print(
            "FAIL：配置无效。BASE_URL 需为 HTTPS API 根路径（本机测试可用 HTTP），"
            "客户端会追加 /chat/completions；如设置 BOT_PROMPT_FILE，请检查文件可读。",
            file=sys.stderr,
        )
        return opener, 2
    return (model, opener), 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Bot LLM 连通性与 supervisor 路由验收探针")
    parser.add_argument("--routing", action="store_true",
                        help="逐条发送路由验收用例（每条一次真实模型请求）")
    args = parser.parse_args(argv)
    built, status = build_model()
    if built is None:
        return status
    model, opener = built
    if args.routing:
        print(f"正在使用 Bot 实际提示词执行 {len(ROUTING_CASES)} 条路由验收……", flush=True)
        return run_routing(model, opener)

    print("正在使用 Bot 实际客户端和提示词探测（超时 15 秒）……", flush=True)
    started = time.monotonic()
    try:
        intent = model.plan("请列出近期会议。", [], None, now=time.time())
    except (ModelUnavailable, AttributeError):
        print(
            "FAIL："
            + (
                opener.failure
                or "响应无法通过 Bot 意图协议校验；检查模型的工具调用/JSON 输出。"
            ),
            file=sys.stderr,
        )
        return 1
    if intent.action != "meetings":
        print(
            f"FAIL：请求成功，但预期意图为 meetings，实际为 {intent.action}。",
            file=sys.stderr,
        )
        return 1
    print(
        f"PASS：连通性、鉴权、模型和 Bot 意图输出均通过（{time.monotonic() - started:.1f}s）。"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
