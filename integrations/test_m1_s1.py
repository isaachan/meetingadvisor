"""Plan-3.2 acceptance: S1 main chain end to end on the fake bed.

小A says 上线 -> authorization link -> fake OAuth -> retry -> calendar check ->
session + stream token -> recorder command rendered (red line asserted) ->
fake recorder pushes audio -> ingest -> fake STT -> captions persisted.
"""
import json
import re
import time
import unittest
from urllib import request

from test_bed import TestBed, http_get_json

OPENER = request.build_opener(request.ProxyHandler({}))


class S1MainChainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bed = TestBed(fast=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.bed.stop()

    def test_s1_full_chain(self):
        bed, bus = self.bed, self.bed.bus

        # 1) Any unauthenticated text shows A, without interpreting the join.
        _, reply = bus.join_says(bed.service, 'ou_A', '上线 123456789')
        self.assertEqual([a['label'] for a in reply.view['actions']], ['开通会参谋'])
        link = re.search(r'https?://\S+', reply)
        self.assertTrue(link, reply)

        # 2) fake OAuth in the browser role, then retry the instruction
        bed.authorize('ou_A')
        _, reply = bus.join_says(bed.service, 'ou_A', '上线 123456789')
        self.assertIn('已上线', reply)
        self.assertIn('请确保会参谋客户端已开启', reply)
        # red line: no user credentials leak into the chat reply
        self.assertNotIn('stub-ou_A', reply)
        self.assertNotIn('u-at-', reply)

        # 3) discover the session args the way the GUI client does, then stream
        session_id, token, event = bed.recorder_args('ou_A', '123456789')
        self.assertTrue(session_id.startswith('s-'))
        self.assertEqual(event, 'cal_stub/evt_123456789')

        ws = bed.ingest_connect(session_id, token)
        greeting = bed.ingest_start(ws, session_id, token)
        self.assertEqual(greeting['acked_sequence'], 0)
        for seq in range(1, 13):
            bed.ingest_frame(ws, seq)
        acked = bed.drain_acks(ws, 10)
        self.assertGreaterEqual(acked, 10)
        ws.send(json.dumps({'type': 'stream_end', 'last_sequence': 12}))
        stopped = json.loads(ws.recv(timeout=10))
        self.assertEqual(stopped, {'type': 'stopped', 'acked_sequence': 12})
        ws.close()

        # 4) captions flowed through the fake STT into this session's context
        deadline = time.monotonic() + 15
        context_rows = []
        while time.monotonic() < deadline:
            context_rows = bed.advisor_db_read(
                'SELECT body FROM context WHERE session_id=?', (session_id,))
            if context_rows:
                break
            time.sleep(0.2)
        self.assertTrue(context_rows, 'no captions landed in context')
        self.assertTrue(any('今天我们讨论预算方案' in body for (body,) in context_rows),
                        context_rows)
        status = http_get_json(
            f'http://127.0.0.1:{bed.ports["api"]}/sessions/{session_id}/status')
        self.assertEqual(status.get('phase'), 'running')
        self.assertTrue(status.get('material_present'), status)

        # 5) source drained in status projection
        sources = {row['source']: row for row in status.get('sources', [])}
        self.assertEqual(sources.get('loopback', {}).get('state'), 'drained')

    def test_s1_rejections_live(self):
        bed, bus = self.bed, self.bed.bus
        # v2 single-claim: another user takes the second meeting
        bed.authorize('ou_B')
        _, reply = bus.join_says(bed.service, 'ou_B',
                                '上线 https://vc.feishu.cn/j/987654321?pwd=abc')
        self.assertIn('已上线', reply)
        _, reply = bus.join_says(bed.service, 'ou_B', '上线 987654321')
        self.assertIn('已上线', reply)  # duplicate join stays idempotent


if __name__ == '__main__':
    unittest.main()
