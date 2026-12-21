"""T77: real VC/calendar parsers -> watcher -> HTTP controls -> GUI discovery."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib import parse, request

from advisor.api import AdvisorApi, build_api_server
from advisor.auto_online import AutoOnlineWatcher
from advisor.calendar import FeishuCalendarValidator
from advisor.store import SessionStore
from advisor.vc_presence import VC_SCOPE, VcPresence
from bot.advisor_client import AdvisorApiError, AdvisorClient

NOW = 2_000_000_000
OWNER = 'ou_owner'


class Auth:
    def get_token(self, owner, **kwargs):
        return {'access_token': 'test-token', 'scopes': [VC_SCOPE]}

    def get_jira_token(self, owner):
        return {'token': 'test-jira'}

    def user_profile(self, owner):
        return {'open_id': owner, 'name': 'Owner'}


class Supervisor:
    def start_session(self, sid):
        pass


class AutomaticActivationIntegrationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = NOW
        self.pages = []
        outer = self

        class Feishu(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                path = parse.urlsplit(self.path)
                if path.path.endswith('/user_info'):
                    data = {'open_id': OWNER}
                elif path.path.endswith('/calendars'):
                    data = {'calendar_list': [{'calendar_id': 'cal', 'type': 'primary', 'role': 'owner'}]}
                elif path.path.endswith('/events'):
                    outer.pages.append(self.path)
                    if 'page_token=next' not in self.path:
                        data = {'items': [], 'has_more': True, 'page_token': 'next'}
                    else:
                        data = {'items': [{'event_id': 'event', 'summary': 'Calendar meeting',
                            'event_organizer': {'user_id': OWNER},
                            'start_time': {'timestamp': str(NOW)},
                            'end_time': {'timestamp': str(NOW + 3600)},
                            'vchat': {'meeting_url': 'https://vc.feishu.cn/j/123456789'}}]}
                elif path.path.endswith('/user_active_meeting'):
                    data = {'meetings': [{'meeting_id': 'vc-1', 'meeting_no': '123456789'}]}
                elif path.path.endswith('/meetings/vc-1'):
                    data = {'meeting': {'meeting_no': '123456789', 'status': 2,
                        'meeting_source': 1, 'host_user': {'id': OWNER},
                        'participants': [{'id': OWNER, 'status': 2}]}}
                else:
                    raise AssertionError(self.path)
                raw = json.dumps({'code': 0, 'data': data}).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        def serve(server):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

        feishu = ThreadingHTTPServer(('127.0.0.1', 0), Feishu)
        serve(feishu)
        origin = f'http://127.0.0.1:{feishu.server_port}'
        path = Path(tmp.name) / 'adviser.sqlite3'
        SessionStore.initialize(path)
        self.store = SessionStore(path)
        self.addCleanup(self.store.close)
        auth = Auth()
        calendar = FeishuCalendarValidator(auth, base_url=origin, clock=lambda: self.now)
        self.api = AdvisorApi(self.store, Supervisor(), auth_client=auth,
            calendar_validator=calendar, ingest_url='ws://local', clock=lambda: self.now)
        self.watcher = AutoOnlineWatcher(self.store, self.api.creation, calendar,
            VcPresence(auth, base_url=origin + '/open-apis'), clock=lambda: self.now, jitter=lambda: 0)
        self.api.auto_online = self.watcher
        server = build_api_server(self.api, port=0)
        serve(server)
        self.base = f'http://127.0.0.1:{server.server_port}'
        self.client = AdvisorClient(self.base)
        self.store.register_device('device', OWNER, now=self.now)

    def operation(self, identifier, action, arguments):
        self.client.enqueue_operation(identifier, OWNER, action, arguments)
        return self.client.execute_operation(identifier)

    def gui_sessions(self):
        req = request.Request(self.base + '/gui/sessions', headers={'Authorization': 'Bearer device'})
        with request.build_opener(request.ProxyHandler({})).open(req) as response:
            return json.loads(response.read())['sessions']

    def test_calendar_discovery_history_restart_and_exclusive_controls(self):
        self.assertEqual(self.operation('mode', 'set_auto_mode', {'enabled': True})['state'], 'succeeded')
        self.watcher.run_due()
        sessions = self.gui_sessions()
        self.assertEqual(len(sessions), 1)
        self.assertEqual((sessions[0]['activation'], sessions[0]['phase']), ('auto', 'running'))
        self.assertTrue(any('page_token=next' in path for path in self.pages))
        status = self.client.auto_status(OWNER)
        self.assertNotIn('stream_token', json.dumps(status))
        self.assertEqual(self.operation('manual', 'set_auto_mode', {'enabled': False})['state'], 'failed')
        with self.assertRaises(AdvisorApiError) as blocked:
            self.client.list_supervisor_sessions(OWNER)
        self.assertEqual(blocked.exception.code, 'manual_mode_required')
        self.assertEqual(self.operation('old-join', 'join', {'meeting_no': '123456789'})['state'], 'failed')
        self.operation('end', 'end', {'session_id': sessions[0]['session_id']})
        self.store.force_end(sessions[0]['session_id'], now=self.now)
        self.now += 5
        self.watcher.run_due()
        self.assertEqual(self.gui_sessions(), [])
        meeting = self.client.auto_status(OWNER)['meetings'][0]
        self.assertTrue(meeting['can_restart'])
        args = {key: meeting[key] for key in ('vc_meeting_id', 'instance_key')}
        self.assertEqual(self.operation('restart', 'restart_auto', args)['state'], 'succeeded')
        self.client.execute_operation('restart')
        reopened = self.gui_sessions()
        self.assertEqual(len(reopened), 1)
        self.assertNotEqual(reopened[0]['session_id'], sessions[0]['session_id'])
        self.assertEqual((reopened[0]['activation'], reopened[0]['phase']), ('auto', 'running'))
        admin = self.client._call('GET', '/admin/sessions')
        self.assertTrue(admin['auto_online_audit'])
        self.assertEqual(len(admin['sessions']), 2)
