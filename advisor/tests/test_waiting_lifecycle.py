"""Waiting is a reservation, with no capture or idle activity until binding."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from advisor.api import AdvisorApi, StubCalendarValidator
from advisor.errors import StateError
from advisor.settings import AdviserSettings
from advisor.store import SessionStore
from advisor.supervisor import SessionSupervisor
from test_api import FakeAuth, SupervisorSpy


class WaitingLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'db.sqlite3'
        SessionStore.initialize(self.path)
        self.store = SessionStore(self.path)
        self.addCleanup(self.store.close)
        self.now = 100
        self.api = AdvisorApi(self.store, SupervisorSpy(), auth_client=FakeAuth(),
            calendar_validator=StubCalendarValidator(occurrences={
                '123456789': [{'start_ts': 1900}]}),
            ingest_url='ws://localhost', clock=lambda: self.now)
        self.result = self.api.create_session({'owner_open_id': 'A',
            'meeting_ref': {'no': '123456789'}})
        self.sid = self.result['session_id']
        self.supervisor = SessionSupervisor(self.store, AdviserSettings(), nsdp=None,
            backend_factory=lambda: None, clock=lambda: self.now)

    def test_waiting_has_no_capture_parameters_and_holds_claim(self):
        self.assertEqual(self.result['phase'], 'waiting')
        self.assertIsNone(self.result['recorder_command_args'])
        self.assertEqual(self.store.active_claim('A')['session_id'], self.sid)
        self.assertEqual(self.result['waiting_deadline_at'], 7300)
        status = self.api.session_status(self.sid)
        self.assertEqual(status['meeting_instance_key'], self.result['meeting_instance_key'])
        self.assertEqual(status['waiting_deadline_at'], 7300)
        self.assertEqual(status['binding_alternatives'], [])
        self.store.register_device('device', 'A', now=self.now)
        self.assertIsNone(self.api.gui_sessions('device')['sessions'][0]['recorder_command_args'])
        with self.assertRaisesRegex(StateError, 'not_found'):
            self.store.create_subscription_request(self.sid, 'B', now=self.now)

    def test_waiting_survives_30_minutes_and_no_audio_idle_clock(self):
        self.now = 1901
        self.supervisor._active_tick(SimpleNamespace(session_id=self.sid), self.store.require_session(self.sid), self.now)
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'waiting')
        self.assertFalse(self.supervisor._idle_expired(self.sid))
        self.assertIsNone(self.store.prepare_job(self.sid, AdviserSettings(), 'role', now=self.now))

    def test_presence_without_identity_does_not_activate(self):
        self.store.apply_observation(self.sid, owner_presence='present', now=110)
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'waiting')

    def test_bound_presence_starts_idle_at_first_activation_and_resume_keeps_it(self):
        self.store.bind_vc_meeting(self.sid, 'vc-X')
        self.store.apply_observation(self.sid, owner_presence='present', now=1901)
        row = self.store.require_session(self.sid)
        self.assertEqual((row['phase'], row['activated_at'], row['last_audio_at']),
                         ('running', 1901, 1901))
        self.now = 2000
        self.assertFalse(self.supervisor._idle_expired(self.sid))
        self.store.apply_observation(self.sid, owner_presence='left', now=2001)
        self.store.apply_observation(self.sid, owner_presence='present', now=2002)
        self.assertEqual(self.store.require_session(self.sid)['activated_at'], 1901)
        self.now = 2801
        self.assertTrue(self.supervisor._idle_expired(self.sid))

    def test_waiting_expiry_persists_across_restart_and_releases_claim(self):
        restored = SessionStore(self.path)
        self.addCleanup(restored.close)
        self.assertEqual(restored.recoverable_sessions()[0]['phase'], 'waiting')
        self.now = 7300
        self.supervisor._active_tick(SimpleNamespace(session_id=self.sid), restored.require_session(self.sid), self.now)
        self.assertEqual(restored.require_session(self.sid)['phase'], 'draining')
        self.store.force_end(self.sid, now=self.now)
        self.assertIsNone(self.store.active_claim('A'))
        self.assertFalse(self.store.bind_vc_meeting(self.sid, 'late-vc'))

    def test_late_binding_cannot_activate_expired_waiting(self):
        self.store.bind_vc_meeting(self.sid, 'vc-X')
        self.store.apply_observation(self.sid, owner_presence='present', now=7300)
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'draining')
        self.assertIsNone(self.store.require_session(self.sid)['activated_at'])

    def test_target_end_can_end_waiting_but_unknown_does_not(self):
        self.store.apply_observation(self.sid, meeting_status='unknown', now=101)
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'waiting')
        self.store.apply_observation(self.sid, meeting_status='ended', now=102)
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'draining')

    def test_binding_without_audio_does_not_count_as_a_served_meeting(self):
        self.store.bind_vc_meeting(self.sid, 'vc-X')
        self.store.apply_observation(self.sid, owner_presence='present', now=1901)
        self.store.set_phase(self.sid, 'draining', now=1950)
        self.store.force_end(self.sid, now=1951)
        self.assertEqual(self.store.public_stats()['meetings'], 0)

    def test_waiting_reuse_and_instance_uniqueness(self):
        result = self.api.create_session({'owner_open_id': 'A',
            'meeting_ref': {'no': '123456789'}})
        self.assertTrue(result['existing'])
        self.assertEqual(result['session_id'], self.sid)
        with self.assertRaisesRegex(StateError, 'session_claimed'):
            self.store.create_session(owner_open_id='B', meeting_no='123456789', title='X',
                event_calendar_id='cal_stub', event_id='evt_123456789',
                instance_key=self.result['meeting_instance_key'], now=100, initial_phase='waiting')
