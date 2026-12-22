"""T71 P1.2: one-bed golden journey that must stay fast and honest.

Unauthorized prompt -> OAuth -> join -> GUI discovery -> streaming and
captions -> decision and delivery -> rendered card + end button -> ended and
cleared from the GUI. Subscription fan-out and restart recovery stay in the
full suite.
"""
import json
import time
import unittest

from bot.render import render
from test_bed import TestBed, http_get_json, message_title, wait_until

MEETING_NO = '123456789'
OWNER = 'ou_A'
CAPTION = '今天我们讨论预算方案'
JOURNEY_BUDGET = 40.0


class SmokeJourneyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bed = TestBed()
        cls.addClassCleanup(cls.bed.stop)
        cls.bed.start()

    def diagnose(self, session_id=None):
        bed = self.bed
        lines = []
        if session_id:
            try:
                status = http_get_json(
                    f'http://127.0.0.1:{bed.ports["api"]}/sessions/{session_id}/status')
                lines.append(f'status={status}')
            except Exception as exc:  # noqa: BLE001 - diagnostics only
                lines.append(f'status error={exc!r}')
        lines.append(f'recent dms={[message_title(m) for m in bed.bus.dms_to(OWNER)[-6:]]}')
        lines.append('advisor log tail=' + bed.log_text('advisor')[-2000:])
        return '\n'.join(lines)

    def remaining(self, deadline):
        return max(0.1, deadline - time.monotonic())

    def wait_value(self, func, deadline, desc, session_id=None):
        while time.monotonic() < deadline:
            value = func()
            if value:
                return value
            time.sleep(0.1)
        self.fail(f'{desc} not observed before the journey deadline\n'
                  f'{self.diagnose(session_id)}')

    def test_golden_path(self):
        bed, bus = self.bed, self.bed.bus
        deadline = time.monotonic() + JOURNEY_BUDGET

        _, prompt = bus.join_says(bed.service, OWNER, f'上线 {MEETING_NO}')
        self.assertEqual([a['label'] for a in prompt.view['actions']], ['开通会参谋'])
        self.assertRegex(str(prompt), r'https?://\S+')

        bed.authorize(OWNER)
        auth = f'http://127.0.0.1:{bed.ports["auth"]}'
        for provider in ('nsdp', 'jira'):
            self.assertTrue(http_get_json(
                f'{auth}/credentials/{OWNER}/token?provider={provider}')['token'])
        _, reply = bus.join_says(bed.service, OWNER, f'上线 {MEETING_NO}')
        self.assertIn('已上线', reply)

        def session_row():
            rows = [s for s in bed.admin_sessions() if s['meeting_no'] == MEETING_NO]
            return rows[0] if len(rows) == 1 else None

        session = self.wait_value(session_row, deadline, 'session created')
        session_id = session['session_id']
        self.assertEqual(session['owner_open_id'], OWNER)
        self.assertEqual(session['phase'], 'running')
        self.assertTrue(session_id.startswith('s-'))

        device_token = bed.gui_device_token(OWNER)

        def discovery():
            return next((item for item in bed.gui_sessions(device_token)
                         if item['session_id'] == session_id), None)

        item = self.wait_value(discovery, deadline, 'GUI discovery', session_id)
        args = item['recorder_command_args']
        self.assertEqual(item['meeting_no'], MEETING_NO)
        self.assertEqual(args['session'], session_id)
        token, event = args['token'], args['event']

        with bed.ingest_connect(session_id, token) as ws:
            greeting = bed.ingest_start(ws, session_id, token, event=event)
            self.assertEqual(greeting['acked_sequence'], 0)
            for sequence in range(1, 13):
                bed.ingest_frame(ws, sequence)
            acked = bed.drain_acks(ws, 10, timeout=self.remaining(deadline))
            self.assertGreaterEqual(acked, 10, f'only acked {acked}: {self.diagnose(session_id)}')
            ws.send(json.dumps({'type': 'stream_end', 'last_sequence': 12}))
            stopped = json.loads(ws.recv(timeout=self.remaining(deadline)))
            self.assertEqual(stopped, {'type': 'stopped', 'acked_sequence': 12})

        def captions():
            rows = bed.advisor_db_read(
                'SELECT body FROM context WHERE session_id=?', (session_id,))
            return rows if any(CAPTION in row[0] for row in rows) else None

        self.assertIsNotNone(self.wait_value(captions, deadline, 'captions persisted', session_id))

        def delivered():
            rows = bed.advisor_db_read(
                "SELECT content,state,uuid FROM outbox WHERE session_id=? AND kind='reply' "
                "AND channel='im' AND recipient_id=?", (session_id, OWNER))
            for content, state, delivery_id in rows:
                if state == 'sent' and any(
                        getattr(message, 'delivery_id', '') == delivery_id
                        and content in str(message) and MEETING_NO in str(message)
                        for message in bus.dms_to(OWNER)):
                    return content
            return None

        content = self.wait_value(delivered, deadline, 'decision delivered', session_id)
        self.assertTrue(content)

        def desktop_reply():
            for item in bed.gui_notifications(device_token)['notifications']:
                if (item['kind'] == 'reply' and item['category'] == 'reply'
                        and item['session_id'] == session_id and item['popup']):
                    return item
            return None

        reply_item = self.wait_value(desktop_reply, deadline,
                                     'desktop reply visible', session_id)
        self.assertTrue(reply_item['text'])
        self.assertEqual(reply_item['meeting_no'], MEETING_NO)

        status_card = bus.card_says(bed.service, OWNER, '状态', '当前状态',
                                    timeout=self.remaining(deadline))
        self.assertIsNotNone(status_card, f'no status card\n{self.diagnose(session_id)}')
        rendered = render(status_card)
        self.assertEqual(rendered.content['schema'], '2.0')
        end_button = next(
            (action for list_item in status_card.view['items']
             for action in list_item['actions'] if action['action'] == 'end'), None)
        self.assertIsNotNone(end_button, f'no end button: {status_card.view}')
        self.assertEqual(end_button['arguments']['session_id'], session_id)
        result = bed.service.handle_card(OWNER, end_button['value'], 'smoke-end')
        self.assertEqual(result['type'], 'info')

        def ended_row():
            row = next((s for s in bed.admin_sessions()
                        if s['session_id'] == session_id), None)
            return row if row and row['phase'] == 'ended' else None

        ended = self.wait_value(ended_row, deadline, 'session ended', session_id)
        self.assertIsNone(ended['drain_forced_reason'])

        def end_receipt():
            return next((message for message in bus.dms_to(OWNER)
                         if message_title(message) == '会参谋已停止'), None)

        self.assertIsNotNone(self.wait_value(end_receipt, deadline, 'end receipt', session_id))

        def desktop_ended():
            for item in bed.gui_notifications(device_token)['notifications']:
                if (item['kind'] == 'session.ended' and item['session_id'] == session_id
                        and item['popup']):
                    return item
            return None

        ended_item = self.wait_value(desktop_ended, deadline,
                                     'desktop end notice', session_id)
        self.assertEqual(ended_item['category'], 'status')

        def gui_cleared():
            return not any(s['session_id'] == session_id
                           for s in bed.gui_sessions(device_token))

        self.assertTrue(wait_until(gui_cleared, timeout=self.remaining(deadline),
                                   desc='GUI cleared'),
                        f'session still listed: {bed.gui_sessions(device_token)}')


if __name__ == '__main__':
    unittest.main()
