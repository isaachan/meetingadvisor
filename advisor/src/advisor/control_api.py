"""Bot-specific reliable operations API. No model or Feishu dependencies."""
import json
import threading

from .control import ControlPlane, record_effect
from .errors import ApiError, StateError, state_error


class BotControlApi:
    def __init__(self, api):
        self.api = api
        self.control = ControlPlane(api.store)
        self._locks = {}
        self._guard = threading.Lock()

    def enqueue(self, body):
        try:
            args = body.get('arguments', {})
            action = body.get('action')
            allowed = {
                'join': {'meeting_no', 'password', 'instance_key'},
                'supervisor_join': {'meeting_no', 'password', 'instance_key'},
                'supervisor_end': {'session_id'},
                'subscribe': {'meeting_no', 'session_id', 'instance_key'}, 'end': {'session_id'},
                'approve': {'request_no'}, 'deny': {'request_no'},
                'revoke': {'request_no'}, 'unsubscribe': {'request_no'},
                'switch_waiting': {'session_id', 'source_instance_key', 'meeting_no', 'vc_meeting_id'},
                'keep_waiting': {'session_id', 'source_instance_key'},
                'cancel_waiting': {'session_id', 'source_instance_key'},
                'set_auto_mode': {'enabled'},
                'restart_auto': {'meeting_no', 'vc_meeting_id', 'instance_key'},
                'switch_manual_join': {'meeting_no', 'password', 'instance_key'},
            }
            if (action not in allowed or not isinstance(args, dict)
                    or set(args) - allowed[action]
                    or len(json.dumps(args)) > 4096):
                raise ValueError('invalid arguments')
            if action in ('switch_waiting', 'keep_waiting', 'cancel_waiting'):
                if any(not isinstance(args.get(key), str) or not args[key]
                       for key in ('session_id', 'source_instance_key')):
                    raise ValueError('missing waiting target')
                if action == 'switch_waiting' and (
                        not isinstance(args.get('vc_meeting_id'), str) or not args['vc_meeting_id']):
                    raise ValueError('missing VC occurrence')
            if action == 'set_auto_mode':
                if type(args.get('enabled')) is not bool:
                    raise ValueError('enabled must be boolean')
            elif action == 'restart_auto':
                if any(not isinstance(args.get(key), str) or not args[key]
                       for key in ('vc_meeting_id', 'instance_key')):
                    raise ValueError('missing automatic meeting target')
            elif action in ('join', 'supervisor_join', 'subscribe', 'switch_waiting', 'switch_manual_join'):
                number = args.get('meeting_no')
                if not isinstance(number, str) or not number.isascii() or not number.isdigit() or len(number) != 9:
                    raise ValueError('invalid meeting number')
            elif action in ('end', 'supervisor_end'):
                if not isinstance(args.get('session_id'), str) or not args['session_id']:
                    raise ValueError('missing session')
            elif action not in ('keep_waiting', 'cancel_waiting') and (
                    type(args.get('request_no')) is not int or args['request_no'] <= 0):
                raise ValueError('invalid request number')
            row = self.control.enqueue(body.get('operation_id'), body.get('actor'), action,
                                       args, now=self.api.clock())
            return {'operation_id': row['operation_id'], 'state': row['state']}
        except ValueError:
            raise ApiError(400, 'bad_message', 'invalid Bot operation') from None
        except StateError:
            raise ApiError(409, 'operation_conflict', 'operation id reused') from None

    def execute(self, operation_id):
        with self._guard:
            lock = self._locks.setdefault(operation_id, threading.Lock())
        with lock:
            try:
                row = self.control.operation(operation_id)
            except StateError:
                raise ApiError(404, 'not_found', 'unknown operation') from None
            if row['state'] != 'pending':
                return {'state': row['state']}
            try:
                if row['effect']:
                    result = json.loads(row['effect'])
                    if row['action'] in ('join', 'supervisor_join', 'switch_waiting',
                                         'restart_auto', 'switch_manual_join'):
                        effect = result
                        result = self.api.creation.session_response(
                            self.api.store.require_session(result['session_id']), existing=True)
                        if 'previous_session' in effect:
                            result['previous_session'] = effect['previous_session']
                    elif row['action'] in ('keep_waiting', 'cancel_waiting'):
                        result['phase'] = self.api.store.require_session(result['session_id'])['phase']
                elif self.api.clock() - row['created_at'] > 600:
                    raise ApiError(409, 'stale_card', 'operation expired before execution')
                else:
                    result = self._perform(row)
                if row['effect'] and row['action'] in ('subscribe','approve','deny','revoke','unsubscribe'):
                    state = self.api.store.subscription_state(result.get('request_no'))
                    if state is not None:
                        result['state'] = state
                result.pop('recorder_command_args', None)
                self.control.finish(operation_id, 'succeeded', {'result': result}, now=self.api.clock())
            except ApiError as exc:
                state = 'authorization_required' if exc.code == 'authorization_required' else 'failed'
                self.control.finish(operation_id, state,
                                    {'error': {'code': exc.code, **exc.extra}}, now=self.api.clock())
            return {'state': self.control.operation(operation_id)['state']}

    def _perform(self, row):
        actor, action = row['actor'], row['action']
        args = json.loads(row['arguments'])
        op = row['operation_id']
        if action.startswith('supervisor_'):
            self.api.supervisor_sessions.require_manual(actor)
        if action == 'set_auto_mode':
            return self.api.set_auto_mode(actor, args['enabled'], op)
        if action == 'restart_auto':
            return self.api.restart_automatic(actor, args, op)
        if action == 'switch_manual_join':
            self.api.set_auto_mode(actor, False)
            return self.api.create_session({'owner_open_id': actor,
                'meeting_ref': {'no': args['meeting_no'], 'password': args.get('password', ''),
                                'instance_key': args.get('instance_key')}, '_bot_operation_id': op})
        if action in ('keep_waiting', 'cancel_waiting'):
            try:
                return self.api.store.waiting_decision(args['session_id'], actor,
                    args['source_instance_key'], cancel=action == 'cancel_waiting',
                    operation_id=op, now=self.api.clock())
            except StateError as exc:
                raise state_error(exc) from None
        if action == 'switch_waiting':
            return self.api.waiting_sessions.switch(actor, args, op)
        if action in ('join', 'supervisor_join'):
            create = (self.api.supervisor_sessions.create if action == 'supervisor_join'
                      else self.api.create_session)
            return create({'owner_open_id': actor,
                'meeting_ref': {'no': args['meeting_no'], 'password': args.get('password', ''),
                                'instance_key': args.get('instance_key')},
                '_bot_operation_id': op})
        if action == 'subscribe':
            return self.api.create_subscription({'subscriber_open_id': actor,
                'meeting_no': args['meeting_no'], 'session_id': args.get('session_id'),
                'instance_key':args.get('instance_key'),
                '_bot_operation_id': op})
        if action in ('end', 'supervisor_end'):
            if bool(self.api.session_status(
                    args['session_id'])['is_supervisor_session']) != (action == 'supervisor_end'):
                        raise ApiError(409, 'invalid_state',
                               'target session belongs to the other usage mode')
            result = self.api.end_session(args['session_id'], {'owner_open_id': actor})
        elif action in ('approve', 'deny'):
            result = self.api.decide_subscription(args['request_no'],
                {'owner_open_id': actor, 'decision': 'approve' if action == 'approve' else 'deny',
                 '_bot_operation_id':op})
        else:
            field = 'owner_open_id' if action == 'revoke' else 'subscriber_open_id'
            result = self.api.revoke_subscription(args['request_no'], {field: actor, '_bot_operation_id':op})
        with self.api.store.unit_of_work() as tx:
            record_effect(tx, op, result)
        return result
