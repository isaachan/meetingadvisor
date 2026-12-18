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
from urllib import error, parse, request

from .auth_client import AuthUnavailable, AuthorizationRequired
from .meeting_identity import occurrence_anchor

LOG = logging.getLogger(__name__)
BASE_URL = 'https://open.feishu.cn/open-apis'
VC_SCOPE = 'vc:meeting.meetingevent:read'
MAX_BODY = 262_144
TOKEN_INVALID = {20005, 99991661, 99991663, 99991668, 99991677}
LIST_BY_NO_DENIED = {99991672, 99991679}
DIAGNOSTIC_INTERVAL_S = 300
MAX_DIAGNOSTIC_SESSIONS = 1024
MAX_DIAGNOSTIC_CANDIDATES = 10


class ObservationUnavailable(Exception):
    def __init__(self, code=None, *, reason='api_error', endpoint=None,
                 http_status=None, error_type=None):
        self.code = code
        self.diagnostic = {'reason': reason, 'endpoint': endpoint,
                           'api_code': code if type(code) is int else None,
                           'http_status': http_status, 'error_type': error_type}
        super().__init__('meeting observation unavailable')


def _timestamp(value):
    if isinstance(value, dict):
        value = value.get('timestamp')
    if isinstance(value, str) and value.isdecimal():
        value = int(value)
    return value if type(value) is int and 0 < value < 10**11 else None


class FeishuMeetingObserver:
    def __init__(self, store, auth, *, base_url=BASE_URL, timeout_s=10,
                 max_age_s=60, clock=time.time, opener=None, monotonic=time.monotonic):
        self.store, self.auth = store, auth
        self.base_url = base_url.rstrip('/')
        self.timeout_s = timeout_s
        self.max_age_s = max_age_s
        self.clock = clock
        self.monotonic = monotonic
        self._open = opener or request.build_opener(request.ProxyHandler({})).open
        self._user_ids = {}
        self._lookup_denied = False
        self._lookup_denied_code = None
        self._notified_at = {}
        self._diagnostics = OrderedDict()
        self._diagnostic_lock = threading.Lock()

    def _get(self, path, token, query=None, *, timeout_s=None):
        url = self.base_url + path
        if query:
            url += '?' + parse.urlencode(query)
        req = request.Request(url, headers={
            'Authorization': 'Bearer ' + token, 'Accept': 'application/json'})
        try:
            with self._open(req, timeout=self.timeout_s if timeout_s is None
                            else min(self.timeout_s, timeout_s)) as response:
                raw = response.read(MAX_BODY + 1)
        except error.HTTPError as exc:
            try:
                raw = exc.read(MAX_BODY + 1)
                result = json.loads(raw) if len(raw) <= MAX_BODY else {}
            except (ValueError, OSError):
                result = {}
            raise ObservationUnavailable(result.get('code') if isinstance(result, dict)
                                         else None, endpoint=path,
                                         http_status=exc.code) from None
        except (error.URLError, TimeoutError, OSError) as exc:
            raise ObservationUnavailable(reason='transport_error', endpoint=path,
                                         error_type=type(exc).__name__) from None
        try:
            result = json.loads(raw) if len(raw) <= MAX_BODY else {}
        except (ValueError, UnicodeDecodeError):
            raise ObservationUnavailable(reason='invalid_response', endpoint=path) from None
        if not isinstance(result, dict) or result.get('code') != 0:
            raise ObservationUnavailable(result.get('code') if isinstance(result, dict) else None,
                                         endpoint=path)
        data = result.get('data')
        if not isinstance(data, dict):
            raise ObservationUnavailable(reason='invalid_response', endpoint=path)
        return data

    def _ids(self, owner, token):
        if owner not in self._user_ids:
            data = self._get('/authen/v1/user_info', token)
            ids = {data[key] for key in ('open_id', 'user_id', 'union_id')
                   if isinstance(data.get(key), str) and data[key]}
            if owner not in ids:
                raise ObservationUnavailable(reason='token_owner_mismatch',
                                             endpoint='/authen/v1/user_info')
            self._user_ids[owner] = ids
        return self._user_ids[owner]

    def _active_meetings(self, token, diagnostic):
        data = self._get('/vc/v1/bots/user_active_meeting', token)
        meetings = data.get('meetings')
        if not isinstance(meetings, list):
            raise ObservationUnavailable(reason='invalid_active_meetings',
                                         endpoint='/vc/v1/bots/user_active_meeting')
        diagnostic['active_meeting_count'] = len(meetings)
        result = {}
        for item in meetings:
            if (not isinstance(item, dict) or not item.get('meeting_id')
                    or not str(item.get('meeting_no', '')).isdigit()):
                raise ObservationUnavailable(reason='invalid_active_meetings',
                                             endpoint='/vc/v1/bots/user_active_meeting')
            identifier = str(item['meeting_id'])
            result[identifier] = {'meeting_id': identifier,
                'meeting_no': str(item['meeting_no']),
                'title': str(item.get('meeting_title') or item.get('topic') or '')[:120]}
        return list(result.values())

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

    def _details(self, meeting_id, token, *, timeout_s=None):
        data = self._get('/vc/v1/meetings/' + parse.quote(meeting_id, safe=''),
                         token, {'with_participants': 'true'}, timeout_s=timeout_s)
        meeting = data.get('meeting')
        if not isinstance(meeting, dict):
            raise ObservationUnavailable(reason='invalid_meeting_details',
                                         endpoint='/vc/v1/meetings/' + str(meeting_id))
        return meeting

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

    @staticmethod
    def _presence_evidence(meeting, owner_ids):
        people = meeting.get('participants')
        evidence = {'owner_presence': 'unknown', 'participants_count': None,
                    'owner_match_count': 0, 'owner_statuses': [], 'owner_status_types': []}
        if not isinstance(people, list):
            return {**evidence, 'presence_reason': 'participants_unavailable'}
        matched = [person for person in people if isinstance(person, dict)
                   and str(person.get('id')) in owner_ids]
        evidence.update(participants_count=len(people), owner_match_count=len(matched),
                        owner_statuses=[person.get('status') if type(person.get('status')) is int
                                        else None for person in matched[:10]],
                        owner_status_types=[type(person.get('status')).__name__
                                            for person in matched[:10]])
        if len(matched) != 1:
            return {**evidence, 'presence_reason': 'owner_not_found' if not matched
                    else 'owner_multiple_matches'}
        status = matched[0].get('status')
        presence = {2: 'present', 4: 'left'}.get(
            status if isinstance(status, int) else -1, 'unknown')
        return {**evidence, 'owner_presence': presence,
                'presence_reason': 'owner_present' if presence == 'present' else
                'owner_left' if presence == 'left' else 'owner_status_unknown'}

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
