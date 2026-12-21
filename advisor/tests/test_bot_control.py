"""Bot durable actions, occurrence checks and lifecycle notifications."""
import json
from pathlib import Path
import tempfile
import unittest

from advisor.api import AdvisorApi, ApiError, StubCalendarValidator
from advisor.control import ControlPlane
from advisor.store import SessionStore
from test_api import FakeAuth, SupervisorSpy


class BotControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = Path(self.tmp.name) / 'private' / 'db.sqlite3'
        SessionStore.initialize(path)
        self.store = SessionStore(path)
        self.auth = FakeAuth()
        self.api = AdvisorApi(self.store, SupervisorSpy(), auth_client=self.auth,
            calendar_validator=StubCalendarValidator(in_meeting=True), ingest_url='ws://localhost', clock=lambda: 100)
        self.control = ControlPlane(self.store)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def enqueue_join(self, identifier='join-1'):
        return self.api.bot_control.enqueue({'operation_id': identifier, 'actor': 'ou_A',
            'action': 'join', 'arguments': {'meeting_no': '123456789'}})

    def test_mode_operation_is_durable_and_old_join_is_rejected(self):
        self.api.bot_control.enqueue({'operation_id': 'auto-mode', 'actor': 'ou_A',
            'action': 'set_auto_mode', 'arguments': {'enabled': True}})
        self.api.bot_control.execute('auto-mode')
        self.api.bot_control.execute('auto-mode')
        self.assertTrue(self.store.auto_online.enabled('ou_A'))
        self.enqueue_join()
        self.api.bot_control.execute('join-1')
        result = self.control.operation('join-1')
        self.assertEqual(result['state'], 'failed')
        self.assertIn('manual_mode_required', result['result'])
        self.assertFalse(self.store.list_sessions())

    def test_switch_manual_join_cannot_bypass_an_active_auto_session(self):
        self.api.set_auto_mode('ou_A', True)
        self.store.create_session(owner_open_id='ou_A', meeting_no='123456789', title='auto',
            event_calendar_id='cal', event_id='event', vc_meeting_id='vc-1', activation='auto')
        self.api.bot_control.enqueue({'operation_id': 'manual', 'actor': 'ou_A',
            'action': 'switch_manual_join', 'arguments': {'meeting_no': '987654321'}})
        self.api.bot_control.execute('manual')
        result = self.control.operation('manual')
        self.assertEqual(result['state'], 'failed')
        self.assertIn('mode_change_blocked', result['result'])
        self.assertTrue(self.store.auto_online.enabled('ou_A'))

    def test_duplicate_operation_and_durable_result(self):
        self.enqueue_join()
        self.enqueue_join()
        self.assertEqual(len(self.control.pending_operations()), 1)
        self.api.bot_control.execute('join-1')
        self.api.bot_control.execute('join-1')
        self.assertEqual(len(self.store.list_sessions()), 1)
        notices = self.control.notifications(now=100)
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0]['kind'], 'operation.succeeded')
        self.assertNotIn('token', notices[0]['payload'])
        with self.assertRaises(ApiError):
            self.api.bot_control.enqueue({'operation_id': 'join-1', 'actor': 'ou_B',
                'action': 'join', 'arguments': {'meeting_no': '123456789'}})

    def test_recovery_after_business_commit_does_not_reopen_ended_session(self):
        self.enqueue_join()
        old_finish = self.control.finish
        # Simulate process loss after the atomic business mutation, before result delivery.
        self.api.bot_control.control.finish = lambda *a, **k: None
        self.api.bot_control.execute('join-1')
        session = self.store.list_sessions()[0]
        self.store.set_phase(session['session_id'], 'draining', now=101)
        self.store.set_phase(session['session_id'], 'ended', now=102)
        self.api.bot_control.control.finish = old_finish
        self.api.bot_control.execute('join-1')
        self.assertEqual(len(self.store.list_sessions_all()), 1)
        self.assertEqual(self.control.operation('join-1')['state'], 'succeeded')

    def test_authorization_required_and_failure_are_durable_without_session(self):
        self.auth.mode = 'missing'
        self.enqueue_join()
        self.api.bot_control.execute('join-1')
        row = self.control.notifications(now=100)[0]
        self.assertEqual(row['kind'], 'operation.authorization_required')
        self.assertIn('authorize_url', json.loads(row['payload'])['error'])
        self.assertEqual(self.store.list_sessions(), [])

    def test_occurrence_mismatch_is_rejected(self):
        with self.assertRaises(ApiError) as caught:
            self.api.create_session({'owner_open_id': 'ou_A',
                'meeting_ref': {'no': '123456789', 'instance_key': 'old-occurrence'}})
        self.assertEqual(caught.exception.code, 'stale_card')
        self.assertFalse(self.store.list_sessions())

    def test_pause_resume_and_end_notifications_do_not_block_drain(self):
        self.enqueue_join()
        self.api.bot_control.execute('join-1')
        sid = self.store.list_sessions()[0]['session_id']
        self.store.apply_observation(sid, owner_presence='present', now=101)
        self.store.apply_observation(sid, owner_presence='left', now=102)
        self.store.apply_observation(sid, owner_presence='left', now=103)
        self.store.apply_observation(sid, owner_presence='present', now=104)
        self.store.set_phase(sid, 'draining', now=105)
        self.assertTrue(self.store.drain_ready(sid))
        self.store.force_end(sid, now=106)
        kinds = [r['kind'] for r in self.control.notifications(now=106)]
        self.assertEqual(kinds.count('session.paused'), 1)
        self.assertEqual(kinds.count('session.running'), 1)
        self.assertIn('session.ended', kinds)

    def test_delivery_claim_and_uncertainty_survive_restart(self):
        self.enqueue_join()
        self.api.bot_control.execute('join-1')
        identifier = self.control.notifications(now=100)[0]['uuid']
        self.assertTrue(self.control.delivery(identifier, 'sending', now=100))
        self.assertFalse(self.control.delivery(identifier, 'sending', now=100))
        self.assertEqual(self.control.notifications(now=230), [])
        self.assertEqual(self.store._db.execute('SELECT state FROM bot_notifications').fetchone()[0],
                         'uncertain')

    def test_approval_notification_uses_known_applicant_identity(self):
        self.store.upsert_user('ou_B',user_id='kai.han',name='Kai Han')
        self.enqueue_join()
        self.api.bot_control.execute('join-1')
        self.api.create_subscription({'subscriber_open_id':'ou_B','meeting_no':'123456789'})
        notice=next(n for n in self.control.notifications(now=100)
                    if n['kind']=='subscription.requested')
        self.assertEqual(json.loads(notice['payload'])['subscriber_display'],'kai.han')

    def test_v13_pending_subscription_notice_migrates_without_loss(self):
        self.enqueue_join()
        self.api.bot_control.execute('join-1')
        sid=self.store.list_sessions()[0]['session_id']
        with self.store.unit_of_work() as tx:
            tx.connection.execute(
                "INSERT INTO outbox(uuid,session_id,kind,content,evidence,generation,created_ns,"
                "answer_uuid,channel,recipient_id,state) VALUES "
                "('legacy-notice',?,'subscription_notice','已获同意','{}',0,100000000000,"
                "'legacy-notice','im','ou_B','pending')",(sid,))
            tx.connection.execute('PRAGMA user_version=13')
        path=self.store.path
        self.store.close()
        self.store=SessionStore(path)
        row=self.store._db.execute(
            "SELECT * FROM bot_notifications WHERE uuid='legacy-notice'").fetchone()
        self.assertEqual(row['state'],'pending')
        self.assertEqual(row['recipient'],'ou_B')
        self.assertEqual(json.loads(row['payload'])['text'],'已获同意')
        self.assertEqual(self.store._db.execute(
            "SELECT state FROM outbox WHERE uuid='legacy-notice'").fetchone()[0],'cancelled')

    def test_supervisor_operation_recovers_committed_effect_without_mode_switch(self):
        self.store.put_supervisor_grant('ou_A', open_id='ou_A', enabled=True)
        self.api.bot_control.enqueue({'operation_id': 'special-1', 'actor': 'ou_A',
            'action': 'supervisor_join', 'arguments': {'meeting_no': '123456789'}})
        original_finish = self.api.bot_control.control.finish
        self.api.bot_control.control.finish = lambda *a, **k: None
        self.api.bot_control.execute('special-1')
        special = self.store.list_sessions()[0]
        self.store.set_phase(special['session_id'], 'draining', now=101)
        self.store.set_phase(special['session_id'], 'ended', now=102)
        self.store.put_supervisor_grant('ou_A', open_id='ou_A', enabled=False)
        self.api.bot_control.control.finish = original_finish
        self.api.bot_control.execute('special-1')
        self.assertEqual(len(self.store.list_sessions_all()), 1)
        result = json.loads(self.control.operation('special-1')['result'])['result']
        self.assertIs(result['is_supervisor_session'], True)
        self.assertEqual(result['phase'], 'ended')
        self.assertNotIn('recorder_command_args', result)

    def test_operation_id_conflicts_when_mode_changes(self):
        self.enqueue_join()
        with self.assertRaises(ApiError) as caught:
            self.api.bot_control.enqueue({'operation_id': 'join-1', 'actor': 'ou_A',
                'action': 'supervisor_join', 'arguments': {'meeting_no': '123456789'}})
        self.assertEqual(caught.exception.code, 'operation_conflict')

    def test_supervisor_end_requires_existing_supervisor_target(self):
        self.enqueue_join()
        self.api.bot_control.execute('join-1')
        normal = self.store.list_sessions()[0]
        for identifier, sid in (('wrong-mode', normal['session_id']), ('missing', 's-missing')):
            self.api.bot_control.enqueue({'operation_id': identifier, 'actor': 'ou_A',
                'action': 'supervisor_end', 'arguments': {'session_id': sid}})
            self.assertEqual(self.api.bot_control.execute(identifier)['state'], 'failed')
        self.assertEqual(self.store.require_session(normal['session_id'])['phase'], 'running')

    def test_end_actions_check_the_target_mode_symmetrically(self):
        self.enqueue_join()
        self.api.bot_control.execute('join-1')
        normal = self.store.list_sessions()[0]
        self.store.put_supervisor_grant('ou_A', open_id='ou_A', enabled=True)
        self.api.bot_control.enqueue({'operation_id': 'special-1', 'actor': 'ou_A',
            'action': 'supervisor_join', 'arguments': {'meeting_no': '123456789'}})
        self.assertEqual(self.api.bot_control.execute('special-1')['state'], 'succeeded')
        special = next(s for s in self.store.list_sessions_all() if s['is_supervisor_session'])
        self.api.bot_control.enqueue({'operation_id': 'end-normal', 'actor': 'ou_A',
            'action': 'end', 'arguments': {'session_id': special['session_id']}})
        self.assertEqual(self.api.bot_control.execute('end-normal')['state'], 'failed')
        self.assertEqual(self.store.require_session(special['session_id'])['phase'], 'running')
        self.api.bot_control.enqueue({'operation_id': 'end-special', 'actor': 'ou_A',
            'action': 'supervisor_end', 'arguments': {'session_id': special['session_id']}})
        self.assertEqual(self.api.bot_control.execute('end-special')['state'], 'succeeded')
        self.assertEqual(self.store.require_session(special['session_id'])['phase'], 'draining')
        self.assertEqual(self.store.require_session(normal['session_id'])['phase'], 'running')
