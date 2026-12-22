import json
import unittest

from bot.auto_online import activation_notice
from bot.model import Intent, validate_intent
from bot.runtime import DialogueStore
from bot.service import BotService
from test_service import FakeAdvisor, FakeModel, FakeTransport


class AutomaticBotTests(unittest.TestCase):
    def setUp(self):
        self.store = DialogueStore(clock=lambda: 100)
        self.addCleanup(self.store.close)
        self.advisor, self.transport = FakeAdvisor(), FakeTransport()
        self.model = FakeModel(Intent('status'))
        self.bot = BotService(self.advisor, self.transport, model=self.model,
                              store=self.store, clock=lambda: 100)

    def enable(self):
        self.advisor.sessions = []
        self.advisor.auto = {'auto_online': True, 'can_change_mode': True,
                            'reason': 'client_offline', 'sessions': [], 'meetings': []}

    def say(self, text):
        self.bot.handle_message('owner', text, 'message-1')
        self.assertTrue(self.bot.process_once())
        return self.transport.replies[-1][1].view if self.transport.replies else None

    def test_mode_instruction_queues_a_durable_operation_without_model(self):
        self.say('开启自动模式')
        self.assertEqual(self.advisor.calls[-1][2:], ('set_auto_mode', {'enabled': True}))
        self.assertEqual(self.model.calls, [])

    def test_auto_join_offers_explicit_manual_switch_without_creating(self):
        self.enable()
        self.model.intent = Intent('join', meeting_ref='123456789')
        card = self.say('入会 123456789')
        self.assertEqual(self.advisor.calls, [])
        self.assertEqual(card['actions'][0]['action'], 'switch_manual_join')

    def test_active_auto_join_cannot_offer_mode_change(self):
        self.enable()
        self.advisor.auto['can_change_mode'] = False
        self.model.intent = Intent('join', meeting_ref='123456789')
        card = self.say('入会 123456789')
        self.assertNotIn('switch_manual_join', str(card))
        self.assertEqual(self.advisor.calls, [])

    def test_supervisor_is_rejected_in_automatic_mode(self):
        self.enable()
        for name in ('supervisor_join', 'supervisor_status', 'supervisor_end', 'supervisor_meetings'):
            card, _ = self.bot._dispatch({'actor': 'owner'}, name, {})
            self.assertIn('仅支持手动', card['title'])
        self.assertEqual(self.advisor.calls, [])

    def test_auto_list_explains_reason_and_only_offers_restart(self):
        self.enable()
        self.advisor.meetings[0].update(can_restart=True, vc_meeting_id='vc-1',
                                       start_ts=10, end_ts=200,
                                       auto_reason='auto_already_activated')
        card, _ = self.bot._meetings({'actor': 'owner'}, {})
        self.assertEqual([a['action'] for a in card['items'][0]['actions']], ['restart_auto'])
        self.assertIn('本场已结束自动会话', card['items'][0]['text'])
        self.assertNotIn('join', [a['action'] for i in card['items'] for a in i['actions']])

    def test_auto_list_does_not_borrow_reason_for_upcoming_meeting(self):
        self.enable()
        self.advisor.meetings[0].update(auto_reason='not_organizer')
        card, _ = self.bot._meetings({'actor': 'owner'}, {})
        text = card['items'][0]['text']
        self.assertIn('自动模式：会议还未开始，开始后将自动上线', text)
        self.assertNotIn('未确认你是本场会议的组织者', text)

    def test_auto_list_shows_reason_only_while_meeting_is_in_progress(self):
        self.enable()
        self.advisor.meetings[0].update(start_ts=10, end_ts=200, auto_reason='not_organizer')
        card, _ = self.bot._meetings({'actor': 'owner'}, {})
        self.assertIn('自动模式：未确认你是本场会议的组织者', card['items'][0]['text'])

    def test_auto_list_omits_reason_for_ended_meeting(self):
        self.enable()
        self.advisor.meetings[0].update(start_ts=10, end_ts=50, auto_reason='not_organizer')
        card, _ = self.bot._meetings({'actor': 'owner'}, {})
        self.assertNotIn('自动模式', card['items'][0]['text'])

    def test_status_and_notices_include_reasons_and_stop_consequence(self):
        self.enable()
        card = self.say('状态')
        self.assertIn('客户端离线', card['text'])
        notice = activation_notice('auto_online.created', {'session_id': 's-1',
            'title': 'test', 'meeting_no': '123456789'})
        self.assertIn('客户端连接后', notice['text'])
        self.assertIn('本场不会再自动上线', notice['actions'][0]['confirm_text'])
        auth = self.bot._notification_view('authorization.notice',
            {'text': '授权链接：https://auth.test'}, 'owner')
        self.assertIn('https://auth.test', auth['text'])
        self.assertNotIn('会议号', auth['text'])

    def test_model_accepts_mode_and_restart_intents(self):
        for name in ('auto_on', 'auto_off', 'restart_auto'):
            self.assertEqual(validate_intent({'action': name, 'reply': ''}).action, name)

    def test_switch_end_notification_is_delivered_to_subscribers(self):
        self.bot._deliver_notification({'uuid': 'switch-end', 'recipient': 'subscriber',
            'kind': 'session.ended', 'payload': json.dumps({'session_id': 's-1',
                'owner_open_id': 'owner', 'title': 'X', 'meeting_no': '123456789',
                'reason': 'meeting_switch'})})
        self.assertEqual(self.transport.dms[-1][0], 'subscriber')
        self.assertIn('已停止', str(self.transport.dms[-1][1]))
