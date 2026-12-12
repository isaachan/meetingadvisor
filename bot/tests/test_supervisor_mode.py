"""T39 explicit mode routing, safe target selection and authorization continuation."""
import unittest

from bot.model import Intent, validate_intent
from bot.runtime import DialogueStore
from bot.service import BotService
from test_service import FakeAdvisor, FakeModel, FakeTransport


class SupervisorDialogueTests(unittest.TestCase):
    def setUp(self):
        self.store = DialogueStore(clock=lambda: 100)
        self.addCleanup(self.store.close)
        self.advisor = FakeAdvisor()
        self.special = [{
            'session_id': 's-special-one', 'title': '周会', 'meeting_no': '123456789',
            'phase': 'running', 'is_supervisor_session': True, 'instance_key': 'occurrence-0'}]
        self.advisor.list_supervisor_sessions = lambda actor: {'sessions': self.special}
        self.model = FakeModel(Intent('supervisor_status'))
        self.transport = FakeTransport()
        self.bot = BotService(self.advisor, self.transport, model=self.model,
                              store=self.store, clock=lambda: 100)
        self.count = 0

    def say(self, intent, text='查看 Supervisor 会话'):
        self.model.intent = intent
        self.count += 1
        self.bot.handle_message('ou_A', text, f'm-{self.count}')
        self.assertTrue(self.bot.process_once())
        return self.transport.replies[-1][1] if self.transport.replies else None

    def test_explicit_reference_dispatches_special_creation_only(self):
        self.say(Intent('supervisor_join', meeting_ref='123456789'),
                 '以 Supervisor 身份上线 123456789')
        self.assertEqual(self.advisor.calls[-1][2:],
                         ('supervisor_join', {'meeting_no': '123456789', 'password': ''}))
        self.assertFalse(self.transport.replies)

    def test_supervisor_selection_does_not_add_buttons_to_normal_list(self):
        self.advisor.meetings[0]['title'] = ' NT3 DPM weekly Meeting '
        special = self.say(Intent('supervisor_join'))
        self.assertEqual(special.view['items'][0]['text'].splitlines()[0],
                         '[Supervisor] **NT3 DPM weekly Meeting**')
        self.assertEqual(special.view['items'][0]['actions'][0]['action'], 'supervisor_join')
        ordinary = self.say(Intent('meetings'))
        self.assertEqual(ordinary.view['items'][0]['actions'][0]['action'], 'join')
        self.assertNotIn('supervisor_join', str(ordinary.view))

    def test_normal_meeting_mapping_cannot_be_overwritten_by_special_session(self):
        normal = dict(self.special[0], session_id='s-normal', is_supervisor_session=False)
        self.advisor.sessions = [normal, self.special[0]]
        card = self.say(Intent('meetings'))
        self.assertEqual(card.view['items'][0]['actions'][0]['arguments'], {'session_id': 's-normal'})

    def test_status_and_end_keep_explicit_session_and_hide_subscriptions(self):
        self.special.append(dict(self.special[0], session_id='s-special-two'))
        card = self.say(Intent('supervisor_status'))
        self.assertEqual(len(card.view['items']), 2)
        self.assertIn('Supervisor', card.view['items'][0]['text'])
        self.assertNotEqual(card.view['items'][0]['text'], card.view['items'][1]['text'])
        button = card.view['items'][1]['actions'][0]
        self.bot.handle_card('ou_A', button['value'], 'click-two')
        self.bot.process_once()
        self.assertEqual(self.advisor.calls[-1][2:], ('supervisor_end', {'session_id': 's-special-two'}))

    def test_ambiguous_number_never_ends_first_session(self):
        self.special.append(dict(self.special[0], session_id='s-special-two'))
        card = self.say(Intent('supervisor_end', meeting_ref='123456789'),
                        '停止 Supervisor 会议 123456789')
        self.assertEqual(len(card.view['items']), 2)
        self.assertEqual(self.advisor.calls, [])

    def test_unique_number_ends_only_special_mode(self):
        self.say(Intent('supervisor_end', meeting_ref='123456789'),
                 '停止 Supervisor 会议 123456789')
        self.assertEqual(self.advisor.calls[-1][2:], ('supervisor_end', {'session_id': 's-special-one'}))

    def test_authorization_continue_does_not_replay_supervisor_creation(self):
        arguments = {'meeting_no': '123456789', 'instance_key': 'specific-occurrence'}
        card = self.bot._notification_view('operation.authorization_required', {
            'action': 'supervisor_join', 'arguments': arguments,
            'error': {'code': 'authorization_required', 'provider': 'feishu',
                      'authorize_url': 'https://auth/authorize'}}, 'ou_A')
        self.bot._send(card, 'ou_A', self.bot.scope('ou_A'))
        button = next(a for a in self.transport.dms[-1][1].view['actions'] if a.get('action') == 'onboarding-continue')
        self.bot.handle_card('ou_A', button['value'], 'first-click')
        self.bot.handle_card('ou_A', button['value'], 'second-click')
        self.bot.process_once()
        self.assertEqual(self.advisor.calls, [])
        self.assertTrue(self.bot.process_once())
        self.assertEqual([a['label'] for a in self.transport.dms[-1][1].view['actions']],
                         ['会议列表', '当前状态', '授权中心'])

    def test_notifications_and_replies_identify_mode_and_source(self):
        row = dict(self.special[0], uuid='reply-1', recipient_open_id='ou_A', kind='reply')
        self.advisor.outbox_result = lambda *args, **kwargs: None
        self.bot._deliver_outbox(row, {'text': '建议', 'format': 'text'})
        self.assertIn('Supervisor', str(self.transport.dms[-1][1]))
        self.assertIn('123456789', str(self.transport.dms[-1][1]))
        notice = self.bot._notification_view('session.ended', self.special[0], 'ou_A')
        self.assertIn('Supervisor', notice['text'])
        result = self.bot._notification_view('operation.succeeded',
            {'action': 'supervisor_join', 'result': self.special[0]}, 'ou_A')
        self.assertIn('Supervisor', result['text'])
        reauth = self.bot._notification_view('authorization.notice', dict(
            self.special[0], text='请重新授权'), 'ou_A')
        self.assertIn('Supervisor', reauth['text'])
        self.assertNotIn('Supervisor', self.bot._notification_view('authorization.notice',
            dict(self.special[0], is_supervisor_session=False, text='请重新授权'), 'ou_A')['text'])

    def test_model_protocol_accepts_only_explicit_supervisor_actions(self):
        for action in ('supervisor_join', 'supervisor_status', 'supervisor_end'):
            self.assertEqual(validate_intent({'action': action, 'reply': ''}).action, action)

    def test_precise_snapshot_target_wins_over_ambiguous_meeting_number(self):
        self.special.append(dict(self.special[0], session_id='s-special-two'))
        self.say(Intent('supervisor_status'))
        self.say(Intent('supervisor_end', target_id='s-special-two', meeting_ref='123456789'),
                 '停止 123456789 的第二个 Supervisor 会话')
        self.assertEqual(self.advisor.calls[-1][2:], ('supervisor_end', {'session_id': 's-special-two'}))

    def test_explicit_number_outranks_a_stale_supervisor_target(self):
        self.say(Intent('supervisor_join'))
        self.say(Intent('supervisor_join', target_id='occurrence-0', meeting_ref='123456795'),
                 '以 Supervisor 身份上线 123456795')
        self.assertEqual(self.advisor.calls[-1][2:],
                         ('supervisor_join', {'meeting_no': '123456795', 'password': ''}))

    def test_supervisor_end_target_of_another_number_falls_back_to_that_number(self):
        self.say(Intent('supervisor_status'))
        card = self.say(Intent('supervisor_end', target_id='s-special-one', meeting_ref='999999999'),
                        '停止 999999999 的 Supervisor 会话')
        self.assertEqual(self.advisor.calls, [])
        self.assertEqual(len(card.view['items']), 1)
