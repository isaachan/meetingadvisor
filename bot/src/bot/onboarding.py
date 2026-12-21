"""A/B/D delivery cards. Credential truth belongs to auth, never the model."""

from .cards import action, navigation, view

INTRO_TITLE = "你好，我是会参谋"
INTRO_VALUE = "会参谋结合实时讨论和会议材料，及时提供建议，帮助你发现问题、做出决策。"
CLIENT_REQUIREMENTS = (
    "使用组织者功能需要 MeetingAdvisor 客户端。"
    "客户端支持 Windows 和 macOS，不支持移动设备。"
)
DOWNLOAD_LINK = "[下载 MeetingAdvisor 客户端](http://meetingadvisor.nioint.com/#download)"
USAGE_STEPS = (
    "只需2步，开启会参谋：\n"
    "1. 打开 MeetingAdvisor 客户端；\n"
    "2. 在会议列表中选择“上线”。\n"
    "请在会议【开始时间前30分钟】内开启会参谋；即时会议请先进入飞书会议。"
    "\n也可发送「开启自动模式」，进入自己组织或主持的会议后自动上线。"
    "有未结束会话时不能切换模式；自动模式不支持 Supervisor。"
)
INTRO_TEXT = "\n\n".join([
    INTRO_VALUE, DOWNLOAD_LINK, CLIENT_REQUIREMENTS,
])
HOME_TEXT = "\n\n".join([
    INTRO_VALUE, USAGE_STEPS, CLIENT_REQUIREMENTS + "\n" + DOWNLOAD_LINK,
])


def ready(configured):
    return configured["feishu"] and configured["jira"]


def home(configured):
    if ready(configured):
        return view(INTRO_TITLE, HOME_TEXT, actions=navigation())
    flags = "　".join(f"{'🟢' if configured[p] else '🔴'} {label}"
                     for p, label in (("feishu", "OAuth"), ("jira", "Jira"), ("nsdp", "NSDP（可选）")))
    return view(INTRO_TITLE, INTRO_TEXT, actions=[action("开通会参谋", "credentials", primary=True)], footer=flags)


def authorization_center(result):
    configured = result["configured"]
    items = []
    for provider, label in (("feishu", "开通飞书"), ("jira", "开通 Jira"), ("nsdp", "开通 NSDP")):
        url = result["authorize_url"] if provider == "feishu" else result[provider + "_manage_url"]
        items.append({"text": "🟢" if configured[provider] else "🔴",
                      "actions": [{"label": label, "url": url}]})
    return view("授权中心", "飞书、Jira 必需，NSDP 可选。完成网页授权后返回这里，点击「继续」。",
                items=items, actions=[action("继续", "onboarding-continue", primary=True)],
                footer="🟢 已开通　🔴 未开通\n链接 10 分钟内有效；失效后重新打开授权中心获取新链接。",
                layout="authorization")
