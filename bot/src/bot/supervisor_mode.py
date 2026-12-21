"""Supervisor-specific control presentation; transports remain in BotService."""
import datetime
from zoneinfo import ZoneInfo

from .cards import action, navigation, view
from .render import escape_md, meeting_header, normalize_meeting_title

JOIN = "supervisor_join"
END = "supervisor_end"
STATUS = "supervisor_status"
MEETINGS = "supervisor_meetings"
WRITES = {JOIN, END}


def session_header(data, *, markdown=True):
    label = meeting_header(data.get("title"), data.get("meeting_no", ""), markdown=markdown)
    if data.get("is_supervisor_session"):
        label = "[Supervisor · " + data.get("session_id", "")[-8:] + "] " + label
    return label


def sessions(service, task):
    rows = service.advisor.list_supervisor_sessions(task["actor"]).get("sessions", [])
    return service._session_status(task, rows, end_action=END, title="Supervisor 会话",
        include_subscriptions=False, stop_confirm_text="将停止这场 Supervisor 会话。", actions=[action("上线其他会议", MEETINGS),
            action("刷新 Supervisor 会话", STATUS), *navigation()])


def meetings(service, task, args):
    rows = service.advisor.list_supervisor_meetings(task["actor"]).get("meetings", [])
    filters = args.get("filters", {})
    rows = [r for r in rows if r.get("meeting_no")
            and (not filters.get("title") or filters["title"] in r["title"])
            and r["start_ts"] >= filters.get("start_after", 0)
            and r["start_ts"] < filters.get("start_before", 10**11)]
    page = max(0, int(args.get("page", 0)))
    items, targets = [], []
    for row in rows[page * 5:(page + 1) * 5]:
        arguments = {"meeting_no": row["meeting_no"], "instance_key": row.get("instance_key")}
        start = datetime.datetime.fromtimestamp(row["start_ts"], ZoneInfo("Asia/Shanghai"))
        label = normalize_meeting_title(row["title"]) or f"会议 {row['meeting_no']}"
        items.append({"text": f"[Supervisor] **{escape_md(label)}**\n"
                              f"{start:%m-%d %H:%M} · 会议号 {row['meeting_no']}",
                      "is_supervisor_session": True,
                      "actions": [action("Supervisor 上线", JOIN, arguments)]})
        targets.append({"id": row.get("instance_key") or f"meeting:{row['meeting_no']}:{row['start_ts']}",
                        "label": row["title"], "allowed": [JOIN], "arguments": {JOIN: arguments}})
    nav = [action("我的 Supervisor 会话", STATUS)]
    if page:
        nav.append(action("上一页", MEETINGS, {"page": page - 1, "filters": filters}))
    if (page + 1) * 5 < len(rows):
        nav.append(action("下一页", MEETINGS, {"page": page + 1, "filters": filters}))
    nav.append(action("刷新列表", MEETINGS, {"page": page, "filters": filters}))
    return view("Supervisor 上线", "请选择会议；即时会议可直接发送会议号或链接。",
                items=items, actions=nav), {"items": targets, "page": page}
