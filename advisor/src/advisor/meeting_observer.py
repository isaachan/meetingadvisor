"""Owner-token observation of ordinary Feishu meetings (SM-08).

The user-token fallback follows studies/meeting-events/poll_user.py. Absence
from user_active_meeting only means "not currently resolvable"; it never
proves a departure. Only an explicit participant status=4 in a bound meeting
can pause a session. All other unavailable observations are unknown.
"""
import json
import logging
import threading
import time
from collections import OrderedDict
from urllib import error

from .auth_client import AuthUnavailable, AuthorizationRequired
from .meeting_identity import occurrence_anchor
from .vc_presence import (BASE_URL, VC_SCOPE, MAX_BODY, TOKEN_INVALID,
                          ObservationUnavailable, VcPresence, timestamp as _timestamp)

LOG = logging.getLogger(__name__)
LIST_BY_NO_DENIED = {99991672, 99991679}
DIAGNOSTIC_INTERVAL_S = 300
MAX_DIAGNOSTIC_SESSIONS = 1024
MAX_DIAGNOSTIC_CANDIDATES = 10


class FeishuMeetingObserver(VcPresence):
    def __init__(self, store, auth, *, base_url=BASE_URL, timeout_s=10,
                 max_age_s=60, clock=time.time, opener=None, monotonic=time.monotonic):
        super().__init__(auth, base_url=base_url, timeout_s=timeout_s, opener=opener)
        self.store = store
        self.max_age_s = max_age_s
        self.clock = clock
        self.monotonic = monotonic
        self._lookup_denied = False
        self._lookup_denied_code = None
        self._notified_at = {}
        self._diagnostics = OrderedDict()
        self._diagnostic_lock = threading.Lock()


    def _resolve(self, meeting_no, token, diagnostic, active=None):
        if not self._lookup_denied:
            diagnostic['lookup_source'] = 'list_by_no'
            now = int(self.clock())
            try:
                data = self._get('/vc/v1/meetings/list_by_no', token, {
                    'meeting_no': meeting_no, 'start_time': now - 3600,
                    'end_time': now, 'page_size': 50})
                if data.get('has_more'):
                    raise ObservationUnavailable(reason='incomplete_candidate_page',
                                                 endpoint='/vc/v1/meetings/list_by_no')
                briefs = data.get('meeting_briefs')
                if not isinstance(briefs, list):
                    raise ObservationUnavailable(reason='invalid_candidate_list',
                                                 endpoint='/vc/v1/meetings/list_by_no')
                return list(dict.fromkeys(str(item['id']) for item in briefs
                                          if isinstance(item, dict) and item.get('id')))
            except ObservationUnavailable as exc:
                if exc.code not in LIST_BY_NO_DENIED:
                    raise
                self._lookup_denied_code = exc.code
                self._lookup_denied = True
        diagnostic.update(lookup_source='user_active_meeting',
                          lookup_denied_code=self._lookup_denied_code)
        active = self._active_meetings(token, diagnostic) if active is None else active
        return [item['meeting_id'] for item in active if item['meeting_no'] == meeting_no]


    def _observe(self, session, token, now, diagnostic):
        owner = session['owner_open_id']
        owner_ids = self._ids(owner, token)
        meeting_id = session['vc_meeting_id']
        if not meeting_id:
            anchor = occurrence_anchor(session)
            active = None
            if session['phase'] == 'waiting':
                active = self._active_meetings(token, diagnostic)
                mismatch = active if active and not any(
                    item['meeting_no'] == session['meeting_no'] for item in active) else []
                self.store.record_binding_mismatch(session['session_id'], mismatch,
                                                   now=now)
                if mismatch:
                    diagnostic.update(reason='active_meeting_mismatch',
                                      other_meetings=mismatch)
                    return
            candidates = self._resolve(session['meeting_no'], token, diagnostic, active)
            diagnostic.update(candidate_count=len(candidates), match_count=0,
                              examined_count=0, candidates=[], candidate_reasons={},
                              candidates_truncated=len(candidates) > MAX_DIAGNOSTIC_CANDIDATES,
                              occurrence_start=anchor[1] if anchor else None)
            matches = []
            deadline = self.monotonic() + self.timeout_s
            for candidate in candidates:
                remaining = deadline - self.monotonic()
                if remaining <= 0:
                    diagnostic['reason'] = 'candidate_budget_exhausted'
                    return  # unexamined candidates cannot prove uniqueness
                evidence: dict[str, object] = {'meeting_id': candidate}
                if len(diagnostic['candidates']) < MAX_DIAGNOSTIC_CANDIDATES:
                    diagnostic['candidates'].append(evidence)
                diagnostic['examined_count'] += 1
                detail = self._details(candidate, token, timeout_s=remaining)
                evidence.update(self._candidate_evidence(session, detail, owner_ids, anchor))
                reason = evidence['reason']
                counts = diagnostic['candidate_reasons']
                counts[reason] = counts.get(reason, 0) + 1
                if evidence.get('owner_presence') == 'present':
                    matches.append((candidate, detail))
                    diagnostic['match_count'] = len(matches)
            if len(matches) != 1:
                diagnostic['reason'] = ('no_candidates' if not candidates else
                                        'no_matching_candidate' if not matches else
                                        'ambiguous_candidates')
                return  # incomplete or ambiguous evidence is always unknown
            meeting_id, meeting = matches[0]
            binding = {}
            if not self.store.bind_vc_meeting(session['session_id'], meeting_id,
                                              diagnostic=binding):
                diagnostic.update(reason=binding.get('reason', 'binding_rejected'),
                                  binding=binding)
                return
            diagnostic['reason'] = 'bound'
        else:
            meeting = self._details(meeting_id, token)
            if str(meeting.get('meeting_no')) != session['meeting_no']:
                diagnostic.update(reason='bound_meeting_number_mismatch',
                                  actual_meeting_no=str(meeting.get('meeting_no'))[:64])
                return
            diagnostic['reason'] = 'observed'
        status = meeting.get('status')
        diagnostic.update(self._presence_evidence(meeting, owner_ids))
        diagnostic.update(vc_meeting_id=meeting_id,
                          meeting_status=status if type(status) is int else None,
                          meeting_status_type=type(status).__name__)
        applied = self.store.apply_observation(
            session['session_id'], owner_presence=diagnostic['owner_presence'],
            meeting_status='ended' if status == 3 else 'in_progress' if status == 2 else 'unknown',
            observed_at=now, now=self.clock(), max_age_s=self.max_age_s)
        diagnostic.update(observation_applied=applied['applied'],
                          observation_reason=applied.get('reason'), phase=applied['phase'])

    def _candidate_evidence(self, session, meeting, owner_ids, anchor):
        start = _timestamp(meeting.get('start_time'))
        evidence: dict[str, object] = {'meeting_no': str(meeting.get('meeting_no'))[:64],
                                      'start_time': start}
        if str(meeting.get('meeting_no')) != session['meeting_no']:
            return {**evidence, 'reason': 'meeting_number_mismatch'}
        if start and anchor and abs(start - anchor[1]) > 3600:
            return {**evidence, 'reason': 'occurrence_time_mismatch',
                    'start_delta_s': start - anchor[1]}
        presence = self._presence_evidence(meeting, owner_ids)
        return {**evidence, **presence, 'reason': presence['presence_reason']}


    def observe(self, session):
        owner = session['owner_open_id']
        diagnostic = {'lookup_source': 'bound_meeting' if session['vc_meeting_id'] else
                      'user_active_meeting' if self._lookup_denied else 'list_by_no',
                      'vc_meeting_id': session['vc_meeting_id'], 'phase': session['phase'],
                      'meeting_instance_key': session['meeting_instance_key'],
                      'is_supervisor_session': bool(session['is_supervisor_session'])}
        try:
            credential = self.auth.get_token(owner)
            if VC_SCOPE not in credential.get('scopes', []):
                diagnostic['reason'] = 'missing_scope'
                self._notify_reauthorize(session)
                return
            token = credential['access_token']
            try:
                self._observe(session, token, self.clock(), diagnostic)
            except ObservationUnavailable as exc:
                if exc.code not in TOKEN_INVALID:
                    raise
                diagnostic['token_refreshed'] = True
                diagnostic['rejected_token_code'] = exc.code
                credential = self.auth.get_token(owner, rejected_token=token)
                self._observe(session, credential['access_token'], self.clock(), diagnostic)
        except AuthorizationRequired:
            diagnostic['reason'] = 'authorization_required'
            self._notify_reauthorize(session)
        except AuthUnavailable:
            diagnostic['reason'] = 'auth_unavailable'
        except ObservationUnavailable as exc:
            diagnostic.update(exc.diagnostic)
        finally:
            if 'reason' in diagnostic:
                self._report(session, diagnostic)

    def _report(self, session, diagnostic):
        """Log evidence changes immediately and repeat stable results every 5 min."""
        signature = json.dumps(diagnostic, sort_keys=True, ensure_ascii=True)
        now = self.clock()
        session_id = session['session_id']
        with self._diagnostic_lock:
            previous, last_at, suppressed = self._diagnostics.pop(
                session_id, (None, 0, 0))
            if (signature == previous and 0 <= now - last_at < DIAGNOSTIC_INTERVAL_S):
                self._diagnostics[session_id] = (previous, last_at, suppressed + 1)
                return
            self._diagnostics[session_id] = (signature, now, 0)
            if len(self._diagnostics) > MAX_DIAGNOSTIC_SESSIONS:
                self._diagnostics.popitem(last=False)
        LOG.info('meeting observation: session=%s meeting=%s owner=%s '
                 'reason=%s suppressed=%s diagnostic=%s',
                 session_id, session['meeting_no'], session['owner_open_id'],
                 diagnostic['reason'], suppressed, signature)

    def _notify_reauthorize(self, session):
        now = self.clock()
        if now - self._notified_at.get(session['session_id'], 0) < 3600:
            return
        try:
            url = self.auth.authorize_url(session['owner_open_id'], 'meeting:observe')
            self.store.insert_owner_notice(
                session['session_id'], session['owner_open_id'],
                '会参谋暂时无法确认你是否在会。请打开链接重新授权飞书：\n' + url,
                now=now, dedupe_s=3600, provider='meeting-observer')
            self._notified_at[session['session_id']] = now
        except (AuthUnavailable, error.HTTPError, error.URLError, OSError, KeyError):
            LOG.info('meeting observation authorization unavailable: session=%s',
                     session['session_id'])
