"""Shared user-token VC transport, identity and meeting evidence parsing."""
import json
import re
from urllib import error, parse, request

from .errors import CalendarError
from .persistence import ADHOC_CALENDAR_ID

BASE_URL = 'https://open.feishu.cn/open-apis'
VC_SCOPE = 'vc:meeting.meetingevent:read'
MAX_BODY = 262_144
TOKEN_INVALID = {20005, 99991661, 99991663, 99991668, 99991677}
ID_TEXT = re.compile(r'[A-Za-z0-9_.@~-]{1,256}\Z')


class ObservationUnavailable(Exception):
    def __init__(self, code=None, *, reason='api_error', endpoint=None,
                 http_status=None, error_type=None):
        self.code = code
        self.diagnostic = {'reason': reason, 'endpoint': endpoint,
                           'api_code': code if type(code) is int else None,
                           'http_status': http_status, 'error_type': error_type}
        super().__init__('meeting observation unavailable')


def timestamp(value):
    if isinstance(value, dict):
        value = value.get('timestamp')
    if isinstance(value, str) and value.isdecimal():
        value = int(value)
    return value if type(value) is int and 0 < value < 10**11 else None


class VcPresence:
    def __init__(self, auth, *, base_url=BASE_URL, timeout_s=10, opener=None):
        self.auth = auth
        self.base_url = base_url.rstrip('/')
        self.timeout_s = timeout_s
        self._open = opener or request.build_opener(request.ProxyHandler({})).open
        self._user_ids = {}

    def _authorized(self, owner, action):
        credential = self.auth.get_token(owner)
        if VC_SCOPE not in credential.get('scopes', []):
            raise ObservationUnavailable(reason='missing_scope')
        token = credential['access_token']
        try:
            return action(token)
        except ObservationUnavailable as exc:
            if exc.code not in TOKEN_INVALID:
                raise
            fresh = self.auth.get_token(owner, rejected_token=token)
            return action(fresh['access_token'])

    def active(self, owner):
        return self._authorized(owner, lambda token: self._active_meetings(token, {}))

    def details(self, owner, meeting_id):
        return self._authorized(owner, lambda token: self._details(meeting_id, token))

    def identities(self, owner):
        return self._authorized(owner, lambda token: self._ids(owner, token))

    @staticmethod
    def present_any(meeting, owner_ids):
        return any(isinstance(person, dict) and person.get('id') in owner_ids
                   and type(person.get('status')) is int and person['status'] == 2
                   for person in meeting.get('participants') or [])

    @staticmethod
    def instant_binding(meeting, owner_ids, meeting_id, meeting_no):
        if not isinstance(meeting, dict) or str(meeting.get('meeting_no')) != str(meeting_no):
            raise CalendarError('meeting_not_found')
        if meeting.get('status') != 2:
            raise CalendarError('meeting_not_live')
        host = meeting.get('host_user')
        host_id = host.get('id') if isinstance(host, dict) else None
        if not isinstance(host_id, str) or not ID_TEXT.fullmatch(host_id):
            host_id = None
        active = set()
        for person in meeting.get('participants') or []:
            if not isinstance(person, dict) or person.get('status') != 2:
                continue
            identifier = person.get('id')
            if not isinstance(identifier, str) or not ID_TEXT.fullmatch(identifier):
                continue
            active.add(identifier)
            if host_id is None and person.get('is_host') is True:
                host_id = identifier
        return {'kind': 'instant', 'event_calendar_id': ADHOC_CALENDAR_ID,
                'event_id': meeting_id, 'title': (meeting.get('topic') or '即时会议')[:120],
                'description': '', 'organizer': host_id or '',
                'organizer_ok': host_id is not None and host_id in owner_ids,
                'attendees': active, 'chat_attendee_ids': [], 'caller_ids': set(owner_ids),
                'start': timestamp(meeting.get('start_time')) or 0,
                'end': timestamp(meeting.get('end_time')) or 0,
                'vc_meeting_id': meeting_id}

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
        if len(raw) > MAX_BODY:
            raise ObservationUnavailable(reason='meeting_too_large', endpoint=path)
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


    def _details(self, meeting_id, token, *, timeout_s=None):
        data = self._get('/vc/v1/meetings/' + parse.quote(meeting_id, safe=''),
                         token, {'with_participants': 'true', 'user_id_type': 'open_id'},
                         timeout_s=timeout_s)
        meeting = data.get('meeting')
        if not isinstance(meeting, dict):
            raise ObservationUnavailable(reason='invalid_meeting_details',
                                         endpoint='/vc/v1/meetings/' + str(meeting_id))
        return meeting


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

