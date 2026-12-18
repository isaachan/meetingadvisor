"""Prod log coverage for dialogue, button choices and meeting operations."""

import unittest

from bot.model import Intent
from bot.runtime import DialogueStore
from bot.service import BotService

from test_service import FakeAdvisor, FakeModel, FakeTransport


class BotLogTests(unittest.TestCase):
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

    def test_user_text_and_bot_reply_are_logged_with_actor(self):
        with self.assertLogs("bot.service", level="INFO") as logs:
            self.say("会议列表")
        output = "\n".join(logs.output)
        self.assertIn("bot user message: actor=ou_A kind=text", output)
        self.assertIn("text=会议列表", output)
        self.assertIn("actor=ou_A", output)
        self.assertIn("bot reply: actor=ou_A kind=card", output)
        self.assertIn("title=会议列表", output)

    def test_menu_choice_is_logged(self):
        with self.assertLogs("bot.service", level="INFO") as logs:
            self.bot.handle_menu("ou_A", "status", "menu-one")
        output = "\n".join(logs.output)
        self.assertIn("bot user menu: actor=ou_A event_id=menu-one action=status", output)

    def test_button_choice_is_logged_with_action_and_target(self):
        message = self.say()
        button = message.view["items"][0]["actions"][0]
        with self.assertLogs("bot.service", level="INFO") as logs:
            self.click(button)
        output = "\n".join(logs.output)
        self.assertIn("bot user button: actor=ou_A event_id=event-one action=join", output)
        self.assertIn("meeting_no", output)
        self.assertIn("123456789", output)
        self.assertIn("actor=ou_A", output)

    def test_join_operation_logs_meeting_number_and_title(self):
        button = self.say().view["items"][0]["actions"][0]
        self.click(button)
        with self.assertLogs("bot.service", level="INFO") as logs:
            self.bot.process_once()
        output = "\n".join(logs.output)
        self.assertIn("bot operation: actor=ou_A action=join", output)
        self.assertIn("meeting_no=123456789", output)
        self.assertIn("target=会议0", output)
        self.assertIn("instance_key=occurrence-0", output)

    def test_end_operation_resolves_meeting_from_visible_status_card(self):
        card = self.say("状态")
        button = card.view["items"][0]["actions"][0]
        self.assertEqual(button["action"], "end")
        self.click(button)
        with self.assertLogs("bot.service", level="INFO") as logs:
            self.bot.process_once()
        output = "\n".join(logs.output)
        self.assertIn("bot operation: actor=ou_A action=end", output)
        self.assertIn("meeting_no=123456789", output)
        self.assertIn("target=周会", output)
        self.assertIn("session_id=s-one", output)

    def test_authorization_reply_logs_no_links_or_tokens(self):
        self.advisor.configured = {
            "feishu": False,
            "jira": False,
            "nsdp": False,
        }
        card = self.say("你好")
        with self.assertLogs("bot.service", level="INFO") as logs:
            self.click(card.view["actions"][0], event="open-center")
            self.bot.process_once()
        output = "\n".join(logs.output)
        self.assertIn("title=授权中心", output)
        self.assertNotIn("state=", output)
        self.assertNotIn("authorize?", output)
        self.assertNotIn("manage?", output)

    def test_user_meeting_link_password_is_not_logged(self):
        with self.assertLogs("bot.service", level="INFO") as logs:
            self.bot.handle_message(
                "ou_A",
                "https://vc.feishu.cn/j/123456789?pwd=secret",
                "message-link",
            )
        output = "\n".join(logs.output)
        self.assertIn("pwd=***", output)
        self.assertNotIn("secret", output)

    def test_button_arguments_redact_password(self):
        view = {
            "title": "测试",
            "actions": [
                {
                    "label": "上线",
                    "action": "join",
                    "arguments": {"meeting_no": "123456789", "password": "secret"},
                }
            ],
        }
        self.store.save_card(self.bot.scope("ou_A"), "ou_A", view)
        with self.assertLogs("bot.service", level="INFO") as logs:
            self.bot.handle_card(
                "ou_A", view["actions"][0]["value"], "event-password"
            )
        output = "\n".join(logs.output)
        self.assertNotIn("secret", output)
        self.assertIn("***", output)
        self.assertIn("action=join", output)

    def test_outbox_delivery_is_logged(self):
        self.advisor.outbox_result = lambda *args, **kwargs: {"state": "ok"}
        self.advisor.pending_outbox = lambda **kwargs: {
            "rows": [
                {
                    "uuid": "u1",
                    "recipient_open_id": "ou_B",
                    "session_id": "s-" + "1" * 32,
                    "kind": "reply",
                    "meeting_no": "123456789",
                    "payload": {"text": "建议先确认范围。"},
                }
            ]
        }
        with self.assertLogs("bot.service", level="INFO") as logs:
            self.bot.poll_once()
        output = "\n".join(logs.output)
        self.assertIn("bot delivery: actor=ou_B kind=reply", output)
        self.assertIn("meeting_no=123456789", output)
        self.assertIn("建议先确认范围。", output)
        self.assertIn("actor=ou_B", output)


if __name__ == "__main__":
    unittest.main()
