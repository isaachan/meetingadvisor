"""Reliable waiting decisions: admission, atomic replacement and replay."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from advisor.api import AdvisorApi, ApiError, StubCalendarValidator
from advisor.control import ControlPlane
from advisor.errors import StateError
from advisor.store import SessionStore
from test_api import FakeAuth, SupervisorSpy


class WaitingSwitchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'db.sqlite3'
        SessionStore.initialize(self.path)
        self.store = SessionStore(self.path)
        self.addCleanup(self.store.close)
        self.calendar = StubCalendarValidator(occurrences={
            '123456789': [{'title': 'X', 'start_ts': 100, 'description': 'X materials'}],
            '987654321': [{'title': 'Y', 'start_ts': 100, 'description': 'Y materials'}]},
            live_meetings={'987654321': [{'vc_meeting_id': 'vc-Y', 'host_open_id': 'A', 'start_ts': 100}]})
        self.api = AdvisorApi(self.store, SupervisorSpy(), auth_client=FakeAuth(),
            calendar_validator=self.calendar, ingest_url='ws://localhost', clock=lambda: 100)
        self.control = ControlPlane(self.store)
        self.source = self.api.create_session({'owner_open_id': 'A',
            'meeting_ref': {'no': '123456789'}})
        self.sid = self.source['session_id']
        self.args = {'session_id': self.sid,
                     'source_instance_key': self.source['meeting_instance_key'],
                     'meeting_no': '987654321', 'vc_meeting_id': 'vc-Y'}

    def execute(self, action='switch_waiting', identifier='switch', actor='A', args=None):
        args = args if args is not None else (self.args if action == 'switch_waiting' else
            {k: self.args[k] for k in ('session_id', 'source_instance_key')})
        self.api.bot_control.enqueue({'operation_id': identifier, 'actor': actor,
                                      'action': action, 'arguments': args})
        self.api.bot_control.execute(identifier)
        return self.control.operation(identifier)

    def test_switch_moves_claim_and_keeps_sessions_and_materials_separate(self):
        row = self.execute()
        self.assertEqual(row['state'], 'succeeded')
        result = json.loads(row['result'])['result']
        self.assertEqual(result['phase'], 'running')
        self.assertEqual(result['previous_session']['session_id'], self.sid)
        target = self.store.require_session(result['session_id'])
        self.assertEqual(target['vc_meeting_id'], 'vc-Y')
        self.assertNotEqual(target['session_id'], self.sid)
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'ended')
        self.assertEqual(self.store.active_claim('A')['session_id'], target['session_id'])
        self.assertEqual(self.store.subscriptions_for(target['session_id']), [])
        self.assertEqual(self.store.materials(target['session_id'])['description'], 'Y materials')
        self.assertEqual(self.store.materials(self.sid)['description'], 'X materials')

    def test_preflight_failure_leaves_source_and_claim_untouched(self):
        self.calendar.live_meetings['987654321'][0]['status'] = 3
        row = self.execute()
        self.assertEqual(row['state'], 'failed')
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'waiting')
        self.assertEqual(self.store.active_claim('A')['session_id'], self.sid)
        self.assertEqual(len(self.store.list_sessions_all()), 1)

    def test_changed_target_occurrence_rejects_old_card(self):
        self.calendar.live_meetings['987654321'][0]['vc_meeting_id'] = 'new-vc-Y'
        self.assertEqual(self.execute()['state'], 'failed')
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'waiting')

    def test_live_meeting_must_match_the_selected_calendar_occurrence(self):
        self.calendar.live_meetings['987654321'][0]['start_ts'] = 86500
        row = self.execute()
        self.assertEqual(json.loads(row['result'])['error']['code'], 'stale_card')
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'waiting')

    def test_target_admission_failure_preserves_x(self):
        self.calendar.occurrences['987654321'][0]['organizer_open_id'] = 'other'
        row = self.execute()
        self.assertEqual(json.loads(row['result'])['error']['code'], 'not_organizer')
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'waiting')

    def test_creation_conflict_rolls_back_source_cancellation(self):
        self.store.create_session(owner_open_id='B', meeting_no='987654321', title='Y',
            event_calendar_id='cal_stub', event_id='evt_987654321', now=100,
            instance_key='987654321|cal_stub/evt_987654321|100')
        row = self.execute()
        self.assertEqual(row['state'], 'failed')
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'waiting')
        self.assertEqual(self.store.active_claim('A')['session_id'], self.sid)
        self.assertFalse(any(row['session_id'] == self.sid and row['kind'] == 'session.ended'
                             for row in self.control.notifications(now=100)))

    def test_crash_after_commit_replays_effect_without_reopening_y(self):
        with patch.object(self.api.bot_control.control, 'finish'):
            self.execute()
        effect = json.loads(self.control.operation('switch')['effect'])
        target_id = effect['session_id']
        self.store.set_phase(target_id, 'draining', now=101)
        self.store.force_end(target_id, now=102)
        self.api.bot_control.execute('switch')
        row = self.control.operation('switch')
        result = json.loads(row['result'])['result']
        self.assertEqual(result['phase'], 'ended')
        self.assertEqual(result['previous_session']['session_id'], self.sid)
        self.assertEqual(len(self.store.list_sessions_all()), 2)
        self.assertIsNone(self.store.active_claim('A'))

    def test_foreign_owner_and_stale_source_cannot_switch_or_cancel(self):
        self.assertEqual(self.execute(actor='B')['state'], 'failed')
        args = {**self.args, 'source_instance_key': 'old-instance'}
        self.assertEqual(self.execute(identifier='stale', args=args)['state'], 'failed')
        self.store.bind_vc_meeting(self.sid, 'vc-X')
        self.store.apply_observation(self.sid, owner_presence='present', now=101)
        for action in ('switch_waiting', 'cancel_waiting', 'keep_waiting'):
            self.assertEqual(self.execute(action, identifier=action)['state'], 'failed')
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'running')

    def test_keep_and_cancel_are_durable_idempotent_decisions(self):
        self.assertEqual(self.execute('keep_waiting', 'keep')['state'], 'succeeded')
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'waiting')
        self.assertEqual(self.execute('cancel_waiting', 'cancel')['state'], 'succeeded')
        self.api.bot_control.execute('cancel')
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'ended')
        self.assertIsNone(self.store.active_claim('A'))

    def test_competing_switches_create_only_one_target(self):
        for op in ('one', 'two'):
            self.api.bot_control.enqueue({'operation_id': op, 'actor': 'A',
                'action': 'switch_waiting', 'arguments': self.args})
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(self.api.bot_control.execute, ('one', 'two')))
        states = [self.control.operation(op)['state'] for op in ('one', 'two')]
        self.assertEqual(sorted(states), ['failed', 'succeeded'])
        self.assertEqual(len(self.store.list_sessions_all()), 2)

    def test_invalid_operation_arguments_are_rejected(self):
        for args in ({}, {'session_id': self.sid}, {**self.args, 'meeting_no': 'bad'}):
            with self.assertRaises(ApiError):
                self.api.bot_control.enqueue({'operation_id': 'bad', 'actor': 'A',
                                              'action': 'switch_waiting', 'arguments': args})

    def test_cancel_and_switch_are_serialized_across_connections(self):
        def cancel():
            store = SessionStore(self.path)
            try:
                store.waiting_decision(self.sid, 'A', self.args['source_instance_key'],
                                       cancel=True, now=100)
                return 'cancelled'
            except StateError:
                return 'stale'
            finally:
                store.close()
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(lambda f: f(), (cancel, lambda: self.execute()['state'])))
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'ended')
        self.assertLessEqual(len(self.store.list_sessions()), 1)
        self.assertTrue('succeeded' in result or 'cancelled' in result)
