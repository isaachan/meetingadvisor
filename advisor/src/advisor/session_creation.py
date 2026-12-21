"""Shared session creation for the normal API and the explicit supervisor use case.

``SessionCreator`` owns everything that happens once a caller is admitted to a
meeting: the credentials gate, occurrence resolution, materials, persistence
and the capture parameters. It knows neither HTTP nor who is allowed to join;
callers supply the admission decision as a callback.
"""
import logging

from .auth_client import AuthUnavailable, AuthorizationRequired
from .errors import ApiError, CalendarError, StateError, state_error
from .feishu_docs import DocsFetch
from .persistence import ADHOC_CALENDAR_ID, meeting_instance_key

LOG = logging.getLogger(__name__)


class SessionCreator:
    def __init__(self, store, *, auth, calendar, ingest_url, clock, idle_timeout_s,
                 start_session, docs_fetcher=None):
        self.store = store
        self.auth = auth
        self.calendar = calendar
        self.ingest_url = ingest_url.rstrip('/')
        self.clock = clock
        self.idle_timeout_s = idle_timeout_s
        self.start_session = start_session
        self.docs_fetcher = docs_fetcher

    def create(self, body, *, admission, is_supervisor_session=False,
               replace_waiting=None, expected_vc_meeting_id=None):
        owner = body.get('owner_open_id')
        meeting_ref = body.get('meeting_ref') or {}
        meeting_no = meeting_ref.get('no')
        if not isinstance(owner, str) or not owner or not isinstance(meeting_no, str) \
                or not meeting_no.isdigit() or not 6 <= len(meeting_no) <= 12:
            raise ApiError(400, 'bad_message', 'owner_open_id and meeting_ref.no required')

        try:
            self.store.auto_online.require_mode(owner, automatic=False)
        except StateError as exc:
            raise state_error(exc) from None
        self._gate_join_credentials(owner, meeting_no)
        try:
            binding = self.calendar.validate(owner, meeting_ref)
        except CalendarError as exc:
            if exc.code not in ('meeting_not_found', 'outside_window'):
                raise ApiError(409, exc.code, 'calendar validation failed') from None
            binding = self._live_binding(owner, meeting_no, exc)

        admission(owner, binding)

        if replace_waiting:
            # Re-read the current active meeting, never trust a card's Y id
            # after the user left or the same meeting number was reused.
            try:
                live = self.calendar.validate_live(owner, meeting_no)
            except CalendarError as exc:
                raise ApiError(409, exc.code, 'target meeting is no longer available') from None
            if (binding.get('kind') != 'instant' and binding.get('start') and live.get('start')
                    and abs(binding['start'] - live['start']) > 3600):
                raise ApiError(409, 'stale_card', 'calendar and live occurrence differ')
            if live.get('vc_meeting_id') != expected_vc_meeting_id:
                raise ApiError(409, 'stale_card', 'target VC occurrence changed')
            binding = {**binding, 'vc_meeting_id': live['vc_meeting_id']}

        return self._create_bound(body, owner, meeting_no, binding,
                                  is_supervisor_session=is_supervisor_session,
                                  replace_waiting=replace_waiting)

    def create_automatic(self, owner, binding, *, operation_id=None, restart=False,
                         expected_instance=None):
        """Create from freshly verified VC/calendar evidence, bypassing manual validation."""
        self.check_automatic_credentials(owner, binding)
        meeting_no = binding['meeting_no']
        body = {'meeting_ref': {'instance_key': expected_instance}, '_bot_operation_id': operation_id}
        return self._create_bound(body, owner, meeting_no, binding,
                                  activation='auto', auto_restart=restart)

    def check_automatic_credentials(self, owner, binding):
        if not binding.get('vc_meeting_id') or not binding.get('organizer_ok'):
            raise ApiError(409, 'not_organizer', 'verified organizer presence is required')
        self._gate_join_credentials(owner, binding['meeting_no'])

    def _create_bound(self, body, owner, meeting_no, binding, *, is_supervisor_session=False,
                      replace_waiting=None, activation='manual', auto_restart=False):
        expected_instance = (body.get('meeting_ref') or {}).get('instance_key')
        actual_instance = meeting_instance_key(
            meeting_no, binding['event_calendar_id'], binding['event_id'], binding.get('start') or 0)
        if expected_instance and expected_instance != actual_instance:
            raise ApiError(409, 'stale_card', 'meeting occurrence changed; refresh the list')
        description = binding.get('description') or ''
        documents = self._fetch_documents(owner, description)
        try:
            session, existing = self.store.create_session(
                owner_open_id=owner, meeting_no=meeting_no,
                title=binding['title'], event_calendar_id=binding['event_calendar_id'],
                event_id=binding['event_id'], description=description,
                documents=documents.documents,
                material_state='partial' if documents.partial else None,
                now=self.clock(),
                idle_timeout_s=self.idle_timeout_s(),
                instance_key=actual_instance,
                organizer_open_id=binding.get('organizer') or owner,
                vc_meeting_id=binding.get('vc_meeting_id'),
                operation_id=body.get('_bot_operation_id'),
                is_supervisor_session=is_supervisor_session,
                initial_phase='running' if binding.get('vc_meeting_id') else 'waiting',
                waiting_deadline_at=(binding['end'] + 1800 if binding.get('end')
                                     and not binding.get('vc_meeting_id') else None),
                replace_waiting=replace_waiting, activation=activation, auto_restart=auto_restart)
        except StateError as exc:
            failure = state_error(exc)
            if failure.code == 'claim_conflict':
                failure.extra['conflicting_title'] = self.store.claimed_session_title(owner)
            raise failure from None
        assert session is not None
        if not existing:
            self.start_session(session['session_id'])
            if documents.reauthorize:
                self._notify_docs_reauthorize(session['session_id'], owner)
        LOG.info('session created: session=%s meeting=%s owner=%s instance=%s existing=%s',
                 session['session_id'], meeting_no, owner,
                 session['meeting_instance_key'], existing)
        return self.session_response(session, existing=existing)

    def chat_invite_hit(self, owner, binding, caller_ids):
        """v2.6: invite proof via an invited chat group (lazy expansion).

        Only reached when the organizer and direct-invite checks missed;
        validators without chat attendees (empty chat_attendee_ids, the
        pre-v2.6 shape) never trigger the expansion calls.
        """
        if not binding.get('chat_attendee_ids'):
            return False
        try:
            return bool(self.calendar.chat_member_hit(owner, binding, caller_ids))
        except CalendarError as exc:
            raise ApiError(409, exc.code, 'calendar validation failed') from None

    def session_response(self, session, existing=False):
        token_row = self.store.session_token(session['session_id'])
        assert token_row is not None
        return {
            'session_id': session['session_id'], 'meeting_no': session['meeting_no'],
            'title': session['title'], 'phase': session['phase'],
            'meeting_kind': ('instant' if session['event_calendar_id'] == ADHOC_CALENDAR_ID
                             else 'calendar'),
            'meeting_instance_key': session['meeting_instance_key'],
            'started_at': session['started_at'], 'existing': existing,
            'waiting_deadline_at': session['waiting_deadline_at'],
            'is_supervisor_session': bool(session['is_supervisor_session']),
            'activation': session['activation'],
            'recorder_command_args': {
                'session': session['session_id'],
                'event': f"{session['event_calendar_id']}/{session['event_id']}",
                'url': self.ingest_url, 'token': token_row['stream_token'],
            } if session['phase'] == 'running' else None}

    def _gate_join_credentials(self, owner, meeting_no):
        missing = []
        for provider, getter in (('feishu', self.auth.get_token),
                                 ('jira', self.auth.get_jira_token)):
            try:
                getter(owner)
            except AuthorizationRequired:
                if provider == 'feishu':
                    try:
                        url = self.auth.authorize_url(owner, f'join:{meeting_no}')
                    except Exception:
                        raise ApiError(409, 'auth_unavailable', 'auth node unreachable') from None
                    missing.append({'provider': provider, 'authorize_url': url})
                else:
                    try:
                        url = self.auth.credentials_manage_url(owner, provider)
                    except Exception:
                        raise ApiError(409, 'auth_unavailable', 'auth node unreachable') from None
                    missing.append({'provider': provider, 'manage_url': url})
            except AuthUnavailable:
                raise ApiError(409, 'auth_unavailable', 'auth node unreachable') from None
        if missing:
            first = missing[0]
            raise ApiError(409, 'authorization_required', 'join credentials missing',
                           missing_credentials=missing, **first)

    def _live_binding(self, owner, meeting_no, original):
        """Instant-meeting fallback for calendar misses (REQUIREMENTS S1/S6).

        A live VC meeting is authoritative only when the caller is in it and
        either hosts it or is an enabled in-meeting supervisor. Lookup
        failures preserve the calendar verdict (so "not started yet" stays
        outside_window); a missing VC OAuth scope asks for re-authorization.
        """
        validate_live = getattr(self.calendar, 'validate_live', None)
        if validate_live is None:
            raise ApiError(409, original.code, 'calendar validation failed') from None
        try:
            return validate_live(owner, meeting_no)
        except CalendarError as exc:
            if exc.code == 'vc_scope_required':
                try:
                    url = self.auth.authorize_url(owner, f'instant:{meeting_no}')
                except Exception:  # noqa: BLE001 - auth node down is not the user's fault
                    raise ApiError(409, 'auth_unavailable',
                                   'auth node unreachable') from None
                raise ApiError(409, 'authorization_required',
                               'feishu vc scope missing', provider='feishu',
                               authorize_url=url) from None
            if exc.code == 'meeting_ambiguous':
                raise ApiError(409, 'meeting_ambiguous',
                               'multiple live meetings share this number') from None
            if exc.code == 'auth_unavailable':
                raise ApiError(409, 'auth_unavailable',
                               'live meeting lookup unavailable') from None
            raise ApiError(409, original.code, 'calendar validation failed') from None

    def _fetch_documents(self, owner, description):
        """Best-effort document material; never blocks session creation."""
        if self.docs_fetcher is None or not description:
            return DocsFetch()
        try:
            return self.docs_fetcher.fetch(owner, description)
        except Exception:  # noqa: BLE001 - material is background, not a gate
            LOG.exception('feishu document material failed; degrading')
            return DocsFetch(partial=True)

    def _notify_docs_reauthorize(self, session_id, owner):
        """One deduped nudge when the credential lacks a document scope."""
        try:
            url = self.auth.authorize_url(owner, 'docs:material')
        except Exception:  # noqa: BLE001 - notice is best-effort
            LOG.info('docs re-authorize link unavailable: session=%s', session_id)
            url = None
        content = '会参谋未能读取会议描述中的飞书文档背景。请重新授权飞书以启用文档读取。'
        if url:
            content += '\n' + url
        try:
            self.store.insert_owner_notice(
                session_id, owner, content, now=self.clock(), dedupe_s=3600,
                provider='feishu-docs')
        except Exception:  # noqa: BLE001 - notice failure must not fail join
            LOG.exception('docs re-authorize notice failed: session=%s', session_id)
