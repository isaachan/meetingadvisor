import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from advisor.errors import ApiError, StateError
from advisor.session_creation import SessionCreator
from advisor.store import SessionStore


class Auth:
    def get_token(self, owner):
        return {}

    def get_jira_token(self, owner):
        return {}


class AutoCreationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / 'advisor.sqlite3'
        SessionStore.initialize(path)
        self.store = SessionStore(path)
        self.addCleanup(self.store.close)
        self.started = []
        self.creator = SessionCreator(self.store, auth=Auth(), calendar=None,
            ingest_url='ws://local', clock=lambda: 100, idle_timeout_s=lambda: 900,
            start_session=self.started.append)
        self.binding = {'meeting_no': '123456789', 'event_calendar_id': 'cal',
            'event_id': 'cal/event', 'title': 'meeting', 'organizer_ok': True,
            'organizer': 'owner', 'start': 100, 'end': 200, 'vc_meeting_id': 'vc-1'}

    def automatic(self, **kwargs):
        return self.creator.create_automatic('owner', self.binding, **kwargs)

    def finish(self, session_id):
        self.store.set_phase(session_id, 'draining', now=101)
        self.store.force_end(session_id, now=102)

    def test_automatic_calendar_starts_running_and_history_blocks_rebuild(self):
        self.store.auto_online.set_mode('owner', True, now=99)
        result = self.automatic()
        self.assertEqual((result['phase'], result['activation']), ('running', 'auto'))
        row = self.store.session(result['session_id'])
        self.assertEqual(row['owner_presence'], 'present')
        self.finish(result['session_id'])
        with self.assertRaises(ApiError) as raised:
            self.automatic()
        self.assertEqual(raised.exception.code, 'auto_already_activated')
        # A later stable start must not bypass history for a VC initially seen at start=0.
        self.binding['start'] = 101
        with self.assertRaises(ApiError):
            self.automatic()
        restarted = self.automatic(restart=True)
        self.assertNotEqual(restarted['session_id'], result['session_id'])
        self.assertEqual((restarted['activation'], restarted['phase']), ('auto', 'running'))

    def test_manual_history_does_not_block_automatic_activation(self):
        session, _ = self.store.create_session(owner_open_id='owner', meeting_no='123456789',
            title='manual', event_calendar_id='cal', event_id='cal/event',
            instance_key='123456789|cal/event|100', vc_meeting_id='vc-1', now=90)
        self.finish(session['session_id'])
        self.store.auto_online.set_mode('owner', True, now=99)
        self.assertEqual(self.automatic()['activation'], 'auto')

    def test_auto_mode_rejects_manual_and_supervisor_at_storage_boundary(self):
        self.store.auto_online.set_mode('owner', True, now=99)
        for special in (False, True):
            with self.subTest(supervisor=special), self.assertRaisesRegex(StateError, 'manual_mode_required'):
                self.store.create_session(owner_open_id='owner', meeting_no='123456789',
                    title='manual', event_calendar_id='cal', event_id='evt',
                    is_supervisor_session=special)
        with self.assertRaises(ApiError) as raised:
            self.creator.create({'owner_open_id': 'owner', 'meeting_ref': {'no': '123456789'}},
                                admission=lambda *args: None)
        self.assertEqual(raised.exception.code, 'manual_mode_required')

    def test_concurrent_switch_to_manual_and_automatic_creation_cannot_cross_modes(self):
        self.store.auto_online.set_mode('owner', True, now=99)
        barrier = threading.Barrier(2)
        outcomes = []
        def run(action):
            barrier.wait()
            try:
                action()
                outcomes.append('ok')
            except (StateError, ApiError):
                outcomes.append('blocked')
        threads = [threading.Thread(target=run, args=(self.automatic,)),
                   threading.Thread(target=run, args=(lambda: self.store.auto_online.set_mode(
                       'owner', False, now=100),))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertCountEqual(outcomes, ['ok', 'blocked'])
        active = self.store.list_sessions('owner')
        self.assertEqual(bool(active), self.store.auto_online.enabled('owner'))
