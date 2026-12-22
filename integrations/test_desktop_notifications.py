"""Desktop notification feed end to end (T81 / CONTRACT_ADVISOR_API §8.7).

Owner device sees the reply and session end notice with cursor pagination;
another user's device receives nothing from the owner's session.
"""
import json
import time
import unittest

from test_bed import TestBed


class DesktopNotificationE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bed = TestBed(fast=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.bed.stop()

    def test_owner_feed_reply_pagination_end_and_isolation(self):
        bed, bus = self.bed, self.bed.bus
        assert bus is not None
        bed.authorize('ou_A')
        _, reply = bus.join_says(bed.service, 'ou_A', '上线 123456789')
        self.assertIn('已上线', reply)
        session_id, token, event = bed.recorder_args('ou_A', '123456789')
        with bed.ingest_connect(session_id, token) as ws:
            bed.ingest_start(ws, session_id, token, event=event)
            for sequence in range(1, 13):
                bed.ingest_frame(ws, sequence)
            bed.drain_acks(ws, 10)
            ws.send(json.dumps({'type': 'stream_end', 'last_sequence': 12}))
            self.assertEqual(json.loads(ws.recv(timeout=5)),
                             {'type': 'stopped', 'acked_sequence': 12})

        device_token = bed.gui_device_token('ou_A')
        deadline = time.monotonic() + 30
        item = None
        while time.monotonic() < deadline:
            items = bed.gui_notifications(device_token)['notifications']
            item = next((entry for entry in items
                         if entry['kind'] == 'reply'
                         and entry['session_id'] == session_id), None)
            if item is not None:
                break
            time.sleep(0.1)
        assert item is not None, 'reply not visible in desktop feed'
        self.assertEqual(item['category'], 'reply')
        self.assertTrue(item['popup'])
        self.assertTrue(item['text'])
        self.assertEqual(item['meeting_no'], '123456789')

        first_page = bed.gui_notifications(device_token)
        cursor = first_page['next_cursor']
        self.assertIsNotNone(cursor)
        limited = bed.gui_notifications(device_token, limit=1)
        self.assertLessEqual(len(limited['notifications']), 1)

        other_token = bed.gui_device_token('ou_B')
        other_items = bed.gui_notifications(other_token)['notifications']
        self.assertFalse([entry for entry in other_items
                          if entry['session_id'] == session_id])

        reply = bus.user_says(bed.service, 'ou_A', '结束会议')
        self.assertIn('停止请求', reply)
        ended = None
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            page = bed.gui_notifications(device_token, after=cursor)
            ended = next((entry for entry in page['notifications']
                          if entry['kind'] == 'session.ended'
                          and entry['session_id'] == session_id), None)
            if ended is not None:
                break
            time.sleep(0.1)
        assert ended is not None, 'ended notice not visible in desktop feed'
        self.assertEqual(ended['category'], 'status')
        self.assertTrue(ended['popup'])
        self.assertNotIn(ended['id'],
                         [entry['id'] for entry in first_page['notifications']])


if __name__ == '__main__':
    unittest.main()
