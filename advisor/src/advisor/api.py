"""Advisor HTTP API on 127.0.0.1:8380 per CONTRACT_ADVISOR_API v1.

Ports (auth client, calendar validator) are injected; the calendar validator
interface returns the binding + title + description on success and raises
CalendarError(code) for the four S1 rejection paths.
"""
from datetime import datetime, timezone
import json
import logging
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import parse

from .auth_client import AuthorizationRequired, AuthUnavailable
from .auto_online import AutoOnlineWatcher, session_summary
from .control_api import BotControlApi
from . import desktop_feed
from .errors import ApiError, CalendarError, StateError, StorageError, state_error
from .gui_policy import GuiPolicy
from .models import digest
from .persistence import ADHOC_CALENDAR_ID, meeting_instance_key
from .session_creation import SessionCreator
from .store import SessionStore
from .supervisor_mode import SupervisorSessionUseCase
from .waiting_sessions import WaitingSessionUseCase
from .vc_presence import ObservationUnavailable

LOG = logging.getLogger(__name__)

INGEST_PORT = 8400


class CalendarValidator:
    def validate(self, owner_open_id, meeting_ref) -> dict:
        """Returns dict(event_calendar_id, event_id, title, description)."""
        raise NotImplementedError

    def chat_member_hit(self, owner_open_id, binding, caller_ids) -> bool:
        """v2.6: caller invited via a chat attendee (lazy expansion)."""
        raise NotImplementedError

    def validate_live(self, owner_open_id, meeting_no) -> dict:
        """Resolve a live instant meeting (no calendar event)."""
        raise NotImplementedError


class StubCalendarValidator(CalendarValidator):
    """Deterministic occurrence model for tests and the integration bed.

    ``occurrences`` maps meeting_no -> list of occurrence dicts
    ({start_ts, organizer_open_id?, attendees?, chat_attendee_ids?,
    chat_members?, title?, description?, event_id?}). ``chat_members`` maps
    chat attendee_id -> member id collection for the v2.6 group-invite
    admission path. Default (no registry): one implicit occurrence per
    meeting_no that anyone can organize (stub-first stages; preserves the
    pre-v2 stub behavior). ``in_meeting=True`` additionally supplies explicit
    synthetic VC binding evidence for active-session fixtures; the default
    models a calendar selection awaiting the owner joining.
    """

    DEFAULT_START_TS = 1762800000

    def __init__(self, description='', occurrences=None, live_meetings=None, *, in_meeting=False):
        self.description = description
        self.occurrences = occurrences
        self.live_meetings = live_meetings or {}
        self.in_meeting = in_meeting

    def _occurrences_for(self, meeting_no):
        if self.occurrences is not None:
            return self.occurrences.get(meeting_no, [])
        return [{'start_ts': self.DEFAULT_START_TS, 'organizer_open_id': None}]

    def validate(self, owner_open_id, meeting_ref):
        meeting_no = (meeting_ref or {}).get('no')
        occurrences = self._occurrences_for(meeting_no)
        if not occurrences:
            raise CalendarError('meeting_not_found')
        if len(occurrences) > 1:
            raise CalendarError('meeting_ambiguous')
        occurrence = occurrences[0]
        organizer = occurrence.get('organizer_open_id')
        organizer_ok = organizer is None or organizer == owner_open_id
        attendees = set(occurrence.get('attendees') or ())
        return {'event_calendar_id': 'cal_stub',
                'event_id': occurrence.get('event_id') or f'evt_{meeting_no}',
                'title': occurrence.get('title') or f'会议 {meeting_no}',
                'description': occurrence.get('description', self.description),
                'organizer': organizer if organizer is not None else owner_open_id,
                'organizer_ok': organizer_ok,
                'attendees': attendees,
                'chat_attendee_ids': list(occurrence.get('chat_attendee_ids') or ()),
                'chat_members': {chat_id: set(members) for chat_id, members
                                 in (occurrence.get('chat_members') or {}).items()},
                'caller_ids': {owner_open_id},
                'start': occurrence.get('start_ts', self.DEFAULT_START_TS),
                'end': occurrence.get('start_ts', self.DEFAULT_START_TS) + 3600,
                'vc_meeting_id': f"stub-vc-{meeting_no}-{occurrence.get('start_ts', self.DEFAULT_START_TS)}"
                    if self.in_meeting else None}

    def chat_member_hit(self, owner_open_id, binding, caller_ids):
        members_map = binding.get('chat_members') or {}
        for attendee_id in binding.get('chat_attendee_ids') or ():
            if set(members_map.get(attendee_id) or ()) & set(caller_ids):
                return True
        return False

    def validate_live(self, owner_open_id, meeting_no):
        entries = self.live_meetings.get(meeting_no) or []
        if not entries:
            raise CalendarError('meeting_not_found')
        if len(entries) > 1:
            raise CalendarError('meeting_ambiguous')
        entry = entries[0]
        if entry.get('status', 2) != 2:
            raise CalendarError('meeting_not_live')
        host = entry.get('host_open_id') or owner_open_id
        start = entry.get('start_ts', self.DEFAULT_START_TS)
        vc_meeting_id = entry.get('vc_meeting_id') or f'vc_{meeting_no}'
        return {'kind': 'instant',
                'event_calendar_id': ADHOC_CALENDAR_ID,
                'event_id': vc_meeting_id,
                'title': entry.get('title') or f'即时会议 {meeting_no}',
                'description': '',
                'organizer': host,
                'organizer_ok': host == owner_open_id,
                'attendees': set(entry.get('participants') or ()),
                'chat_attendee_ids': [],
                'caller_ids': {owner_open_id},
                'start': start,
                'end': start + 3600,
                'vc_meeting_id': vc_meeting_id}

    def list_meetings(self, owner_open_id, *, days=7, limit=10):
        now = int(time.time())
        return {'now': now, 'meetings': [{
            'meeting_no': '123456789', 'title': '桩会议', 'start_ts': now + 3600,
            'end_ts': now + 7200, 'is_organizer': True, 'in_progress': False,
            'instance_key': meeting_instance_key(
                '123456789', 'cal_stub', 'evt_123456789', self.DEFAULT_START_TS)}]}


def admit_organizer(owner, binding):
    """Normal-mode admission: the caller must organize or host the meeting."""
    if not binding.get('organizer_ok', True):
        raise ApiError(409, 'not_organizer', 'caller is not the organizer or host')


class AdvisorApi:
    """Domain glue between HTTP and store/supervisor; testable without HTTP."""

    def __init__(self, store: SessionStore, supervisor, *,
                 auth_client, calendar_validator, ingest_url, host='127.0.0.1',
                 clock=time.time, email_domain='nio.com', approval_ttl_s: float = 1800,
                 drain_deadline_s: float = 600, idle_timeout_s=900, docs_fetcher=None):
        self.store = store
        self.supervisor = supervisor
        self.auth = auth_client
        self.calendar = calendar_validator
        self.ingest_url = ingest_url.rstrip('/')
        self.host = host
        self.clock = clock
        self.email_domain = email_domain
        self.approval_ttl_s = approval_ttl_s
        self.drain_deadline_s = drain_deadline_s
        self.idle_timeout_s = idle_timeout_s
        self._gui_logins: dict = {}
        self._gui_lock = threading.Lock()
        self.auto_online: AutoOnlineWatcher | None = None
        # Single-process guard: serialize same-key requests so get -> action ->
        # save is one critical section (the DB row itself survives restarts).
        self._idempotency_locks: dict = {}
        self._idempotency_guard = threading.Lock()
        self.creation = SessionCreator(
            store, auth=auth_client, calendar=calendar_validator, ingest_url=ingest_url,
            clock=clock, idle_timeout_s=self._effective_idle_timeout_s,
            start_session=self._start_session, docs_fetcher=docs_fetcher)
        self.bot_control = BotControlApi(self)
        self.supervisor_sessions = SupervisorSessionUseCase(
            self.creation, store, auth=auth_client, clock=clock, email_domain=email_domain)
        self.waiting_sessions = WaitingSessionUseCase(
            self.creation, store, normal_admission=admit_organizer,
            supervisor_admission=self.supervisor_sessions.admit)

    def _start_session(self, session_id):
        self.supervisor.start_session(session_id)

    def with_idempotency(self, key, scope, request, action, *, require_fingerprint=False):
        if not key or not isinstance(key, str) or len(key) > 128:
            raise ApiError(400, 'bad_message', 'missing or invalid idempotency key')
        fingerprint = digest([scope, request])
        with self._idempotency_guard:
            lock = self._idempotency_locks.setdefault(key, threading.Lock())
        with lock:
            cached = self.store.idempotent_response(key)
            if cached is not None:
                stored_fingerprint, cached_response = cached
                if ((stored_fingerprint is None and require_fingerprint)
                        or (stored_fingerprint is not None and stored_fingerprint != fingerprint)):
                    raise ApiError(409, 'operation_conflict',
                                   'idempotency key reused for a different request')
                return cached_response, True
            response = action()
            self.store.save_idempotent_response(key, fingerprint, response, now=self.clock())
            return response, False

    # -- POST /sessions ------------------------------------------------------

    def create_session(self, body):
        return self.creation.create(body, admission=admit_organizer)

    # -- meetings (plan-C T1) ---------------------------------------------------

    def list_meetings(self, owner):
        if not isinstance(owner, str) or not owner:
            raise ApiError(400, 'bad_message', 'owner_open_id required')
        try:
            self.auth.get_token(owner)  # credentials gate (same as join)
        except AuthorizationRequired:
            url = self.auth.authorize_url(owner, 'list:meetings')
            raise ApiError(409, 'authorization_required', 'user token missing/expired',
                           authorize_url=url) from None
        except AuthUnavailable:
            raise ApiError(409, 'auth_unavailable', 'auth node unreachable') from None
        try:
            result = self.calendar.list_meetings(owner)
        except CalendarError as exc:
            raise ApiError(409, exc.code, 'calendar read failed') from None
        self._attach_advisor_phase(result)
        auto = self.auto_status(owner)
        result['auto_online'] = auto['auto_online']
        by_key = {m['instance_key']: m for m in auto['meetings'] if m.get('instance_key')}
        for row in result.get('meetings', []):
            match = by_key.get(row.get('instance_key'))
            row['auto_reason'] = auto['reason']
            if match:
                row.update(can_restart=match['can_restart'], vc_meeting_id=match['vc_meeting_id'])
        return result

    def auto_status(self, owner):
        if not isinstance(owner, str) or not owner:
            raise ApiError(400, 'bad_message', 'owner_open_id required')
        if self.auto_online is not None:
            return self.auto_online.status(owner)
        sessions = self.store.list_sessions(owner)
        return {'auto_online': self.store.auto_online.enabled(owner),
                'reason': 'watcher_unavailable', 'observed_at': None,
                'can_change_mode': not sessions, 'meetings': [],
                'sessions': [session_summary(s) for s in sessions]}

    def set_auto_mode(self, owner, enabled, operation_id=None):
        try:
            return self.store.auto_online.set_mode(owner, enabled, now=self.clock(),
                                                   operation_id=operation_id)
        except StateError as exc:
            raise state_error(exc) from None

    def restart_automatic(self, owner, args, operation_id):
        if self.auto_online is None:
            raise ApiError(409, 'auto_unavailable', 'automatic discovery is not configured')
        try:
            return self.auto_online.restart(owner, vc_meeting_id=args['vc_meeting_id'],
                expected_instance=args['instance_key'], operation_id=operation_id)
        except StateError as exc:
            raise state_error(exc) from None
        except (ObservationUnavailable, CalendarError, AuthorizationRequired, AuthUnavailable):
            raise ApiError(409, 'auto_unavailable', 'automatic meeting could not be verified') from None

    def _attach_advisor_phase(self, result):
        """Mark each occurrence with its active normal-mode session phase."""
        by_instance, by_start = {}, {}
        for session in self.store.active_normal_occurrences():
            phase = session['phase']
            instance_key = session.get('meeting_instance_key')
            if instance_key:
                by_instance[instance_key] = phase
            parts = (instance_key or '').split('|')
            if len(parts) == 3:
                try:
                    by_start[(session['meeting_no'], int(parts[-1]))] = phase
                except ValueError:
                    pass
        for row in result.get('meetings', []):
            phase = by_instance.get(row.get('instance_key'))
            if phase is None:
                try:
                    started = int(row.get('start_ts', 0))
                except (TypeError, ValueError):
                    started = 0
                phase = by_start.get((row.get('meeting_no'), started))
            row['advisor_phase'] = phase

    def credentials_manage_link(self, owner, provider):
        """Mint a short-lived link to the selected provider's credential page."""
        if not isinstance(owner, str) or not owner:
            raise ApiError(400, 'bad_message', 'owner_open_id required')
        if provider not in ('jira', 'nsdp'):
            raise ApiError(400, 'bad_message', 'provider must be jira or nsdp')
        try:
            url = self.auth.credentials_manage_url(owner, provider)
        except AuthUnavailable:
            raise ApiError(409, 'auth_unavailable', 'auth node unreachable') from None
        return {'manage_url': url}

    def bot_credentials(self, owner, *, links=False):
        if not isinstance(owner, str) or not owner:
            raise ApiError(400, 'bad_message', 'open_id required')
        try:
            result = {'configured': self.auth.credential_status(owner)}
            if links:
                result.update(self.auth.authorization_center(owner))
            return result
        except AuthUnavailable:
            raise ApiError(409, 'auth_unavailable', 'auth node unreachable') from None

    # -- sessions ------------------------------------------------------------

    def list_sessions(self, owner):
        return self.list_mode_sessions(owner, is_supervisor_session=False)

    def list_mode_sessions(self, owner, *, is_supervisor_session):
        if not isinstance(owner, str) or not owner:
            raise ApiError(400, 'bad_message', 'owner_open_id required')
        if is_supervisor_session:
            self.supervisor_sessions.require_manual(owner)
        sessions = self.store.list_sessions(owner, is_supervisor_session=is_supervisor_session)
        return {'sessions': [{'session_id': s['session_id'], 'meeting_no': s['meeting_no'],
                              'title': s['title'], 'phase': s['phase'],
                              'instance_key': s['meeting_instance_key'],
                              'is_supervisor_session': bool(s['is_supervisor_session']),
                              'activation': s['activation'],
                              'started_at': s['started_at']} for s in sessions]}

    def public_stats(self):
        """Public aggregate counters; the values carry no owner or meeting data."""
        stats = self.store.public_stats()
        generated_at = datetime.fromtimestamp(
            self.clock(), tz=timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
        return {'schema': 1,
                'generated_at': generated_at,
                'meetings': stats['meetings'],
                'minutes': int(stats['seconds'] // 60),
                'suggestions': stats['suggestions']}

    def session_status(self, session_id):
        try:
            result = self.store.status(session_id, now=self.clock())
        except StorageError:
            raise ApiError(404, 'not_found', 'unknown session') from None
        if result.get('is_supervisor_session'):
            self.supervisor_sessions.require_manual(result['owner_open_id'])
        for sub in result.get('subscriptions', []):
            try:
                profile = self.auth.user_profile(sub['subscriber_open_id']) or {}
            except AuthUnavailable:
                profile = {}
            sub['subscriber_name'] = profile.get('name')
        return result

    def end_session(self, session_id, body):
        owner = body.get('owner_open_id')
        try:
            session = self.store.require_session(session_id)
        except StorageError:
            raise ApiError(404, 'not_found', 'unknown session') from None
        if owner != session['owner_open_id']:
            raise ApiError(409, 'not_owner', 'only the organizer may end this session')
        if session['is_supervisor_session']:
            self.supervisor_sessions.require_manual(owner)
        if session['phase'] in ('ended', 'draining'):
            return self._end_response(session)
        updated = self.store.set_phase(session_id, 'draining', now=self.clock(),
                                       drain_deadline_at=self.clock() + self.drain_deadline_s)
        assert updated is not None
        LOG.info('session ending: session=%s -> draining (owner=%s)', session_id, owner)
        return self._end_response(updated)

    @staticmethod
    def _end_response(session):
        return {key: session[key] for key in ('session_id', 'phase', 'title', 'meeting_no',
                                              'started_at')} | {
            'is_supervisor_session': bool(session['is_supervisor_session'])}

    # -- supervisor grants (CONTRACT_ADVISOR_API §9.3/§9.4) --------------------

    def admin_supervisors(self):
        return self.supervisor_sessions.admin_supervisors()

    def admin_put_supervisor(self, body):
        return self.supervisor_sessions.admin_put_supervisor(body)

    # -- admin config (CONTRACT_ADVISOR_API §9.5) ------------------------------

    IDLE_TIMEOUT_MIN_S = 60
    IDLE_TIMEOUT_MAX_S = 86400

    def _effective_idle_timeout_s(self) -> int:
        """Runtime config wins over the process default (§9.5); applied to
        new sessions only — existing rows keep their persisted value."""
        stored = self.store.app_config_value('idle_timeout_s')
        return self.idle_timeout_s if stored is None else int(stored)

    def _config_response(self, row):
        return {'idle_timeout_s': self._effective_idle_timeout_s(),
                'default_idle_timeout_s': self.idle_timeout_s,
                'updated_at': row['updated_ns'] / 1e9 if row else None,
                'updated_by': row['updated_by'] if row else None}

    def admin_get_config(self):
        return self._config_response(self.store.app_config_row('idle_timeout_s'))

    def admin_put_config(self, body):
        value = body.get('idle_timeout_s')
        if not isinstance(value, int) or isinstance(value, bool) \
                or not self.IDLE_TIMEOUT_MIN_S <= value <= self.IDLE_TIMEOUT_MAX_S:
            raise ApiError(400, 'bad_message',
                           f'idle_timeout_s must be an integer in '
                           f'[{self.IDLE_TIMEOUT_MIN_S}, {self.IDLE_TIMEOUT_MAX_S}]')
        row = self.store.put_app_config('idle_timeout_s', value, now=self.clock())
        LOG.info('admin config: idle_timeout_s=%s (applies to new sessions only)', value)
        return self._config_response(row)

    # -- admin face (CONTRACT_ADVISOR_API §9) --------------------------------

    def _identity_directory(self, open_ids):
        """open_id -> {name, email, ...} for display; backfills from auth
        profiles (CONTRACT_AUTH §2.4), degrading to open_id-only when auth is
        unreachable or the user never authorized (tombstone, 5min re-check)."""
        directory = self.store.users_map(open_ids)
        now = self.clock()
        now_ns = int(now * 1_000_000_000)
        for open_id in sorted(open_ids):
            row = directory.get(open_id)
            stale = (row is None or row['checked_ns'] == 0  # migration seed: never checked
                     or ((row['name'] is None or row.get('user_id') is None)
                         and now_ns - row['checked_ns'] > 300 * 1_000_000_000))
            if not stale:
                continue
            try:
                profile = self.auth.user_profile(open_id)
            except AuthUnavailable:
                continue
            if profile is None and row is not None:
                self.store.upsert_user(open_id, now=now)  # tombstone refresh
                directory[open_id] = row | {'checked_ns': now_ns}
                continue
            self.store.upsert_user(open_id, name=profile.get('name') if profile else None,
                                   en_name=profile.get('en_name') if profile else None,
                                   email=profile.get('email') if profile else None,
                                   user_id=profile.get('user_id') if profile else None,
                                   now=now)
            directory[open_id] = {'open_id': open_id,
                                  'name': profile.get('name') if profile else None,
                                  'en_name': profile.get('en_name') if profile else None,
                                  'email': profile.get('email') if profile else None,
                                  'user_id': profile.get('user_id') if profile else None,
                                  'checked_ns': now_ns}
        return directory

    def admin_sessions(self):
        """All owners, all phases incl. ended; ops listing, no NSDP gate."""
        sessions = self.store.list_sessions_all()
        subscriptions = self.store.all_subscriptions()
        ids = {s['owner_open_id'] for s in sessions}
        ids |= {s.get('organizer_open_id') for s in sessions if s.get('organizer_open_id')}
        ids |= {r['subscriber_open_id'] for r in subscriptions}
        directory = self._identity_directory(ids)
        by_session = {}
        for row in subscriptions:  # newest first -> group then reverse per session
            by_session.setdefault(row['session_id'], []).append(row)
        items = []
        for s in sessions:
            owner = directory.get(s['owner_open_id']) or {}
            organizer = (directory.get(s.get('organizer_open_id')) or {}
                         if s.get('organizer_open_id') else {})
            diagnostics = None
            if s.get('drain_diagnostics'):
                try:
                    diagnostics = json.loads(s['drain_diagnostics'])
                except ValueError:
                    diagnostics = None
            subs = [{'request_no': r['request_no'],
                     'subscriber_open_id': r['subscriber_open_id'],
                     'state': r['state'],
                     'subscriber_name': (directory.get(r['subscriber_open_id']) or {}).get('name'),
                     'subscriber_email': (directory.get(r['subscriber_open_id']) or {}).get('email')}
                    for r in reversed(by_session.get(s['session_id'], []))]
            items.append({'session_id': s['session_id'],
                          'owner_open_id': s['owner_open_id'],
                          'activation': s['activation'],
                          'meeting_kind': 'instant' if s['event_calendar_id'] == ADHOC_CALENDAR_ID else 'calendar',
                          'is_supervisor_session': bool(s['is_supervisor_session']),
                          'owner_name': owner.get('name'),
                          'owner_email': owner.get('email'),
                          'organizer_open_id': s.get('organizer_open_id'),
                          'organizer_name': organizer.get('name'),
                          'organizer_email': organizer.get('email'),
                          'meeting_no': s['meeting_no'], 'title': s['title'],
                          'phase': s['phase'], 'started_at': s['started_at'],
                          'ended_at': s['ended_ns'] / 1e9 if s['ended_ns'] else None,
                          'drain_deadline_at': s.get('drain_deadline_at'),
                          'drain_forced': bool(diagnostics),
                          'drain_forced_reason': (diagnostics or {}).get('reason'),
                          'nsdp_hold': bool(s['nsdp_hold']),
                          'subscriptions': subs})
        return {'sessions': items, 'auto_online_audit': self.store.auto_online.recent()}

    def admin_end_session(self, session_id):
        """Ops stop: owner check and NSDP gate intentionally bypassed."""
        try:
            session = self.store.require_session(session_id)
        except StorageError:
            raise ApiError(404, 'not_found', 'unknown session') from None
        if session['phase'] in ('draining', 'ended'):
            return self._end_response(session)
        updated = self.store.set_phase(session_id, 'draining', now=self.clock(),
                                       drain_deadline_at=self.clock() + self.drain_deadline_s)
        assert updated is not None
        LOG.info('admin ending: session=%s -> draining', session_id)
        return {'session_id': session_id, 'phase': updated['phase']}

    def admin_session_transcript(self, session_id):
        """Ops export (§9.6): merged caption + LLM reply text timeline."""
        try:
            session = self.store.require_session(session_id)
        except StorageError:
            raise ApiError(404, 'not_found', 'unknown session') from None
        return {'session_id': session_id, 'meeting_no': session['meeting_no'],
                'title': session['title'],
                'records': self.store.session_transcript(session_id)}

    def admin_session_timings(self, session_id):
        """Ops export (§9.7): per-task stage timings for this session."""
        try:
            session = self.store.require_session(session_id)
        except StorageError:
            raise ApiError(404, 'not_found', 'unknown session') from None
        return {'session_id': session_id, 'meeting_no': session['meeting_no'],
                'title': session['title'],
                'jobs': self.store.session_job_timings(session_id)}

    # -- subscriptions --------------------------------------------------------

    def create_subscription(self, body):
        subscriber = body.get('subscriber_open_id')
        meeting_no = body.get('meeting_no')
        if not isinstance(subscriber, str) or not subscriber \
                or not isinstance(meeting_no, str):
            raise ApiError(400, 'bad_message', 'subscriber_open_id and meeting_no required')
        if body.get('session_id'):
            target = self.store.session(body['session_id'])
            if target is None:
                raise ApiError(404, 'not_found', 'unknown session')
            if target['is_supervisor_session']:
                raise ApiError(409, 'subscription_not_supported', 'supervisor sessions cannot be subscribed')
            if target['meeting_no'] != meeting_no or target['phase'] not in ('running', 'paused'):
                raise ApiError(409, 'stale_card', 'served session changed')
        else:
            targets = self.store.active_sessions_by_meeting_no(meeting_no, normal_only=True)
            if body.get('instance_key'):
                targets = [s for s in targets if s['meeting_instance_key'] == body['instance_key']]
            if not targets:
                raise ApiError(404, 'not_found', 'meeting not currently served')
            if len(targets) > 1:
                raise ApiError(409, 'meeting_ambiguous', 'multiple normal occurrences share this number')
            target = targets[0]
        if body.get('instance_key') and target['meeting_instance_key'] != body['instance_key']:
            raise ApiError(409, 'stale_card', 'served session changed')
        try:
            result = self.store.create_subscription_request(
                target['session_id'], subscriber, now=self.clock(),
                approval_ttl_s=self.approval_ttl_s,
                operation_id=body.get('_bot_operation_id'))
            if not result['existing']:
                profile = self._identity_directory({subscriber}).get(subscriber) or {}
                result['subscriber_display'] = (profile.get('user_id') or profile.get('name')
                                                or subscriber)
            return result
        except StateError as exc:
            failure = state_error(exc)
            if failure.code == 'claim_conflict':
                failure.extra['conflicting_title'] = self.store.claimed_session_title(subscriber)
            raise failure from None
        except StorageError:
            raise ApiError(500, 'internal', 'storage') from None

    def decide_subscription(self, request_no, body):
        owner = body.get('owner_open_id')
        try:
            result = self.store.decide_subscription(
                request_no, owner, body.get('decision'),
                now=self.clock(), operation_id=body.get('_bot_operation_id'))
            if result.get('expired'):
                raise ApiError(409, 'invalid_state', 'approval deadline expired')
            return result
        except StateError as exc:
            raise state_error(exc) from None
        except StorageError:
            raise ApiError(404, 'not_found', 'unknown request') from None

    def revoke_subscription(self, request_no, body):
        caller = body.get('owner_open_id') or body.get('subscriber_open_id')
        try:
            return self.store.revoke_subscription(
                request_no, caller, now=self.clock(), operation_id=body.get('_bot_operation_id'))
        except StateError as exc:
            raise state_error(exc) from None
        except StorageError:
            raise ApiError(404, 'not_found', 'unknown request') from None

    # -- outbox ---------------------------------------------------------------

    def list_subscriptions(self, subscriber):
        if not isinstance(subscriber, str) or not subscriber:
            raise ApiError(400, 'bad_message', 'subscriber_open_id required')
        rows = self.store.subscriptions_for_subscriber(subscriber)
        names = {}
        for row in rows:
            owner = row['owner_open_id']
            if owner not in names:
                try:
                    profile = self.auth.user_profile(owner) or {}
                except AuthUnavailable:
                    profile = {}
                names[owner] = profile.get('name') or owner
            row['owner_name'] = names[owner]
        return {'subscriptions': rows}

    def pending_outbox(self, limit):
        try:
            limit = max(1, min(50, int(limit)))
        except (TypeError, ValueError):
            limit = 10
        rows = self.store.pending_im_rows(limit=limit)
        return {'rows': [{'uuid': r['uuid'], 'kind': r['kind'],
                          'channel': r['channel'],
                          'recipient_open_id': r['recipient_id'],
                          'session_id': r['session_id'],
                          'title': r['title'],
                          'meeting_no': r['meeting_no'],
                          'is_supervisor_session': bool(r['is_supervisor_session']),
                          'payload': {'text': r['content'],
                                      'format': 'markdown' if r['kind'] == 'reply' else 'text'},
                          'created_at': r['created_ns'],
                          'attempts': r['attempts']} for r in rows]}

    def outbox_result(self, uuid, body):
        status = body.get('status')
        if status not in ('sending', 'sent', 'uncertain'):
            raise ApiError(400, 'bad_message', 'status must be sending|sent|uncertain')
        row = self.store.ack_outbox(
            uuid, status, error=body.get('error') or 'uncertain', now=self.clock())
        if row is None:
            raise ApiError(404, 'not_found', 'unknown outbox row')
        if status != 'sending' and row['state'] in ('pending', 'sending'):
            LOG.info('outbox result: uuid=%s status=%s session=%s',
                     uuid, status, row['session_id'])
        return {'uuid': uuid, 'state': 'acknowledged'}

    # -- GUI face (CONTRACT_ADVISOR_API §8) -------------------------------------

    def gui_login_start(self):
        try:
            started = self.auth.gui_authorize_start()
        except AuthUnavailable:
            raise ApiError(409, 'auth_unavailable', 'auth node unreachable') from None
        device_code = 'dc-' + secrets.token_urlsafe(24)
        expires_at = started.get('expires_at')
        if not isinstance(expires_at, (int, float)) or expires_at <= self.clock():
            expires_at = self.clock() + 600
        with self._gui_lock:
            self._prune_gui_logins()
            self._gui_logins[device_code] = {'state': started['state'],
                                             'expires_at': expires_at,
                                             'consumed': False}
        LOG.info('gui login started: device_code=%s…', device_code[:6])
        return {'login_url': started['authorize_url'], 'device_code': device_code,
                'expires_at': expires_at}

    def _prune_gui_logins(self):
        now = self.clock()
        for code in [c for c, e in self._gui_logins.items()
                     if e.get('consumed') or e['expires_at'] <= now]:
            del self._gui_logins[code]

    def gui_login_poll(self, device_code):
        if not isinstance(device_code, str) or not device_code.startswith('dc-') \
                or len(device_code) > 128:
            raise ApiError(404, 'unknown_device', 'unknown device code')
        with self._gui_lock:
            entry = self._gui_logins.get(device_code)
            if entry is not None and entry.get('consumed'):
                del self._gui_logins[device_code]
                entry = None
        if entry is None:
            raise ApiError(404, 'unknown_device', 'unknown or consumed device code')
        if self.clock() >= entry['expires_at']:
            with self._gui_lock:
                self._gui_logins.pop(device_code, None)
            raise ApiError(410, 'expired', 'device code expired; open a new login link')
        try:
            status = self.auth.authorize_status(entry['state'])
        except AuthUnavailable:
            raise ApiError(409, 'auth_unavailable', 'auth node unreachable') from None
        if status.get('status') == 'expired':
            with self._gui_lock:
                self._gui_logins.pop(device_code, None)
            raise ApiError(410, 'expired', 'login state expired; open a new login link')
        if status.get('status') != 'completed':
            return {'status': 'pending'}
        user = status.get('user') or {}
        open_id = user.get('open_id')
        if not isinstance(open_id, str) or not open_id:
            raise ApiError(410, 'expired', 'login completed without identity')
        device_token = 'dt-' + secrets.token_urlsafe(32)
        self.store.register_device(device_token, open_id, name=user.get('name'),
                                   email=user.get('email'), now=self.clock())
        self.store.upsert_user(open_id, name=user.get('name'),
                               en_name=user.get('en_name'), email=user.get('email'),
                               user_id=user.get('user_id'), now=self.clock())
        with self._gui_lock:
            self._gui_logins.pop(device_code, None)  # one-shot: second poll 404s
        LOG.info('gui device registered: open_id=%s', open_id)
        return {'status': 'completed', 'device_token': device_token,
                'user': {'open_id': open_id, 'name': user.get('name'),
                         'email': user.get('email'), 'user_id': user.get('user_id')}}

    def gui_sessions(self, token):
        device = self.store.device(token, now=self.clock())
        if device is None:
            raise ApiError(401, 'bad_token', 'unknown device token')
        sessions = self.store.list_sessions(device['open_id'])
        items = []
        for s in sessions:
            args = None
            if s['phase'] == 'running':
                token_row = self.store.session_token(s['session_id'])
                assert token_row is not None
                args = {'session': s['session_id'],
                        'event': f"{s['event_calendar_id']}/{s['event_id']}",
                        'url': self.ingest_url, 'token': token_row['stream_token'],
                        'mic': False}
            items.append({'session_id': s['session_id'], 'meeting_no': s['meeting_no'],
                          'title': s['title'], 'phase': s['phase'],
                          'activation': s['activation'],
                          'started_at': s['started_at'],
                          'is_supervisor_session': bool(s['is_supervisor_session']),
                          'recorder_command_args': args})
        return {'user': {'open_id': device['open_id'], 'name': device['user_name'],
                         'email': device['user_email']}, 'sessions': items}

    def gui_notifications(self, token, after=None, limit=None):
        device = self.store.device(token, now=self.clock())
        if device is None:
            raise ApiError(401, 'bad_token', 'unknown device token')
        try:
            after_key = desktop_feed.parse_cursor(after)
            page_limit = desktop_feed.parse_limit(limit)
        except desktop_feed.CursorError as exc:
            raise ApiError(400, 'bad_message', str(exc)) from None
        now = self.clock()
        window = (desktop_feed.FIRST_WINDOW_S
                  if after is None else desktop_feed.RETENTION_S)
        replies, notices = self.store.desktop_feed_rows(
            device['open_id'], since_s=now - window)
        items = desktop_feed.build_notifications(
            replies, notices, after=after_key, limit=page_limit, now=now)
        next_cursor = items[-1]['cursor'] if items else after
        return {'notifications': items, 'next_cursor': next_cursor}

    def gui_logout(self, token):
        if self.store.device(token, now=self.clock()) is not None:
            self.store.drop_device(token)
            LOG.info('gui device removed')
        return {'ok': True}


def build_api_server(api: AdvisorApi, host='127.0.0.1', port=8380,
                     gui_policy: GuiPolicy | None = None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _reply(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def _read_json(self):
            raw_length = self.headers.get('Content-Length')
            if raw_length is None:
                raise ApiError(400, 'bad_message', 'body required')
            try:
                length = int(raw_length)
            except ValueError:
                raise ApiError(400, 'bad_message', 'bad content length') from None
            if not 0 <= length <= 65536:
                raise ApiError(400, 'bad_message', 'body too large')
            try:
                value = json.loads(self.rfile.read(length))
            except (ValueError, UnicodeDecodeError):
                raise ApiError(400, 'bad_message', 'invalid json') from None
            if not isinstance(value, dict):
                raise ApiError(400, 'bad_message', 'object body required')
            return value

        def _bearer_token(self):
            value = self.headers.get('Authorization', '')
            if not value.startswith('Bearer '):
                raise ApiError(401, 'bad_token', 'bearer device token required')
            return value[len('Bearer '):].strip()

        def _run(self, action):
            path = self.path.split('?')[0]
            if gui_policy is not None and path.startswith('/gui/'):
                blocked = gui_policy.check(
                    self.headers.get('X-Client-Version'))
                if blocked is not None:
                    gui_policy.note_rejection(path, blocked)
                    self._reply(426, {'error': {
                        'code': 'upgrade_required',
                        'message': (f'client version {blocked} is below '
                                    f'minimum {gui_policy.min_supported}'),
                        'min_supported': gui_policy.min_supported}})
                    return
            try:
                status = 200
                payload, replay = action()
                if isinstance(payload, tuple):
                    payload, replay = payload
                if replay:
                    status = 200
                quiet = (self.command == 'GET'
                         and (path == '/healthz' or path == '/outbox/pending'
                              or path == '/gui/login/poll' or path == '/gui/sessions'
                              or path == '/gui/notifications'
                              or path == '/admin/sessions'
                              or path == '/bot/operations/pending'
                              or path == '/bot/notifications/pending'))
                if not quiet:
                    LOG.info('api %s %s -> %s', self.command, path, status)
                self._reply(status, payload)
            except ApiError as exc:
                LOG.warning('api error %s %s -> %s %s %s', self.command, self.path,
                            exc.status, exc.code, exc.message)
                self._reply(exc.status, {'error': {'code': exc.code,
                                                    'message': exc.message} | exc.extra})
            except StorageError:
                self._reply(500, {'error': {'code': 'internal', 'message': 'storage'}})

        def do_GET(self):
            parsed = parse.urlsplit(self.path)
            query = parse.parse_qs(parsed.query, keep_blank_values=True)
            if parsed.path == '/healthz':
                self._reply(200, {'status': 'ok'})
            elif parsed.path == '/gui/login/poll':
                device_code = query.get('device_code', [None])[0]
                self._run(lambda: (api.gui_login_poll(device_code), False))
            elif parsed.path == '/gui/sessions':
                self._run(lambda: (api.gui_sessions(self._bearer_token()), False))
            elif parsed.path == '/gui/notifications':
                after = query.get('after', [None])[0]
                limit = query.get('limit', [None])[0]
                self._run(lambda: (api.gui_notifications(
                    self._bearer_token(), after=after, limit=limit), False))
            elif parsed.path == '/bot/operations/pending':
                self._run(lambda: ({'operations': api.bot_control.control.pending_operations()}, False))
            elif parsed.path == '/bot/credentials':
                self._run(lambda: (api.bot_credentials(query.get('open_id', [None])[0]), False))
            elif parsed.path == '/bot/notifications/pending':
                self._run(lambda: ({'notifications': api.bot_control.control.notifications(
                    now=api.clock())}, False))
            elif parsed.path == '/meetings':
                owner = query.get('owner_open_id', [None])[0]
                self._run(lambda: (api.list_meetings(owner), False))
            elif parsed.path == '/auto/status':
                self._run(lambda: (api.auto_status(query.get('owner_open_id', [None])[0]), False))
            elif parsed.path == '/supervisor/meetings':
                owner = query.get('owner_open_id', [None])[0]
                def supervisor_meetings():
                    api.supervisor_sessions.require_manual(owner)
                    return api.list_meetings(owner), False
                self._run(supervisor_meetings)
            elif parsed.path == '/supervisor/sessions':
                self._run(lambda: (api.list_mode_sessions(
                    query.get('owner_open_id', [None])[0], is_supervisor_session=True), False))
            elif parsed.path == '/sessions':
                self._run(lambda: (api.list_sessions(query.get('owner_open_id', [None])[0]), False))
            elif parsed.path == '/public-stats':
                self._run(lambda: (api.public_stats(), False))
            elif parsed.path == '/admin/sessions':
                self._run(lambda: (api.admin_sessions(), False))
            elif parsed.path == '/admin/supervisors':
                self._run(lambda: (api.admin_supervisors(), False))
            elif parsed.path == '/admin/config':
                self._run(lambda: (api.admin_get_config(), False))
            elif parsed.path.startswith('/sessions/') and parsed.path.endswith('/status'):
                session_id = parsed.path[len('/sessions/'):-len('/status')]
                self._run(lambda: (api.session_status(session_id), False))
            elif parsed.path.startswith('/admin/sessions/') and parsed.path.endswith('/transcript'):
                session_id = parsed.path[len('/admin/sessions/'):-len('/transcript')]
                self._run(lambda: (api.admin_session_transcript(session_id), False))
            elif parsed.path.startswith('/admin/sessions/') and parsed.path.endswith('/timings'):
                session_id = parsed.path[len('/admin/sessions/'):-len('/timings')]
                self._run(lambda: (api.admin_session_timings(session_id), False))
            elif parsed.path == '/subscriptions':
                subscriber = query.get('subscriber_open_id', [None])[0]
                self._run(lambda: (api.list_subscriptions(subscriber), False))
            elif parsed.path == '/outbox/pending':
                limit = query.get('limit', ['10'])[0]
                self._run(lambda: (api.pending_outbox(limit), False))
            else:
                self._reply(404, {'error': {'code': 'not_found', 'message': 'unknown path'}})

        def do_POST(self):
            parsed = parse.urlsplit(self.path)
            key = self.headers.get('X-Idempotency-Key')

            if parsed.path.startswith('/bot/'):
                def bot_action():
                    body = self._read_json()
                    if parsed.path == '/bot/authorization-center':
                        return api.bot_credentials(body.get('open_id'), links=True), False
                    if parsed.path == '/bot/operations':
                        return api.bot_control.enqueue(body), False
                    if parsed.path.startswith('/bot/operations/') and parsed.path.endswith('/execute'):
                        identifier = parsed.path[len('/bot/operations/'):-len('/execute')]
                        return api.bot_control.execute(identifier), False
                    if parsed.path.startswith('/bot/notifications/'):
                        identifier = parsed.path[len('/bot/notifications/'):]
                        try:
                            claimed = api.bot_control.control.delivery(identifier, body.get('state'),
                                now=api.clock(), error=body.get('error', ''),
                                message_id=body.get('message_id', ''))
                        except ValueError:
                            raise ApiError(400, 'bad_message', 'invalid delivery state') from None
                        return {'claimed': claimed}, False
                    raise ApiError(404, 'not_found', 'unknown Bot endpoint')
                self._run(bot_action)
                return

            if parsed.path == '/gui/login/start':
                self._run(lambda: (api.gui_login_start(), False))  # 201-ish; keep 200
                return
            if parsed.path == '/gui/logout':
                self._run(lambda: (api.gui_logout(self._bearer_token()), False))
                return
            if parsed.path.startswith('/admin/sessions/') and parsed.path.endswith('/end'):
                session_id = parsed.path[len('/admin/sessions/'):-len('/end')]
                self._run(lambda: (api.admin_end_session(session_id), False))
                return
            if parsed.path == '/admin/supervisors':
                body = self._read_json()
                self._run(lambda: api.with_idempotency(
                    key, 'admin_put_supervisor', body,
                    lambda: api.admin_put_supervisor(body)))
                return
            if parsed.path == '/admin/config':
                body = self._read_json()
                self._run(lambda: api.with_idempotency(
                    key, 'admin_put_config', body,
                    lambda: api.admin_put_config(body)))
                return

            def run(body):
                if parsed.path == '/credentials/manage-url':
                    return api.credentials_manage_link(body.get('open_id'), body.get('provider')), False
                if parsed.path == '/supervisor/sessions':
                    return api.with_idempotency(
                        key, 'create_supervisor_session', body,
                        lambda: api.supervisor_sessions.create(body), require_fingerprint=True)
                if parsed.path == '/sessions':
                    return api.with_idempotency(
                        key, 'create_session', body,
                        lambda: api.create_session(body))
                if parsed.path.startswith('/sessions/') and parsed.path.endswith('/end'):
                    session_id = parsed.path[len('/sessions/'):-len('/end')]
                    return api.end_session(session_id, body), False
                if parsed.path.startswith('/subscription-requests') and parsed.path.endswith('/decide'):
                    request_no = parsed.path[len('/subscription-requests/'):-len('/decide')]
                    try:
                        number = int(request_no)
                    except ValueError:
                        raise ApiError(404, 'not_found', 'bad request number') from None
                    return api.with_idempotency(
                        key, f'decide_subscription:{number}', body,
                        lambda: api.decide_subscription(number, body))
                if parsed.path.startswith('/subscriptions/') and parsed.path.endswith('/revoke'):
                    request_no = parsed.path[len('/subscriptions/'):-len('/revoke')]
                    try:
                        number = int(request_no)
                    except ValueError:
                        raise ApiError(404, 'not_found', 'bad request number') from None
                    return api.with_idempotency(
                        key, f'revoke_subscription:{number}', body,
                        lambda: api.revoke_subscription(number, body))
                if parsed.path == '/subscription-requests':
                    return api.with_idempotency(
                        key, 'create_subscription', body,
                        lambda: api.create_subscription(body))
                if parsed.path.startswith('/outbox/') and parsed.path.endswith('/result'):
                    uuid = parsed.path[len('/outbox/'):-len('/result')]
                    return api.outbox_result(uuid, body), False
                raise ApiError(404, 'not_found', 'unknown path')

            self._run(lambda: run(self._read_json()))

    class Server(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            pass

    return Server((host, port), Handler)
