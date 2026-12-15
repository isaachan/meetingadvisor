"""Direct LLM API -> grouped card -> callback -> durable advisor event -> restart."""

import json
from pathlib import Path
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import request

from test_bed import TestBed, message_title, wait_until
from bot.advisor_client import AdvisorClient
from bot.model import DirectModel
from bot.render import render
from bot.runtime import DialogueStore
from bot.service import BotService


class BotDialogueIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.route = {"action": "meetings", "reply": "查看近期会议。"}
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                owner.requests.append(
                    json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                )
                body = json.dumps(
                    {
                        "choices": [
                            {
                                "message": {
                                    "tool_calls": [
                                        {
                                            "function": {
                                                "name": "route_bot",
                                                "arguments": json.dumps(owner.route),
                                            }
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.bed = TestBed(fast=True).start()
        self.addCleanup(self.bed.stop)
        self.bed.service.stop_polling()
        self.bed.service.store.close()
        self.database = Path(self.bed.tmp) / "bot" / "dialogue.sqlite3"
        self.restart_bot()

    def restart_bot(self):
        model = DirectModel(
            f"http://127.0.0.1:{self.server.server_port}/v1",
            "direct-fixture",
            "test-key",
            opener=request.build_opener(request.ProxyHandler({})),
        )
        self.bed.service = BotService(
            AdvisorClient(f"http://127.0.0.1:{self.bed.ports['api']}"),
            self.bed.bus,
            model=model,
            store=DialogueStore(self.database),
            poll_interval=0.05,
        )
        self.bed.service.start_polling()

    def wait_card(self, title, *, after=0):
        def match():
            return any(
                actor == "ou_A" and message_title(m) == title
                for actor, m in self.bed.bus.dms[after:]
            )

        self.assertTrue(wait_until(match, timeout=10), self.bed.bus.dms_to("ou_A"))
        return next(
            m
            for actor, m in self.bed.bus.dms[after:]
            if actor == "ou_A" and message_title(m) == title
        )

    def test_single_card_buttons_and_context_survive_bot_restart(self):
        bed = self.bed
        bed.authorize("ou_A")
        card = bed.bus.user_says(bed.service, "ou_A", "帮我看看接下来的会议")
        rendered = render(card)
        self.assertEqual(rendered.content["schema"], "2.0")
        self.assertEqual(len(card.view["items"]), 1)
        button = card.view["items"][0]["actions"][0]
        bed.service.handle_card("ou_A", button["value"], "click-one")
        bed.service.handle_card("ou_A", button["value"], "click-two")
        self.wait_card("上线成功")
        self.assertEqual(len(self.requests), 1, "buttons must not invoke the model")
        self.assertEqual(len(bed.advisor_db_read("SELECT session_id FROM sessions")), 1)
        self.assertEqual(
            len(bed.advisor_db_read("SELECT operation_id FROM bot_operations")), 1
        )
        bed.service.stop_polling()
        bed.service.store.close()
        self.restart_bot()
        self.route = {"action": "status", "reply": "查看当前状态。"}
        bed.bus.user_says(bed.service, "ou_A", "刚才那场现在怎么样了")
        self.assertIn(
            "帮我看看接下来的会议",
            json.dumps(self.requests[-1]["messages"], ensure_ascii=False),
        )
        self.assertNotIn("test-key", json.dumps(self.requests[-1]))

    def test_A_B_C_D_flow_checks_both_required_credentials_without_replaying_join(self):
        bed = self.bed
        bed.auto_personal_tokens = False
        self.route = {"action": "join", "reply": "", "meeting_ref": "123456789"}
        a = bed.bus.user_says(bed.service, "ou_A", "请开启 123456789 的会参谋")
        self.assertEqual([x["label"] for x in a.view["actions"]], ["开通会参谋"])
        self.assertEqual(self.requests, [])
        bed.service.handle_card("ou_A", a.view["actions"][0]["value"], "open-center")
        b = self.wait_card("授权中心")
        self.assertEqual([x["text"] for x in b.view["items"]], ["🔴"] * 3)
        bed.authorize("ou_A")
        after = len(bed.bus.dms)
        bed.service.handle_card("ou_A", b.view["actions"][0]["value"], "continue-missing-jira")
        b2 = self.wait_card("授权中心", after=after)
        self.assertEqual([x["text"] for x in b2.view["items"]], ["🟢", "🔴", "🔴"])
        bed.token_submit("ou_A", "jira", "stub-jira-token")
        bed.service.stop_polling(); bed.service.store.close(); self.restart_bot()
        after = len(bed.bus.dms)
        bed.service.handle_card("ou_A", b2.view["actions"][0]["value"], "continue-ready")
        d = self.wait_card("你好，我是会参谋", after=after)
        self.assertEqual([x["label"] for x in d.view["actions"]], ["会议列表", "当前状态", "授权中心"])
        self.assertEqual(bed.advisor_db_read("SELECT session_id FROM sessions"), [])
        self.assertEqual(self.requests, [])
        result = bed.bus.user_says(bed.service, "ou_A", "请开启 123456789 的会参谋")
        self.assertIn("已上线", result)
        self.assertEqual(len(self.requests), 1)

    def test_queued_operation_and_notification_survive_bot_downtime(self):
        bed = self.bed
        bed.authorize("ou_A")
        bed.service.stop_polling()
        bed.service.store.close()
        client = AdvisorClient(f"http://127.0.0.1:{bed.ports['api']}")
        client.enqueue_operation(
            "queued-while-down", "ou_A", "join", {"meeting_no": "123456789"}
        )
        self.restart_bot()
        self.wait_card("上线成功")
        self.assertEqual(len(self.requests), 0)
        self.assertEqual(
            bed.advisor_db_read(
                "SELECT state FROM bot_operations WHERE operation_id='queued-while-down'"
            )[0][0],
            "succeeded",
        )
        self.assertTrue(
            wait_until(
                lambda: bool(
                    bed.advisor_db_read(
                        "SELECT uuid FROM bot_notifications WHERE state='sent'"
                    )
                ),
                timeout=5,
            )
        )

    def test_E_approval_and_subscriber_status_use_live_advisor_data(self):
        bed = self.bed
        bed.authorize("ou_A"); bed.authorize("ou_B")
        self.route = {"action": "join", "reply": "", "meeting_ref": "123456789"}
        self.assertIn("已上线", bed.bus.user_says(bed.service, "ou_A", "上线 123456789"))
        self.route = {"action": "subscribe", "reply": "", "meeting_ref": "123456789"}
        self.assertIn("订阅申请", bed.bus.user_says(bed.service, "ou_B", "订阅 123456789"))
        before = len(self.requests)
        owner = bed.bus.user_says(bed.service, "ou_A", "状态")
        self.assertEqual(owner.view["title"], "当前状态")
        pending = next(i for i in owner.view["items"] if "待审批" in i["text"])
        self.assertIn("用户", pending["text"])
        approve = next(a for a in pending["actions"] if a["action"] == "approve")
        after = len(bed.bus.dms)
        bed.service.handle_card("ou_A", approve["value"], "approve-from-E")
        self.wait_card("操作结果", after=after)
        subscriber = bed.bus.user_says(bed.service, "ou_B", "状态")
        item = subscriber.view["items"][0]
        self.assertIn("负责人：用户", item["text"])
        self.assertIn("已订阅", item["text"])
        self.assertEqual(item["actions"][0]["label"], "退订")
        self.assertEqual(len(self.requests), before, "current-state and approvals bypass the model")
        bed.service.handle_menu("ou_B", "status", "summon-E")
        self.assertTrue(wait_until(lambda: any(actor == "ou_B" and getattr(m, "view", None)
            and m.view["title"] == "当前状态" for actor, m in bed.bus.dms)))

    def test_stop_button_on_joined_meeting_card(self):
        bed = self.bed
        bed.authorize("ou_A")
        self.route = {"action": "meetings", "reply": "查看近期会议。"}
        card = bed.bus.user_says(bed.service, "ou_A", "帮我看看接下来的会议")
        self.assertEqual(card.view["items"][0]["actions"][0]["label"], "上线")
        bed.service.handle_card(
            "ou_A", card.view["items"][0]["actions"][0]["value"], "join-click"
        )
        self.wait_card("上线成功")

        self.route = {"action": "meetings", "reply": "查看近期会议。"}
        card = bed.bus.user_says(bed.service, "ou_A", "会议列表")
        item = card.view["items"][0]
        self.assertIn("会参谋：进行中", item["text"])
        self.assertEqual([a["label"] for a in item["actions"]], ["下线"])
        stop = item["actions"][0]
        bed.service.handle_card("ou_A", stop["value"], "stop-click")
        self.wait_card("操作结果")
        phase = bed.advisor_db_read("SELECT phase FROM sessions")[0][0]
        self.assertIn(phase, ("draining", "ended"))
        # 来源卡片随结果原地更新：上线后补「停止会参谋」，停止后恢复「上线」。
        self.assertTrue(wait_until(lambda: len(bed.bus.updates) >= 2), bed.bus.updates)
        joined = bed.bus.updates[0][1].view["items"][0]
        self.assertIn("会参谋：进行中", joined["text"])
        self.assertEqual([a["label"] for a in joined["actions"]], ["下线"])
        stopped = bed.bus.updates[-1][1].view["items"][0]
        self.assertIn([a["label"] for a in stopped["actions"]], [[], ["上线"]])
        self.assertTrue(wait_until(lambda: bed.service.advisor.session_status(
            bed.advisor_db_read("SELECT session_id FROM sessions")[0][0])["phase"] == "ended"))
        refreshed = bed.bus.user_says(bed.service, "ou_A", "会议列表")
        self.assertEqual(refreshed.view["items"][0]["actions"][0]["label"], "上线")

    def test_supervisor_authorization_resume_and_normal_fanout_stay_separate(self):
        from contextlib import ExitStack
        from bot.advisor_client import AdvisorApiError

        bed = self.bed
        client = bed.service.advisor
        client._call('POST', '/admin/supervisors', {'login_name': 'ou_A', 'enabled': True},
                     idempotency_key='grant-mode-owner')
        self.route = {'action': 'supervisor_join', 'reply': '', 'meeting_ref': '123456789'}
        bed.authorize('ou_B')
        rejected = bed.bus.user_says(bed.service, 'ou_B', '以 supervisor 身份上线 123456789')
        self.assertIn('尚未获授权', str(rejected))
        a = bed.bus.user_says(bed.service, 'ou_A', '以 supervisor 身份上线 123456789')
        self.assertEqual([x['label'] for x in a.view['actions']], ['开通会参谋'])
        bed.authorize('ou_A')
        created_notice = bed.bus.user_says(bed.service, 'ou_A', '以 supervisor 身份上线 123456789')
        self.assertIn('Supervisor', str(created_notice))
        client = bed.service.advisor
        special = client.list_supervisor_sessions('ou_A')['sessions'][0]
        self.assertTrue(special['is_supervisor_session'])
        self.assertEqual(client.list_sessions('ou_A')['sessions'], [])
        self.assertEqual(bed.advisor_db_read('SELECT COUNT(*) FROM sessions')[0][0], 1)

        self.route = {'action': 'join', 'reply': '', 'meeting_ref': '123456789'}
        normal_notice = bed.bus.user_says(bed.service, 'ou_A', '正常上线会议 123456789')
        self.assertIn('已上线', str(normal_notice))
        normal = client.list_sessions('ou_A')['sessions'][0]
        self.assertFalse(normal['is_supervisor_session'])
        self.assertNotEqual(normal['session_id'], special['session_id'])
        request_result = client.create_subscription('ou_B', '123456789', message_id='normal-sub')
        self.assertEqual(request_result['session_id'], normal['session_id'])
        client.decide_subscription(request_result['request_no'], 'ou_A', 'approve', message_id='normal-approval')
        with self.assertRaises(AdvisorApiError) as caught:
            client._call('POST', '/subscription-requests', {'subscriber_open_id': 'ou_B',
                'meeting_no': '123456789', 'session_id': special['session_id']},
                idempotency_key='cannot-subscribe-special')
        self.assertEqual(caught.exception.code, 'subscription_not_supported')
        self.assertEqual(bed.advisor_db_read('SELECT COUNT(*) FROM subscriptions')[0][0], 1)

        gui_token = bed.gui_device_token('ou_A')
        opener = request.build_opener(request.ProxyHandler({}))
        req = request.Request(f'http://127.0.0.1:{bed.ports["api"]}/gui/sessions',
                              headers={'Authorization': 'Bearer ' + gui_token})
        with opener.open(req, timeout=10) as response:
            sessions = json.loads(response.read())['sessions']
        b_start = len(bed.bus.dms)
        with ExitStack() as stack:
            streams = []
            for session in sessions:
                args = session['recorder_command_args']
                ws = stack.enter_context(bed.ingest_connect(session['session_id'], args['token']))
                bed.ingest_start(ws, session['session_id'], args['token'], event=args['event'])
                streams.append(ws)
            for sequence in range(1, 13):
                for ws in streams:
                    bed.ingest_frame(ws, sequence)
            for ws in streams:
                self.assertGreaterEqual(bed.drain_acks(ws, 10), 10)
            self.assertTrue(wait_until(lambda: bed.advisor_db_read(
                "SELECT COUNT(DISTINCT session_id) FROM outbox WHERE kind='reply'")[0][0] == 2,
                timeout=20), 'both modes should produce independent replies')
        recipients = bed.advisor_db_read(
            "SELECT DISTINCT s.is_supervisor_session,o.recipient_id FROM outbox o "
            "JOIN sessions s ON s.session_id=o.session_id WHERE o.kind='reply' AND o.channel='im'")
        self.assertIn((False, 'ou_B'), recipients)
        self.assertEqual({recipient for mode, recipient in recipients if mode}, {'ou_A'})
        self.assertTrue(all('Supervisor' not in str(message)
                            for actor, message in bed.bus.dms[b_start:] if actor == 'ou_B'))
        with self.assertRaises(AdvisorApiError) as caught:
            client.end_session(special['session_id'], 'ou_B')
        self.assertEqual(caught.exception.code, 'not_owner')
        self.route = {'action': 'supervisor_end', 'reply': '', 'meeting_ref': '123456789'}
        ended_notice = bed.bus.user_says(bed.service, 'ou_A', '结束 supervisor 会参谋 123456789')
        self.assertIn('Supervisor', str(ended_notice))
        self.assertTrue(wait_until(lambda: client.session_status(special['session_id'])['phase'] == 'ended'))
        self.assertEqual(client.session_status(normal['session_id'])['phase'], 'running')
        self.assertEqual(client._call('GET', '/public-stats')['meetings'], 0)
        client.end_session(normal['session_id'], 'ou_A', message_id='normal-end')
        self.assertTrue(wait_until(lambda: client.session_status(normal['session_id'])['phase'] == 'ended'))
        before = client._call('GET', '/public-stats')
        self.assertEqual(before['meetings'], 1)
        client._call('POST', '/admin/supervisors', {'login_name': 'ou_A', 'enabled': False},
                     idempotency_key='revoke-mode-owner')
        after = client._call('GET', '/public-stats')
        for field in ('meetings', 'minutes', 'suggestions'):
            self.assertEqual(after[field], before[field])
