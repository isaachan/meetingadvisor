"""Explicit supervisor usage mode. Unrelated to the lifecycle SessionSupervisor.

The use case owns the grant list and the supervisor admission decision; the
shared ``SessionCreator`` does everything that follows admission.
"""
import logging

from .auth_client import AuthUnavailable
from .errors import ApiError, StateError, state_error

LOG = logging.getLogger(__name__)


class SupervisorSessionUseCase:
    def __init__(self, creator, store, *, auth, clock, email_domain):
        self.creator = creator
        self.store = store
        self.auth = auth
        self.clock = clock
        self.email_domain = email_domain

    def create(self, body):
        owner = body.get('owner_open_id')
        if not isinstance(owner, str) or not owner:
            raise ApiError(400, 'bad_message', 'owner_open_id required')
        self.require_manual(owner)
        # Check before any reuse or credentials prompt. Revocation blocks new
        # requests, while completed technical operation replays remain stable.
        if owner not in self.store.enabled_supervisor_open_ids():
            raise ApiError(409, 'not_supervisor', 'supervisor grant required')
        return self.creator.create(body, admission=self.admit, is_supervisor_session=True)

    def require_manual(self, owner):
        try:
            self.store.auto_online.require_mode(owner, automatic=False)
        except StateError as exc:
            raise state_error(exc) from None

    def admit(self, owner, binding):
        attendees = binding.get('attendees') or set()
        caller_ids = binding.get('caller_ids') or {owner}
        if binding.get('kind') == 'instant':
            if not attendees & caller_ids:
                raise ApiError(409, 'not_in_meeting', 'supervisor is not currently in the meeting')
        elif not binding.get('organizer_ok', True) and not attendees & caller_ids:
            if not self.creator.chat_invite_hit(owner, binding, caller_ids):
                raise ApiError(409, 'not_invited', 'supervisor is not invited to this occurrence')

    def _resolve_grant_identity(self, login_name):
        """login_name -> unique open_id via the identity directory.

        Accepts an ``ou_`` open_id directly, a full email, or a bare login
        that is matched against the directory's Feishu ``user_id`` (login
        name, CONTRACT_AUTH v1.7) and then completed with the configured
        default email domain. Returns None when the directory cannot resolve
        it uniquely (the grant row is then stored disabled with open_id NULL,
        per §9.4).
        """
        if not isinstance(login_name, str) or not login_name.strip():
            return None
        candidate = login_name.strip()
        if candidate.startswith('ou_'):
            return candidate
        return self.store.find_user_by_login(candidate, self.email_domain)

    def _refresh_directory_logins(self):
        """Best-effort pull of auth profiles for pre-v1.7 directory rows.

        Runs when a supervisor login cannot be resolved: the auth profile may
        already carry the Feishu user_id (CONTRACT_AUTH v1.7 lazy backfill).
        Degrades silently — resolution then simply fails as before.
        """
        for open_id in self.store.users_missing_user_id():
            try:
                profile = self.auth.user_profile(open_id)
            except AuthUnavailable:
                return
            if profile is None:
                self.store.upsert_user(open_id, now=self.clock())
                continue
            self.store.upsert_user(open_id, name=profile.get('name'),
                                   en_name=profile.get('en_name'),
                                   email=profile.get('email'),
                                   user_id=profile.get('user_id'), now=self.clock())

    def admin_supervisors(self):
        rows = self.store.supervisor_grants()
        return {'supervisors': [
            {'login_name': row['login_name'], 'open_id': row['open_id'],
             'enabled': bool(row['enabled']),
             'updated_at': row['updated_ns'] / 1e9,
             'updated_by': row['updated_by']} for row in rows]}

    def admin_put_supervisor(self, body):
        login_name = body.get('login_name')
        enabled = body.get('enabled')
        if not isinstance(login_name, str) or not login_name.strip() \
                or not isinstance(enabled, bool):
            raise ApiError(400, 'bad_message', 'login_name and enabled required')
        open_id = self._resolve_grant_identity(login_name)
        if enabled and open_id is None and not login_name.strip().startswith('ou_'):
            # the directory may predate CONTRACT_AUTH v1.7 login capture
            self._refresh_directory_logins()
            open_id = self._resolve_grant_identity(login_name)
        if enabled and open_id is None:
            # keep an audit trail but never enable an unresolved identity
            self.store.put_supervisor_grant(login_name.strip(), open_id=None,
                                            enabled=False, now=self.clock())
            raise ApiError(409, 'identity_unresolved',
                           'login does not resolve to a unique known open_id; '
                           'the user must authorize/login once first')
        row = self.store.put_supervisor_grant(login_name.strip(), open_id=open_id,
                                              enabled=enabled, now=self.clock())
        LOG.info('supervisor grant: login=%s open_id=%s enabled=%s',
                 row['login_name'], row['open_id'], row['enabled'])
        return {'login_name': row['login_name'], 'open_id': row['open_id'],
                'enabled': bool(row['enabled']),
                'updated_at': row['updated_ns'] / 1e9, 'updated_by': row['updated_by']}
