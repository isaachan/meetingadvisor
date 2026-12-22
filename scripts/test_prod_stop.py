"""Production stop must never silently interrupt active sessions."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('prod_stop', Path(__file__).with_name('prod-stop.py'))
stop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stop)

# STATE_MACHINES v2: every phase except ``ended`` can still be ended by ops.
ACTIVE_PHASES = ('waiting', 'running', 'paused', 'draining')


def sessions(*items):
    return {'sessions': [{'session_id': f's-{i}', 'phase': phase} for i, phase in enumerate(items)]}


class StopTests(unittest.TestCase):
    @patch.object(stop, 'api')
    def test_active_is_everything_not_ended(self, api):
        api.return_value = sessions(*ACTIVE_PHASES, 'ended', 'recording')
        self.assertEqual([s['phase'] for s in stop.active()], [*ACTIVE_PHASES, 'recording'])

    @patch.object(stop, 'api')
    def test_active_treats_missing_phase_as_active(self, api):
        api.return_value = {'sessions': [{'session_id': 's-1'}]}
        self.assertEqual([s['session_id'] for s in stop.active()], ['s-1'])

    @patch.object(stop, 'systemctl')
    @patch.object(stop.subprocess, 'run')
    @patch.object(stop, 'api')
    @patch('sys.argv', ['prod-stop'])
    def test_refuses_active_session(self, api, run, ctl):
        run.return_value.returncode = 0
        for phase in (*ACTIVE_PHASES, 'recording', None):
            with self.subTest(phase=phase):
                session = {'session_id': 's-1'} if phase is None else {'session_id': 's-1', 'phase': phase}
                api.return_value = {'sessions': [session]}
                with self.assertRaisesRegex(RuntimeError, 'active/draining'):
                    stop.main()
        ctl.assert_not_called()

    @patch.object(stop, 'systemctl')
    @patch.object(stop.subprocess, 'run')
    @patch.object(stop, 'api')
    @patch('sys.argv', ['prod-stop'])
    def test_ended_sessions_do_not_block(self, api, run, ctl):
        run.return_value.returncode = 0
        api.return_value = sessions('ended', 'ended')
        stop.main()
        self.assertEqual([c.args for c in api.call_args_list], [('/admin/sessions',)] * 2)
        self.assertEqual([c.args for c in ctl.call_args_list],
                         [('stop', 'meeting-advisor@bot.service')]
                         + [('stop', f'meeting-advisor@{name}.service') for name in stop.SERVICES])

    @patch.object(stop, 'systemctl')
    @patch.object(stop.subprocess, 'run')
    @patch.object(stop, 'api')
    @patch.object(stop.time, 'sleep')
    @patch('sys.argv', ['prod-stop', '--drain'])
    def test_drains_before_stopping(self, sleep, api, run, ctl):
        run.return_value.returncode = 0
        for phase in ACTIVE_PHASES:
            with self.subTest(phase=phase):
                api.reset_mock(side_effect=True)
                ctl.reset_mock()
                api.side_effect = [sessions(phase), {'phase': 'draining'}, sessions(), sessions()]
                stop.main()
                self.assertEqual(api.call_args_list[1].args, ('/admin/sessions/s-0/end', 'POST'))
                self.assertEqual(ctl.call_args_list[0].args, ('stop', 'meeting-advisor@bot.service'))
                self.assertEqual(ctl.call_args_list[-1].args, ('stop', 'meeting-advisor@auth.service'))

    @patch.object(stop, 'systemctl')
    @patch.object(stop.subprocess, 'run')
    @patch.object(stop, 'api')
    @patch('sys.argv', ['prod-stop', '--drain', '--timeout', '0'])
    def test_timeout_leaves_bot_running(self, api, run, ctl):
        run.return_value.returncode = 0
        for phase in ACTIVE_PHASES:
            with self.subTest(phase=phase):
                ctl.reset_mock()
                api.reset_mock(side_effect=True)
                api.side_effect = [sessions(phase), {'phase': 'draining'}, sessions(phase)]
                with self.assertRaisesRegex(RuntimeError, 'timed out'):
                    stop.main()
                ctl.assert_not_called()

    @patch.object(stop, 'systemctl')
    @patch.object(stop.subprocess, 'run')
    @patch.object(stop, 'api')
    @patch('sys.argv', ['prod-stop'])
    def test_new_session_during_shutdown_restores_bot(self, api, run, ctl):
        run.return_value.returncode = 0
        for phase in ACTIVE_PHASES:
            with self.subTest(phase=phase):
                api.reset_mock(side_effect=True)
                ctl.reset_mock()
                api.side_effect = [sessions(), sessions(phase)]
                with self.assertRaisesRegex(RuntimeError, 'new session appeared'):
                    stop.main()
                self.assertEqual([c.args for c in ctl.call_args_list],
                                 [('stop', 'meeting-advisor@bot.service'),
                                  ('start', 'meeting-advisor@bot.service')])


if __name__ == '__main__':
    unittest.main()
