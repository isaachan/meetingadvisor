"""Send A1/A2 as native Feishu JSON 2.0 cards; standard library only."""

import argparse
import json
import os
import sys
from urllib import error, request
import uuid

API = "https://open.feishu.cn/open-apis"
DEMO_URL = (
    "https://open.feishu.cn/document/feishu-cards/"
    "card-json-v2-components/interactive-components/button"
)


def markdown(content):
    return {"tag": "markdown", "content": content}


def button(label, *, primary=False):
    return {
        "tag": "button",
        "text": {"tag": "plain_text", "content": label},
        "type": "primary" if primary else "default",
        "width": "fill",
        "behaviors": [{"type": "open_url", "default_url": DEMO_URL}],
    }


def button_row(*labels):
    return {
        "tag": "column_set",
        "flex_mode": "none",
        "columns": [
            {"tag": "column", "width": "weighted", "weight": 1,
             "elements": [button(label)]}
            for label in labels
        ],
    }


def build_card(card_id):
    if card_id == "A1":
        title = "会参谋 · 私聊"
        elements = [
            markdown("**会议里，有我帮你盯着**"),
            markdown("会议进行时，我会把相关建议发到你的飞书私聊。"),
            {"tag": "hr"},
            markdown("**这次你想做什么？**"),
            button("为我的会议开启会参谋", primary=True),
            markdown("<font color='grey'>需要在电脑上运行会参谋客户端。</font>"),
            button("订阅一场会议的建议"),
            markdown("<font color='grey'>负责人同意后接收，无需安装客户端。</font>"),
            button_row("查看当前状态", "连接与设置"),
        ]
    elif card_id == "A2":
        title = "会参谋 · 使用准备"
        elements = [
            markdown("**先连接你的飞书**"),
            markdown("用于识别你的身份，并查找你参与的会议。"),
            markdown("<font color='grey'>具体访问范围会在飞书授权页列出。</font>"),
            button("授权飞书 ↗", primary=True),
            button_row("刷新授权状态", "查看使用入口"),
        ]
    else:
        raise ValueError("卡片编号仅支持 A1、A2")
    elements.append(markdown(
        f"<font color='grey'>{card_id} · 样式演示：按钮仅打开飞书文档，不执行业务操作。</font>"
    ))
    return {
        "schema": "2.0",
        "config": {"wide_screen_mode": True},
        "header": {
            "title": {"tag": "plain_text", "content": title},
            "template": "grey",
        },
        "body": {"elements": elements},
    }


def post_json(path, payload, *, token=None):
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = request.Request(
        API + path, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers, method="POST",
    )
    try:
        with request.urlopen(req, timeout=15) as response:
            result = json.load(response)
    except error.HTTPError as exc:
        try:
            result = json.loads(exc.read(65536))
        except (ValueError, OSError):
            result = None
        raise RuntimeError(api_error(result, status=exc.code)) from None
    except (error.URLError, OSError, ValueError) as exc:
        raise RuntimeError(f"飞书请求失败：{type(exc).__name__}；未自动重试") from None
    if not isinstance(result, dict) or result.get("code") != 0:
        raise RuntimeError(api_error(result))
    return result


def api_error(result, *, status=200):
    if not isinstance(result, dict):
        return f"飞书返回无效响应（HTTP {status}）"
    return f"飞书 API 失败：HTTP {status}，code={result.get('code')}，msg={result.get('msg', '')}"


def send_card(app_id, app_secret, open_id, card_id):
    # Construct before authenticating so an unknown card never makes an API call.
    card = build_card(card_id)
    token = None
    try:
        auth = post_json("/auth/v3/tenant_access_token/internal", {
            "app_id": app_id, "app_secret": app_secret,
        })
        token = auth.get("tenant_access_token")
        if not isinstance(token, str) or not token:
            raise RuntimeError("飞书认证响应缺少 tenant_access_token")
        result = post_json("/im/v1/messages?receive_id_type=open_id", {
            "receive_id": open_id,
            "msg_type": "interactive",
            "content": json.dumps(card, ensure_ascii=False),
            "uuid": str(uuid.uuid4()),
        }, token=token)
        data = result.get("data")
        message_id = data.get("message_id") if isinstance(data, dict) else None
        if not isinstance(message_id, str) or not message_id:
            raise RuntimeError("飞书发送响应缺少 message_id，请在客户端确认是否已收到卡片")
        return message_id
    except RuntimeError as exc:
        # API errors sometimes echo input; never emit the secret or bearer token.
        detail = str(exc).replace(app_secret, "***")
        if isinstance(token, str) and token:
            detail = detail.replace(token, "***")
        raise RuntimeError(detail[:500]) from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-id", help="飞书企业自建应用 App ID")
    parser.add_argument("--app-secret", default=os.environ.get("FEISHU_APP_SECRET"),
                        help="App Secret；也可通过 FEISHU_APP_SECRET 环境变量提供")
    parser.add_argument("--open-id", help="属于该应用的接收人 open_id（ou_...）")
    parser.add_argument("--card-id", required=True, choices=("A1", "A2"))
    parser.add_argument("--dry-run", action="store_true", help="只输出卡片 JSON，不请求飞书")
    args = parser.parse_args(argv)
    if args.dry_run:
        print(json.dumps(build_card(args.card_id), ensure_ascii=False, indent=2))
        return 0
    for name in ("app_id", "app_secret", "open_id"):
        if not getattr(args, name) or not getattr(args, name).strip():
            parser.error("发送时必须提供 --" + name.replace("_", "-"))
    if not args.open_id.startswith("ou_") or len(args.open_id) <= 3:
        parser.error("--open-id 必须是接收人的 ou_... 标识")
    try:
        message_id = send_card(args.app_id, args.app_secret, args.open_id, args.card_id)
    except RuntimeError as exc:
        print(f"发送失败：{exc}", file=sys.stderr)
        return 1
    print(json.dumps({"card_id": args.card_id, "message_id": message_id, "status": "sent"},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
