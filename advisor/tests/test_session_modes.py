"""T39 persistence isolation, migration and cross-connection concurrency."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from advisor.errors import StateError
from advisor.store import SessionStore


class SessionModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'sessions.sqlite3'
        SessionStore.initialize(self.path)
        self.store = SessionStore(self.path)
        self.addCleanup(self.store.close)

    def create(self, owner='A', key='123456789|cal/event|100', special=False,
               store=None, vc=None):
        return (store or self.store).create_session(
            owner_open_id=owner, meeting_no='123456789', title='meeting',
            event_calendar_id='cal', event_id=key.split('|')[1],
            instance_key=key, now=100, vc_meeting_id=vc,
            is_supervisor_session=special)

    def test_normal_and_supervisor_claims_are_independent(self):
        normal, _ = self.create()
        special, _ = self.create(special=True)
        other, _ = self.create(key='123456789|cal/other|200', special=True)
        self.assertEqual(len({s['session_id'] for s in (normal, special, other)}), 3)
        self.assertEqual(self.store.active_claim('A')['session_id'], normal['session_id'])
        self.assertEqual(self.store.claims_for_session(special['session_id']), [])
        with self.assertRaisesRegex(StateError, 'claim_conflict'):
            self.create(key='123456789|cal/third|300')
        with self.assertRaisesRegex(StateError, 'session_claimed'):
            self.create(owner='B')

    def test_two_supervisors_same_vc_and_instance_reuse_only_their_own(self):
        normal, _ = self.create(vc='vc-1')
        first, _ = self.create(special=True, vc='vc-1')
        second, _ = self.create(owner='B', special=True, vc='vc-1')
        repeated, existing = self.create(special=True, vc='vc-1')
        self.assertTrue(existing)
        self.assertEqual(repeated['session_id'], first['session_id'])
        self.assertEqual(len({s['session_id'] for s in (normal, first, second)}), 3)

    def test_draining_is_scoped_by_owner_and_mode_and_ended_can_reopen(self):
        special, _ = self.create(special=True)
        self.store.set_phase(special['session_id'], 'draining', now=101)
        with self.assertRaisesRegex(StateError, 'instance_draining'):
            self.create(special=True)
        self.create(owner='B', special=True)
        self.create()
        self.store.set_phase(special['session_id'], 'ended', now=102)
        fresh, existing = self.create(special=True)
        self.assertFalse(existing)
        self.assertNotEqual(fresh['session_id'], special['session_id'])

    def test_simultaneous_requests_across_connections_create_once(self):
        def attempt(_):
            store = SessionStore(self.path)
            try:
                return self.create(special=True, store=store)[0]['session_id']
            finally:
                store.close()
        with ThreadPoolExecutor(max_workers=6) as workers:
            results = list(workers.map(attempt, range(12)))
        self.assertEqual(len(set(results)), 1)
        self.assertIsNone(self.store.active_claim('A'))

    def test_database_rejects_invalid_mode(self):
        row, _ = self.create()
        with self.assertRaises(sqlite3.IntegrityError):
            with self.store.unit_of_work() as tx:
                tx.connection.execute('UPDATE sessions SET is_supervisor_session=2 WHERE session_id=?',
                                      (row['session_id'],))

    def test_v15_migration_keeps_active_and_ended_history_normal(self):
        path = Path(self.tmp.name) / 'v15.sqlite3'
        fixtures = json.loads(Path(__file__).with_name('schema_versions.json').read_text())
        db = sqlite3.connect(path)
        for statement in fixtures['15']:
            db.execute(statement)
        for identifier, phase in (('active', 'running'), ('past', 'ended')):
            db.execute('INSERT INTO sessions(session_id,owner_open_id,meeting_no,title,'
                       'event_calendar_id,event_id,meeting_instance_key,phase,stream_token,'
                       'created_ns,started_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                       (identifier, 'A', '123456789', 'old', 'cal', identifier,
                        identifier, phase, 'token', 1, 1))
        db.execute("INSERT INTO session_claims(user_open_id,session_id,kind,created_ns) "
                   "VALUES ('A','active','controller',1)")
        db.execute('PRAGMA user_version=15')
        db.commit()
        db.close()
        path.chmod(0o600)
        migrated = SessionStore(path)
        self.addCleanup(migrated.close)
        self.assertTrue(all(not row['is_supervisor_session']
                            for row in migrated.list_sessions_all()))
        self.assertEqual(migrated.active_claim('A')['session_id'], 'active')

    def test_account_local_calendar_references_share_real_vc_by_mode(self):
        normal, _ = self.create(key='123456789|calendar-A/shared-event|100')
        special, _ = self.create(owner='B', key='123456789|calendar-B/shared-event|100', special=True)
        self.assertTrue(self.store.bind_vc_meeting(normal['session_id'], 'vc-shared'))
        self.assertTrue(self.store.bind_vc_meeting(special['session_id'], 'vc-shared'))
        self.assertEqual(self.store.require_session(special['session_id'])['vc_meeting_id'], 'vc-shared')

    def test_distant_occurrence_does_not_block_vc_binding(self):
        first, _ = self.create()
        second, _ = self.create(owner='B', key='123456789|cal/next-day|86500')
        self.assertTrue(self.store.bind_vc_meeting(first['session_id'], 'vc-day-one'))
        self.assertTrue(self.store.bind_vc_meeting(second['session_id'], 'vc-day-two'))
        self.assertFalse(self.store.bind_vc_meeting(second['session_id'], 'vc-day-one'))

    def test_supervisor_subscription_is_rejected_at_store_boundary(self):
        special, _ = self.create(special=True)
        with self.assertRaisesRegex(StateError, 'subscription_not_supported'):
            self.store.create_subscription_request(special['session_id'], 'B', now=101)
        self.assertIsNone(self.store.active_claim('B'))
        self.assertEqual(self.store.subscriptions_for(special['session_id']), [])

    def test_subscriber_normal_claim_does_not_block_supervisor_use(self):
        normal, _ = self.create(owner='B')
        self.store.create_subscription_request(normal['session_id'], 'A', now=101)
        special, _ = self.create(special=True)
        self.assertEqual(self.store.active_claim('A')['session_id'], normal['session_id'])
        self.assertEqual(self.store.claims_for_session(special['session_id']), [])

    def test_pause_resume_and_idle_clocks_are_independent_even_for_same_owner(self):
        from advisor.settings import AdviserSettings
        from advisor.supervisor import SessionSupervisor
        from fakes import MockNsdp
        normal, _ = self.create()
        special, _ = self.create(special=True)
        self.store.apply_observation(special['session_id'], owner_presence='present', now=101)
        self.store.apply_observation(special['session_id'], owner_presence='left', now=102)
        self.assertEqual(self.store.require_session(special['session_id'])['phase'], 'paused')
        self.assertEqual(self.store.require_session(normal['session_id'])['phase'], 'running')
        self.store.record_audio_at(normal['session_id'], now=950)
        supervisor = SessionSupervisor(self.store, AdviserSettings(), nsdp=MockNsdp(),
            backend_factory=lambda: None, clock=lambda: 1001)
        self.assertTrue(supervisor._idle_expired(special['session_id']))
        self.assertFalse(supervisor._idle_expired(normal['session_id']))
        self.store.apply_observation(special['session_id'], owner_presence='present', now=1002)
        self.assertEqual(self.store.require_session(special['session_id'])['phase'], 'running')
        self.assertTrue(supervisor._idle_expired(special['session_id']))  # resume does not reset idle budget

    def test_normal_and_distinct_supervisors_create_concurrently(self):
        requests = [('A', False), ('A', True), ('B', True)] * 4
        def attempt(spec):
            owner, special = spec
            store = SessionStore(self.path)
            try:
                row, _ = self.create(owner=owner, special=special, store=store)
                return owner, special, row['session_id']
            finally:
                store.close()
        with ThreadPoolExecutor(max_workers=6) as workers:
            results = list(workers.map(attempt, requests))
        by_scope = {}
        for owner, special, sid in results:
            by_scope.setdefault((owner, special), set()).add(sid)
        self.assertTrue(all(len(ids) == 1 for ids in by_scope.values()))
        self.assertEqual(len({sid for _, _, sid in results}), 3)
        self.assertIsNone(self.store.active_claim('B'))
        self.assertEqual(len(self.store.list_sessions()), 3)

    def test_paused_reuse_and_recovery_keep_every_mode_and_unfinished_phase(self):
        from advisor.settings import AdviserSettings
        from advisor.supervisor import SessionSupervisor
        from fakes import MockNsdp
        normal, _ = self.create()
        paused, _ = self.create(special=True)
        draining, _ = self.create(key='123456789|cal/other|200', special=True)
        self.store.set_phase(paused['session_id'], 'paused', now=101)
        reused, existing = self.create(special=True)
        self.assertTrue(existing)
        self.assertEqual(reused['session_id'], paused['session_id'])
        self.assertEqual(reused['phase'], 'paused')
        self.store.set_phase(draining['session_id'], 'draining', now=102)
        launched = []
        supervisor = SessionSupervisor(self.store, AdviserSettings(), nsdp=MockNsdp(),
            backend_factory=lambda: None, clock=lambda: 103)
        supervisor.start_session = launched.append
        supervisor.start()
        self.assertEqual(set(launched), {s['session_id'] for s in (normal, paused, draining)})
        self.assertEqual(self.store.require_session(paused['session_id'])['phase'], 'paused')
        self.assertEqual(self.store.require_session(draining['session_id'])['phase'], 'draining')

    def test_independent_account_event_ids_can_bind_same_slot_and_vc(self):
        normal, _ = self.create(key='123456789|calendar-A/event-A|100')
        special, _ = self.create(owner='B', key='123456789|calendar-B/event-B|100', special=True)
        self.assertTrue(self.store.bind_vc_meeting(normal['session_id'], 'same-real-vc'))
        self.assertTrue(self.store.bind_vc_meeting(special['session_id'], 'same-real-vc'))

    def test_reschedule_reuses_supervisor_session_and_follows_the_new_occurrence(self):
        first, _ = self.create(special=True)
        moved, existing = self.create(key='123456789|cal/event|200', special=True)
        self.assertTrue(existing)
        self.assertEqual(moved['session_id'], first['session_id'])
        self.assertEqual(moved['meeting_instance_key'], '123456789|cal/event|200')
        self.assertEqual(self.store.require_session(first['session_id'])['meeting_instance_key'],
                         '123456789|cal/event|200')
        self.assertTrue(self.store.bind_vc_meeting(first['session_id'], 'vc-1'))
        self.store.apply_observation(first['session_id'], owner_presence='present', now=101)
        self.store.apply_observation(first['session_id'], owner_presence='left', now=102)
        paused, existing = self.create(key='123456789|cal/event|300', special=True)
        self.assertTrue(existing)
        self.assertEqual((paused['session_id'], paused['phase']), (first['session_id'], 'paused'))
        self.assertEqual(len(self.store.list_sessions()), 1)

    def test_reschedule_reuse_is_scoped_by_mode_and_owner(self):
        normal, _ = self.create(owner='A')
        special, _ = self.create(owner='C', special=True)
        moved_normal, existing = self.create(owner='A', key='123456789|cal/event|200')
        self.assertTrue(existing)
        self.assertEqual(moved_normal['session_id'], normal['session_id'])
        moved_special, existing = self.create(owner='C', key='123456789|cal/event|200',
                                              special=True)
        self.assertTrue(existing)
        self.assertEqual(moved_special['session_id'], special['session_id'])
        other_mode, existing = self.create(owner='A', key='123456789|cal/event|200', special=True)
        self.assertFalse(existing)
        self.assertTrue(other_mode['is_supervisor_session'])
        other_owner, existing = self.create(owner='B', special=True)
        self.assertFalse(existing)
        with self.assertRaisesRegex(StateError, 'session_claimed'):
            self.create(owner='B', key='123456789|cal/event|200')
        self.assertEqual(len(self.store.list_sessions()), 4)

    def test_reused_session_keeps_its_key_while_the_new_occurrence_is_occupied(self):
        first, _ = self.create(special=True)
        with self.store.unit_of_work() as tx:
            tx.sessions.insert(
                session_id='s-legacy-duplicate', owner_open_id='A', meeting_no='123456789',
                title='meeting', event_calendar_id='cal', event_id='event',
                instance_key='123456789|cal/event|200', stream_token='st-legacy',
                organizer_open_id='A', material_version=None, material_state='disabled',
                created_ns=100, started_at=100.0, idle_timeout_s=900, vc_meeting_id=None,
                is_supervisor_session=True)
        self.store.set_phase('s-legacy-duplicate', 'draining', now=101)
        reused, existing = self.create(key='123456789|cal/event|200', special=True)
        self.assertTrue(existing)
        self.assertEqual(reused['session_id'], first['session_id'])
        self.assertEqual(reused['meeting_instance_key'], first['meeting_instance_key'])

    def test_owner_notices_carry_the_session_mode(self):
        normal, _ = self.create()
        special, _ = self.create(special=True)
        for session in (normal, special):
            self.store.insert_owner_notice(session['session_id'], 'A', 'notice', now=100,
                                           provider='meeting-observer')
        payloads = {row[0]: json.loads(row[1]) for row in self.store._db.execute(
            'SELECT session_id,payload FROM bot_notifications')}
        self.assertIs(payloads[normal['session_id']]['is_supervisor_session'], False)
        self.assertIs(payloads[special['session_id']]['is_supervisor_session'], True)
