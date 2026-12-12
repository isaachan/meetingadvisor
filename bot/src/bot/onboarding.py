"""A/B/D delivery cards. Credential truth belongs to auth, never the model."""

from urllib.parse import urlsplit, urlunsplit

from .cards import action, navigation, view

INTRO_TITLE = "你好，我是会参谋"
INTRO_TEXT = "\n\n".join([
    "会议进行时，我会把相关建议发送到你的飞书私聊。",
    "[官网 · 下载与使用说明](https://meetingadvisor.nioint.com)",
    "**上线采集声音仅限 laptop（macOS / Windows 电脑端）。**"
    "请使用会参谋桌面客户端连接会议；手机可以接收消息、完成授权和管理订阅。",
])


def ready(configured):
    return configured["feishu"] and configured["jira"]


def home(configured):
    if ready(configured):
        return view(INTRO_TITLE, INTRO_TEXT, actions=navigation())
    flags = "　".join(f"{'🟢' if configured[p] else '🔴'} {label}"
                     for p, label in (("feishu", "OAuth"), ("jira", "Jira"), ("nsdp", "NSDP（可选）")))
    return view(INTRO_TITLE, INTRO_TEXT, actions=[action("开通会参谋", "credentials", primary=True)], footer=flags)


def authorization_center(result):
    configured = result["configured"]
    items = []
    for provider, label in (("feishu", "开通飞书"), ("jira", "开通 Jira"), ("nsdp", "开通 NSDP")):
        url = result["authorize_url"] if provider == "feishu" else _form_url(result["manage_url"], provider)
        items.append({"text": "🟢" if configured[provider] else "🔴",
                      "actions": [{"label": label, "url": url}]})
    return view("授权中心", "飞书、Jira 必需，NSDP 可选。完成网页授权后返回这里，点击「继续」。",
                items=items, actions=[action("继续", "onboarding-continue", primary=True)],
                footer="🟢 已开通　🔴 未开通\n链接 10 分钟内有效；失效后重新打开授权中心获取新链接。",
                layout="authorization")


def _form_url(url, provider):
    parsed = urlsplit(url)
    return urlunsplit(parsed._replace(fragment="form-" + provider))
