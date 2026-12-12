"""Schema 2.0 presentation shared by dialogue, controls, notifications and replies."""


def action(label, name, arguments=None, *, danger=False, primary=False, confirm_title="", confirm_text=""):
    return {
        "label": label,
        "action": name,
        "arguments": arguments or {},
        "danger": danger,
        "primary": primary,
        "confirm_title": confirm_title,
        "confirm_text": confirm_text,
    }


def navigation():
    return [
        action("会议列表", "meetings", primary=True),
        action("当前状态", "status"),
        action("授权中心", "credentials"),
    ]


def view(title, text="", *, items=None, actions=None, footer="", layout=""):
    return {
        "title": title,
        "text": text,
        "items": items or [],
        "actions": navigation() if actions is None else actions,
        "footer": footer,
        "layout": layout,
    }


def plain(title, text=""):
    """A status/result message rendered as a plain text message, not a card."""
    return {
        "title": title,
        "text": text,
        "items": [],
        "actions": [],
        "plain": True,
    }


def plain_text(value):
    return "\n".join(part for part in (value["title"], value.get("text", "")) if part)


def _button(item, *, fill=False):
    result = {
        "tag": "button",
        "text": {"tag": "plain_text", "content": item["label"]},
        "type": "danger" if item.get("danger") else "primary" if item.get("primary") else "default",
    }
    if fill:
        result["width"] = "fill"
    if item.get("url"):
        result["behaviors"] = [{"type": "open_url", "default_url": item["url"]}]
    else:
        result["behaviors"] = [{"type": "callback", "value": item["value"]}]
    if item.get("danger"):
        result["confirm"] = {
            "title": {
                "tag": "plain_text",
                "content": item.get("confirm_title") or "确认操作",
            },
            "text": {
                "tag": "plain_text",
                "content": item.get("confirm_text") or ("确认" + item["label"] + "？"),
            },
        }
    return result


def render_view(value, markdown):
    elements = []
    if value.get("text"):
        elements.append({"tag": "markdown", "content": markdown(value["text"])})
    for index, item in enumerate(value.get("items", [])):
        authorization = value.get("layout") == "authorization"
        if index and not authorization:
            elements.append({"tag": "hr"})
        columns = [
            {
                "tag": "column",
                **({"width": "auto"} if authorization else {"width": "weighted", "weight": 1}),
                "vertical_align": "center" if authorization else "top",
                "elements": [{"tag": "markdown", "content": markdown(item["text"])}],
            }
        ]
        if item.get("actions"):
            columns.append(
                {
                    "tag": "column",
                    **({"width": "weighted", "weight": 1} if authorization else {"width": "auto"}),
                    "vertical_align": "center",
                    "elements": [_button(a, fill=authorization) for a in item["actions"]],
                }
            )
        elements.append({"tag": "column_set", "flex_mode": "none", "columns": columns})
    if value.get("actions"):
        elements.append(
            {
                "tag": "column_set",
                "flex_mode": "none",
                "columns": [
                    {
                        "tag": "column",
                        "width": "weighted",
                        "weight": 1,
                        "elements": [_button(a, fill=True)],
                    }
                    for a in value["actions"]
                ],
            }
        )
    if value.get("footer"):
        elements.append({"tag": "markdown", "content": markdown(value["footer"])})
    return {
        "schema": "2.0",
        "config": {"wide_screen_mode": True},
        "header": {
            "title": {"tag": "plain_text", "content": value["title"]},
            "template": "blue",
        },
        "body": {"elements": elements or [{"tag": "markdown", "content": "暂无内容"}]},
    }


def text_fallback(value):
    parts = [value["title"], value.get("text", "")]
    parts.extend(item["text"] for item in value.get("items", []))
    parts.extend(a["label"] + "：" + a["url"] for item in value.get("items", [])
                 for a in item.get("actions", []) if a.get("url"))
    parts.extend(
        a["label"] + "：" + a["url"] for a in value.get("actions", []) if a.get("url")
    )
    parts.append("交互卡片暂不可用，可用自然语言描述要进行的会议或订阅操作。")
    parts.append(value.get("footer", ""))
    return "\n\n".join(p for p in parts if p)
