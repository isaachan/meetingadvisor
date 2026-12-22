"""Private Bot dialogue, card controls and durable advisor event delivery."""

import datetime
import json
import logging
import re
import threading
import time
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from .advisor_client import AdvisorApiError
from .cards import action, navigation, plain, plain_text, view
from .commands import CommandError, collapse_digit_spaces, parse_meeting_reference
from meeting_shared.jsonlog import log_context
from .model import ModelUnavailable
from . import onboarding
from .render import (DeliveryRejected, OutboundMessage, escape_md, meeting_header,
                     normalize_meeting_title)
from .runtime import DialogueStore, ExpiredAction
from . import supervisor_mode
from . import auto_online

LOG = logging.getLogger(__name__)
_URL_PASSWORD = re.compile(r"(?i)([?&]pwd=)[^&\s]+")


def redact_secrets(value):
    """Remove meeting passwords from log-bound text and button arguments."""
    if isinstance(value, str):
        return _URL_PASSWORD.sub(r"\1***", value)
    if isinstance(value, dict):
        return {
            key: "***" if str(key).lower() == "password" else redact_secrets(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_secrets(item) for item in value]
    return value


PHASES = {
    "waiting": "等待入会绑定",
    "running": "进行中",
    "paused": "已暂停",
    "draining": "正在停止",
    "ended": "已停止",
}
STATES = {
    "requested": "待审批",
    "approved": "已订阅",
    "denied": "未获批准",
    "expired": "已过期",
    "owner_revoked": "已撤销",
    "subscriber_cancelled": "已取消",
    "revoked": "已撤销",
}
WAITING_ACTIONS = {"switch_waiting", "keep_waiting", "cancel_waiting"}
WRITES = WAITING_ACTIONS | {"join", "end", "subscribe", "approve", "deny", "revoke", "unsubscribe"} | supervisor_mode.WRITES | auto_online.WRITES
REFERENCE_ACTIONS = ("join", "subscribe", "end", supervisor_mode.JOIN, supervisor_mode.END)
SILENT_NOTIFICATIONS = {"session.draining"}
STOP_CONFIRM_TITLE = "确认停止会参谋"
STOP_CONFIRM_TEXT = "将停止会参谋，订阅者不再收到回答。"
ERRORS = {
    "not_found": "未找到该会议或申请，可能已经结束。",
    "meeting_not_found": "未在日历中找到这场会议。如果是即时会议，请先进入飞书会议。",
    "calendar_not_found": (
        "没有找到你的飞书主日历，暂时无法读取会议列表。"
        "请确认飞书日历可以正常打开后重试；如果仍然失败，请联系管理员。"
    ),
    "meeting_ambiguous": "该会议号对应多个场次，请刷新列表并选择目标场次。",
    "stale_card": "会议场次或服务状态已经变化，请刷新后重新选择。",
    "outside_window": "请在会议【开始时间前30分钟】内开启会参谋；即时会议请先进入飞书会议。",
    "not_organizer": "未确认你是本场会议的组织者或主持人。",
    "not_supervisor": "你尚未获授权使用 Supervisor 模式，请联系管理员。",
    "subscription_not_supported": "Supervisor 会话不支持订阅，请订阅正常会议会话。",
    "not_owner": "只有这场会参谋会议的负责人可以操作。",
    "not_invited": "你不在这场会议的邀请名单中。",
    "not_in_meeting": "请先进入飞书会议，再开启会参谋。",
    "claim_conflict": "你已有一场会参谋会议或订阅，请先查看当前状态。",
    "session_claimed": "这场会议的会参谋已由其他人开启。",
    "instance_draining": "这场会议的会参谋正在结束中，请稍后再试。",
    "instance_ended": "这场会参谋会话已停止，请刷新列表。",
    "invalid_state": "这项操作已失效，请刷新状态或订阅列表。",
    "auth_unavailable": "授权服务暂时不可用，请稍后重试。",
    "nsdp_unavailable": "版本计划暂时无法查询，请稍后重试。",
    "vc_scope_required": "缺少会议查询授权，请打开授权中心重新授权飞书。",
    "meeting_not_live": "目标会议已经结束或尚未开始，未执行切换。",
    "advisor_unreachable": "暂时没有收到结果，请查看当前状态确认，先不要重复操作。",
    "manual_mode_required": "此功能仅支持手动模式。请先结束当前会话，再切换到手动模式。",
    "auto_mode_required": "重新上线仅支持自动模式，请刷新状态。",
    "mode_change_blocked": "请先结束当前会参谋会话，等待结束完成后再切换模式。",
    "auto_already_activated": "本场不会再自动上线，请在状态卡选择「重新上线」。",
    "auto_unavailable": "暂时无法核实目标会议，请稍后刷新状态。",
}


class BotService:
    MODEL_ATTEMPTS = 2
    MODEL_RETRY_DELAY = 1
    CONTEXT_ATTEMPTS = 3

    def __init__(
        self,
        advisor,
        transport=None,
        *,
        model=None,
        store=None,
        namespace="meeting-adviser",
        poll_interval: float = 1,
        outbox_limit=10,
        clock=time.time,
    ):
        self.advisor, self.transport, self.model = advisor, transport, model
        self.store = store or DialogueStore(clock=clock)
        self.namespace, self.clock = namespace, clock
        self.poll_interval, self.outbox_limit = poll_interval, outbox_limit
        self._stop = threading.Event()
        self._threads = []
        self._operations = set()
        self._operations_lock = threading.Lock()

    def scope(self, actor, tenant=""):
        return f"{self.namespace}:{tenant}:{actor}:private"

    def handle_message(
        self,
        sender_open_id,
        text,
        message_id,
        *,
        sender_name="",
        tenant="",
        chat_type="p2p",
        chat_id="",
    ):
        if (
            not sender_open_id
            or not isinstance(text, str)
            or len(text.encode()) > 12000
        ):
            return
        with log_context(actor=sender_open_id, message_id=message_id):
            LOG.info("bot user message: actor=%s kind=text chat_type=%s text=%s",
                     sender_open_id, chat_type, redact_secrets(text))
        if chat_type != "p2p":
            self._send(
                plain("会参谋", "请在与机器人的私聊中管理会议和订阅。"),
                sender_open_id,
                self.scope(sender_open_id, tenant),
                reply_to=message_id,
            )
            return
        self.store.enqueue(
            message_id,
            self.scope(sender_open_id, tenant),
            sender_open_id,
            message_id,
            "text",
            {"text": text},
        )

    def handle_menu(self, operator, event_key, event_id, *, tenant=""):
        if not operator or not event_id or event_key not in {"meetings", "status", "credentials", "home"}:
            return
        with log_context(actor=operator, event_id=event_id):
            LOG.info("bot user menu: actor=%s event_id=%s action=%s",
                     operator, event_id, event_key)
        self.store.enqueue("menu:" + event_id, self.scope(operator, tenant), operator,
                           "", "menu", {"action": event_key, "arguments": {}}, invalidate=True)

    def handle_card(self, operator, value, event_id):
        identifier = value.get("card_id", "") if isinstance(value, dict) else ""
        token = value.get("token", "") if isinstance(value, dict) else ""
        pressed = self.store.button_action(identifier, token) if identifier else None
        with log_context(actor=operator, event_id=event_id):
            LOG.info(
                "bot user button: actor=%s event_id=%s action=%s arguments=%s card=%s",
                operator,
                event_id,
                (pressed or {}).get("action", ""),
                redact_secrets((pressed or {}).get("arguments", {})),
                identifier,
            )
        try:
            if not isinstance(value, dict) or not event_id:
                raise ExpiredAction("按钮无效，请刷新列表。")
            inserted = self.store.accept_button(
                operator, identifier, token, event_id
            )
            return {
                "type": "info",
                "content": "已收到，正在处理…"
                if inserted
                else "正在处理或已完成，无需重复点击。",
            }
        except ExpiredAction as exc:
            with log_context(actor=operator, event_id=event_id):
                LOG.info("bot button rejected: actor=%s event_id=%s reason=%s",
                         operator, event_id, exc)
            # Deterministic recovery task; the callback itself performs no network I/O.
            self.store.enqueue(
                "expired:" + event_id,
                self.store.latest_scope(operator, self.scope(operator)),
                operator,
                "",
                "button",
                {"action": "help", "arguments": {}},
            )
            return {"type": "warning", "content": str(exc)}

    def _send(self, content, actor, scope, *, reply_to="", delivery_id=""):
        if content.get("plain"):
            kind = "text"
            identifier = ""
            message = OutboundMessage(
                plain_text(content), "text", delivery_id=delivery_id
            )
        else:
            kind = "card"
            identifier = self.store.save_card(scope, actor, content)
            message = OutboundMessage.from_view(content, delivery_id=delivery_id)
        if self.transport is None:
            raise RuntimeError("no IM transport")
        with log_context(actor=actor):
            mid = (
                self.transport.send_reply(reply_to, message)
                if reply_to
                else self.transport.send_dm(actor, message)
            )
            title, text = self._conversation_text(content)
            LOG.info(
                "bot reply: actor=%s kind=%s message_id=%s title=%s text=%s",
                actor,
                kind,
                mid,
                title,
                redact_secrets(text),
            )
        if identifier:
            self.store.bind_message(identifier, mid)
        return mid

    @staticmethod
    def _conversation_text(content):
        """User-visible reply summary; never includes action URLs or tokens."""
        title = content.get("title", "")
        parts = [content.get("text", "")]
        parts.extend(item.get("text", "") for item in content.get("items", []))
        if content.get("footer"):
            parts.append(content["footer"])
        return title, "\n".join(part for part in parts if part)

    def _plan(self, task, text, history, snapshot, now):
        assert self.model is not None
        for attempt in range(1, self.MODEL_ATTEMPTS + 1):
            try:
                return self.model.plan(text, history, snapshot, now=now)
            except ModelUnavailable as exc:
                LOG.warning(
                    "bot model call failed: task=%s attempt=%d reason=%s status=%s elapsed=%.1fs",
                    task["task_id"],
                    attempt,
                    exc.reason,
                    exc.status,
                    exc.elapsed,
                )
                if not exc.transient or attempt == self.MODEL_ATTEMPTS:
                    raise
                self._stop.wait(self.MODEL_RETRY_DELAY)
        raise ModelUnavailable("model retries exhausted")

    def process_once(self):
        task = self.store.claim()
        if task is None:
            return False
        if self.clock() - task["created_at"] > 600:
            self._finish_error(
                task, plain("操作已过期", "这项请求已超过有效时间，请刷新后重新选择。")
            )
            return True
        actor, scope = task["actor"], task["scope"]
        value = json.loads(task["input"])
        history, snapshot, revision = self.store.context(scope)
        text = value.get("text", "")
        configured = None
        try:
            if task["kind"] == "text":
                configured = self.advisor.credential_status(actor)
                if not onboarding.ready(configured):
                    card, new_snapshot = onboarding.home(configured), {"items": []}
                else:
                    for attempt in range(self.CONTEXT_ATTEMPTS):
                        card, new_snapshot = self._text(
                            task, text, history, snapshot, revision, configured)
                        if card is not None or new_snapshot != {"stale": True}:
                            break
                        context = self.store.retry_context(task)
                        if context is None:
                            self.store.task_state(task["task_id"], "stale")
                            return True
                        LOG.info("Bot context changed: task=%s attempt=%d",
                                 task["task_id"], attempt + 1)
                        history, snapshot, revision = context
                    else:
                        self._finish_error(task, plain(
                            "操作未完成", "会议状态持续变化，本次操作未执行。请查看当前状态后重试。"
                        ), error="context_changed")
                        return True
            else:
                card, new_snapshot = self._dispatch(
                    task, value["action"], value.get("arguments", {}), snapshot
                )
            if new_snapshot is not None:
                self.store.set_snapshot(scope, revision, new_snapshot)
            if card is not None:
                self.store.task_state(
                    task["task_id"], "sending",
                    prompt_version=getattr(self.model, "prompt_version", ""),
                    model=getattr(self.model, "model", ""),
                )
                self._send(card, actor, scope,
                           reply_to=task["message_id"] if task["kind"] == "text" else "",
                           delivery_id="task:" + task["task_id"])
            self.store.task_state(
                task["task_id"], "done",
                prompt_version=getattr(self.model, "prompt_version", ""),
                model=getattr(self.model, "model", ""),
            )
        except ModelUnavailable as exc:
            LOG.error(
                "bot model unavailable, falling back to home: task=%s reason=%s status=%s",
                task["task_id"], exc.reason, exc.status,
            )
            self.store.set_snapshot(scope, revision, {"items": []})
            self._finish_error(task, onboarding.home(configured),
                               error="model_unavailable:" + exc.reason)
        except AdvisorApiError as exc:
            if exc.code == "advisor_unreachable":
                self.store.task_state(task["task_id"], "pending", error="advisor_unreachable")
                self._stop.wait(0.5)
                return True
            self._finish_error(task, self._error_view(exc.code, exc.extra, actor=actor), error=exc.code)
        except Exception:
            LOG.exception("Bot task failed: %s", task["task_id"])
            self.store.task_state(task["task_id"], "failed", error="processing_failed")
        return True

    def _text(self, task, text, history, snapshot, revision, configured):
        modes = {'开启自动模式': True, '切换到自动模式': True, '自动模式': True,
                 '关闭自动模式': False, '切换到手动模式': False, '手动模式': False}
        if text.strip() in modes:
            return self._dispatch(task, 'set_auto_mode', {'enabled': modes[text.strip()]}, snapshot)
        direct = {"状态": "status", "当前状态": "status", "会议列表": "meetings",
                  "授权中心": "credentials", "开通会参谋": "credentials",
                  "开始": "home", "帮助": "home", "你好": "home"}.get(text.strip())
        if direct:
            return self._dispatch(task, direct, {}, snapshot)
        if self.model is None:
            return onboarding.home(configured), {"items": []}
        now = datetime.datetime.fromtimestamp(self.clock(), ZoneInfo("Asia/Shanghai")).isoformat()
        intent = self._plan(task, collapse_digit_spaces(text), history, snapshot, now)
        if not self.store.finish_turn(task["scope"], revision, text,
                json.dumps({"action": intent.action, "reply": intent.reply}, ensure_ascii=False)):
            return None, {"stale": True}
        return self._intent(task, intent, snapshot)

    def _finish_error(self, task, card, *, error=""):
        self.store.task_state(task["task_id"], "sending", error=error)
        try:
            self._send(
                card,
                task["actor"],
                task["scope"],
                reply_to=task["message_id"] if task["kind"] == "text" else "",
                delivery_id="task-error:" + task["task_id"],
            )
        except Exception:
            self.store.task_state(
                task["task_id"], "uncertain", error="delivery_unknown"
            )
            return
        self.store.task_state(task["task_id"], "done", error=error)

    def _intent(self, task, intent, snapshot):
        name = intent.action
        if name in ('auto_on', 'auto_off'):
            return self._dispatch(task, 'set_auto_mode', {'enabled': name == 'auto_on'}, snapshot)
        if name in (supervisor_mode.JOIN, supervisor_mode.END, supervisor_mode.STATUS,
                    supervisor_mode.MEETINGS) and self.advisor.auto_status(task['actor'])['auto_online']:
            return plain('Supervisor 仅支持手动模式', '请先结束当前会话，再切换到手动模式。'), None
        if name in ("out_of_scope", "help", "explain"):
            return self._home(task)
        if name == "credentials":
            return self._credentials(task)
        if name in ("meetings", "status", "subscriptions", supervisor_mode.STATUS):
            return self._dispatch(
                task, name, {"filters": intent.filters} if name == "meetings" else {}, snapshot
            )
        items = snapshot.get("items", [])
        target = next((i for i in items if i["id"] == intent.target_id), None)
        reference = None
        if intent.meeting_ref:
            raw = collapse_digit_spaces(json.loads(task["input"])["text"])
            meeting_ref = collapse_digit_spaces(intent.meeting_ref)
            if meeting_ref not in raw:
                return plain("请选择会议", "请从会议列表选择要操作的场次。"), None
            try:
                reference = parse_meeting_reference(meeting_ref)
            except CommandError:
                return plain("会议引用无效", "请提供完整会议链接或 9 位会议号。"), None
            # The explicit number in this message outranks a stale snapshot
            # target; a target for the same number still disambiguates.
            if target and self._target_meeting_no(target, name) != reference[0]:
                target = None
        waiting = snapshot.get("waiting_notice")
        if waiting and name in ("join", supervisor_mode.JOIN):
            matching = [item for item in items if "switch_waiting" in item.get("allowed", [])
                        and (item is target or reference and item.get("meeting_no") == reference[0])]
            if len(matching) == 1:
                name, target = "switch_waiting", matching[0]
        if name in WAITING_ACTIONS and target is None:
            matching = [item for item in items if name in item.get("allowed", [])
                        and (reference is None or item.get("meeting_no") == reference[0])]
            if len(matching) == 1:
                target = matching[0]
            elif waiting:
                card = self._binding_mismatch_view(waiting)
                card["text"] += "\n请明确选择要操作的会议。"
                return card, card["interaction_snapshot"]
        if target and name in target.get("allowed", []):
            # Snapshots written before per-action arguments carried one flat dict.
            arguments = target.get("arguments") or {}
            if isinstance(arguments, dict) and name in arguments:
                arguments = arguments[name]
            return self._dispatch(task, name, arguments, snapshot)
        if reference is not None:
            if name not in REFERENCE_ACTIONS:
                return plain("请选择会议", "请从会议列表选择要操作的场次。"), None
            no, password = reference
            if name in ("end", supervisor_mode.END):
                getter = (self.advisor.list_supervisor_sessions if name == supervisor_mode.END
                          else self.advisor.list_sessions)
                targets = [s for s in getter(task["actor"]).get("sessions", [])
                           if s["meeting_no"] == no and s["phase"] in ("waiting", "running", "paused")]
                if len(targets) == 1:
                    return self._dispatch(task, name, {"session_id": targets[0]["session_id"]}, snapshot)
                return (supervisor_mode.sessions(self, task) if name == supervisor_mode.END
                        else self._status(task))
            return self._dispatch(
                task,
                name,
                {
                    "meeting_no": no,
                    **({"password": password} if name in ("join", supervisor_mode.JOIN) else {}),
                },
                snapshot,
            )
        # Never pick the newest request or guess a target from a stale/missing snapshot.
        if name == supervisor_mode.JOIN:
            return supervisor_mode.meetings(self, task, {"filters": intent.filters})
        if name == supervisor_mode.END:
            return supervisor_mode.sessions(self, task)
        if name in ("join", "subscribe"):
            return self._meetings(task, {"filters": intent.filters, "choose": name})
        if name in ("end", "approve", "deny", "revoke"):
            return self._status(task)
        return self._status(task)

    def _target_meeting_no(self, target, name):
        """Meeting number a snapshot target refers to, or None when unknown."""
        arguments = target.get("arguments") or {}
        if isinstance(arguments, dict):
            scoped = arguments.get(name)
            if isinstance(scoped, dict):
                arguments = scoped
            if arguments.get("meeting_no"):
                return arguments["meeting_no"]
        if target.get("meeting_no"):
            return target["meeting_no"]
        identifier = arguments.get("session_id") if isinstance(arguments, dict) else None
        if identifier:
            try:
                return self.advisor.session_status(identifier).get("meeting_no")
            except AdvisorApiError as exc:
                if exc.code == "advisor_unreachable":
                    raise
                return None
        return None

    def _dispatch(self, task, name, args, snapshot=None):
        if name in (supervisor_mode.JOIN, supervisor_mode.END, supervisor_mode.STATUS,
                    supervisor_mode.MEETINGS):
            if self.advisor.auto_status(task['actor'])['auto_online']:
                return plain('Supervisor 仅支持手动模式', '请先结束当前会话，再切换到手动模式。'), None
        if name == 'join':
            mode = self.advisor.auto_status(task['actor'])
            if mode['auto_online']:
                return auto_online.manual_join_card(mode, args)
        if name in {"join", "subscribe", supervisor_mode.JOIN, "meetings", supervisor_mode.MEETINGS}:
            configured = self.advisor.credential_status(task["actor"])
            if not onboarding.ready(configured):
                return onboarding.home(configured), {"items": []}
        if name in WRITES:
            operation_id = str(uuid5(NAMESPACE_URL, "bot-operation:" + task["task_id"]))
            self.store.remember_operation(operation_id, task)
            meeting_no, target_label = self._operation_target(args, snapshot)
            with log_context(actor=task["actor"]):
                LOG.info(
                    "bot operation: actor=%s action=%s meeting_no=%s target=%s "
                    "instance_key=%s session_id=%s request_no=%s operation_id=%s",
                    task["actor"],
                    name,
                    meeting_no,
                    target_label,
                    args.get("instance_key", ""),
                    args.get("session_id", ""),
                    args.get("request_no", ""),
                    operation_id,
                )
            accepted = self.advisor.enqueue_operation(
                operation_id, task["actor"], name, args
            )
            if accepted.get("state") != "pending":
                return plain(
                    "操作已处理",
                    "这项操作已经处理过，请查看当前状态或已收到的结果通知。",
                ), None
            # Joining completes almost immediately, so the transient ack would be
            # immediately followed by the result and only add confusion.
            if name in ("join", supervisor_mode.JOIN, 'restart_auto', 'switch_manual_join'):
                return None, None
            return plain(
                "正在处理",
                "已接收操作，完成后会通知你，无需重复提交。",
            ), None
        if name == supervisor_mode.STATUS:
            return supervisor_mode.sessions(self, task)
        if name == supervisor_mode.MEETINGS:
            return supervisor_mode.meetings(self, task, args)
        if name == "meetings":
            return self._meetings(task, args)
        if name == "status":
            return self._status(task)
        if name == "subscriptions":
            return self._status(task)
        if name == "credentials":
            return self._credentials(task)
        if name == "onboarding-continue":
            configured = self.advisor.credential_status(task["actor"])
            return (onboarding.home(configured), {"items": []}) if onboarding.ready(configured) else self._credentials(task)
        return self._home(task)

    @staticmethod
    def _operation_target(args, snapshot):
        """Best-effort meeting number/label from the visible snapshot.

        Logging must not add advisor calls or fail an operation; when the
        snapshot cannot disambiguate, the raw operation identifiers still
        identify the target.
        """
        meeting_no = str(args.get("meeting_no") or "")
        session_id = str(args.get("session_id") or "")
        request_no = args.get("request_no")
        for item in (snapshot or {}).get("items", []):
            arguments = [item.get("arguments") or {}]
            if isinstance(arguments[0], dict):
                arguments.extend(v for v in arguments[0].values() if isinstance(v, dict))
            number = item.get("meeting_no") or next(
                (a.get("meeting_no") for a in arguments if a.get("meeting_no")), ""
            )
            matched = (
                (session_id and (
                    item.get("id") == session_id
                    or any(a.get("session_id") == session_id for a in arguments)
                ))
                or (request_no is not None and (
                    item.get("id") == f"subscription:{request_no}"
                    or any(a.get("request_no") == request_no for a in arguments)
                ))
                or (meeting_no and str(number or "") == meeting_no)
            )
            if matched:
                return meeting_no or str(number or ""), normalize_meeting_title(
                    item.get("label", "")
                )
        return meeting_no, ""

    def _home(self, task):
        return onboarding.home(self.advisor.credential_status(task["actor"])), {"items": []}

    def _credentials(self, task):
        return onboarding.authorization_center(self.advisor.authorization_center(task["actor"])), {"items": []}

    def _meetings(self, task, args):
        result = self.advisor.list_meetings(task["actor"])
        rows = [r for r in result.get("meetings", []) if r.get("meeting_no")]
        sessions = {
            s["instance_key"]: s
            for s in self.advisor.list_sessions(task["actor"]).get("sessions", [])
            if s.get("instance_key") and not s.get("is_supervisor_session", False)
        }
        subscriptions = {
            row["instance_key"]: row
            for row in self.advisor.my_subscriptions(task["actor"]).get("subscriptions", [])
            if row.get("instance_key") and row["state"] in ("requested", "approved")
        }
        filters = args.get("filters", {})
        rows = [
            r
            for r in rows
            if (not filters.get("title") or filters["title"] in r["title"])
            and r["start_ts"] >= filters.get("start_after", 0)
            and r["start_ts"] < filters.get("start_before", 10**11)
        ]
        page = max(0, int(args.get("page", 0)))
        selected = rows[page * 5 : (page + 1) * 5]
        items, targets = [], []
        now = self.clock()
        for row in selected:
            arguments = {"meeting_no": row["meeting_no"]}
            if row.get("instance_key"):
                arguments["instance_key"] = row["instance_key"]
            start = datetime.datetime.fromtimestamp(
                row["start_ts"], ZoneInfo("Asia/Shanghai")
            )
            end = datetime.datetime.fromtimestamp(
                row["end_ts"], ZoneInfo("Asia/Shanghai")
            )
            session = sessions.get(row.get("instance_key") or "")
            phase_note = ""
            # Per-action arguments: one item can carry both join and end targets.
            item_arguments = {"join": dict(arguments), "subscribe": dict(arguments)}
            if session is not None and session.get("phase") in PHASES:
                phase = session["phase"]
                phase_note = "\n会参谋：" + PHASES[phase]
                if phase in ("waiting", "running", "paused"):
                    item_arguments["end"] = {"session_id": session["session_id"]}
                    allowed = ["end"]
                else:
                    allowed = []
            elif row.get("instance_key") in subscriptions:
                sub = subscriptions[row["instance_key"]]
                item_arguments["unsubscribe"] = {"request_no": sub["request_no"]}
                allowed = ["unsubscribe"]
                phase_note = "\n订阅：" + STATES[sub["state"]]
            elif row.get("is_organizer"):
                if result.get('auto_online'):
                    allowed = ['restart_auto'] if row.get('can_restart') else []
                    item_arguments['restart_auto'] = {**arguments, 'vc_meeting_id': row.get('vc_meeting_id')}
                    if row['start_ts'] > now:
                        phase_note = '\n自动模式：' + auto_online.UPCOMING_TEXT
                    elif row['end_ts'] >= now:
                        phase_note = '\n自动模式：' + auto_online.reason_text(row.get('auto_reason'))
                else:
                    allowed = ["join"]
            elif "advisor_phase" not in row:
                # Older advisor: keep the previous list behavior during rollout.
                allowed = ["subscribe"]
            else:
                advisor_phase = row.get("advisor_phase")
                if advisor_phase in ("running", "paused"):
                    allowed = ["subscribe"]
                else:
                    allowed = []
                phase_note = "\n会参谋：" + (
                    PHASES.get(advisor_phase) or "未上线"
                )
            label = normalize_meeting_title(row["title"]) or f"会议 {row['meeting_no']}"
            text = (
                f"**{escape_md(label)}**\n"
                f"{start:%m-%d %H:%M}–{end:%m-%d %H:%M} · 会议号 {row['meeting_no']}\n"
                + ("进行中 · " if row.get("in_progress") else "")
                + ("你是组织者" if row.get("is_organizer") else "非组织者")
                + phase_note
            )
            # Subscription lookup is resolved at execution; a meeting occurrence
            # is not itself a subscription grant.
            buttons = []
            if "end" in allowed:
                buttons.append(
                    action(
                        "下线",
                        "end",
                        item_arguments["end"],
                        danger=True,
                        confirm_title="确认停止会参谋",
                        confirm_text=auto_online.STOP_CONFIRM_TEXT if result.get('auto_online') else STOP_CONFIRM_TEXT,
                    )
                )
            if "join" in allowed:
                buttons.append(action("上线", "join", arguments))
            if 'restart_auto' in allowed:
                buttons.append(action('重新上线', 'restart_auto', item_arguments['restart_auto']))
            if "subscribe" in allowed:
                buttons.append(action("订阅", "subscribe", arguments))
            if "unsubscribe" in allowed:
                sub = subscriptions[row["instance_key"]]
                buttons.append(action("撤回申请" if sub["state"] == "requested" else "退订",
                                      "unsubscribe", item_arguments["unsubscribe"]))
            items.append(
                {
                    "text": text,
                    "actions": buttons,
                    "is_organizer": bool(row.get("is_organizer")),
                }
            )
            targets.append(
                {
                    "id": row.get("instance_key")
                    or f"meeting:{row['meeting_no']}:{row['start_ts']}",
                    "label": row["title"],
                    "arguments": item_arguments,
                    "allowed": allowed,
                }
            )
        nav = []
        if page:
            nav.append(
                action("上一页", "meetings", {"page": page - 1, "filters": filters})
            )
        if (page + 1) * 5 < len(rows):
            nav.append(
                action("下一页", "meetings", {"page": page + 1, "filters": filters})
            )
        nav += [
            action("刷新列表", "meetings", {"page": page, "filters": filters}),
            *navigation()[1:],
        ]
        card = view("会议列表", "点击对应会议右侧的按钮。" if items else "没有符合条件的会议。",
                    items=items, actions=nav)
        card["query"] = {"page": page, "filters": filters}
        snapshot = {"items": targets, "page": page}
        card["interaction_snapshot"] = snapshot
        return card, snapshot

    def _status(self, task):
        actor = task["actor"]
        mode = self.advisor.auto_status(actor)
        if mode['auto_online']:
            card, snapshot = auto_online.status(mode)
            sub_card, sub_snapshot = self._subscriptions(task)
            card['items'].extend(sub_card['items'])
            snapshot['items'].extend(sub_snapshot['items'])
            card['interaction_snapshot'] = snapshot
            return card, snapshot
        sessions = self.advisor.list_sessions(actor).get("sessions", [])
        card, snapshot = self._session_status(task, sessions)
        sub_card, sub_snapshot = self._subscriptions(task)
        card["items"].extend(sub_card["items"])
        snapshot["items"].extend(sub_snapshot["items"])
        card["text"] = "" if card["items"] else "当前没有上线的会议或订阅。"
        card["actions"] = [action("刷新状态", "status"), action("会议列表", "meetings"), action("授权中心", "credentials")]
        queried = datetime.datetime.fromtimestamp(self.clock(), ZoneInfo("Asia/Shanghai"))
        card["footer"] = f"查询于 {queried:%m-%d %H:%M:%S}。随时发送「状态」或点击机器人菜单「当前状态」，获取最新卡片。"
        card["interaction_snapshot"] = snapshot
        return card, snapshot

    def _session_status(self, task, sessions, *, end_action="end", title="当前状态",
                        include_subscriptions=True, actions=None, stop_confirm_text=STOP_CONFIRM_TEXT):
        items, targets = [], []
        waiting_notice = None
        for session in sessions:
            status = self.advisor.session_status(session["session_id"])
            sid = session["session_id"]
            args = {"session_id": sid}
            collecting = any(
                s.get("state") == "live" for s in status.get("sources", [])
            )
            buttons = (
                [
                    action(
                        "停止会参谋",
                        end_action,
                        args,
                        danger=True,
                        confirm_title=STOP_CONFIRM_TITLE,
                        confirm_text=stop_confirm_text,
                    )
                ]
                if status["phase"] in ("waiting", "running", "paused")
                else []
            )
            mismatch_card = None
            if status["phase"] == "waiting" and status.get("binding_alternatives"):
                notice = {**session, **status, "alternatives": status["binding_alternatives"]}
                mismatch_card = self._binding_mismatch_view(notice)
                buttons = mismatch_card["actions"]
                targets.extend(mismatch_card["interaction_snapshot"]["items"])
                if len(sessions) == 1:
                    waiting_notice = notice
            items.append(
                {
                    "text": ("我上线的会议：" if include_subscriptions else "") + supervisor_mode.session_header(session)
                    + "\n"
                    + PHASES.get(status["phase"], "状态未知")
                    + "\n"
                    + ("请进入所选飞书会议，确认绑定后开始服务" if status["phase"] == "waiting"
                       else "客户端已连接" if collecting else "等待客户端连接"),
                    "actions": buttons,
                }
            )
            if mismatch_card:
                items[-1]["text"] += "\n" + mismatch_card["text"]
                items.extend(mismatch_card["items"])
            targets.append(
                {
                    "id": sid,
                    "label": session["title"],
                    "meeting_no": session.get("meeting_no"),
                    "arguments": args,
                    "allowed": [end_action],
                }
            )
            for sub in (status.get("subscriptions", []) if include_subscriptions else []):
                state = sub["state"]
                number = sub["request_no"]
                if state not in ("requested", "approved"):
                    continue
                args = {"request_no": number}
                buttons = (
                    [action("同意", "approve", args), action("拒绝", "deny", args)]
                    if state == "requested"
                    else [action("撤销订阅", "revoke", args, danger=True)]
                )
                label = (
                    sub.get("subscriber_name")
                    or sub.get("subscriber_open_id")
                    or "参会者"
                )
                items.append(
                    {
                        "text": "订阅者：" + escape_md(label) + " · " + STATES[state],
                        "actions": buttons,
                    }
                )
                targets.append(
                    {
                        "id": f"subscription:{number}",
                        "label": label,
                        "meeting_no": session.get("meeting_no"),
                        "arguments": args,
                        "allowed": ["approve", "deny"]
                        if state == "requested"
                        else ["revoke"],
                    }
                )
        return view(
            title, "" if items else "当前没有进行中的会参谋会话。", items=items, actions=actions
        ), {"items": targets, **({"waiting_notice": waiting_notice} if waiting_notice else {})}

    def _subscriptions(self, task):
        rows = self.advisor.my_subscriptions(task["actor"]).get("subscriptions", [])
        items, targets = [], []
        for row in rows:
            if row["state"] not in ("requested", "approved", "denied", "expired", "owner_revoked", "revoked"):
                continue
            args = {"request_no": row["request_no"]}
            items.append(
                {
                    "text": "我订阅的会议：" + meeting_header(row.get("title"), row["meeting_no"])
                    + "\n负责人：" + escape_md(row.get("owner_name") or row.get("owner_open_id") or "未知")
                    + "\n" + STATES[row["state"]],
                    "actions": [
                        action(
                            "撤回申请" if row["state"] == "requested" else "退订",
                            "unsubscribe",
                            args,
                        )
                    ] if row["state"] in ("requested", "approved") else [],
                }
            )
            targets.append(
                {
                    "id": f"subscription:{row['request_no']}",
                    "label": row.get("title", ""),
                    "meeting_no": row.get("meeting_no"),
                    "arguments": args,
                    "allowed": ["unsubscribe"] if row["state"] in ("requested", "approved") else [],
                }
            )
        return view(
            "我的订阅", "" if items else "当前没有待审批或已批准的订阅。", items=items
        ), {"items": targets}

    def _error_view(self, code, extra, *, actor):
        if code == "authorization_required":
            try:
                return self._credentials({"actor": actor})[0]
            except AdvisorApiError:
                return view("授权服务暂时不可用", "请稍后重新打开授权中心。",
                            actions=[action("授权中心", "credentials")])
        return plain("操作未完成", ERRORS.get(code, "操作失败，请刷新状态后重试。"))

    def _binding_mismatch_view(self, payload):
        sid = payload["session_id"]
        source = {"session_id": sid, "source_instance_key": payload["meeting_instance_key"]}
        selected = supervisor_mode.session_header(payload)
        alternatives = payload.get("alternatives", [])
        targets, choices, items = [], [], []
        for other in alternatives:
            args = {**source, "meeting_no": other["meeting_no"],
                    "vc_meeting_id": other["meeting_id"]}
            label = other.get("title") or f"会议 {other['meeting_no']}"
            choice = action("改为服务 " + label, "switch_waiting", args, primary=True)
            choices.append(choice)
            items.append({"text": meeting_header(label, other["meeting_no"]), "actions": [choice]})
            targets.append({"id": "switch:" + sid + ":" + other["meeting_id"],
                            "label": label, "meeting_no": other["meeting_no"],
                            "allowed": ["switch_waiting"], "arguments": args})
        targets.append({"id": "waiting:" + sid, "label": payload["title"],
                        "meeting_no": payload["meeting_no"],
                        "allowed": ["keep_waiting", "cancel_waiting"], "arguments": source})
        actions = [action("继续等待 " + (payload.get("title") or payload["meeting_no"]),
                          "keep_waiting", source),
                   action("取消本次上线", "cancel_waiting", source)]
        labels = "、".join("「" + escape_md(item.get("title") or item["meeting_no"]) + "」"
                           for item in alternatives)
        card = view("会议不一致，尚未开始服务",
            f"你选择上线的是 {selected}，飞书当前查询到你正在参加 {labels}，未查到你在目标会议中。"
            "\n会参谋正在等待确认，尚未开始转录和分析。",
            items=[] if len(choices) == 1 else items,
            actions=choices + actions if len(choices) == 1 else actions)
        card["interaction_snapshot"] = {"items": targets, "waiting_notice": payload}
        return card

    def _waiting_result_view(self, name, result):
        label = supervisor_mode.session_header(result, markdown=False)
        if name == "keep_waiting" and result.get("phase") != "waiting":
            return plain("操作已处理", f"「{label}」当前状态：{PHASES.get(result.get('phase'), '未知')}。")
        if name == "keep_waiting":
            return plain("继续等待入会", f"继续等待你进入「{label}」，确认绑定后开始服务。")
        if name == "cancel_waiting":
            return plain("已取消本次上线", f"已取消「{label}」的本次上线。")
        previous = result.get("previous_session", {})
        prefix = f"已取消「{previous.get('title') or previous.get('meeting_no') or '原会议'}」的本次上线，"
        if result.get("phase") == "running":
            text = prefix + f"开始服务「{label}」。"
        elif result.get("phase") == "waiting":
            text = prefix + f"已改为等待「{label}」，确认绑定后开始服务。"
        else:
            text = f"切换操作已处理。「{label}」当前状态：{PHASES.get(result.get('phase'), '未知')}。"
        return plain("会议切换结果", text)

    def _notification_view(self, kind, payload, actor):
        if kind.startswith('auto_online.'):
            return auto_online.activation_notice(kind, payload)
        if kind == 'authorization.notice' and not payload.get('meeting_no'):
            return view('自动上线需要授权', payload.get('text', ''),
                        actions=[action('授权中心', 'credentials'), action('当前状态', 'status')])
        if kind == "session.binding_mismatch":
            return self._binding_mismatch_view(payload)
        if kind.startswith("operation."):
            name = payload["action"]
            if kind != "operation.succeeded":
                error = payload.get("error", {})
                card = self._error_view(
                    error.get("code", ""), error, actor=actor)
                if name in supervisor_mode.WRITES:
                    arguments = payload.get("arguments", {})
                    target = arguments.get("meeting_no") or arguments.get("session_id", "")
                    card["text"] = "[Supervisor] " + escape_md(target) + "\n" + card["text"]
                if name in WAITING_ACTIONS:
                    source_id = payload.get("arguments", {}).get("session_id")
                    try:
                        source = self.advisor.session_status(source_id)
                    except AdvisorApiError:
                        source = {}
                    if source.get("phase") == "waiting":
                        card["text"] += "\n本次操作未执行，仍为你保留原会议的等待上线。"
                    else:
                        card["text"] += "\n本次操作未执行，请查看当前状态。"
                return card
            result = payload.get("result", {})
            if name == 'set_auto_mode':
                return plain('模式已切换', '当前模式：' + ('自动' if result.get('auto_online') else '手动'))
            if name == 'restart_auto':
                return plain('重新上线成功', '已建立自动会话，请查看客户端连接状态。')
            if name == 'switch_manual_join':
                name = 'join'
            if name in WAITING_ACTIONS:
                return self._waiting_result_view(name, result)
            name = {supervisor_mode.JOIN: "join", supervisor_mode.END: "end"}.get(str(name), str(name))
            text = {
                "join": "已上线，会参谋会话已建立。请确保会参谋客户端已开启；连接状态请查看「当前状态」。",
                "end": "已接收停止请求，收尾完成后会另行通知。",
                "subscribe": "订阅申请已提交，等待会议负责人同意。",
                "approve": "已批准订阅，之后的新回答会发送给对方。",
                "deny": "已拒绝订阅申请。",
                "revoke": "已撤销订阅，对方不再接收新的回答。",
                "unsubscribe": "已取消订阅或撤回待审批申请。",
            }[name]
            if name == "join" and result.get("phase") == "waiting":
                return plain("等待入会", supervisor_mode.session_header(result, markdown=False)
                    + "\n已选择该会议，等待确认入会。请开启会参谋客户端；绑定目标会议后才开始转录和分析。")
            if name == "join" and result.get("phase") != "running":
                text = (
                    "会参谋会话已建立，当前状态："
                    + PHASES.get(result.get("phase"), "状态未知")
                    + "。"
                )
            if name == "unsubscribe" and result.get("state") == "subscriber_cancelled":
                text = "已撤回待审批申请或取消订阅，不再接收新的回答。"
            if name == "subscribe" and result.get("state") == "approved":
                text = "你已订阅该会议，之后的新回答将发送给你。"
            expected = {
                "approve": "approved",
                "deny": "denied",
                "revoke": "owner_revoked",
                "unsubscribe": "subscriber_cancelled",
            }
            if name in expected and result.get("state") != expected[name]:
                text = (
                    "该订阅当前状态："
                    + STATES.get(result.get("state"), "状态未知")
                    + "，本次没有改变已有结果。"
                )
            if name == "end" and result.get("phase") == "ended":
                text = "会参谋已停止。"
            if result.get("is_supervisor_session"):
                text = supervisor_mode.session_header(result, markdown=False) + "\n" + text.replace(
                    "当前状态", "Supervisor 会话")
            return plain("上线成功" if name == "join" else "操作结果", text)
        if kind == "subscription.requested":
            args = {"request_no": payload["request_no"]}
            return view(
                "订阅申请",
                f"{escape_md(payload.get('subscriber_display') or payload['subscriber_open_id'])} "
                f"申请接收「{escape_md(payload['title'])}」（会议号 {payload['meeting_no']}）的会参谋回答。",
                actions=[
                    action("同意", "approve", args),
                    action("拒绝", "deny", args),
                    *navigation(),
                ],
            )
        if kind.startswith("subscription."):
            state = kind.split(".", 1)[1]
            return plain(
                "订阅结果", payload.get("text") or STATES.get(state, "订阅状态已更新")
            )
        labels = {
            "session.paused": "会参谋已暂停",
            "session.running": "会参谋已恢复",
            "session.draining": "会参谋正在停止",
            "session.ended": "会参谋已停止",
        }
        reason = {
            "owner_presence": "负责人离会或回会，服务状态已同步。",
            "meeting_ended": "飞书会议已结束。",
            "idle_timeout": "长时间没有收到音频。",
            "drain_deadline": "收尾达到时限，服务已停止。",
            "manual": "停止请求已生效。",
            "meeting_bound": "已确认目标会议绑定，开始服务。",
            "waiting_expired": "已超过本场日历允许上线的时间窗口，本次等待上线已取消。",
        }
        return plain(
            "会参谋已开始服务" if payload.get("reason") == "meeting_bound" else labels.get(kind, "会参谋通知"),
            supervisor_mode.session_header(payload, markdown=False)
            + "\n"
            + payload.get("text", reason.get(payload.get("reason"), "状态已更新。")),
        )

    def _update_source(self, payload, card):
        context = self.store.operation_context(payload.get("operation_id", ""))
        old = self.store.card(context.get("source_card", ""))
        if not (self.transport is not None and old and old["message_id"]
                and hasattr(self.transport, "update_card")):
            return
        task = {"actor": old["actor"], "scope": old["scope"]}
        previous = json.loads(old["view"])
        _, expected, revision = self.store.context(old["scope"])
        try:
            snapshot = None
            if previous["title"] == "会议列表":
                replacement, snapshot = self._meetings(task, previous.get("query", {}))
            elif previous["title"] == "当前状态":
                replacement, snapshot = self._status(task)
            elif previous["title"] in ("Supervisor 上线", "Supervisor 会话"):
                replacement, snapshot = supervisor_mode.sessions(self, task)
            else:
                replacement = view(card["title"], card["text"])
            identifier = self.store.save_card(old["scope"], old["actor"], replacement)
            self.store.bind_message(identifier, old["message_id"])
            self.transport.update_card(old["message_id"], OutboundMessage.from_view(replacement))
            if snapshot is not None and previous.get("interaction_snapshot") == expected:
                self.store.set_snapshot(old["scope"], revision, snapshot, expected_snapshot=expected)
        except Exception:
            LOG.warning("source card refresh failed; result notification remains authoritative", exc_info=True)

    def poll_once(self):
        if self.transport is None:
            return
        # Existing meeting-model replies retain Markdown and their established outbox contract.
        for row in self.advisor.pending_outbox(limit=self.outbox_limit).get("rows", []):
            payload = row.get("payload") or {}
            if not row.get("recipient_open_id") or not payload.get("text"):
                continue
            with log_context(session_id=row.get("session_id")):
                self._deliver_outbox(row, payload)
        for row in self.advisor.pending_notifications().get("notifications", []):
            with log_context(session_id=row.get("session_id")):
                self._deliver_notification(row)

    def _deliver_outbox(self, row, payload):
        assert self.transport is not None
        text = payload.get("text", "")
        if row.get("kind") == "reply" and row.get("meeting_no"):
            text = (
                supervisor_mode.session_header(row) + "\n\n" + text
            )
        try:
            self.advisor.outbox_result(row["uuid"], "sending")
            with log_context(actor=row["recipient_open_id"]):
                self.transport.send_dm(
                    row["recipient_open_id"],
                    OutboundMessage(
                        text, payload.get("format", "text"), delivery_id=row["uuid"]
                    ),
                )
                LOG.info(
                    "bot delivery: actor=%s kind=%s meeting_no=%s text=%s",
                    row["recipient_open_id"],
                    row.get("kind", ""),
                    row.get("meeting_no", ""),
                    redact_secrets(text),
                )
        except Exception:
            self.advisor.outbox_result(
                row["uuid"], "uncertain", error="delivery_unknown"
            )
        else:
            self.advisor.outbox_result(row["uuid"], "sent")

    def _deliver_notification(self, row):
        actor = row["recipient"]
        payload = json.loads(row["payload"])
        if not self.advisor.notification_result(row["uuid"], "sending").get(
            "claimed"
        ):
            return
        # Draining is almost always followed by the ended notification; showing
        # the transient "stopping" message only confuses users.
        if (row["kind"] in SILENT_NOTIFICATIONS or
                row["kind"] == "session.ended" and payload.get("reason") in
                ("meeting_switch", "waiting_cancelled")
                and actor == payload.get('owner_open_id')):
            self.advisor.notification_result(row["uuid"], "sent")
            return
        if row["kind"] == "session.binding_mismatch":
            try:
                source = self.advisor.session_status(payload["session_id"])
            except AdvisorApiError as exc:
                self.advisor.notification_result(row["uuid"],
                    "pending" if exc.code == "advisor_unreachable" else "sent", error=exc.code)
                return
            if source.get("phase") != "waiting":
                self.advisor.notification_result(row["uuid"], "sent")
                return
        scope = self.store.latest_scope(actor, self.scope(actor))
        _, prior_snapshot, prior_revision = self.store.context(scope)
        card = self._notification_view(row["kind"], payload, actor)
        try:
            mid = self._send(card, actor, scope, delivery_id=row["uuid"])
        except DeliveryRejected:
            self.advisor.notification_result(
                row["uuid"], "pending", error="explicit_rejection"
            )
        except Exception:
            self.advisor.notification_result(
                row["uuid"], "uncertain", error="delivery_unknown"
            )
        else:
            self.advisor.notification_result(row["uuid"], "sent", message_id=mid)
            self._update_source(payload, card)
            self.store.observe_event(scope, row["uuid"], card["title"])
            if card.get("interaction_snapshot"):
                self.store.set_snapshot(scope, prior_revision + 1, card["interaction_snapshot"])
            elif prior_snapshot.get("waiting_notice"):
                source_id = prior_snapshot["waiting_notice"]["session_id"]
                completed = (payload.get("action") in ("switch_waiting", "cancel_waiting")
                             and row["kind"] == "operation.succeeded"
                             and payload.get("arguments", {}).get("session_id") == source_id)
                activated = (row["kind"] in ("session.running", "session.ended")
                             and payload.get("session_id") == source_id)
                if completed or activated:
                    self.store.set_snapshot(scope, prior_revision + 1, {"items": []})

    def _execute_operations(self):
        while not self._stop.is_set():
            try:
                rows = self.advisor.pending_operations().get("operations", [])
                for row in rows:
                    identifier = row["operation_id"]
                    with self._operations_lock:
                        if identifier in self._operations or len(self._operations) >= 4:
                            continue
                        self._operations.add(identifier)

                    def execute(op=identifier):
                        try:
                            self.advisor.execute_operation(op)
                        except Exception:
                            LOG.warning(
                                "operation execution interrupted; durable job will resume"
                            )
                        finally:
                            with self._operations_lock:
                                self._operations.discard(op)

                    thread = threading.Thread(
                        target=execute, name="bot-operation", daemon=True
                    )
                    thread.start()
            except Exception:
                LOG.warning("operation queue unavailable")
            self._stop.wait(self.poll_interval)

    def start_polling(self):
        if self._threads:
            return
        self._stop.clear()

        def tasks():
            while not self._stop.is_set():
                if not self.process_once():
                    self._stop.wait(0.05)

        def notifications():
            while not self._stop.is_set():
                try:
                    self.poll_once()
                except Exception:
                    LOG.warning("notification poll interrupted")
                self._stop.wait(self.poll_interval)

        for target in (tasks, tasks, notifications, self._execute_operations):
            thread = threading.Thread(target=target, daemon=True)
            self._threads.append(thread)
            thread.start()

    def stop_polling(self, timeout=65):
        self._stop.set()
        deadline = time.monotonic() + timeout
        for thread in self._threads:
            thread.join(max(0, deadline - time.monotonic()))
        self._threads = []
