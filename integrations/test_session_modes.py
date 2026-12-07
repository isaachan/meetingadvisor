"""T39 server multi-session capture and existing GUI discovery contract."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import unittest
from urllib import request
from uuid import uuid4

from test_bed import TestBed, wait_until


class SessionModeCaptureTests(unittest.TestCase):
    def call(self, path, body=None, *, token=None):
        headers = {'Content-Type': 'application/json', 'X-Idempotency-Key': uuid4().hex}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        req = request.Request(f'http://127.0.0.1:{self.bed.ports["api"]}' + path,
            data=None if body is None else json.dumps(body).encode(), headers=headers,
            method='GET' if body is None else 'POST')
        with request.build_opener(request.ProxyHandler({})).open(req, timeout=15) as response:
            return json.loads(response.read())

    def create(self, owner, no, special=False):
        return self.call('/supervisor/sessions' if special else '/sessions',
            {'owner_open_id': owner, 'meeting_ref': {'no': no}})

    def test_modes_keep_independent_capture_tokens_and_recover_together(self):
        self.bed = TestBed(extra_advisor_args=['--drain-deadline-s', '3']).start()
        self.addCleanup(self.bed.stop)
        bed = self.bed
        for owner in ('ou_multi', 'ou_other'):
            bed.authorize(owner)
            self.call('/admin/supervisors', {'login_name': owner, 'enabled': True})
        normal = self.create('ou_multi', '123456789')
        with ThreadPoolExecutor(max_workers=4) as workers:
            repeated = list(workers.map(lambda _: self.create('ou_multi', '123456789', True), range(8)))
        self.assertEqual(len({s['session_id'] for s in repeated}), 1)
        special = repeated[0]
        other_meeting = self.create('ou_multi', '987654321', True)
        other_owner = self.create('ou_other', '123456789', True)
        created = (normal, special, other_meeting, other_owner)
        ids = {s['session_id'] for s in created}
        self.assertEqual(len(ids), 4)
        token = bed.gui_device_token('ou_multi')
        gui = self.call('/gui/sessions', token=token)['sessions']
        self.assertEqual({s['session_id'] for s in gui}, ids - {other_owner['session_id']})
        self.assertEqual(sum(s['is_supervisor_session'] for s in gui), 2)
        self.assertEqual(len({s['recorder_command_args']['token'] for s in gui}), 3)
        for session in gui:
            self.assertEqual(session['recorder_command_args']['session'], session['session_id'])
        # A stream token cannot be reused for a different mode/session.
        with bed.ingest_connect(normal['session_id'], special['recorder_command_args']['token']) as ws:
            ws.send(json.dumps({'type': 'start', 'protocol': 1,
                'session_id': normal['session_id'], 'source': 'loopback',
                'stream_token': special['recorder_command_args']['token'],
                'event': normal['recorder_command_args']['event'], 'resume': False,
                'first_sequence': 1, 'wall_clock_at': '2026-11-10T14:00:00+08:00'}))
            rejected = json.loads(ws.recv(timeout=10))
            self.assertEqual((rejected['type'], rejected['code']), ('error', 'bad_token'))
        with ExitStack() as stack:
            streams = []
            for session in created:
                args = session['recorder_command_args']
                ws = stack.enter_context(bed.ingest_connect(session['session_id'], args['token']))
                bed.ingest_start(ws, session['session_id'], args['token'], event=args['event'])
                streams.append(ws)
            for sequence in range(1, 13):
                for ws in streams:
                    bed.ingest_frame(ws, sequence)
            for ws in streams:
                self.assertGreaterEqual(bed.drain_acks(ws, 10), 10)
            self.assertTrue(wait_until(lambda: bed.advisor_db_read(
                'SELECT COUNT(DISTINCT session_id) FROM context')[0][0] == 4),
                'captions did not reach all mode sessions')
        self.assertEqual(bed.advisor_db_read('SELECT COUNT(*) FROM session_claims WHERE active=1')[0][0], 1)
        bed.restart_advisor()
        self.assertTrue(wait_until(lambda: bed.advisor_db_read(
            "SELECT COUNT(*) FROM sessions WHERE lease_owner IS NOT NULL AND phase='running'")[0][0] == 4))
        recovered = self.call('/gui/sessions', token=token)['sessions']
        self.assertEqual({s['session_id'] for s in recovered}, {s['session_id'] for s in gui})
        for session in created:
            result = self.call('/sessions/' + session['session_id'] + '/end',
                               {'owner_open_id': 'ou_other' if session == other_owner else 'ou_multi'})
            self.assertEqual(result['phase'], 'draining')
        self.assertTrue(wait_until(lambda: all(s['phase'] == 'ended' for s in bed.admin_sessions()), timeout=20))
        self.assertEqual(self.call('/gui/sessions', token=token)['sessions'], [])
        self.assertEqual(bed.advisor_db_read('SELECT COUNT(*) FROM session_claims WHERE active=1')[0][0], 0)
