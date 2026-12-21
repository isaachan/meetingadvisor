"""Dialogue, item-level card controls, reliable notifications and context races."""

import json
import threading
import unittest

from bot.advisor_client import AdvisorApiError
from bot.cards import plain
from bot.commands import CommandError, parse_meeting_reference
from bot.model import Intent, ModelUnavailable
from bot.runtime import DialogueStore
from bot.service import BotService


class FakeTransport:
    def __init__(self):
        self.replies = []
        self.dms = []
        self.updates = []

    def send_reply(self, identifier, message):
        self.replies.append((identifier, message))
        return "reply-" + str(len(self.replies))

    def send_dm(self, actor, message):
        self.dms.append((actor, message))
        return "dm-" + str(len(self.dms))

    def update_card(self, identifier, message):
        self.updates.append((identifier, message))


class FakeModel:
    model = "fake-direct"
    prompt_version = "test-v1"

    def __init__(self, intent):
        self.intent = intent
        self.calls = []

    def plan(self, text, history, snapshot, **kwargs):
        self.calls.append((text, history, snapshot))
        outcome = self.intent
        if isinstance(outcome, list):
            outcome = outcome.pop(0) if len(outcome) > 1 else outcome[0]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeAdvisor:
    def __init__(self):
        self.calls = []
        self.notifications = []
        self.claimed = set()
        self.error = None
        self.configured = {"feishu": True, "jira": True, "nsdp": False}
        self.center_number = 0
        self.auto = None
        self.sessions = [
            {
                "session_id": "s-one",
                "title": "周会",
                "meeting_no": "123456789",
                "phase": "running",
            }
        ]
        self.meetings = [
            {
                "meeting_no": str(123456789 + i),
                "title": "会议" + str(i),
                "instance_key": "occurrence-" + str(i),
                "start_ts": 1000 + i * 3600,
                "end_ts": 4600 + i * 3600,
                "is_organizer": True,
                "in_progress": False,
            }
            for i in range(7)
        ]

    def list_meetings(self, actor):
        if self.error:
            raise self.error
        return {"meetings": self.meetings, 'auto_online': bool(self.auto and self.auto['auto_online'])}

    def list_supervisor_meetings(self, actor):
        return self.list_meetings(actor)

    def auto_status(self, actor):
        return self.auto or {'auto_online': False, 'can_change_mode': not self.sessions,
                             'reason': 'manual_mode', 'sessions': [], 'meetings': []}

    def credential_status(self, actor):
        if self.error and self.error.code == "auth_unavailable":
            raise self.error
        return dict(self.configured)

    def authorization_center(self, actor):
        if self.error:
            raise self.error
        self.center_number += 1
        return {"configured": dict(self.configured),
                "authorize_url": f"https://auth.example/authorize?state={actor}-{self.center_number}",
                "jira_manage_url": f"http://meetingadvisor-admin.nioint.com/credentials/manage?state={actor}-jira-{self.center_number}&provider=jira",
                "nsdp_manage_url": f"http://meetingadvisor-admin.nioint.com/credentials/manage?state={actor}-nsdp-{self.center_number}&provider=nsdp"}

    def list_sessions(self, actor):
        return {"sessions": self.sessions}

    def session_status(self, identifier):
        return {
            "phase": "running",
            "sources": [],
            "subscriptions": [
                {"request_no": 7, "state": "requested", "subscriber_open_id": "ou_B"}
            ],
        }

    def my_subscriptions(self, actor):
        return {
            "subscriptions": [
                {
                    "request_no": 8,
                    "state": "approved",
                    "meeting_no": "123456789",
                    "title": "周会",
                }
            ]
        }

    def enqueue_operation(self, identifier, actor, name, args):
        self.calls.append((identifier, actor, name, args))
        return {"state": "pending"}

    def pending_outbox(self, **kwargs):
        return {"rows": []}

    def pending_notifications(self):
        return {"notifications": self.notifications}

    def notification_result(self, identifier, state, **kwargs):
        if state == "sending":
            if identifier in self.claimed:
                return {"claimed": False}
            self.claimed.add(identifier)
        return {"claimed": True}


class BotServiceTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.store = DialogueStore(clock=lambda: self.now)
        self.addCleanup(self.store.close)
        self.model = FakeModel(Intent("meetings"))
        self.transport = FakeTransport()
        self.advisor = FakeAdvisor()
        self.bot = BotService(
            self.advisor,
            self.transport,
            store=self.store,
            model=self.model,
            clock=lambda: self.now,
        )
        self.bot.MODEL_RETRY_DELAY = 0
        self.counter = 0

    def say(self, text="自然语言", actor="ou_A"):
        self.counter += 1
        self.bot.handle_message(actor, text, "message-" + str(self.counter))
        self.assertTrue(self.bot.process_once())
        return self.transport.replies[-1][1]

    def click(self, item, actor="ou_A", event="event-one"):
        return self.bot.handle_card(actor, item["value"], event)

    def test_one_card_with_per_item_join_buttons_and_pagination(self):
        message = self.say()
        self.assertEqual(len(self.transport.replies), 1)
        self.assertEqual(len(message.view["items"]), 5)
        self.assertTrue(
            all(item["actions"][0]["label"] == "上线" for item in message.view["items"])
        )
        next_button = next(a for a in message.view["actions"] if a["label"] == "下一页")
        self.click(next_button)
        self.bot.process_once()
        self.assertEqual(len(self.transport.dms[-1][1].view["items"]), 2)
        self.assertEqual(
            self.store.context(self.bot.scope("ou_A"))[1]["items"][0]["id"],
            "occurrence-5",
        )

    def test_non_organizer_active_meeting_shows_only_subscribe(self):
        self.advisor.meetings[0]["is_organizer"] = False
        self.advisor.meetings[0]["advisor_phase"] = "running"
        message = self.say()
        item = message.view["items"][0]
        self.assertEqual([a["label"] for a in item["actions"]], ["订阅"])
        self.assertIn("会参谋：进行中", item["text"])
        self.assertEqual(
            item["actions"][0]["arguments"],
            {"meeting_no": "123456789", "instance_key": "occurrence-0"},
        )
        snapshot = self.store.context(self.bot.scope("ou_A"))[1]
        self.assertEqual(snapshot["items"][0]["allowed"], ["subscribe"])

    def test_non_organizer_meeting_without_advisor_session_hides_subscribe(self):
        for phase, note in ((None, "会参谋：未上线"), ("draining", "会参谋：正在停止")):
            with self.subTest(phase=phase):
                self.advisor.meetings[0]["is_organizer"] = False
                self.advisor.meetings[0]["advisor_phase"] = phase
                item = self.say().view["items"][0]
                self.assertEqual(item["actions"], [])
                self.assertIn(note, item["text"])
                snapshot = self.store.context(self.bot.scope("ou_A"))[1]
                self.assertEqual(snapshot["items"][0]["allowed"], [])

    def test_non_organizer_meeting_without_advisor_phase_keeps_subscribe(self):
        self.advisor.meetings[0]["is_organizer"] = False
        self.advisor.meetings[0].pop("advisor_phase", None)
        item = self.say().view["items"][0]
        self.assertEqual([a["label"] for a in item["actions"]], ["订阅"])

    def test_meeting_title_whitespace_is_normalized_before_bold_and_escaping(self):
        from bot.render import render
        cases = [
            (" NT3 DPM weekly Meeting", "NT3 DPM weekly Meeting"),
            ("\u3000NT3 DPM weekly Meeting\u00a0", "NT3 DPM weekly Meeting"),
            ("\tNT3\nDPM  weekly Meeting\r\n", "NT3 DPM weekly Meeting"),
            (" Q3 *预算* [草案] ", r"Q3 \*预算\* \[草案\]"),
            ("   ", "会议 123456789"),
        ]
        for original, expected in cases:
            with self.subTest(title=original):
                self.advisor.meetings[0]["title"] = original
                card = self.say()
                rendered = render(card)
                row = next(e for e in rendered.content["body"]["elements"] if e["tag"] == "column_set")
                text = row["columns"][0]["elements"][0]["content"]
                self.assertEqual(text.splitlines()[0], "**" + expected + "**")
                self.assertEqual(self.advisor.meetings[0]["title"], original)
                self.assertEqual(card.view["items"][0]["actions"][0]["arguments"],
                                 {"meeting_no": "123456789", "instance_key": "occurrence-0"})

    def test_non_organizer_own_session_shows_only_end(self):
        self.advisor.meetings[0]["is_organizer"] = False
        self.advisor.sessions = [
            {
                "session_id": "s-supervisor",
                "title": "会议0",
                "meeting_no": "123456789",
                "phase": "paused",
                "instance_key": "occurrence-0",
            }
        ]
        message = self.say()
        item = message.view["items"][0]
        self.assertEqual([a["label"] for a in item["actions"]], ["下线"])
        self.assertEqual(
            item["actions"][0]["arguments"], {"session_id": "s-supervisor"}
        )

    def test_non_organizer_can_join_by_explicit_meeting_reference(self):
        self.advisor.meetings[0]["is_organizer"] = False
        self.model.intent = Intent("join", meeting_ref="123456789")
        self.counter += 1
        self.bot.handle_message("ou_A", "上线 123456789", "message-" + str(self.counter))
        self.assertTrue(self.bot.process_once())
        self.assertEqual(self.advisor.calls[-1][2], "join")
        self.assertEqual(self.advisor.calls[-1][3]["meeting_no"], "123456789")

    def test_spaced_meeting_number_is_normalized_before_model_and_dispatch(self):
        self.advisor.meetings[0]["is_organizer"] = False
        for reference in ("123456789", "123 456 789"):
            with self.subTest(reference=reference):
                self.model.intent = Intent("join", meeting_ref=reference)
                self.counter += 1
                self.bot.handle_message(
                    "ou_A", "上线 123 456 789", "message-" + str(self.counter)
                )
                self.assertTrue(self.bot.process_once())
                self.assertEqual(self.model.calls[-1][0], "上线 123456789")
                self.assertEqual(self.advisor.calls[-1][2], "join")
                self.assertEqual(self.advisor.calls[-1][3]["meeting_no"], "123456789")

    def test_button_bypasses_model_uses_bound_occurrence_and_deduplicates(self):
        message = self.say()
        button = message.view["items"][1]["actions"][0]
        self.click(button)
        self.bot.process_once()
        self.click(button, event="another-event")
        self.assertFalse(self.bot.process_once())
        self.assertEqual(len(self.model.calls), 1)
        self.assertEqual(len(self.advisor.calls), 1)
        self.assertEqual(
            self.advisor.calls[0][3],
            {"meeting_no": "123456790", "instance_key": "occurrence-1"},
        )

    def test_foreign_and_expired_buttons_cannot_execute(self):
        message = self.say()
        button = message.view["items"][0]["actions"][0]
        self.assertEqual(self.click(button, actor="ou_B")["type"], "warning")
        self.bot.process_once()
        self.now = 7301
        self.assertEqual(self.click(button, event="expired")["type"], "warning")
        self.bot.process_once()
        self.assertEqual(self.advisor.calls, [])

    def test_reference_to_second_item_uses_displayed_snapshot(self):
        self.say()
        self.model.intent = Intent("join", target_id="occurrence-1")
        self.say("加入第二个")
        self.assertEqual(self.advisor.calls[-1][3]["instance_key"], "occurrence-1")
        self.assertEqual(self.model.calls[-1][2]["items"][1]["id"], "occurrence-1")

    def test_explicit_meeting_number_outranks_a_stale_snapshot_target(self):
        self.say()
        self.model.intent = Intent("join", target_id="occurrence-0", meeting_ref="123456795")
        self.say("上线 123456795")
        self.assertEqual(self.advisor.calls[-1][2:],
                         ("join", {"meeting_no": "123456795", "password": ""}))

    def test_consistent_snapshot_target_disambiguates_the_explicit_number(self):
        self.advisor.meetings[1]["meeting_no"] = "123456789"
        self.say()
        self.model.intent = Intent("join", target_id="occurrence-1", meeting_ref="123456789")
        self.say("上线 123456789 的第二场")
        self.assertEqual(self.advisor.calls[-1][2:],
                         ("join", {"meeting_no": "123456789", "instance_key": "occurrence-1"}))

    def test_end_target_of_another_meeting_yields_to_the_explicit_number(self):
        self.advisor.sessions = [
            {"session_id": "s-live", "title": "会议", "meeting_no": "111111111",
             "phase": "running"},
            {"session_id": "s-other", "title": "会议", "meeting_no": "222222222",
             "phase": "running"},
        ]
        self.model.intent = Intent("status")
        self.say("状态")
        self.model.intent = Intent("end", target_id="s-live", meeting_ref="222222222")
        self.say("结束 222222222")
        self.assertEqual(self.advisor.calls[-1][2:], ("end", {"session_id": "s-other"}))
        self.model.intent = Intent("end", target_id="s-live", meeting_ref="111111111")
        self.say("结束 111111111")
        self.assertEqual(self.advisor.calls[-1][2:], ("end", {"session_id": "s-live"}))

    def test_session_only_target_is_checked_through_the_session_status(self):
        self.advisor.sessions = [
            {"session_id": "s-live", "title": "会议", "meeting_no": "111111111",
             "phase": "running"}
        ]
        self.say()
        scope = self.bot.scope("ou_A")
        revision = self.store.context(scope)[2]
        self.store.set_snapshot(scope, revision, {"items": [
            {"id": "s-live", "arguments": {"session_id": "s-live"}, "allowed": ["end"]}]})
        self.advisor.session_status = lambda identifier: {
            "meeting_no": "111111111", "phase": "running", "sources": [], "subscriptions": []}
        self.model.intent = Intent("end", target_id="s-live", meeting_ref="222222222")
        self.say("结束 222222222")
        self.assertEqual(self.advisor.calls, [])
        self.model.intent = Intent("end", target_id="s-live", meeting_ref="111111111")
        self.say("结束 111111111")
        self.assertEqual(self.advisor.calls[-1][2:], ("end", {"session_id": "s-live"}))

    def test_subscription_target_is_checked_against_the_explicit_number(self):
        self.model.intent = Intent("status")
        self.say("状态")
        self.model.intent = Intent("approve", target_id="subscription:7", meeting_ref="999999999")
        self.assertIn("请选择会议", self.say("同意 999999999 的订阅"))
        self.assertEqual(self.advisor.calls, [])
        self.model.intent = Intent("approve", target_id="subscription:7", meeting_ref="123456789")
        self.say("同意 123456789 的订阅")
        self.assertEqual(self.advisor.calls[-1][2:], ("approve", {"request_no": 7}))

    def test_session_number_lookup_outage_retries_instead_of_guessing(self):
        self.say()
        scope = self.bot.scope("ou_A")
        self.store.set_snapshot(scope, self.store.context(scope)[2], {"items": [
            {"id": "s-live", "arguments": {"session_id": "s-live"}, "allowed": ["end"]}]})

        def offline(identifier):
            raise AdvisorApiError(503, "advisor_unreachable", "down")

        self.advisor.session_status = offline
        self.model.intent = Intent("end", target_id="s-live", meeting_ref="222222222")
        replies = len(self.transport.replies)
        self.bot.handle_message("ou_A", "结束 222222222", "message-outage")
        self.assertTrue(self.bot.process_once())
        self.assertEqual(self.advisor.calls, [])
        self.assertEqual(len(self.transport.replies), replies)
        self.assertEqual(self.store.db.execute(
            "SELECT state FROM tasks WHERE task_id='message-outage'").fetchone()[0], "pending")

    def test_expired_snapshot_and_forged_model_target_show_selection(self):
        self.say()
        self.now = 701
        self.model.intent = Intent("join", target_id="occurrence-1")
        self.say("加入第二个")
        self.assertEqual(self.advisor.calls, [])
        self.assertEqual(len(self.transport.replies[-1][1].view["items"]), 5)

    def test_joined_meeting_shows_stop_and_routes_end_target(self):
        self.advisor.sessions = [
            {
                "session_id": "s-live",
                "title": "会议0",
                "meeting_no": "123456789",
                "phase": "running",
                "instance_key": "occurrence-0",
            }
        ]
        message = self.say()
        joined = message.view["items"][0]
        self.assertIn("会参谋：进行中", joined["text"])
        self.assertEqual([a["label"] for a in joined["actions"]], ["下线"])
        stop = joined["actions"][0]
        self.assertEqual(stop["arguments"], {"session_id": "s-live"})
        self.assertEqual(stop["confirm_title"], "确认停止会参谋")
        self.assertEqual(
            stop["confirm_text"], "将停止会参谋，订阅者不再收到回答。"
        )
        self.model.intent = Intent("end", target_id="occurrence-0")
        self.say("停止第一个")
        self.assertEqual(self.advisor.calls[-1][2], "end")
        self.assertEqual(self.advisor.calls[-1][3], {"session_id": "s-live"})

    def test_draining_joined_meeting_has_no_write_buttons(self):
        self.advisor.sessions = [
            {
                "session_id": "s-drain",
                "title": "会议0",
                "meeting_no": "123456789",
                "phase": "draining",
                "instance_key": "occurrence-0",
            }
        ]
        message = self.say()
        item = message.view["items"][0]
        self.assertIn("会参谋：正在停止", item["text"])
        self.assertEqual(item["actions"], [])
        snapshot = self.store.context(self.bot.scope("ou_A"))[1]
        self.assertEqual(snapshot["items"][0]["allowed"], [])

    def test_join_result_adds_stop_button_to_source_card(self):
        message = self.say()
        button = message.view["items"][0]["actions"][0]
        self.click(button)
        self.bot.process_once()
        self.advisor.notifications = [
            {
                "uuid": "n-join",
                "recipient": "ou_A",
                "kind": "operation.succeeded",
                "payload": json.dumps(
                    {
                        "operation_id": self.advisor.calls[0][0],
                        "action": "join",
                        "arguments": {
                            "meeting_no": "123456789",
                            "instance_key": "occurrence-0",
                        },
                        "result": {"session_id": "s-new", "phase": "running"},
                    }
                ),
            }
        ]
        self.advisor.sessions = [{"session_id": "s-new", "instance_key": "occurrence-0", "phase": "running"}]
        self.bot.poll_once()
        self.assertEqual(len(self.transport.updates), 1)
        item = self.transport.updates[0][1].view["items"][0]
        self.assertIn("会参谋：进行中", item["text"])
        self.assertEqual([a["label"] for a in item["actions"]], ["下线"])
        self.assertEqual(item["actions"][0]["arguments"], {"session_id": "s-new"})

        snapshot = self.store.context(self.bot.scope("ou_A"))[1]
        self.assertEqual(snapshot["items"][0]["allowed"], ["end"])

    def test_end_result_restores_join_button_on_source_card(self):
        self.advisor.sessions = [
            {
                "session_id": "s-live",
                "title": "会议0",
                "meeting_no": "123456789",
                "phase": "running",
                "instance_key": "occurrence-0",
            }
        ]
        message = self.say()
        stop = message.view["items"][0]["actions"][0]
        self.click(stop)
        self.bot.process_once()
        self.advisor.notifications = [
            {
                "uuid": "n-end",
                "recipient": "ou_A",
                "kind": "operation.succeeded",
                "payload": json.dumps(
                    {
                        "operation_id": self.advisor.calls[0][0],
                        "action": "end",
                        "arguments": {"session_id": "s-live"},
                        "result": {"session_id": "s-live", "phase": "draining"},
                    }
                ),
            }
        ]
        self.advisor.sessions = []
        self.bot.poll_once()
        item = self.transport.updates[-1][1].view["items"][0]
        self.assertEqual([a["label"] for a in item["actions"]], ["上线"])
        self.assertEqual(
            item["actions"][0]["arguments"],
            {"meeting_no": "123456789", "instance_key": "occurrence-0"},
        )

    def test_status_card_stop_button_uses_shared_confirm_copy(self):
        self.model.intent = Intent("status")
        message = self.say("现在怎么样")
        stop = message.view["items"][0]["actions"][0]
        self.assertEqual(stop["label"], "停止会参谋")
        self.assertEqual(stop["confirm_title"], "确认停止会参谋")
        self.assertEqual(
            stop["confirm_text"], "将停止会参谋，订阅者不再收到回答。"
        )

    def test_explicit_reference_must_be_present_in_current_message(self):
        self.model.intent = Intent("join", meeting_ref="123456789")
        self.say("加入刚才那个")
        self.assertFalse(self.advisor.calls)
        self.say("帮我开启 123456789")
        self.assertEqual(self.advisor.calls[-1][3]["meeting_no"], "123456789")

    def test_navigation_has_only_the_three_home_entries(self):
        from bot.cards import navigation
        self.assertEqual([a["label"] for a in navigation()], ["会议列表", "当前状态", "授权中心"])

    def test_natural_language_credentials_returns_authorization_center(self):
        self.model.intent = Intent("credentials")
        card = self.say("更新凭据")
        self.assertEqual(card.view["title"], "授权中心")
        self.assertEqual([i["actions"][0]["label"] for i in card.view["items"]],
                         ["开通飞书", "开通 Jira", "开通 NSDP"])
        self.assertEqual([i["text"] for i in card.view["items"]], ["🟢", "🟢", "🔴"])
        links = [i["actions"][0]["url"] for i in card.view["items"]]
        self.assertIn("/authorize?state=ou_A", links[0])
        self.assertTrue(links[1].endswith("provider=jira"))
        self.assertTrue(links[2].endswith("provider=nsdp"))

    def test_credentials_nav_button_opens_authorization_center(self):
        self.model.intent = Intent("out_of_scope")
        card = self.say("随便说句话")
        button = next(a for a in card.view["actions"] if a["label"] == "授权中心")
        self.click(button)
        self.bot.process_once()
        self.assertEqual(self.transport.dms[-1][1].view["title"], "授权中心")

    def test_credentials_auth_unavailable_is_explained(self):
        self.advisor.error = AdvisorApiError(409, "auth_unavailable", "down")
        self.assertIn("授权服务暂时不可用", str(self.say("更新凭据")))

    def test_calendar_not_found_is_explained(self):
        self.advisor.error = AdvisorApiError(409, "calendar_not_found", "down")
        message = self.say("会议列表")
        self.assertIn("没有找到你的飞书主日历", str(message))

    def test_outside_window_copy_mentions_the_30_minute_window(self):
        message = self.bot._error_view("outside_window", {}, actor="ou_A")
        self.assertIn(
            "请在会议【开始时间前30分钟】内开启会参谋；即时会议请先进入飞书会议。",
            str(message),
        )

    def test_unrelated_input_is_not_answered(self):
        self.model.intent = Intent("out_of_scope", reply="通用问题的答案")
        message = self.say("写个排序算法")
        self.assertNotIn("通用问题的答案", message)
        self.assertTrue(message.view["actions"])

    def test_no_legacy_parser_when_model_unavailable(self):
        self.model.intent = ModelUnavailable("down", reason="timeout")
        with self.assertLogs("bot.service", level="ERROR") as logs:
            message = self.say("上线 123456789")
        self.assertFalse(self.advisor.calls)
        self.assertEqual([a["label"] for a in message.view["actions"]], ["会议列表", "当前状态", "授权中心"])
        self.assertIn("reason=timeout", "\n".join(logs.output))
        self.assertEqual(
            self.store.db.execute(
                "SELECT state, error FROM tasks WHERE task_id='message-1'"
            ).fetchone()[:],
            ("done", "model_unavailable:timeout"),
        )

    def test_transient_model_failure_is_retried_once(self):
        self.model.intent = [
            ModelUnavailable("slow", reason="timeout", transient=True),
            Intent("out_of_scope", reply="你好"),
        ]
        with self.assertLogs("bot.service", level="WARNING") as logs:
            message = self.say("hi")
        self.assertEqual(len(self.model.calls), 2)
        self.assertIn("只需2步，开启会参谋：", str(message))
        self.assertTrue(any("attempt=1" in line for line in logs.output))

    def test_non_transient_model_failure_is_not_retried(self):
        self.model.intent = ModelUnavailable(
            "bad", reason="http", status=401, transient=False
        )
        with self.assertLogs("bot.service", level="WARNING"):
            message = self.say("hi")
        self.assertEqual(len(self.model.calls), 1)
        self.assertIn("只需2步，开启会参谋：", str(message))

    def test_consecutive_transient_failures_stop_after_two_attempts(self):
        self.model.intent = [
            ModelUnavailable("slow", reason="timeout", transient=True),
            ModelUnavailable("slow", reason="timeout", transient=True),
        ]
        with self.assertLogs("bot.service", level="WARNING") as logs:
            message = self.say("hi")
        self.assertEqual(len(self.model.calls), 2)
        self.assertIn("只需2步，开启会参谋：", str(message))
        self.assertEqual(
            sum("bot model call failed" in line for line in logs.output), 2
        )
        self.assertEqual(
            sum("bot model unavailable" in line for line in logs.output), 1
        )

    def test_authorization_failure_opens_fresh_B_without_resuming_original_write(self):
        for error in [{"code": "authorization_required", "authorize_url": "https://old.example"},
                      {"code": "authorization_required", "missing_credentials": [{"provider": "jira"}]}]:
            card = self.bot._notification_view("operation.authorization_required", {
                "action": "join", "arguments": {"meeting_no": "123456789"}, "error": error}, "ou_A")
            self.assertEqual(card["title"], "授权中心")
            self.bot._send(card, "ou_A", self.bot.scope("ou_A"))
            self.counter += 1
            self.click(card["actions"][0], event=f"continue-{self.counter}")
            self.bot.process_once()
            self.assertEqual([a["label"] for a in self.transport.dms[-1][1].view["actions"]],
                             ["会议列表", "当前状态", "授权中心"])
            self.assertEqual(self.advisor.calls, [])

    def test_missing_credentials_show_A_before_model_for_every_text(self):
        for configured in [{"feishu": False, "jira": True, "nsdp": True},
                           {"feishu": True, "jira": False, "nsdp": False},
                           {"feishu": False, "jira": False, "nsdp": False}]:
            self.advisor.configured = configured
            for text in ["随便说话", "状态", "上线 123456789", "授权中心"]:
                card = self.say(text)
                self.assertEqual([a["label"] for a in card.view["actions"]], ["开通会参谋"])
                self.assertIn("下载 MeetingAdvisor 客户端", card.view["text"])
                self.assertIn("Windows 和 macOS", card.view["text"])
                self.assertIn("OAuth", card.view["footer"])
        self.assertEqual(self.model.calls, [])
        self.assertEqual(self.advisor.calls, [])

    def test_home_cards_render_http_download_link_and_steps_only_on_D(self):
        from bot.render import render
        self.model.intent = Intent("out_of_scope")
        for ready in (False, True):
            with self.subTest(ready=ready):
                self.advisor.configured["jira"] = ready
                card = self.say("你好")
                text = render(card).content["body"]["elements"][0]["content"]
                self.assertIn("[下载 MeetingAdvisor 客户端](http://meetingadvisor.nioint.com/#download)", text)
                self.assertIn("使用组织者功能需要 MeetingAdvisor 客户端。", text)
                self.assertNotIn("**", text)
                self.assertNotIn("https://meetingadvisor.nioint.com", text)
                self.assertEqual("只需2步，开启会参谋：" in text, ready)
                self.assertEqual("1. 打开 MeetingAdvisor 客户端；" in text, ready)
                self.assertEqual("2. 在会议列表中选择“上线”。" in text, ready)
                window_note = "请在会议【开始时间前30分钟】内开启会参谋；即时会议请先进入飞书会议。"
                self.assertEqual(window_note in text, ready)
                if ready:
                    self.assertLess(text.index("只需2步"), text.index("使用组织者功能"))
                    self.assertLess(text.index("2. 在会议列表"), text.index(window_note))
                    self.assertLess(text.index("不支持移动设备。"), text.index("[下载"))

    def test_open_B_and_continue_recheck_missing_items_then_reach_D_without_NSdp(self):
        self.advisor.configured = {"feishu": False, "jira": False, "nsdp": False}
        a = self.say("hi")
        self.click(a.view["actions"][0]); self.bot.process_once()
        b = self.transport.dms[-1][1]
        self.assertEqual(b.view["title"], "授权中心")
        self.assertEqual([i["text"] for i in b.view["items"]], ["🔴"] * 3)
        old_url = b.view["items"][0]["actions"][0]["url"]
        self.advisor.configured["feishu"] = True
        self.click(b.view["actions"][0], event="continue-missing"); self.bot.process_once()
        b2 = self.transport.dms[-1][1]
        self.assertEqual([i["text"] for i in b2.view["items"]], ["🟢", "🔴", "🔴"])
        self.assertNotEqual(b2.view["items"][0]["actions"][0]["url"], old_url)
        self.advisor.configured["jira"] = True
        self.click(b2.view["actions"][0], event="continue-ready"); self.bot.process_once()
        d = self.transport.dms[-1][1]
        self.assertEqual([a["label"] for a in d.view["actions"]], ["会议列表", "当前状态", "授权中心"])
        self.assertEqual(self.advisor.calls, [])
        self.assertEqual(self.model.calls, [])

    def test_precise_status_and_navigation_bypass_the_model(self):
        for text, title in [("状态", "当前状态"), ("当前状态", "当前状态"),
                            ("会议列表", "会议列表"), ("授权中心", "授权中心")]:
            self.assertEqual(self.say(text).view["title"], title)
        self.assertEqual(self.model.calls, [])

    def test_E_combines_owned_meetings_approvals_and_subscription(self):
        card = self.say("状态")
        text = "\n".join(i["text"] for i in card.view["items"])
        self.assertIn("我上线的会议", text)
        self.assertIn("订阅者：ou\\_B", text)
        self.assertIn("我订阅的会议", text)
        self.assertIn("已订阅", text)
        names = {a["action"] for i in card.view["items"] for a in i["actions"]}
        self.assertTrue({"end", "approve", "deny", "unsubscribe"} <= names)
        self.assertIn("查询于", card.view["footer"])

    def test_E_approval_button_still_works_after_Jira_disappears(self):
        card = self.say("状态")
        approve = next(a for i in card.view["items"] for a in i["actions"] if a["action"] == "approve")
        self.advisor.configured["jira"] = False
        self.click(approve); self.bot.process_once()
        self.assertEqual(self.advisor.calls[-1][2], "approve")

    def test_menu_summons_fresh_E_after_old_cards_expire_and_model_fails(self):
        old = self.say("状态")
        self.now += 7201
        self.advisor.configured["jira"] = False
        self.model.intent = ModelUnavailable("down")
        for event in ("menu-one", "menu-two"):
            self.bot.handle_menu("ou_A", "status", event, tenant="tenant-one")
            self.assertTrue(self.bot.process_once())
        self.assertEqual(self.transport.dms[-1][1].view["title"], "当前状态")
        self.assertNotEqual(self.transport.dms[-1][1].view["actions"][0]["value"], old.view["actions"][0]["value"])
        self.assertEqual(self.model.calls, [])
        self.assertEqual(self.advisor.calls, [])
        self.bot.handle_menu("ou_A", "status", "menu-two", tenant="tenant-one")
        self.assertFalse(self.bot.process_once())
        self.bot.handle_menu("ou_A", "join", "forged")
        self.assertFalse(self.bot.process_once())

    def test_E_shows_denied_subscription_without_cancel_button_and_has_empty_state(self):
        self.advisor.sessions = []
        self.advisor.my_subscriptions = lambda actor: {"subscriptions": [{
            "request_no": 9, "state": "denied", "title": "评审", "meeting_no": "123456789",
            "owner_name": "李明"}]}
        e = self.say("状态")
        self.assertIn("李明", e.view["items"][0]["text"])
        self.assertIn("未获批准", e.view["items"][0]["text"])
        self.assertEqual(e.view["items"][0]["actions"], [])
        self.advisor.my_subscriptions = lambda actor: {"subscriptions": []}
        e = self.say("状态")
        self.assertEqual(e.view["items"], [])
        self.assertIn("当前没有", e.view["text"])

    def test_opening_B_does_not_put_links_into_model_context(self):
        self.say("授权中心")
        self.say("随便聊聊")
        self.assertNotIn("state=", json.dumps(self.model.calls[-1], ensure_ascii=False))

    def test_B_renders_three_url_buttons_and_one_durable_continue_callback(self):
        from bot.render import render
        b = self.say("授权中心")
        card = render(b)
        encoded = json.dumps(card.content)
        self.assertEqual(card.msg_type, "interactive")
        self.assertEqual(card.content["schema"], "2.0")
        self.assertEqual(encoded.count('"type": "open_url"'), 3)
        self.assertEqual(encoded.count('"type": "callback"'), 1)
        self.assertIn("provider=jira", encoded)
        self.assertIn("provider=nsdp", encoded)
        buttons = self.store.db.execute("SELECT actions FROM cards").fetchall()
        callbacks = json.loads(buttons[-1][0])
        self.assertEqual([a["action"] for a in callbacks.values()], ["onboarding-continue"])

    def test_meeting_list_reflects_approved_or_requested_subscription(self):
        self.advisor.meetings[0]["is_organizer"] = False
        for state, label in [("requested", "撤回申请"), ("approved", "退订")]:
            self.advisor.my_subscriptions = lambda actor: {"subscriptions": [{
                "instance_key": "occurrence-0", "request_no": 9, "state": state}]}
            card = self.say("会议列表")
            button = card.view["items"][0]["actions"][0]
            self.assertEqual(button["label"], label)
            self.assertEqual(button["arguments"], {"request_no": 9})

    def test_notification_claim_prevents_repeated_delivery(self):
        self.advisor.notifications = [
            {
                "uuid": "n",
                "recipient": "ou_A",
                "kind": "session.paused",
                "payload": json.dumps(
                    {
                        "meeting_no": "123456789",
                        "title": "周会",
                        "reason": "owner_presence",
                    }
                ),
            }
        ]
        self.bot.poll_once()
        self.bot.poll_once()
        self.assertEqual(len(self.transport.dms), 1)
        message = self.transport.dms[0][1]
        self.assertIsNone(message.view)
        self.assertTrue(str(message).startswith("会参谋已暂停"))
        self.assertIn("周会（会议号 123456789）", str(message))

    def test_draining_notification_is_consumed_without_display(self):
        self.advisor.notifications = [
            {
                "uuid": "n-drain",
                "recipient": "ou_A",
                "kind": "session.draining",
                "payload": json.dumps(
                    {"meeting_no": "123456789", "title": "周会", "reason": "manual"}
                ),
            }
        ]
        self.bot.poll_once()
        self.bot.poll_once()
        self.assertEqual(self.transport.dms, [])
        self.assertIn("n-drain", self.advisor.claimed)

    def test_status_notifications_are_plain_text(self):
        self.advisor.notifications = [
            {
                "uuid": "n-join",
                "recipient": "ou_A",
                "kind": "operation.succeeded",
                "payload": json.dumps(
                    {"action": "join", "arguments": {}, "result": {"phase": "running"}}
                ),
            },
            {
                "uuid": "n-sub",
                "recipient": "ou_A",
                "kind": "subscription.approved",
                "payload": json.dumps({"text": "你已订阅该会议。"}),
            },
            {
                "uuid": "n-end",
                "recipient": "ou_A",
                "kind": "session.ended",
                "payload": json.dumps({"title": "周会", "meeting_no": "123456789"}),
            },
        ]
        self.bot.poll_once()
        messages = [message for _, message in self.transport.dms]
        self.assertTrue(all(message.view is None for message in messages))
        sent = [str(message) for message in messages]
        self.assertTrue(any(text.startswith("上线成功") for text in sent), sent)
        self.assertTrue(any(text.startswith("订阅结果") for text in sent), sent)
        self.assertTrue(any(text.startswith("会参谋已停止") for text in sent), sent)

    def test_end_notification_during_join_replans_and_enqueues_once(self):
        self.model.intent = Intent("join", meeting_ref="244000333")
        original_plan = self.model.plan

        def plan(*args, **kwargs):
            intent = original_plan(*args, **kwargs)
            if len(self.model.calls) == 1:
                self.bot._deliver_notification({
                    "uuid": "ended-before-join", "recipient": "ou_A",
                    "kind": "session.ended", "payload": json.dumps({
                        "title": "上一场会议", "meeting_no": "244000222"}),
                })
            return intent

        self.model.plan = plan
        self.bot.handle_message("ou_A", "上线 244000333", "next-join")
        self.bot.process_once()
        self.assertEqual(len(self.model.calls), 2)
        self.assertIn("会参谋已停止", str(self.model.calls[1][1]))
        self.assertEqual(len(self.advisor.calls), 1)
        self.assertEqual(self.advisor.calls[0][3]["meeting_no"], "244000333")
        self.assertEqual(self.store.db.execute(
            "SELECT state FROM tasks WHERE task_id='next-join'").fetchone()[0], "done")
        self.assertEqual(self.transport.replies, [])  # join has no transient ack
        self.assertEqual([r[0] for r in self.store.db.execute(
            "SELECT user_text FROM turns WHERE user_text='上线 244000333'")],
            ["上线 244000333"])

    def test_context_retry_uses_new_snapshot_instead_of_old_target(self):
        scope = self.bot.scope("ou_A")
        old = {"id": "old", "allowed": ["join"],
               "arguments": {"meeting_no": "123456789"}}
        new = {"id": "new", "allowed": ["join"],
               "arguments": {"meeting_no": "244000333"}}
        self.bot.handle_message("ou_A", "加入列表中的会议", "refresh-join")
        self.store.set_snapshot(scope, 0, {"items": [old]})
        seen = []

        def plan(text, history, snapshot, **kwargs):
            target = snapshot["items"][0]["id"]
            seen.append(target)
            if len(seen) == 1:
                self.store.observe_event(scope, "updated", "会议列表已更新")
                self.store.set_snapshot(scope, 1, {"items": [new]})
            return Intent("join", target_id=target)

        self.model.plan = plan
        self.bot.process_once()
        self.assertEqual(seen, ["old", "new"])
        self.assertEqual(len(self.advisor.calls), 1)
        self.assertEqual(self.advisor.calls[0][3]["meeting_no"], "244000333")
        self.assertEqual(self.store.context(scope)[1]["items"][0]["id"], "new")

    def test_repeated_context_conflicts_reply_without_executing_or_blocking_scope(self):
        scope = self.bot.scope("ou_A")
        calls = []

        def plan(*args, **kwargs):
            calls.append(1)
            self.store.observe_event(scope, f"update-{len(calls)}", "会议状态更新")
            return Intent("join", meeting_ref="244000333")

        self.model.plan = plan
        self.bot.handle_message("ou_A", "上线 244000333", "unstable-join")
        self.bot.process_once()
        self.assertEqual(len(calls), 3)
        self.assertEqual(self.advisor.calls, [])
        self.assertIn("状态持续变化", str(self.transport.replies[-1][1]))
        self.assertEqual(self.store.db.execute(
            "SELECT state,error FROM tasks WHERE task_id='unstable-join'").fetchone()[:],
            ("done", "context_changed"))
        self.assertIn("当前状态", str(self.say("状态")))

    def test_click_invalidates_model_inflight_result(self):
        message = self.say()
        button = message.view["items"][0]["actions"][0]
        entered = threading.Event()
        release = threading.Event()

        def plan(*args, **kwargs):
            entered.set()
            release.wait(3)
            return Intent("join", target_id="occurrence-1")

        self.model.plan = plan
        self.bot.handle_message("ou_A", "加入第二个", "slow")
        worker = threading.Thread(target=self.bot.process_once)
        worker.start()
        self.assertTrue(entered.wait(1))
        self.click(button)
        release.set()
        worker.join(3)
        self.assertFalse(self.advisor.calls)
        self.bot.process_once()
        self.assertEqual(self.advisor.calls[0][3]["instance_key"], "occurrence-0")

    def test_menu_supersedes_inflight_text_without_retrying_it(self):
        calls = []

        def plan(*args, **kwargs):
            calls.append(1)
            self.bot.handle_menu("ou_A", "status", "new-menu")
            return Intent("join", meeting_ref="244000333")

        self.model.plan = plan
        self.bot.handle_message("ou_A", "上线 244000333", "old-text")
        self.bot.process_once()
        self.assertEqual(calls, [1])
        self.assertEqual(self.advisor.calls, [])
        self.assertEqual(self.store.db.execute(
            "SELECT state FROM tasks WHERE task_id='old-text'").fetchone()[0], "stale")
        self.bot.process_once()
        self.assertIn("当前状态", str(self.transport.dms[-1][1]))

    def test_expired_card_recovery_keeps_tenant_dialogue(self):
        self.bot.handle_message(
            "ou_A", "看看会议", "tenant-message", tenant="tenant-one"
        )
        self.bot.process_once()
        button = self.transport.replies[-1][1].view["items"][0]["actions"][0]
        self.now = 7301
        self.click(button, event="expired-tenant")
        task = self.store.claim()
        self.assertEqual(task["scope"], self.bot.scope("ou_A", "tenant-one"))

    def test_old_queued_text_cannot_join_a_later_occurrence_after_restart(self):
        self.model.intent = Intent("join", meeting_ref="123456789")
        self.bot.handle_message("ou_A", "开启 123456789", "old-queued-message")
        self.now = 701
        self.bot.process_once()
        self.assertEqual(self.model.calls, [])
        self.assertEqual(self.advisor.calls, [])
        self.assertTrue(str(self.transport.replies[-1][1]).startswith("操作已过期"))

    def test_recovered_already_completed_action_does_not_claim_still_processing(self):
        self.model.intent = Intent("join", meeting_ref="123456789")
        self.advisor.enqueue_operation = lambda *args: {"state": "succeeded"}
        message = self.say("开启 123456789")
        self.assertIsNone(message.view)
        self.assertTrue(str(message).startswith("操作已处理"))

    def test_join_does_not_send_a_transient_ack(self):
        self.model.intent = Intent("join", meeting_ref="123456789")
        self.bot.handle_message("ou_A", "上线 123456789", "join-message")
        self.assertTrue(self.bot.process_once())
        self.assertEqual(self.transport.replies, [])
        self.assertEqual(self.advisor.calls[-1][2], "join")

    def test_same_message_deduplicated_and_context_isolated(self):
        self.say("我的会议", "ou_A")
        self.bot.handle_message("ou_A", "重复", "message-1")
        self.assertFalse(self.bot.process_once())
        self.say("另一个人", "ou_B")
        self.assertEqual(self.model.calls[-1][1], [])
        self.assertEqual(self.model.calls[-1][2], {})

    def test_model_reply_remains_markdown(self):
        self.model.intent = Intent(
            "explain", reply="**说明**\n- 等待负责人批准", topic="subscriptions"
        )
        message = self.say("如何订阅")
        self.assertEqual(message.msg_format, "markdown")
        self.assertIn("只需2步，开启会参谋：", message.view["text"])
        self.assertNotIn("**说明**", message.view["text"])

    def test_plain_message_sends_text_and_persists_no_card(self):
        self.bot._send(
            plain("操作已过期", "请刷新后重试。"), "ou_A", self.bot.scope("ou_A")
        )
        message = self.transport.dms[-1][1]
        self.assertEqual(message.msg_format, "text")
        self.assertEqual(str(message), "操作已过期\n请刷新后重试。")
        self.assertEqual(
            self.store.db.execute("SELECT count(*) FROM cards").fetchone()[0], 0
        )


class MeetingReferenceTests(unittest.TestCase):
    def test_validation_retained_without_command_parser(self):
        self.assertEqual(
            parse_meeting_reference("https://vc.feishu.cn/j/012345678?pwd=one"),
            ("012345678", "one"),
        )
        self.assertEqual(parse_meeting_reference("123 456 789"), ("123456789", ""))
        self.assertEqual(
            parse_meeting_reference("https://vc.feishu.cn/j/123 456 789?pwd=one"),
            ("123456789", "one"),
        )
        for bad in (
            "12345",
            "https://evil.example/j/012345678",
            "http://vc.feishu.cn/j/012345678",
        ):
            with self.assertRaises(CommandError):
                parse_meeting_reference(bad)


class NotificationRetryTests(unittest.TestCase):
    setUp = BotServiceTests.setUp

    def test_known_rejection_can_retry_but_unknown_send_stays_uncertain(self):
        from bot.render import DeliveryRejected

        outcomes = []
        original = self.advisor.notification_result

        def ack(identifier, state, **kwargs):
            outcomes.append(state)
            return original(identifier, state, **kwargs)

        self.advisor.notification_result = ack
        self.advisor.notifications = [
            {
                "uuid": "retry-one",
                "recipient": "ou_A",
                "kind": "session.ended",
                "payload": json.dumps({"title": "周会", "meeting_no": "123456789"}),
            }
        ]
        self.transport.send_dm = lambda *a: (_ for _ in ()).throw(DeliveryRejected())
        self.bot.poll_once()
        self.assertEqual(outcomes, ["sending", "pending"])
        outcomes.clear()
        self.advisor.claimed.clear()
        self.transport.send_dm = lambda *a: (_ for _ in ()).throw(TimeoutError())
        self.bot.poll_once()
        self.assertEqual(outcomes, ["sending", "uncertain"])
