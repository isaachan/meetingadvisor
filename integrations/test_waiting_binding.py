"""T75: real Bot/HTTP/supervisor/ingest with controlled Feishu and STT edges."""
import asyncio
import io
import json
import struct
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlparse

from advisor.api import (
    AdvisorApi,
    CalendarError,
    StubCalendarValidator,
    build_api_server,
)
from advisor.ingest import IngestServer, serve_async
from advisor.meeting_observer import VC_SCOPE, FeishuMeetingObserver
from advisor.rule_backend import RuleBackend
from advisor.settings import AdviserSettings
from advisor.store import SessionStore
from advisor.stt_client import RemoteSttSessionFactory
from advisor.supervisor import SessionSupervisor
from bot.advisor_client import AdvisorClient
from bot.runtime import DialogueStore
from bot.service import BotService
from test_bed import FakeImBus, FakeSttServer, message_title, wait_until
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

OWNER, X, Y = 'ou_A', '123456789', '987654321'


class Auth:
    def get_token(self, owner, **kwargs):
        return {'access_token': 'test-token', 'scopes': [VC_SCOPE]}

    def get_jira_token(self, owner):
        return {'token': 'test-jira'}

    def credential_status(self, owner):
        return {'feishu': True, 'jira': True, 'nsdp': True}

    def user_profile(self, owner):
        return {'open_id': owner, 'name': 'A'}


class Meetings:
    def __init__(self, now):
        self.active = []
        self.status = {X: 2, Y: 2}
        self.start = now

    def open(self, req, **kwargs):
        path = urlparse(req.full_url).path
        if path.endswith('/user_info'):
            data = {'open_id': OWNER}
        elif path.endswith('/list_by_no'):
            return io.BytesIO(json.dumps({'code': 99991679}).encode())
        elif path.endswith('/user_active_meeting'):
            data = {'meetings': [{'meeting_id': 'vc-' + no, 'meeting_no': no,
                                   'meeting_title': 'X' if no == X else 'Y'} for no in self.active]}
        else:
            no = path.rsplit('vc-', 1)[-1]
            if no not in self.status:
                raise AssertionError(path)
            data = {'meeting': {'meeting_no': no, 'status': self.status[no],
                'start_time': str(self.start), 'participants': [
                    {'id': OWNER, 'status': 2 if no in self.active else 4}]}}
        return io.BytesIO(json.dumps({'code': 0, 'data': data}).encode())


class Calendar(StubCalendarValidator):
    def __init__(self, meetings):
        super().__init__(occurrences={
            X: [{'title': 'X', 'start_ts': meetings.start, 'description': 'X context'}],
            Y: [{'title': 'Y', 'start_ts': meetings.start, 'description': 'Y context'}]})
        self.meetings = meetings

    def validate_live(self, owner_open_id, meeting_no):
        number = meeting_no
        if number not in self.meetings.active:
            raise CalendarError('meeting_not_found')
        if self.meetings.status[number] != 2:
            raise CalendarError('meeting_not_live')
        return {'kind': 'instant', 'vc_meeting_id': 'vc-' + number,
                'organizer': OWNER, 'organizer_ok': True, 'attendees': {OWNER},
                'caller_ids': {OWNER}, 'start': self.meetings.start}


class WaitingBindingIntegrationTests(unittest.TestCase):
    ingest_stop: asyncio.Event
    ingest_port: int

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        path = Path(self.tmp.name) / 'db.sqlite3'
        SessionStore.initialize(path)
        self.store = SessionStore(path)
        self.addCleanup(self.store.close)
        self.stt = FakeSttServer().start()
        self.addCleanup(self.stt.stop)
        self.ingest = IngestServer(self.store, RemoteSttSessionFactory(self.stt.url),
            host='127.0.0.1', port=0, ack_every_frames=1)
        self.start_ingest()
        self.addCleanup(self.stop_ingest)
        self.ingest_url = f'ws://127.0.0.1:{self.ingest_port}/ingest'
        self.cloud = Meetings(int(time.time()))
        self.cloud.active = [Y]
        self.observer = FeishuMeetingObserver(self.store, Auth(), opener=self.cloud.open)
        settings = AdviserSettings(poll_interval=0.02, observe_poll_s=0.03, drain_deadline_s=1)
        self.supervisor = SessionSupervisor(self.store, settings, nsdp=None,
            backend_factory=RuleBackend, meeting_observer=self.observer,
            close_ingest=self.ingest.close_session, source_connected=self.ingest.source_connected)
        self.supervisor.start()
        self.addCleanup(self.supervisor.stop)
        self.api = AdvisorApi(self.store, self.supervisor, auth_client=Auth(),
            calendar_validator=Calendar(self.cloud), ingest_url=self.ingest_url)
        self.server = build_api_server(self.api, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_http)
        self.client = AdvisorClient(f'http://127.0.0.1:{self.server.server_address[1]}')
        self.bus = FakeImBus()
        self.dialogue = DialogueStore()
        self.addCleanup(self.dialogue.close)
        self.bot = BotService(self.client, self.bus, store=self.dialogue, poll_interval=0.02)
        self.bot.start_polling()
        self.addCleanup(self.bot.stop_polling)
        self.client.enqueue_operation('join-X', OWNER, 'join', {'meeting_no': X})
        self.assertTrue(wait_until(lambda: len(self.store.list_sessions()) == 1, timeout=3))
        self.source = self.store.list_sessions()[0]
        self.sid = self.source['session_id']
        self.card = self.wait_card('会议不一致，尚未开始服务')

    def start_ingest(self):
        self.ingest_loop = asyncio.new_event_loop()
        ready = threading.Event()
        async def main():
            self.ingest_stop = asyncio.Event()
            async with serve_async(self.ingest) as listener:
                self.ingest_port = listener.sockets[0].getsockname()[1]
                ready.set()
                await self.ingest_stop.wait()
        def run():
            asyncio.set_event_loop(self.ingest_loop)
            try:
                self.ingest_loop.run_until_complete(main())
            finally:
                self.ingest_loop.close()
        self.ingest_thread = threading.Thread(target=run, daemon=True)
        self.ingest_thread.start()
        self.assertTrue(ready.wait(timeout=3), 'ingest did not become ready')

    def stop_ingest(self):
        self.ingest_loop.call_soon_threadsafe(self.ingest_stop.set)
        self.ingest_thread.join(timeout=3)
        self.assertFalse(self.ingest_thread.is_alive(), 'ingest fixture did not shut down')

    def close_http(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def wait_card(self, title):
        found = []
        def locate():
            found[:] = [m for m in self.bus.dms_to(OWNER) if message_title(m) == title]
            return bool(found)
        self.assertTrue(wait_until(locate, timeout=4), title)
        return found[-1].view or {'title': message_title(found[-1]), 'text': str(found[-1])}

    def click(self, name, event):
        button = next(action for action in self.card['actions'] if action['action'] == name)
        self.bot.handle_card(OWNER, button['value'], event)

    def start_payload(self, sid):
        row = self.store.require_session(sid)
        token_row = self.store.session_token(sid)
        assert token_row is not None
        return {'type': 'start', 'protocol': 1, 'session_id': sid,
            'stream_token': token_row['stream_token'],
            'event': f"{row['event_calendar_id']}/{row['event_id']}",
            'source': 'loopback', 'resume': False, 'first_sequence': 1}

    def test_wrong_meeting_cannot_upload_then_correct_meeting_can_bind_and_finish(self):
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'waiting')
        self.assertIn('等待入会', [message_title(m) for m in self.bus.dms_to(OWNER)])
        with connect(self.ingest_url, proxy=None) as ws:
            ws.send(json.dumps(self.start_payload(self.sid)))
            self.assertEqual(json.loads(ws.recv(timeout=2))['code'], 'session_waiting')
        self.assertEqual(self.stt.finals, [])
        self.assertEqual(self.store.require_session(self.sid)['generation'], 0)
        self.click('keep_waiting', 'keep-X')
        self.wait_card('继续等待入会')
        self.cloud.active = []  # Y ended: cannot conclude anything about X.
        self.cloud.status[Y] = 3
        self.assertTrue(wait_until(lambda: self.store.require_session(self.sid)['binding_mismatch'] is None,
                                   timeout=2))
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'waiting')
        self.cloud.active = [X]
        self.assertTrue(wait_until(lambda: self.store.require_session(self.sid)['phase'] == 'running',
                                   timeout=2))
        self.assertEqual(self.store.require_session(self.sid)['vc_meeting_id'], 'vc-' + X)
        self.store.register_device('device', OWNER)
        self.assertIsNotNone(self.api.gui_sessions('device')['sessions'][0]['recorder_command_args'])
        self.cloud.status[X] = 3
        self.cloud.active = []
        self.assertTrue(wait_until(lambda: self.store.require_session(self.sid)['phase'] == 'ended',
                                   timeout=3))
        self.assertIsNone(self.store.active_claim(OWNER))

    def test_choose_y_creates_independent_bound_session_and_meeting_end_stops_silent_upload(self):
        self.click('switch_waiting', 'switch-Y')
        self.wait_card('会议切换结果')
        self.assertEqual(self.store.require_session(self.sid)['phase'], 'ended')
        target = self.store.list_sessions()[0]
        self.assertEqual((target['meeting_no'], target['phase'], target['vc_meeting_id']),
                         (Y, 'running', 'vc-' + Y))
        sid = target['session_id']
        self.assertNotEqual(sid, self.sid)
        material = self.store.materials(sid)
        claim = self.store.active_claim(OWNER)
        assert material is not None and claim is not None
        self.assertEqual(material['description'], 'Y context')
        self.assertEqual(claim['session_id'], sid)
        with connect(self.ingest_url, proxy=None) as ws:
            ws.send(json.dumps(self.start_payload(sid)))
            self.assertEqual(json.loads(ws.recv(timeout=2))['type'], 'started')
            ws.send(struct.pack('<I', 1) + b'\0\0' * 1600)
            self.assertEqual(json.loads(ws.recv(timeout=2))['type'], 'ack')
            self.cloud.status[Y] = 3
            self.cloud.active = []
            closed = False
            for sequence in range(2, 102):
                try:
                    ws.send(struct.pack('<I', sequence) + b'\0\0' * 1600)
                    ws.recv(timeout=2)
                except ConnectionClosed:
                    closed = True
                    break
                time.sleep(0.01)
            self.assertTrue(closed, 'meeting end must close a still-uploading source')
        self.assertTrue(wait_until(lambda: self.store.require_session(sid)['phase'] == 'ended', timeout=3))
        self.assertIsNone(self.store.active_claim(OWNER))
