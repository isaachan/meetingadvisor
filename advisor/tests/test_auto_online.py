import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from advisor.auto_online import AutoOnlineWatcher, UserSchedule
from advisor.control import ControlPlane
from advisor.errors import ApiError, CalendarError
from advisor.session_creation import SessionCreator
from advisor.store import SessionStore
from advisor.vc_presence import ObservationUnavailable


class Auth:
    def get_token(self, owner):
        return {}

    def get_jira_token(self, owner):
        return {}

    def authorize_url(self, owner, intent):
        return 'https://auth.test/authorize'

    def credentials_manage_url(self, owner, provider):
        return 'https://auth.test/manage'


class Presence:
    def __init__(self):
        self.meetings = [{'meeting_id': 'vc-1', 'meeting_no': '123456789'}]
        self.detail = {'meeting_no': '123456789', 'status': 2, 'host_user': {'id': 'owner'},
                       'participants': [{'id': 'owner', 'status': 2}], 'start_time': '10000'}
        self.failure = None
        self.calls = []

    def active(self, owner):
        self.calls.append(owner)
        if self.failure:
            raise self.failure
        return deepcopy(self.meetings)

    def details(self, owner, vc_id):
        return deepcopy(self.detail)

    def identities(self, owner):
        return {'owner'}


class Calendar:
    def __init__(self):
        self.bindings = []
        self.failure = None
        self.calls = 0

    def automatic_snapshot(self, owner):
        self.calls += 1
        if self.failure:
            raise self.failure
        return deepcopy(self.bindings)


class AutoOnlineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'advisor.sqlite3'
        SessionStore.initialize(self.path)
        self.store = SessionStore(self.path)
        self.addCleanup(lambda: self.store.close())
        self.now = 10000
        self.calendar, self.presence = Calendar(), Presence()
        self.creator = SessionCreator(self.store, auth=Auth(), calendar=None,
            ingest_url='ws://local', clock=lambda: self.now, idle_timeout_s=lambda: 900,
            start_session=lambda sid: None)
        self.watcher = self.make_watcher()
        self.store.auto_online.set_mode('owner', True, now=self.now)

    def make_watcher(self):
        return AutoOnlineWatcher(self.store, self.creator, self.calendar, self.presence,
                                  clock=lambda: self.now, jitter=lambda: 0)

    def tick(self):
        self.watcher._poll('owner', self.watcher._schedules.setdefault('owner', UserSchedule()))

    def finish(self):
        sid = self.store.list_sessions('owner')[0]['session_id']
        self.store.set_phase(sid, 'draining', now=self.now)
        self.store.force_end(sid, now=self.now)
        return sid

    def calendar_meeting(self, *, start=9900, end=11000):
        return {'meeting_no': '123456789', 'event_calendar_id': 'cal', 'event_id': 'cal/event',
                'title': 'calendar', 'organizer_ok': True, 'organizer': 'owner',
                'kind': 'calendar', 'description': 'materials', 'start': start, 'end': end}

    def test_instant_and_calendar_create_running_with_correct_binding(self):
        for calendar in (False, True):
            with self.subTest(calendar=calendar):
                if calendar:
                    self.presence.meetings[0]['meeting_id'] = 'vc-2'
                    self.calendar.bindings = [self.calendar_meeting()]
                self.tick()
                row = self.store.list_sessions('owner')[0]
                self.assertEqual(row['phase'], 'running')
                self.assertEqual(row['event_calendar_id'], 'cal' if calendar else 'adhoc')
                self.finish()

    def test_outside_window_is_not_terminal_and_never_adhoc(self):
        self.calendar.bindings = [self.calendar_meeting(start=self.now + 1900)]
        self.tick()
        self.assertEqual(self.store.list_sessions('owner'), [])
        self.assertEqual(self.store.auto_online.classifications('owner'), {})
        self.now += 101
        self.tick()
        self.assertEqual(self.store.list_sessions('owner')[0]['event_calendar_id'], 'cal')

    def test_calendar_miss_refreshes_and_transient_failure_does_not_classify(self):
        self.calendar.failure = CalendarError('auth_unavailable')
        self.tick()
        self.assertEqual(self.store.auto_online.classifications('owner'), {})
        self.calendar.failure = None
        self.calendar.bindings = [self.calendar_meeting()]
        self.tick()
        self.assertEqual(self.store.auto_online.classifications('owner'), {'vc-1': 'calendar:eligible'})

    def test_not_host_is_terminal_even_after_host_transfer_and_restart(self):
        self.presence.detail['host_user']['id'] = 'other'
        self.tick()
        self.presence.detail['host_user']['id'] = 'owner'
        self.watcher = self.make_watcher()
        self.tick()
        self.assertEqual(self.store.list_sessions('owner'), [])

    def test_two_eligible_candidates_do_not_create(self):
        self.presence.meetings.append({'meeting_id': 'vc-2', 'meeting_no': '123456789'})
        self.tick()
        self.assertEqual(self.store.list_sessions('owner'), [])
        self.assertEqual(self.watcher._states['owner']['reason'], 'meeting_ambiguous')

    def test_history_survives_watcher_and_advisor_restart(self):
        self.tick()
        self.finish()
        self.store.close()
        self.store = SessionStore(self.path)
        self.creator.store = self.store
        self.watcher = self.make_watcher()
        self.tick()
        self.assertEqual(self.store.list_sessions('owner'), [])
        self.assertEqual(self.watcher._states['owner']['reason'], 'auto_already_activated')

    def test_fast_confirmation_idle_schedule_and_backoff(self):
        schedule = UserSchedule()
        self.watcher._poll('owner', schedule)
        self.assertEqual(schedule.next_at, self.now + 5)
        self.now += 31
        self.watcher._poll('owner', schedule)
        self.assertEqual(schedule.next_at, self.now + 60)
        self.presence.failure = ObservationUnavailable(http_status=429)
        for expected in (5, 10, 20, 40, 80, 120):
            self.watcher._poll('owner', schedule)
            self.assertEqual(schedule.next_at, self.now + expected)

    def test_offline_and_manual_users_are_not_polled(self):
        self.watcher.run_due()
        self.assertEqual(self.presence.calls, [])

    def test_unexpected_failure_for_one_user_does_not_starve_other_users(self):
        self.store.register_device('one', 'owner', now=self.now)
        self.store.auto_online.set_mode('healthy', True, now=self.now)
        self.store.register_device('two', 'healthy', now=self.now)
        seen = []
        def active(owner):
            seen.append(owner)
            if owner == 'owner':
                raise TypeError('malformed provider data')
            return []
        self.presence.active = active
        with self.assertLogs('advisor.auto_online', level='ERROR'):
            self.watcher.run_due()
        self.assertCountEqual(seen, ['owner', 'healthy'])
        self.assertEqual(self.watcher._states['owner']['reason'], 'internal_error')
        self.assertEqual(self.watcher._states['healthy']['reason'], 'not_in_meeting')
        self.assertEqual(self.watcher._schedules['owner'].next_at, self.now + 60)

    def test_explicit_restart_revalidates_and_preserves_calendar_binding(self):
        self.calendar.bindings = [self.calendar_meeting()]
        self.tick()
        old = self.store.list_sessions('owner')[0]
        self.finish()
        result = self.watcher.restart('owner', vc_meeting_id='vc-1',
            expected_instance=old['meeting_instance_key'], operation_id=None)
        self.assertEqual((result['phase'], result['activation']), ('running', 'auto'))
        self.assertEqual(self.store.session(result['session_id'])['event_calendar_id'], 'cal')

    def move_to_y(self, *, eligible=True, vc_id='vc-y'):
        self.presence.meetings = [{'meeting_id': vc_id, 'meeting_no': '987654321'}]
        self.presence.detail.update(meeting_no='987654321',
                                    host_user={'id': 'owner' if eligible else 'other'})

    def confirm_switch(self):
        for _ in range(3):
            self.now += 5
            self.tick()

    def test_rule_a_ends_x_only_after_three_confirmations_and_starts_y(self):
        self.tick()
        source = self.store.list_sessions('owner')[0]
        self.move_to_y()
        for _ in range(2):
            self.now += 5
            self.tick()
            self.assertEqual(self.store.session(source['session_id'])['phase'], 'running')
        self.now += 5
        self.tick()
        self.assertEqual(self.store.session(source['session_id'])['phase'], 'ended')
        active = self.store.list_sessions('owner')
        self.assertEqual(len(active), 1)
        self.assertEqual((active[0]['vc_meeting_id'], active[0]['phase']), ('vc-y', 'running'))

    def test_ineligible_y_pauses_x_and_return_preserves_same_session(self):
        self.tick()
        source = self.store.list_sessions('owner')[0]
        self.move_to_y(eligible=False)
        self.confirm_switch()
        self.assertEqual(self.store.session(source['session_id'])['phase'], 'paused')
        self.now += 5
        self.store.apply_observation(source['session_id'], owner_presence='present', now=self.now)
        self.assertEqual(self.store.list_sessions('owner')[0]['session_id'], source['session_id'])
        self.assertEqual(self.store.session(source['session_id'])['phase'], 'running')

    def test_target_credential_failure_preserves_x(self):
        self.tick()
        source = self.store.list_sessions('owner')[0]
        self.move_to_y()
        with patch.object(self.creator, 'check_automatic_credentials',
                          side_effect=ApiError(409, 'authorization_required', 'missing')):
            self.confirm_switch()
        self.assertEqual(self.store.session(source['session_id'])['phase'], 'paused')

    def test_previously_activated_y_pauses_x_instead_of_ending_or_reopening(self):
        self.tick()
        previous = self.finish()
        self.move_to_y()
        self.tick()
        current = self.store.list_sessions('owner')[0]
        self.presence.meetings = [{'meeting_id': 'vc-1', 'meeting_no': '123456789'}]
        self.presence.detail.update(meeting_no='123456789', host_user={'id': 'owner'})
        self.confirm_switch()
        self.assertEqual(self.store.session(current['session_id'])['phase'], 'paused')
        self.assertEqual(self.store.session(previous)['phase'], 'ended')
        self.assertEqual(len(self.store.list_sessions_all()), 2)

    def test_unknown_poll_resets_consecutive_switch_evidence(self):
        self.tick()
        source = self.store.list_sessions('owner')[0]
        self.move_to_y()
        self.now += 5
        self.tick()
        self.presence.failure = ObservationUnavailable(http_status=500)
        self.now += 5
        self.tick()
        self.presence.failure = None
        for _ in range(2):
            self.now += 5
            self.tick()
        self.assertEqual(self.store.session(source['session_id'])['phase'], 'running')

    def test_draining_source_never_switches(self):
        self.tick()
        source = self.store.list_sessions('owner')[0]
        self.store.set_phase(source['session_id'], 'draining', now=self.now)
        self.move_to_y()
        self.confirm_switch()
        self.assertEqual(self.store.session(source['session_id'])['phase'], 'draining')
        self.assertEqual(len(self.store.list_sessions('owner')), 1)

    def test_missing_scope_notifies_without_a_session_and_deduplicates(self):
        self.presence.failure = ObservationUnavailable(reason='missing_scope')
        self.tick()
        self.tick()
        notices = ControlPlane(self.store).notifications(now=self.now)
        self.assertEqual(len(notices), 1)
        self.assertIsNone(notices[0]['session_id'])
        self.assertEqual(notices[0]['kind'], 'authorization.notice')
        self.assertIn('https://auth.test/authorize', notices[0]['payload'])
        self.assertEqual(self.store.list_sessions('owner'), [])

    def test_status_exposes_reopen_target_and_never_stream_credentials(self):
        self.tick()
        running = self.watcher.status('owner')
        self.assertEqual(running['sessions'][0]['activation'], 'auto')
        self.assertNotIn('stream_token', str(running))
        self.assertFalse(running['can_change_mode'])
        self.finish()
        self.tick()
        ended = self.watcher.status('owner')
        self.assertTrue(ended['can_change_mode'])
        self.assertTrue(ended['meetings'][0]['can_restart'])
