"""Waiting mismatch cards, explicit choices and context-preserving delivery."""
import json
import unittest

from bot.model import Intent
from bot.render import render
from bot.runtime import DialogueStore
from bot.service import BotService
from test_service import FakeAdvisor, FakeModel, FakeTransport


class WaitingBotTests(unittest.TestCase):
    def setUp(self):
        self.store = DialogueStore(clock=lambda: 100)
        self.addCleanup(self.store.close)
        self.advisor = FakeAdvisor()
        self.advisor.session_status = lambda sid: {'phase': 'waiting'}
        self.transport = FakeTransport()
        self.model = FakeModel(Intent('switch_waiting'))
        self.bot = BotService(self.advisor, self.transport, store=self.store,
                              model=self.model, clock=lambda: 100)
        self.payload = {'session_id': 's-X', 'title': 'X', 'meeting_no': '123456789',
            'meeting_instance_key': '123456789|cal/X|100',
            'alternatives': [{'meeting_id': 'vc-Y', 'meeting_no': '987654321', 'title': 'Y'}]}
        self.scope = self.bot.scope('A')
        self.store.observe_event(self.scope, 'init', 'init')

    def deliver(self, payload=None, identifier='mismatch', kind='session.binding_mismatch'):
        self.bot._deliver_notification({'uuid': identifier, 'recipient': 'A', 'kind': kind,
            'payload': json.dumps(payload if payload is not None else self.payload)})
        return self.transport.dms[-1][1]

    def test_three_choices_are_bound_to_exact_source_and_target_without_confirmation(self):
        message = self.deliver()
        self.assertEqual(message.view['title'], '会议不一致，尚未开始服务')
        buttons = message.view['actions']
        self.assertEqual([b['action'] for b in buttons],
                         ['switch_waiting', 'keep_waiting', 'cancel_waiting'])
        self.assertEqual(buttons[0]['arguments']['vc_meeting_id'], 'vc-Y')
        self.assertTrue(all(b['arguments']['source_instance_key'] ==
                            self.payload['meeting_instance_key'] for b in buttons))
        rendered = render(message)
        self.assertNotIn('"confirm"', json.dumps(rendered.content))

    def test_double_clicks_use_one_durable_task(self):
        button = self.deliver().view['actions'][0]
        self.bot.handle_card('A', button['value'], 'one')
        self.bot.handle_card('A', button['value'], 'two')
        self.assertTrue(self.bot.process_once())
        self.assertEqual(len(self.advisor.calls), 1)
        self.assertEqual(self.advisor.calls[0][2], 'switch_waiting')
        self.assertFalse(self.bot.process_once())

    def test_natural_switch_uses_notification_snapshot(self):
        self.deliver()
        self.bot.handle_message('A', '改为服务 Y', 'natural')
        self.assertTrue(self.bot.process_once())
        self.assertEqual(self.advisor.calls[-1][2], 'switch_waiting')
        self.assertEqual(self.advisor.calls[-1][3]['meeting_no'], '987654321')
        self.assertEqual(self.model.calls[-1][2]['waiting_notice']['session_id'], 's-X')

    def test_explicit_join_y_in_mismatch_context_uses_the_switch(self):
        self.model.intent = Intent('join', meeting_ref='987654321')
        self.deliver()
        self.bot.handle_message('A', '上线 987654321', 'join-Y')
        self.assertTrue(self.bot.process_once())
        self.assertEqual(self.advisor.calls[-1][2], 'switch_waiting')

    def test_multiple_alternatives_require_a_choice(self):
        self.payload['alternatives'].append({'meeting_id': 'vc-Z',
                                             'meeting_no': '111222333', 'title': 'Z'})
        message = self.deliver()
        self.assertEqual(len(message.view['items']), 2)
        self.bot.handle_message('A', '上线当前这个会', 'ambiguous')
        self.assertTrue(self.bot.process_once())
        self.assertEqual(self.advisor.calls, [])
        self.assertIn('明确选择', self.transport.replies[-1][1].view['text'])

    def test_waiting_join_is_not_announced_as_already_serving(self):
        card = self.bot._notification_view('operation.succeeded', {'action': 'join',
            'result': {'phase': 'waiting', 'title': 'X', 'meeting_no': '123456789'}}, 'A')
        self.assertEqual(card['title'], '等待入会')
        self.assertNotIn('已上线', card['text'])

    def test_failed_switch_explains_x_is_still_waiting(self):
        card = self.bot._notification_view('operation.failed', {'action': 'switch_waiting',
            'arguments': {'session_id': 's-X'}, 'error': {'code': 'meeting_not_live'}}, 'A')
        self.assertIn('已经结束', card['text'])
        self.assertIn('仍为你保留', card['text'])

    def test_switch_result_and_replay_describe_actual_phase(self):
        result = {'title': 'Y', 'meeting_no': '987654321', 'phase': 'running',
                  'previous_session': {'title': 'X'}}
        card = self.bot._waiting_result_view('switch_waiting', result)
        self.assertIn('开始服务', card['text'])
        result['phase'] = 'ended'
        card = self.bot._waiting_result_view('switch_waiting', result)
        self.assertNotIn('开始服务', card['text'])
        self.assertIn('已停止', card['text'])

    def test_notification_does_not_overwrite_a_newer_user_snapshot(self):
        original = self.transport.send_dm
        def navigate(actor, message):
            self.store.observe_event(self.scope, 'navigation', 'user navigated')
            _, _, revision = self.store.context(self.scope)
            self.store.set_snapshot(self.scope, revision, {'items': [], 'navigation': 'home'})
            return original(actor, message)
        self.transport.send_dm = navigate
        self.deliver()
        self.assertEqual(self.store.context(self.scope)[1].get('navigation'), 'home')

    def test_current_status_recovers_choices_even_if_notification_was_missed(self):
        self.advisor.session_status = lambda sid: {**self.payload, 'phase': 'waiting',
            'binding_alternatives': self.payload['alternatives']}
        card, snapshot = self.bot._session_status({'actor': 'A'}, [self.payload])
        self.assertEqual([a['action'] for a in card['items'][0]['actions']],
                         ['switch_waiting', 'keep_waiting', 'cancel_waiting'])
        self.assertEqual(snapshot['waiting_notice']['session_id'], 's-X')

    def test_delayed_mismatch_notification_is_discarded_after_activation(self):
        self.advisor.session_status = lambda sid: {'phase': 'running'}
        self.bot._deliver_notification({'uuid': 'stale', 'recipient': 'A',
            'kind': 'session.binding_mismatch', 'payload': json.dumps(self.payload)})
        self.assertEqual(self.transport.dms, [])

    def test_activation_clears_obsolete_waiting_context(self):
        self.deliver()
        self.deliver({'session_id': 's-X', 'title': 'X', 'meeting_no': '123456789',
                      'reason': 'meeting_bound'}, identifier='active', kind='session.running')
        self.assertNotIn('waiting_notice', self.store.context(self.scope)[1])
