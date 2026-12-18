import contextlib
import io
import json
import unittest
from unittest.mock import patch

import probe_multi_device as multi
import probe_participant_list as participant


class MultiDeviceProbeTest(unittest.TestCase):
    def test_pairs_three_phases_and_uses_real_advisor_rule(self):
        detail_rows = [
            [{'id': 'ou_A', 'status': 2}, {'id': 'ou_A', 'status': 2}],
            [{'id': 'ou_A', 'status': 2}, {'id': 'ou_A', 'status': 4}],
            [{'id': 'ou_A', 'status': 2}],
        ]
        detail_calls, device_calls = [], []

        def fetch(endpoint, token, query=None):
            self.assertEqual(token, 'secret-token')
            if endpoint == '/authen/v1/user_info':
                return 200, {'code': 0, 'data': {'open_id': 'ou_A', 'user_id': 'employee-A'}}
            if endpoint.startswith('/vc/v1/meetings/'):
                self.assertEqual(endpoint, '/vc/v1/meetings/meeting-1')
                self.assertEqual(query, {'with_participants': 'true', 'user_id_type': 'open_id'})
                index = max(0, len(detail_calls) - 1)  # first call binds, remaining calls sample
                detail_calls.append(endpoint)
                return 200, {'code': 0, 'data': {'meeting': {
                    'meeting_no': '123456789', 'status': 2, 'start_time': '100',
                    'participants': detail_rows[index]}}}
            self.assertEqual(endpoint, participant.TARGET)
            assert query is not None
            self.assertEqual(query['meeting_start_time'], 100)
            self.assertEqual(query['meeting_status'], 1)
            device_calls.append(query.copy())
            return 200, {'code': 0, 'data': {'participants': [
                {'user_id': 'employee-A', 'device': 'MAC', 'leave_time': '-'},
                {'user_id': 'employee-A', 'device': 'IPHONE',
                 'leave_time': 'left-at-time' if len(device_calls) == 2 else '-'}],
                'has_more': False}}

        stdout = io.StringIO()
        with patch.object(multi, 'fetch', side_effect=fetch), \
                patch.object(participant, 'fetch', side_effect=fetch), \
                patch.object(multi, 'active_ids', return_value=['meeting-1', 'meeting-1']) as active, \
                patch.object(multi.time, 'time', return_value=200), \
                patch('builtins.input', return_value='') as prompt, \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(multi.compare('123456789', 'secret-token', samples=1,
                                           secrets=('secret-token',)), 0)
        active.assert_called_once()
        self.assertEqual(prompt.call_count, 3)
        records = [json.loads(line) for line in stdout.getvalue().splitlines()]
        details = [row for row in records if row['phase'] == 'meeting_details']
        self.assertEqual([row['experiment_phase'] for row in details],
                         ['both_online', 'phone_left', 'phone_rejoined'])
        self.assertEqual([row['advisor_presence']['owner_presence'] for row in details],
                         ['unknown', 'unknown', 'present'])
        devices = [row for row in records if row['phase'] == 'participant_list']
        self.assertEqual([row['experiment_phase'] for row in devices],
                         ['both_online', 'phone_left', 'phone_rejoined'])
        self.assertEqual(devices[1]['participants'][1]['leave_time'], 'left-at-time')
        self.assertEqual(len(detail_calls), 4)
        self.assertEqual(len(device_calls), 3)
        self.assertNotIn('secret-token', stdout.getvalue())

    def test_ended_bound_meeting_stops_without_switching(self):
        with patch.object(multi, 'fetch', return_value=(200, {'code': 0, 'data': {
                'meeting': {'meeting_no': '123456789', 'status': 3}}})):
            with self.assertRaisesRegex(RuntimeError, '不切换'):
                multi.details('meeting-1', '123456789', 'token')

    def test_main_requests_both_scopes_in_one_login(self):
        with patch.dict('os.environ', {'BOT_APP_ID': 'app', 'BOT_APP_SECRET': 'secret'}, clear=True), \
                patch('sys.argv', ['probe_multi_device.py', '123456789']), \
                patch.object(multi, 'authorize_credentials', return_value={
                    'access_token': 'user-token', 'granted_scopes': multi.SCOPES.split()}) as login, \
                patch.object(multi, 'compare', return_value=0) as compare, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(multi.main(), 0)
        login.assert_called_once_with('app', 'secret', 8767, scope=multi.SCOPES)
        self.assertEqual(compare.call_args.args, ('123456789', 'user-token'))


if __name__ == '__main__':
    unittest.main()
