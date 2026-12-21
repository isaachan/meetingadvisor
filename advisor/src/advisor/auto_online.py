"""One shared scheduler discovers meetings for online, opted-in users."""
from dataclasses import dataclass, field
import logging
import random
import threading
import time

from .auth_client import AuthorizationRequired, AuthUnavailable
from .errors import ApiError, CalendarError, StateError, state_error
from .persistence import meeting_instance_key
from .vc_presence import ObservationUnavailable, VcPresence

LOG = logging.getLogger(__name__)


def instance_key(binding):
    return meeting_instance_key(binding['meeting_no'], binding['event_calendar_id'],
                                binding['event_id'], binding.get('start') or 0)


def session_summary(session):
    return {key: session[key] for key in ('session_id', 'meeting_no', 'title', 'phase',
        'activation', 'vc_meeting_id', 'meeting_instance_key', 'is_supervisor_session')}


class AutoMeetingResolver:
    """Classification is durable; transient failures and outside-window waits are retryable."""
    def __init__(self, store, calendar, presence, *, clock=time.time, cache_s=600):
        self.store, self.calendar, self.presence = store, calendar, presence
        self.clock, self.cache_s = clock, cache_s
        self._calendars = {}
        self._bindings = {}

    def calendar_snapshot(self, owner, *, refresh=False):
        cached = self._calendars.get(owner)
        if refresh or cached is None or self.clock() - cached[0] >= self.cache_s:
            bindings = self.calendar.automatic_snapshot(owner)
            cached = (self.clock(), bindings)
            self._calendars[owner] = cached
        return cached[1]

    def window_active(self, owner):
        now = self.clock()
        return any(b.get('organizer_ok') and b['start'] - 120 <= now <= b['end'] + 120
                   for b in self.calendar_snapshot(owner))

    def resolve(self, owner, active, *, refresh=False):
        vc_id, number = active['meeting_id'], active['meeting_no']
        key = (owner, vc_id)
        previous = self.store.auto_online.classifications(owner).get(vc_id)
        if previous and previous.startswith('ineligible:'):
            return {'reason': previous.split(':', 1)[1], **active}
        if not refresh and key in self._bindings:
            binding = self._bindings[key]
            if binding.get('kind') == 'calendar' and not (
                    binding['start'] - 1800 <= self.clock() <= binding['end'] + 1800):
                return {'reason': 'outside_window', **active}
            return {'reason': 'eligible', **active, 'binding': binding}
        try:
            snapshot = self.calendar_snapshot(owner, refresh=refresh)
            matches = [b for b in snapshot if b['meeting_no'] == number]
            if not matches and not refresh:
                matches = [b for b in self.calendar_snapshot(owner, refresh=True)
                           if b['meeting_no'] == number]
        except CalendarError as exc:
            if exc.code != 'calendar_not_found':
                raise
            matches = []
        now = self.clock()
        detail = self.presence.details(owner, vc_id)
        if str(detail.get('meeting_no')) != number or detail.get('status') != 2:
            raise CalendarError('meeting_not_live')
        ids = self.presence.identities(owner)
        if not VcPresence.present_any(detail, ids):
            return {'reason': 'presence_unknown', **active}
        if matches:
            candidates = [b for b in matches if b['start'] - 1800 <= now <= b['end'] + 1800]
            if not candidates:
                return {'reason': 'outside_window', **active}
            if len(candidates) != 1:
                return {'reason': 'meeting_ambiguous', **active}
            binding = {**candidates[0], 'vc_meeting_id': vc_id}
            reason = 'calendar:eligible' if binding['organizer_ok'] else 'ineligible:not_organizer'
        else:
            # A known calendar meeting must never degrade to an adhoc binding.
            if previous == 'calendar:eligible' or str(detail.get('meeting_source')) == '1':
                return {'reason': 'calendar_not_resolved', **active}
            binding = VcPresence.instant_binding(detail, ids, vc_id, number)
            if previous == 'instant:eligible':
                binding.update(organizer=owner, organizer_ok=True)  # D11: no host transfer handling
            reason = 'instant:eligible' if binding['organizer_ok'] else 'ineligible:not_host'
        if previous is None:
            self.store.auto_online.audit(owner, 'classified', reason, now=now,
                                         meeting_no=number, vc_meeting_id=vc_id)
        if reason.startswith('ineligible:'):
            return {'reason': reason.split(':', 1)[1], **active}
        binding['meeting_no'] = number
        self._bindings[key] = binding
        return {'reason': 'eligible', **active, 'binding': binding}


@dataclass
class UserSchedule:
    next_at: float = 0
    fast_until: float = 0
    failures: int = 0
    active_ids: set = field(default_factory=set)
    switch_target: tuple | None = None
    missing_count: int = 0


class AutoOnlineWatcher:
    def __init__(self, store, creator, calendar, presence, *, clock=time.time,
                 jitter=None, confirmations=3):
        self.store, self.creator, self.presence = store, creator, presence
        self.clock = clock
        self.resolver = AutoMeetingResolver(store, calendar, presence, clock=clock)
        self.jitter = jitter or (lambda: random.uniform(0, 0.5))
        self.confirmations = confirmations
        self._schedules = {}
        self._states = {}
        self._state_lock = threading.Lock()
        self._work_lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name='auto-online', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
            self._thread = None

    def _run(self):
        while not self._stop.is_set():
            try:
                self.run_due()
            except Exception:
                LOG.exception('automatic meeting scheduler failed')
            self._stop.wait(1)

    def run_due(self):
        for owner in self.store.auto_online.online_owners(now=self.clock()):
            if self._stop.is_set():
                break
            schedule = self._schedules.setdefault(owner, UserSchedule())
            if self.clock() < schedule.next_at:
                continue
            with self._work_lock:
                try:
                    self._poll(owner, schedule)
                except Exception:
                    # A malformed provider response for one user must not starve everyone else.
                    LOG.exception('automatic meeting poll failed: owner=%s', owner)
                    schedule.missing_count, schedule.switch_target = 0, None
                    schedule.next_at = self.clock() + 60
                    self._publish(owner, 'internal_error')

    def _publish(self, owner, reason, meetings=None):
        with self._state_lock:
            previous = self._states.get(owner, {}).get('reason')
            self._states[owner] = {'reason': reason, 'meetings': meetings or [],
                                   'observed_at': self.clock()}
        if previous != reason and reason != 'running':
            self.store.auto_online.audit(owner, 'skipped', reason, now=self.clock())

    def _poll(self, owner, schedule):
        try:
            active = self.presence.active(owner)
            ids = {m['meeting_id'] for m in active}
            if ids != schedule.active_ids:
                schedule.fast_until = self.clock() + 30
                schedule.active_ids = ids
            results = [self.resolver.resolve(owner, meeting) for meeting in active]
            schedule.failures = 0
            self._process(owner, results, schedule)
            fast = self.clock() < schedule.fast_until
            # Calendar failures must not disable discovery of instant meetings.
            try:
                window = self.resolver.window_active(owner)
            except CalendarError:
                window = False
            schedule.next_at = self.clock() + (5 if fast or window else 60) + self.jitter()
        except (ObservationUnavailable, AuthorizationRequired, AuthUnavailable,
                CalendarError, ApiError, StateError) as exc:
            schedule.failures += 1
            schedule.switch_target = None
            schedule.missing_count = 0
            schedule.next_at = self.clock() + min(120, 5 * 2 ** min(schedule.failures - 1, 5))
            reason = (exc.diagnostic['reason'] if isinstance(exc, ObservationUnavailable)
                      else exc.code if isinstance(exc, (ApiError, CalendarError))
                      else state_error(exc).code if isinstance(exc, StateError)
                      else 'authorization_required' if isinstance(exc, AuthorizationRequired)
                      else 'auth_unavailable')
            self._publish(owner, reason)
            self._notify_authorization(owner, exc)

    def _process(self, owner, results, schedule):
        candidates = [r['binding'] for r in results if r.get('binding')]
        sessions = self.store.list_sessions(owner)
        if sessions:
            if len(sessions) == 1 and self._switch(owner, sessions[0], results, schedule):
                return
            self._publish(owner, 'session_active', results)
            return
        if len(candidates) != 1:
            reason = 'meeting_ambiguous' if len(candidates) > 1 else (
                results[0]['reason'] if len(results) == 1 else 'not_in_meeting')
            self._publish(owner, reason, results)
            return
        binding = candidates[0]
        if self.store.auto_online.history(owner, instance_key(binding), binding['vc_meeting_id']):
            self._publish(owner, 'auto_already_activated', results)
            return
        self.creator.create_automatic(owner, binding)
        self._publish(owner, 'running', results)

    def _switch(self, owner, source, results, schedule):
        if (source['activation'] != 'auto' or source['phase'] not in ('running', 'paused')
                or any(r['meeting_id'] == source['vc_meeting_id'] for r in results)
                or len(results) != 1):
            schedule.switch_target = None
            schedule.missing_count = 0
            return False
        target = results[0]
        pair = (source['session_id'], target['meeting_id'])
        if schedule.switch_target != pair:
            schedule.switch_target, schedule.missing_count = pair, 0
        schedule.missing_count += 1
        schedule.fast_until = max(schedule.fast_until, self.clock() + 10)
        if schedule.missing_count < self.confirmations:
            return False
        binding = target.get('binding')
        if binding is None:
            self._pause_for_other_meeting(owner, source, results)
            return True
        # Refresh remote evidence and credentials before any irreversible state change.
        verified = self.resolver.resolve(owner, target, refresh=True)
        if not verified.get('binding'):
            self._pause_for_other_meeting(owner, source, results)
            return True
        binding = verified['binding']
        try:
            self.creator.check_automatic_credentials(owner, binding)
            self.store.end_for_auto_switch(source['session_id'], owner, binding, now=self.clock())
        except ApiError:
            self._pause_for_other_meeting(owner, source, results)
            raise
        except StateError as exc:
            if state_error(exc).code not in ('auto_already_activated', 'session_claimed'):
                raise
            self._pause_for_other_meeting(owner, source, results)
            return True
        try:
            result = self.creator.create_automatic(owner, binding)
        except (ApiError, StateError):
            self.store.auto_online.notify(owner, 'auto_online.switch_failed', {
                'previous_title': source['title'], 'meeting_no': binding['meeting_no'],
                'title': binding['title']}, now=self.clock())
            raise
        self.store.auto_online.audit(owner, 'switched', 'meeting_switch', now=self.clock(),
            meeting_no=binding['meeting_no'], vc_meeting_id=binding['vc_meeting_id'],
            session_id=result['session_id'])
        self.store.auto_online.notify(owner, 'auto_online.switched', {
            'session_id': result['session_id'], 'title': binding['title'],
            'meeting_no': binding['meeting_no'], 'previous_title': source['title']},
            now=self.clock(), session_id=result['session_id'])
        schedule.switch_target, schedule.missing_count = None, 0
        self._publish(owner, 'running', results)
        return True

    def _pause_for_other_meeting(self, owner, source, results):
        if source['phase'] == 'running':
            applied = self.store.apply_observation(source['session_id'], owner_presence='left',
                observed_at=self.clock(), now=self.clock())
            if applied['phase'] == 'paused':
                self.store.auto_online.audit(owner, 'paused', 'other_meeting', now=self.clock(),
                    session_id=source['session_id'], vc_meeting_id=source['vc_meeting_id'])
        self._publish(owner, 'paused', results)

    def _notify_authorization(self, owner, exc):
        if isinstance(exc, ApiError) and exc.code == 'authorization_required':
            missing = exc.extra.get('missing_credentials') or [exc.extra]
        elif (isinstance(exc, AuthorizationRequired) or isinstance(exc, ObservationUnavailable)
              and exc.diagnostic['reason'] == 'missing_scope'):
            missing = [{'provider': 'feishu'}]
        else:
            return
        try:
            for item in missing:
                provider = item.get('provider', 'feishu')
                url = item.get('authorize_url') or item.get('manage_url')
                if not url:
                    url = (self.creator.auth.authorize_url(owner, 'auto:discover')
                           if provider == 'feishu' else
                           self.creator.auth.credentials_manage_url(owner, provider))
                self.store.auto_online.authorization_notice(owner, provider,
                    f'自动上线需要重新授权 {provider}，请打开链接：\n{url}', now=self.clock())
        except (AuthUnavailable, AuthorizationRequired):
            LOG.info('automatic activation authorization notice unavailable: owner=%s', owner)

    def status(self, owner):
        enabled = self.store.auto_online.enabled(owner)
        sessions = self.store.list_sessions(owner)
        with self._state_lock:
            state = dict(self._states.get(owner, {}))
        reason = state.get('reason', 'discovering')
        if not enabled:
            reason = 'manual_mode'
        elif owner not in self.store.auto_online.online_owners(now=self.clock()):
            reason = 'client_offline'
        meetings = []
        unique = sum(bool(result.get('binding')) for result in state.get('meetings', [])) == 1
        for result in state.get('meetings', []):
            binding = result.get('binding')
            key = instance_key(binding) if binding else None
            meetings.append({'meeting_no': result['meeting_no'],
                'vc_meeting_id': result['meeting_id'], 'instance_key': key,
                'title': binding['title'] if binding else result.get('title', ''),
                'reason': result['reason'],
                'can_restart': bool(enabled and unique and not sessions and binding and
                    self.store.auto_online.history(owner, key, result['meeting_id']))})
        return {'auto_online': enabled, 'reason': reason,
            'observed_at': state.get('observed_at'), 'can_change_mode': not sessions,
            'meetings': meetings, 'sessions': [session_summary(s) for s in sessions]}

    def restart(self, owner, *, vc_meeting_id, expected_instance, operation_id):
        with self._work_lock:
            try:
                self.store.auto_online.require_mode(owner, automatic=True)
            except StateError as exc:
                raise state_error(exc) from None
            active = self.presence.active(owner)
            results = [self.resolver.resolve(owner, m, refresh=True) for m in active]
            candidates = [r['binding'] for r in results if r.get('binding')]
            if len(candidates) != 1 or candidates[0]['vc_meeting_id'] != vc_meeting_id:
                raise ApiError(409, 'stale_card', 'automatic meeting candidate changed')
            binding = candidates[0]
            if not self.store.auto_online.history(owner, instance_key(binding), vc_meeting_id):
                raise ApiError(409, 'stale_card', 'no previous automatic session for this meeting')
            return self.creator.create_automatic(owner, binding, restart=True,
                operation_id=operation_id, expected_instance=expected_instance)
