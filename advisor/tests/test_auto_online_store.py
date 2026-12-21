import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from advisor.errors import StateError
from advisor.store import SessionStore


class AutoOnlineStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'advisor.sqlite3'
        SessionStore.initialize(self.path)
        self.store = SessionStore(self.path)
        self.addCleanup(lambda: self.store.close())

    def test_default_manual_and_mode_survives_restart(self):
        self.assertFalse(self.store.auto_online.enabled('owner'))
        self.store.auto_online.set_mode('owner', True, now=100)
        self.store.close()
        self.store = SessionStore(self.path)
        self.assertTrue(self.store.auto_online.enabled('owner'))
        self.assertEqual(self.store.auto_online.recent('owner')[0]['reason'], 'auto')

    def test_every_active_phase_and_supervisor_blocks_mode_change(self):
        for special, phase in ((False, 'waiting'), (False, 'running'),
                               (False, 'paused'), (False, 'draining'), (True, 'running')):
            owner = f'{special}-{phase}'
            session, _ = self.store.create_session(
                owner_open_id=owner, meeting_no='123456789', title='test',
                event_calendar_id='cal', event_id=owner, now=100,
                is_supervisor_session=special, initial_phase='waiting' if phase == 'waiting'
                else 'running')
            if phase == 'paused':
                self.store.apply_observation(session['session_id'], owner_presence='present', now=101)
                self.store.apply_observation(session['session_id'], owner_presence='left', now=102)
            elif phase == 'draining':
                self.store.set_phase(session['session_id'], 'draining', now=101)
            with self.subTest(phase=phase, supervisor=special):
                with self.assertRaisesRegex(StateError, 'mode_change_blocked'):
                    self.store.auto_online.set_mode(owner, True, now=103)
                self.assertFalse(self.store.auto_online.enabled(owner))
                self.assertEqual(self.store.auto_online.set_mode(owner, False, now=103),
                                 {'auto_online': False})
            if phase != 'draining':
                self.store.set_phase(session['session_id'], 'draining', now=104)
            self.store.force_end(session['session_id'], now=105)
            self.store.auto_online.set_mode(owner, True, now=106)

    def test_classifications_survive_restart_without_sensitive_content(self):
        self.store.auto_online.audit('owner', 'classified', 'instant:eligible', now=100,
                                     meeting_no='123456789', vc_meeting_id='vc-1')
        self.store.close()
        self.store = SessionStore(self.path)
        self.assertEqual(self.store.auto_online.classifications('owner'), {'vc-1': 'instant:eligible'})


if __name__ == '__main__':
    unittest.main()
