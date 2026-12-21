"""Persistent user mode, automatic activation history and decision audit."""
from .control import emit, record_effect
from .errors import StateError


SCHEMA = (
    '''CREATE TABLE user_preferences (
        open_id TEXT PRIMARY KEY,
        auto_online INTEGER NOT NULL DEFAULT 0 CHECK (auto_online IN (0,1)),
        updated_ns INTEGER NOT NULL, updated_by TEXT NOT NULL DEFAULT 'user')''',
    '''CREATE TABLE auto_online_audit (
        id INTEGER PRIMARY KEY AUTOINCREMENT, open_id TEXT NOT NULL,
        action TEXT NOT NULL, reason TEXT NOT NULL, meeting_no TEXT,
        vc_meeting_id TEXT, session_id TEXT, created_ns INTEGER NOT NULL)''',
    'CREATE INDEX auto_online_audit_owner ON auto_online_audit(open_id,created_ns)',
    'CREATE INDEX auto_online_audit_meeting ON auto_online_audit(open_id,vc_meeting_id)',
)


class AutoOnlineStore:
    def __init__(self, connection, *, lock, unit_of_work):
        self.db, self.lock, self.unit_of_work = connection, lock, unit_of_work

    def enabled(self, owner):
        with self.lock:
            row = self.db.execute('SELECT auto_online FROM user_preferences WHERE open_id=?',
                                  (owner,)).fetchone()
            return bool(row and row['auto_online'])

    def require_mode(self, owner, *, automatic):
        if self.enabled(owner) != automatic:
            raise StateError('auto_mode_required' if automatic else 'manual_mode_required')

    def set_mode(self, owner, enabled, *, now, operation_id=None):
        if not isinstance(owner, str) or not owner or type(enabled) is not bool:
            raise ValueError('invalid mode preference')
        with self.unit_of_work() as tx:
            if enabled != self.enabled(owner):
                if tx.sessions.list_active(owner):
                    raise StateError('mode_change_blocked')
                tx.connection.execute(
                    'INSERT INTO user_preferences(open_id,auto_online,updated_ns) VALUES (?,?,?) '
                    'ON CONFLICT(open_id) DO UPDATE SET auto_online=excluded.auto_online,'
                    'updated_ns=excluded.updated_ns', (owner, int(enabled), int(now * 1e9)))
                self.audit_in(tx, owner, 'switched', 'auto' if enabled else 'manual', now=now)
            result = {'auto_online': enabled}
            record_effect(tx, operation_id, result)
        return result

    @staticmethod
    def audit_in(tx, owner, action, reason, *, now, meeting_no=None,
                 vc_meeting_id=None, session_id=None):
        tx.connection.execute(
            'INSERT INTO auto_online_audit(open_id,action,reason,meeting_no,vc_meeting_id,'
            'session_id,created_ns) VALUES (?,?,?,?,?,?,?)',
            (owner, action, reason, meeting_no, vc_meeting_id, session_id, int(now * 1e9)))

    def audit(self, owner, action, reason, *, now, **target):
        with self.unit_of_work() as tx:
            self.audit_in(tx, owner, action, reason, now=now, **target)

    def notify(self, owner, kind, payload, *, now, session_id=None):
        with self.unit_of_work() as tx:
            emit(tx, kind, [owner], payload, session_id=session_id, now=now)

    def authorization_notice(self, owner, provider, text, *, now, dedupe_s=3600):
        event_id = f'auto-auth:{owner}:{provider}:{int(now // dedupe_s)}'
        with self.unit_of_work() as tx:
            if tx.connection.execute('SELECT 1 FROM bot_notifications WHERE event_id=? '
                                      'AND recipient=?', (event_id, owner)).fetchone():
                return
            emit(tx, 'authorization.notice', [owner], {'text': text, 'provider': provider},
                 event_id=event_id, now=now)
            self.audit_in(tx, owner, 'notified', provider, now=now)

    def history(self, owner, instance_key, vc_meeting_id):
        """Call inside the creation transaction when used as an admission gate."""
        with self.lock:
            return self.db.execute(
                "SELECT session_id FROM sessions WHERE owner_open_id=? AND activation='auto' "
                'AND (meeting_instance_key=? OR (? IS NOT NULL AND vc_meeting_id=?)) LIMIT 1',
                (owner, instance_key, vc_meeting_id, vc_meeting_id)).fetchone() is not None

    def online_owners(self, *, now, max_age_s=90):
        with self.lock:
            return [row['open_id'] for row in self.db.execute(
                'SELECT p.open_id FROM user_preferences p WHERE p.auto_online=1 AND EXISTS '
                '(SELECT 1 FROM gui_devices d WHERE d.open_id=p.open_id AND d.last_seen_ns>=?)',
                (int((now - max_age_s) * 1e9),))]

    def recent(self, owner=None, *, limit=100):
        with self.lock:
            where = ' WHERE open_id=?' if owner is not None else ''
            args = (owner, limit) if owner is not None else (limit,)
            return [dict(row) for row in self.db.execute(
                'SELECT * FROM auto_online_audit' + where + ' ORDER BY id DESC LIMIT ?', args)]

    def classifications(self, owner):
        with self.lock:
            return {row['vc_meeting_id']: row['reason'] for row in self.db.execute(
                "SELECT a.vc_meeting_id,a.reason FROM auto_online_audit a JOIN "
                "(SELECT vc_meeting_id,MAX(id) AS id FROM auto_online_audit "
                "WHERE open_id=? AND action='classified' GROUP BY vc_meeting_id) latest "
                'ON a.id=latest.id', (owner,))}
