"""Explicit, occurrence-checked replacement of a waiting session."""
from .errors import ApiError


class WaitingSessionUseCase:
    def __init__(self, creator, store, *, normal_admission, supervisor_admission):
        self.creator, self.store = creator, store
        self.normal_admission = normal_admission
        self.supervisor_admission = supervisor_admission

    def switch(self, actor, args, operation_id):
        source = self.store.session(args['session_id'])
        if source is None:
            raise ApiError(404, 'not_found', 'unknown waiting session')
        if source['owner_open_id'] != actor:
            raise ApiError(409, 'not_owner', 'waiting session belongs to another owner')
        if (source['phase'] != 'waiting'
                or source['meeting_instance_key'] != args['source_instance_key']):
            raise ApiError(409, 'invalid_state', 'waiting card is no longer applicable')
        special = bool(source['is_supervisor_session'])
        if special and actor not in self.store.enabled_supervisor_open_ids():
            raise ApiError(409, 'not_supervisor', 'supervisor grant required')
        admission = self.supervisor_admission if special else self.normal_admission
        result = self.creator.create({'owner_open_id': actor,
            'meeting_ref': {'no': args['meeting_no']}, '_bot_operation_id': operation_id},
            admission=admission, is_supervisor_session=special,
            replace_waiting=args, expected_vc_meeting_id=args['vc_meeting_id'])
        result['previous_session'] = {'session_id': args['session_id'],
                                      'title': source['title'], 'meeting_no': source['meeting_no']}
        return result
