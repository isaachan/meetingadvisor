"""SM-08: owner-token meeting snapshots; unknown is never inferred as left."""
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from unittest.mock import patch

from advisor.auth_client import AuthorizationRequired, AuthUnavailable
from advisor.meeting_observer import (DIAGNOSTIC_INTERVAL_S, MAX_DIAGNOSTIC_CANDIDATES,
                                     MAX_DIAGNOSTIC_SESSIONS, FeishuMeetingObserver, VC_SCOPE)
from advisor.persistence import meeting_instance_key
from advisor.store import SessionStore

NOW = 1_762_800_000


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


def success(data):
    return Reply(json.dumps({'code': 0, 'data': data}).encode())


class Auth:
    def __init__(self):
        self.scopes = [VC_SCOPE]
        self.refreshes = 0

    def get_token(self, owner, *, rejected_token=None):
        if rejected_token:
            self.refreshes += 1
        return {'access_token': 'user-token', 'scopes': self.scopes}

    def authorize_url(self, owner, intent):
        return 'https://auth/renew'


class MeetingApi:
    def __init__(self):
        self.active = True
        self.participants = [{'id': 'ou_A', 'status': 2}]
        self.status = 2
        self.detail_error = False
        self.number = '123456789'
        self.lookups = 0
        self.user_info = {'open_id': 'ou_A', 'user_id': 'ou_A_user'}

    def __call__(self, req, *, timeout):
        path = req.full_url
        self.assert_token(req)
        if '/authen/v1/user_info' in path:
            return success(self.user_info)
        if '/meetings/list_by_no' in path:
            self.lookups += 1
            raise HTTPError(path, 400, 'scope', {},
                            Reply(b'{"code":99991679,"msg":"scope"}'))
        if '/bots/user_active_meeting' in path:
            return success({'meetings': getattr(self, 'active_entries', [
                {'meeting_no': self.number, 'meeting_id': 'vc-1'}] if self.active else [])})
        if '/meetings/vc-1' in path:
            if self.detail_error:
                raise HTTPError(path, 403, 'unknown', {},
                                Reply(b'{"code":1234,"msg":"unavailable"}'))
            return success({'meeting': {'meeting_no': self.number,
                                        'status': self.status,
                                        'start_time': str(NOW),
                                        'participants': self.participants}})
        raise AssertionError(f'unexpected request {path}')

    @staticmethod
    def assert_token(req):
        assert req.get_header('Authorization') == 'Bearer user-token'


class _ObserverFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        path = Path(self.tmp.name) / 'adviser.sqlite3'
        SessionStore.initialize(path)
        self.store = SessionStore(path)
        self.addCleanup(self.store.close)
        self.now = NOW
        self.auth = Auth()
        self.api = MeetingApi()
        self.observer = FeishuMeetingObserver(
            self.store, self.auth, opener=self.api, clock=lambda: self.now)
        self.sid = self.create_session('ou_A', '123456789')

    def create_session(self, owner, number):
        session, _ = self.store.create_session(
            owner_open_id=owner, meeting_no=number, title='会',
            event_calendar_id='cal', event_id='cal/evt-' + owner, now=NOW,
            instance_key=meeting_instance_key(number, 'cal', 'evt-' + owner, NOW),
            initial_phase=getattr(self, 'initial_phase', 'running'))
        return session['session_id']

    def tick(self):
        self.observer.observe(self.store.require_session(self.sid))
        self.now += 3
        return self.store.require_session(self.sid)


class ObserverTests(_ObserverFixture):
    def test_resolves_while_owner_present_then_explicit_leave_and_return(self):
        row = self.tick()
        self.assertEqual((row['phase'], row['vc_meeting_id'], row['owner_presence']),
                         ('running', 'vc-1', 'present'))
        self.api.active = False  # ID already bound; details still queryable
        self.api.participants = [{'id': 'ou_A', 'status': 4}]
        self.assertEqual(self.tick()['phase'], 'paused')
        self.api.participants = [{'id': 'ou_A', 'status': 2}]
        self.assertEqual(self.tick()['phase'], 'running')
        self.assertEqual(self.api.lookups, 1)

    def test_prebound_instant_meeting_observes_without_number_lookup(self):
        session, _ = self.store.create_session(
            owner_open_id='ou_C', meeting_no='123456789', title='临时会',
            event_calendar_id='adhoc', event_id='vc-1', vc_meeting_id='vc-1',
            instance_key=meeting_instance_key('123456789', 'adhoc', 'vc-1', NOW),
            now=NOW)
        self.api.user_info = {'open_id': 'ou_C', 'user_id': 'ou_C_user'}
        self.api.participants = [{'id': 'ou_C', 'status': 2}]
        self.observer.observe(self.store.require_session(session['session_id']))
        row = self.store.require_session(session['session_id'])
        self.assertEqual((row['vc_meeting_id'], row['owner_presence']),
                         ('vc-1', 'present'))
        self.api.participants = [{'id': 'ou_C', 'status': 4}]
        self.now += 3
        self.observer.observe(self.store.require_session(session['session_id']))
        self.assertEqual(self.store.require_session(session['session_id'])['phase'],
                         'paused')
        self.assertEqual(self.api.lookups, 0)

    def test_absent_active_meeting_is_unknown_not_left(self):
        self.api.active = False
        self.assertEqual(self.tick()['phase'], 'running')
        self.assertIsNone(self.store.require_session(self.sid)['vc_meeting_id'])

    def test_after_binding_details_failure_is_unknown_not_left(self):
        self.tick()
        self.api.detail_error = True
        self.api.active = False
        self.assertEqual(self.tick()['phase'], 'running')

    def test_non_owner_left_does_not_pause(self):
        self.api.participants = [{'id': 'ou_A', 'status': 2},
                                 {'id': 'ou_B', 'status': 4}]
        self.tick()
        self.assertEqual(self.tick()['phase'], 'running')

    def test_explicit_meeting_end_drains(self):
        self.tick()
        self.api.status = 3
        self.api.participants = []
        self.assertEqual(self.tick()['phase'], 'draining')

    def test_reused_number_mismatch_does_not_bind(self):
        self.api.number = '999888777'
        self.assertIsNone(self.tick()['vc_meeting_id'])

    def test_second_active_occurrence_with_same_number_is_ambiguous(self):
        self.create_session('ou_B', '123456789')
        self.assertIsNone(self.tick()['vc_meeting_id'])

    def test_bound_meeting_survives_observer_restart(self):
        self.api.participants = [{'id': 'ou_A_user', 'status': 2}]
        self.assertEqual(self.tick()['vc_meeting_id'], 'vc-1')
        self.api.active = False
        self.api.participants = [{'id': 'ou_A_user', 'status': 4}]
        restarted = FeishuMeetingObserver(
            self.store, self.auth, opener=self.api, clock=lambda: self.now)
        restarted.observe(self.store.require_session(self.sid))
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'paused')

    def test_ended_session_lets_new_session_rebind_vc(self):
        self.assertEqual(self.tick()['vc_meeting_id'], 'vc-1')
        self.store.set_phase(self.sid, 'draining')
        self.store.set_phase(self.sid, 'ended')
        reopened = self.create_session('ou_A', '123456789')
        self.observer.observe(self.store.require_session(reopened))
        self.assertEqual(self.store.require_session(reopened)['vc_meeting_id'], 'vc-1')
        self.assertEqual(self.store.require_session(self.sid)['vc_meeting_id'], 'vc-1')

    def test_old_oauth_scope_is_notified_without_false_observation(self):
        self.auth.scopes = ['calendar:calendar.event:read']
        self.tick()
        self.assertIsNone(self.store.require_session(self.sid)['vc_meeting_id'])
        count = self.store._db.execute(
            'SELECT count(*) FROM bot_notifications WHERE session_id=?', (self.sid,)).fetchone()[0]
        self.assertEqual(count, 1)

    def test_multiple_vc_candidates_are_filtered_by_occurrence_evidence(self):
        original_details = self.observer._details
        self.observer._resolve = lambda number, token, diagnostic, active=None: ['vc-old', 'vc-1']
        def details(identifier, token, **kwargs):
            if identifier == 'vc-old':
                return {'meeting_no': '123456789', 'start_time': NOW - 86400,
                        'status': 3, 'participants': [{'id': 'ou_A', 'status': 2}]}
            return original_details(identifier, token)
        self.observer._details = details
        self.assertEqual(self.tick()['vc_meeting_id'], 'vc-1')

    def test_multiple_plausible_vc_candidates_remain_unknown(self):
        self.observer._resolve = lambda number, token, diagnostic, active=None: ['vc-first', 'vc-second']
        self.observer._details = lambda identifier, token, **kwargs: {
            'meeting_no': '123456789', 'start_time': NOW,
            'status': 2, 'participants': [{'id': 'ou_A', 'status': 2}]}
        self.assertIsNone(self.tick()['vc_meeting_id'])

    def test_supervisor_does_not_block_normal_observation_or_receive_others_presence(self):
        self.store.create_session(owner_open_id='ou_C', meeting_no='123456789', title='special',
            event_calendar_id='other-calendar', event_id='other-calendar/evt-ou_A', now=NOW,
            instance_key=meeting_instance_key('123456789', 'other-calendar', 'evt-ou_A', NOW),
            is_supervisor_session=True)
        self.assertEqual(self.tick()['vc_meeting_id'], 'vc-1')
        self.assertEqual(self.store.list_sessions('ou_C')[0]['phase'], 'running')

    def test_candidate_resolution_has_one_shared_deadline_and_incomplete_evidence_is_unknown(self):
        ticks = iter((0.0, 0.0, 11.0))
        self.observer.monotonic = lambda: next(ticks)
        self.observer.timeout_s = 10
        self.observer._resolve = lambda number, token, diagnostic, active=None: ['vc-first', 'vc-second']
        budgets = []
        def details(identifier, token, *, timeout_s=None):
            budgets.append(timeout_s)
            return {'meeting_no': '123456789', 'start_time': NOW, 'status': 2,
                    'participants': [{'id': 'ou_A', 'status': 2}]}
        self.observer._details = details
        self.assertIsNone(self.tick()['vc_meeting_id'])
        self.assertEqual(budgets, [10.0])

    def test_rescheduled_supervisor_reuse_keeps_coexisting_sessions_bindable(self):
        def create(start):
            return self.store.create_session(
                owner_open_id='ou_C', meeting_no='123456789', title='special',
                event_calendar_id='cal-C', event_id='evt-C', now=start,
                instance_key=meeting_instance_key('123456789', 'cal-C', 'evt-C', start),
                is_supervisor_session=True)
        first, _ = create(NOW - 1800)
        _, existing = create(NOW)
        self.assertTrue(existing)
        self.api.user_info = {'open_id': 'ou_C', 'user_id': 'ou_C_user'}
        self.api.participants = [{'id': 'ou_C', 'status': 2}]
        self.observer.observe(self.store.require_session(first['session_id']))
        row = self.store.require_session(first['session_id'])
        self.assertEqual((row['vc_meeting_id'], row['owner_presence']), ('vc-1', 'present'))
        self.assertTrue(self.store.bind_vc_meeting(self.sid, 'vc-1'))


class ObserverDiagnosticTests(_ObserverFixture):
    def diagnostic(self, action=None):
        with self.assertLogs('advisor.meeting_observer', level='INFO') as captured:
            (action or self.tick)()
        messages = [record.getMessage() for record in captured.records
                    if record.getMessage().startswith('meeting observation:')]
        self.assertEqual(len(messages), 1, captured.output)
        message = messages[0]
        self.assertIn('session=' + self.sid, message)
        self.assertIn('meeting=123456789 owner=ou_A', message)
        return json.loads(message.split(' diagnostic=', 1)[1]), message

    def test_empty_and_nonmatching_active_meetings_are_distinguishable(self):
        self.api.active = False
        data, _ = self.diagnostic()
        self.assertEqual(data['reason'], 'no_candidates')
        self.assertEqual(data['lookup_source'], 'user_active_meeting')
        self.assertEqual(data['lookup_denied_code'], 99991679)
        self.assertEqual(data['active_meeting_count'], 0)
        self.api.active = True
        self.api.number = '999888777'
        data, _ = self.diagnostic()
        self.assertEqual(data['reason'], 'no_candidates')
        self.assertEqual(data['active_meeting_count'], 1)
        self.assertIsNone(self.store.require_session(self.sid)['vc_meeting_id'])

    def test_list_by_number_empty_and_incomplete_page(self):
        original = self.api
        response = {'has_more': False, 'meeting_briefs': []}
        self.observer._open = lambda req, **kw: (
            success(response) if '/list_by_no' in req.full_url else original(req, **kw))
        data, _ = self.diagnostic()
        self.assertEqual((data['reason'], data['lookup_source']),
                         ('no_candidates', 'list_by_no'))
        response['has_more'] = True
        data, _ = self.diagnostic()
        self.assertEqual(data['reason'], 'incomplete_candidate_page')
        self.assertEqual(data['endpoint'], '/vc/v1/meetings/list_by_no')

    def test_presence_failures_explain_owner_match_and_status(self):
        cases = [(None, 'participants_unavailable', 0),
                 ([], 'owner_not_found', 0),
                 ([{'id': 'ou_other', 'status': 2}], 'owner_not_found', 0),
                 ([{'id': 'ou_A', 'status': 2}] * 2, 'owner_multiple_matches', 2),
                 ([{'id': 'ou_A', 'status': 4}], 'owner_left', 1),
                 ([{'id': 'ou_A', 'status': '2'}], 'owner_status_unknown', 1)]
        for people, reason, count in cases:
            with self.subTest(reason=reason, people=people):
                self.api.participants = people
                data, _ = self.diagnostic()
                self.assertEqual(data['reason'], 'no_matching_candidate')
                evidence = data['candidates'][0]
                self.assertEqual(evidence['presence_reason'], reason)
                self.assertEqual(evidence['owner_match_count'], count)
                self.assertEqual(evidence['meeting_id'], 'vc-1')
                self.assertEqual(evidence['start_time'], NOW)
                row = self.store.require_session(self.sid)
                self.assertEqual(row['phase'], 'running')
                self.assertIsNone(row['vc_meeting_id'])
                self.assertIsNone(row['observed_at'])
        self.assertEqual(data['candidates'][0]['owner_status_types'], ['str'])

    def test_candidate_number_and_time_filters_include_evidence(self):
        original = self.observer._details
        for fields, reason in [({'meeting_no': '999888777'}, 'meeting_number_mismatch'),
                               ({'start_time': NOW - 7200}, 'occurrence_time_mismatch')]:
            with self.subTest(reason=reason):
                self.observer._details = lambda *args, **kwargs: {
                    **original(*args, **kwargs), **fields}
                data, _ = self.diagnostic()
                self.assertEqual(data['reason'], 'no_matching_candidate')
                self.assertEqual(data['candidates'][0]['reason'], reason)
                self.assertEqual(data['occurrence_start'], NOW)
        self.assertEqual(data['candidates'][0]['start_delta_s'], -7200)

    def test_ambiguity_and_candidate_budget_are_distinguishable(self):
        self.observer._resolve = lambda *args: ['vc-1', 'vc-2']
        self.observer._details = lambda *args, **kwargs: {
            'meeting_no': '123456789', 'start_time': NOW,
            'participants': [{'id': 'ou_A', 'status': 2}]}
        data, _ = self.diagnostic()
        self.assertEqual((data['reason'], data['match_count']), ('ambiguous_candidates', 2))
        ticks = iter((0.0, 0.0, 11.0))
        self.observer.monotonic = lambda: next(ticks)
        data, _ = self.diagnostic()
        self.assertEqual(data['reason'], 'candidate_budget_exhausted')
        self.assertEqual((data['candidate_count'], data['examined_count']), (2, 1))
        self.assertIsNone(self.store.require_session(self.sid)['vc_meeting_id'])

    def test_binding_conflict_identifies_competing_session_without_stream_token(self):
        peer = self.create_session('ou_B', '123456789')
        data, message = self.diagnostic()
        self.assertEqual(data['reason'], 'binding_conflict')
        self.assertEqual(data['binding']['conflict_count'], 1)
        self.assertEqual(data['binding']['peers'][0]['session_id'], peer)
        self.assertIn('meeting_instance_key', data['binding']['peers'][0])
        self.assertNotIn(self.store.session_token(peer)['stream_token'], message)
        self.assertIsNone(self.store.require_session(self.sid)['vc_meeting_id'])

    def test_store_rejection_diagnostic_uses_current_transaction_state(self):
        self.assertTrue(self.store.bind_vc_meeting(self.sid, 'vc-existing'))
        diagnostic = {}
        self.assertFalse(self.store.bind_vc_meeting(self.sid, 'vc-other',
                                                   diagnostic=diagnostic))
        self.assertEqual(diagnostic, {'reason': 'binding_already_bound',
                                      'vc_meeting_id': 'vc-existing'})
        self.store.set_phase(self.sid, 'draining')
        self.assertFalse(self.store.bind_vc_meeting(self.sid, 'vc-existing',
                                                   diagnostic=diagnostic))
        self.assertEqual(diagnostic['reason'], 'binding_session_inactive')
        self.assertEqual(diagnostic['phase'], 'draining')

    def test_missing_scope_and_unavailable_auth_are_logged(self):
        self.auth.scopes = []
        data, _ = self.diagnostic()
        self.assertEqual(data['reason'], 'missing_scope')
        for failure, reason in [(AuthorizationRequired('https://secret'), 'authorization_required'),
                                (AuthUnavailable('secret'), 'auth_unavailable')]:
            with self.subTest(reason=reason):
                with patch.object(self.auth, 'get_token', side_effect=failure):
                    data, message = self.diagnostic()
                self.assertEqual(data['reason'], reason)
                self.assertNotIn('secret', message)

    def test_api_failure_logs_endpoint_and_codes_without_response_body(self):
        self.tick()  # bind successfully first
        original = self.api
        def fail(req, **kwargs):
            if '/meetings/vc-1' in req.full_url:
                raise HTTPError(req.full_url, 403, 'secret-error', {},
                                Reply(b'{"code":1234,"msg":"secret-body"}'))
            return original(req, **kwargs)
        self.observer._open = fail
        data, message = self.diagnostic()
        self.assertEqual(data['reason'], 'api_error')
        self.assertEqual(data['endpoint'], '/vc/v1/meetings/vc-1')
        self.assertEqual((data['http_status'], data['api_code']), (403, 1234))
        for secret in ('secret-error', 'secret-body', 'user-token', 'Authorization'):
            self.assertNotIn(secret, message)
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'running')

    def test_network_and_invalid_response_failures(self):
        for response, reason in [(TimeoutError('secret-network'), 'transport_error'),
                                 (Reply(b'secret-invalid-json'), 'invalid_response')]:
            with self.subTest(reason=reason):
                with patch.object(self.observer, '_open', side_effect=(
                        response if isinstance(response, Exception) else None),
                        return_value=response):
                    data, message = self.diagnostic()
                self.assertEqual(data['reason'], reason)
                self.assertEqual(data['endpoint'], '/authen/v1/user_info')
                self.assertNotIn('secret', message)

    def test_token_refresh_and_recovery_are_visible(self):
        original = self.api
        failures = [True]
        def expired(req, **kwargs):
            if failures and '/user_info' in req.full_url:
                failures.pop()
                return Reply(b'{"code":99991668,"msg":"secret"}')
            return original(req, **kwargs)
        self.observer._open = expired
        data, message = self.diagnostic()
        self.assertEqual(data['reason'], 'bound')
        self.assertTrue(data['token_refreshed'])
        self.assertEqual(data['rejected_token_code'], 99991668)
        self.assertEqual(self.auth.refreshes, 1)
        self.assertNotIn('secret', message)
        self.api.detail_error = True
        self.diagnostic()
        self.api.detail_error = False
        data, _ = self.diagnostic()
        self.assertEqual(data['reason'], 'observed')
        self.assertTrue(data['observation_applied'])
        self.assertEqual(data['owner_presence'], 'present')
        self.api.status = 3
        data, _ = self.diagnostic()
        self.assertEqual(data['phase'], 'draining')

    def test_bound_meeting_number_mismatch_is_visible(self):
        self.tick()
        self.api.number = '999888777'
        data, _ = self.diagnostic()
        self.assertEqual(data['reason'], 'bound_meeting_number_mismatch')
        self.assertEqual(data['actual_meeting_no'], '999888777')

    def test_stable_results_are_throttled_per_session_but_changes_log_immediately(self):
        self.api.active = False
        self.diagnostic()
        with self.assertNoLogs('advisor.meeting_observer', level='INFO'):
            self.tick()
        # A clock rollback must not silence diagnostics until the old time catches up.
        self.now = NOW - 1
        self.diagnostic()
        self.now += DIAGNOSTIC_INTERVAL_S
        _, message = self.diagnostic()
        self.assertIn('suppressed=0', message)
        with self.assertNoLogs('advisor.meeting_observer', level='INFO'):
            self.tick()
        self.now += DIAGNOSTIC_INTERVAL_S
        _, message = self.diagnostic()
        self.assertIn('suppressed=1', message)
        other = self.create_session('ou_B', '999888777')
        self.api.user_info = {'open_id': 'ou_B'}
        with self.assertLogs('advisor.meeting_observer', level='INFO') as captured:
            self.observer.observe(self.store.require_session(other))
        self.assertIn(other, captured.output[0])
        self.api.active = True
        data, _ = self.diagnostic()
        self.assertEqual(data['reason'], 'bound')

    def test_diagnostic_candidate_samples_and_session_cache_are_bounded(self):
        self.observer._resolve = lambda *args: [
            'vc-' + str(n) for n in range(MAX_DIAGNOSTIC_CANDIDATES + 2)]
        self.observer._details = lambda *args, **kwargs: {
            'meeting_no': '123456789', 'start_time': NOW, 'participants': []}
        data, _ = self.diagnostic()
        self.assertTrue(data['candidates_truncated'])
        self.assertEqual(len(data['candidates']), MAX_DIAGNOSTIC_CANDIDATES)
        session = self.store.require_session(self.sid)
        with patch('advisor.meeting_observer.LOG.info'):
            for index in range(MAX_DIAGNOSTIC_SESSIONS + 1):
                self.observer._report({**session, 'session_id': str(index)}, data)
        self.assertEqual(len(self.observer._diagnostics), MAX_DIAGNOSTIC_SESSIONS)



class WaitingObserverTests(_ObserverFixture):
    initial_phase = 'waiting'

    def notices(self):
        from advisor.control import ControlPlane
        return [row for row in ControlPlane(self.store).notifications(now=self.now)
                if row['kind'] == 'session.binding_mismatch']

    def enter_y(self):
        self.api.active_entries = [{'meeting_no': '987654321', 'meeting_id': 'vc-Y',
                                    'meeting_title': '会议 Y'}]

    def test_mismatch_is_visible_and_deduped_across_observer_restarts(self):
        self.enter_y()
        row = self.tick()
        self.assertEqual((row['phase'], row['vc_meeting_id']), ('waiting', None))
        self.tick()
        self.observer = FeishuMeetingObserver(self.store, self.auth, opener=self.api,
                                              clock=lambda: self.now)
        self.tick()
        notices = self.notices()
        self.assertEqual(len(notices), 1)
        payload = json.loads(notices[0]['payload'])
        self.assertEqual(payload['meeting_no'], '123456789')
        self.assertEqual(payload['alternatives'][0]['meeting_id'], 'vc-Y')
        self.assertEqual(payload['alternatives'][0]['title'], '会议 Y')

    def test_leaving_y_does_not_end_or_activate_x(self):
        self.enter_y()
        self.tick()
        self.api.active_entries = []
        row = self.tick()
        self.assertEqual((row['phase'], row['vc_meeting_id']), ('waiting', None))
        self.assertIsNone(row['binding_mismatch'])

    def test_correcting_to_x_binds_and_activates(self):
        self.enter_y()
        self.tick()
        del self.api.active_entries
        row = self.tick()
        self.assertEqual((row['phase'], row['vc_meeting_id']), ('running', 'vc-1'))
        self.assertIsNone(row['binding_mismatch'])
        self.assertEqual(row['activated_at'], NOW + 3)

    def test_x_and_y_do_not_cause_automatic_switch(self):
        self.api.active_entries = [{'meeting_no': '987654321', 'meeting_id': 'vc-Y'},
                                   {'meeting_no': '123456789', 'meeting_id': 'vc-1'}]
        row = self.tick()
        self.assertEqual(row['vc_meeting_id'], 'vc-1')
        self.assertFalse(self.notices())

    def test_multiple_other_meetings_are_all_reported(self):
        self.enter_y()
        self.api.active_entries.append({'meeting_no': '111222333', 'meeting_id': 'vc-Z'})
        self.tick()
        self.assertEqual(len(json.loads(self.notices()[0]['payload'])['alternatives']), 2)
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'waiting')

    def test_bad_active_response_never_proves_mismatch(self):
        self.api.active_entries = [{'meeting_id': 'vc-Y'}]
        self.assertEqual(self.tick()['phase'], 'waiting')
        self.assertFalse(self.notices())

    def test_target_details_failure_does_not_activate(self):
        self.api.detail_error = True
        self.assertEqual(self.tick()['phase'], 'waiting')
        self.assertIsNone(self.store.require_session(self.sid)['activated_at'])

if __name__ == '__main__':
    unittest.main()
