"""Adviser domain errors."""

MODEL_ERRORS = frozenset({
    'model_authentication_required', 'model_context_budget', 'model_invalid_decision',
    'model_invalid_evidence', 'model_role_unavailable', 'model_unavailable',
    'model_disconnected', 'model_protocol', 'model_tool_request', 'model_stopped',
    'model_timeout', 'model_failed', 'model_subscription_required',
    'model_tools_unavailable', 'unknown_model_error',
})


class StorageError(Exception):
    """Safe local error, never includes database contents or a sensitive path."""


class CapacityError(StorageError):
    pass


class StateError(StorageError):
    """Illegal state machine transition (STATE_MACHINES.md)."""


STATE_ERROR_STATUS = {
    'not_found': (404, 'not_found'), 'invalid_state': (409, 'invalid_state'),
    'not_owner': (409, 'not_owner'), 'session_not_recording': (409, 'session_ended'),
    'session_claimed': (409, 'session_claimed'),
    'subscription_not_supported': (409, 'subscription_not_supported'),
    'instance_draining': (409, 'instance_draining'),
    'instance_ended': (409, 'instance_ended'),
    'claim_conflict': (409, 'claim_conflict'),
    'auto_mode_required': (409, 'auto_mode_required'),
    'manual_mode_required': (409, 'manual_mode_required'),
    'mode_change_blocked': (409, 'mode_change_blocked'),
    'auto_already_activated': (409, 'auto_already_activated')}


def state_error(exc: StateError) -> 'ApiError':
    status, code = STATE_ERROR_STATUS.get(exc.args[0] if exc.args else '', (409, 'invalid_state'))
    return ApiError(status, code, 'state machine rejected the operation')


class ApiError(Exception):
    """Failure of an API operation, carrying its HTTP status and contract code."""

    def __init__(self, status, code, message, **extra):
        self.status, self.code, self.message = status, code, message
        self.extra = extra
        super().__init__(code)


class CalendarError(Exception):
    """Calendar or live-meeting lookup failure identified by a contract code."""

    def __init__(self, code):
        # meeting_not_found | calendar_not_found | not_organizer | outside_window
        self.code = code
        super().__init__(code)


class ModelError(Exception):
    def __init__(self, reason):
        self.reason = reason if isinstance(reason, str) and reason in MODEL_ERRORS else 'unknown_model_error'
        super().__init__(f'{self.reason}; model/server details hidden')
