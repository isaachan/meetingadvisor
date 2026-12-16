"""SM-13 acceptance: state-machine v2 end-to-end on the fake bed.

Covers the matrix rows that need the real bot+advisor+ingest chain:
instance claiming (first-wins), single-claim across sessions, duplicate
join idempotence, and the absolute drain deadline with a dead bot.
Occurrence identity / paused transitions / STT isolation are covered by
advisor unit suites (test_domain, test_observation, test_ingest).
"""
import json
import threading
import time
import unittest

from test_bed import TestBed, http_get_json, wait_until


class StateMatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bed = TestBed(extra_advisor_args=[
            '--drain-deadline-s', '3',
            '--reply-validity-s', '3600',
        ]).start()

    @classmethod
    def tearDownClass(cls):
        cls.bed.stop()

    def setUp(self):
        self.users = []

    def tearDown(self):
        bus, bed = self.bed.bus, self.bed
        bed.service.start_polling()
        for user, meeting in self.users:
            try:
                bus.user_says(bed.service, user, f'结束会议 {meeting}')
            except Exception:
                pass
        self.assertTrue(wait_until(
            lambda: all(s['phase'] == 'ended' for s in self.bed.admin_sessions()),
            timeout=20), 'sessions did not end')
        self.assertEqual(bed.advisor_db_read(
            'SELECT COUNT(*) FROM session_claims WHERE active=1')[0][0], 0)

    def track(self, user, meeting):
        self.users.append((user, meeting))
        return user, meeting

    def test_first_join_wins_and_second_owner_gets_claimed(self):
        bed, bus = self.bed, self.bed.bus
        bed.authorize('ou_A')
        bed.authorize('ou_C')
        self.track('ou_A', '244000111')
        _ack, first = bus.join_says(bed.service, 'ou_A', '上线 244000111')
        self.assertIn('已上线', first)
        _ack, second = bus.join_says(bed.service, 'ou_C', '上线 244000111')
        self.assertIn('已由其他人开启', second)
        # same owner re-join stays idempotent
        _ack, again = bus.join_says(bed.service, 'ou_A', '上线 244000111')
        self.assertIn('已上线', again)
        owners = [s['owner_open_id'] for s in self.bed.admin_sessions()
                  if s['meeting_no'] == '244000111']
        self.assertEqual(owners, ['ou_A'])

    def test_single_claim_blocks_second_meeting(self):
        bed, bus = self.bed, self.bed.bus
        bed.authorize('ou_D')
        self.track('ou_D', '244000222')
        _ack, reply = bus.join_says(bed.service, 'ou_D', '上线 244000222')
        self.assertIn('已上线', reply)
        _ack, conflict = bus.join_says(bed.service, 'ou_D', '上线 244000333')
        self.assertIn('已有一场会参谋会议或订阅', conflict)
        # 结束后可再建（不同实例）——占位只到 ended 为止
        bus.user_says(bed.service, 'ou_D', '结束会议 244000222')
        self.assertTrue(wait_until(lambda: all(
            s['phase'] == 'ended' for s in self.bed.admin_sessions()
            if s['meeting_no'] == '244000222')), 'session never drained to ended')
        _ack, again = bus.join_says(bed.service, 'ou_D', '上线 244000333')
        self.assertIn('已上线', again)

    def test_reopen_after_manual_end_creates_new_session(self):
        bed, bus = self.bed, self.bed.bus
        bed.authorize('ou_E')
        self.track('ou_E', '244000555')
        _ack, first = bus.join_says(bed.service, 'ou_E', '上线 244000555')
        self.assertIn('已上线', first)
        first_sid, first_token, _first_event = bed.recorder_args('ou_E', '244000555')
        bus.user_says(bed.service, 'ou_E', '结束会议 244000555')
        self.assertTrue(wait_until(lambda: any(
            s['session_id'] == first_sid and s['phase'] == 'ended'
            for s in self.bed.admin_sessions()), timeout=20), 'first session never ended')

        _ack, second = bus.join_says(bed.service, 'ou_E', '上线 244000555')
        self.assertIn('已上线', second)
        second_sid, second_token, second_event = bed.recorder_args('ou_E', '244000555')
        self.assertNotEqual(second_sid, first_sid)

        old = bed.ingest_connect(first_sid, first_token)
        old.send(json.dumps({'type': 'start', 'protocol': 1, 'session_id': first_sid,
                             'stream_token': first_token, 'source': 'loopback',
                             'event': _first_event, 'resume': False, 'first_sequence': 1,
                             'wall_clock_at': '2026-11-10T14:20:00+08:00'}))
        error = json.loads(old.recv(timeout=10))
        self.assertEqual((error['type'], error['code']), ('error', 'session_ended'))
        old.close()

        ws = bed.ingest_connect(second_sid, second_token)
        bed.ingest_start(ws, second_sid, second_token, event=second_event)
        bed.ingest_frame(ws, 1)
        bed.drain_acks(ws, 1, timeout=10)
        ws.close()

    def test_ended_notification_during_next_join_does_not_drop_request(self):
        bed, bus = self.bed, self.bed.bus
        service = bed.service
        assert bus is not None and service is not None
        bed.authorize('ou_I')
        self.track('ou_I', '244000666')
        self.assertIn('已上线', bus.join_says(service, 'ou_I', '上线 244000666')[1])
        target_scope = service.scope('ou_I')
        ended_ready, release, observed, armed = (threading.Event() for _ in range(4))
        original_observe = service.store.observe_event
        original_context = service.store.context

        def observe(scope, identifier, summary):
            if scope == target_scope and summary == '会参谋已停止':
                ended_ready.set()
                if not release.wait(5):
                    raise RuntimeError('next join did not reach context read')
                original_observe(scope, identifier, summary)
                observed.set()
            else:
                original_observe(scope, identifier, summary)

        def context(scope):
            result = original_context(scope)
            if scope == target_scope and armed.is_set():
                armed.clear()
                release.set()
                if not observed.wait(3):
                    raise RuntimeError('ended notification did not finish')
            return result

        service.store.observe_event = observe
        service.store.context = context
        try:
            bus.user_says(service, 'ou_I', '结束会议 244000666')
            self.assertTrue(wait_until(lambda: all(
                s['phase'] == 'ended' for s in bed.admin_sessions()), timeout=10))
            self.assertTrue(ended_ready.wait(3))
            self.assertEqual(bed.advisor_db_read(
                'SELECT COUNT(*) FROM session_claims WHERE active=1')[0][0], 0)
            self.track('ou_I', '244000777')
            armed.set()
            # Deliver the previous ended event just after the next join reads
            # context. Before T72 this permanently dropped the request as stale.
            result = bus.join_says(service, 'ou_I', '上线 244000777', timeout=5)[1]
            self.assertIn('已上线', result)
            self.assertEqual(bed.advisor_db_read(
                "SELECT COUNT(*) FROM bot_operations WHERE actor='ou_I' AND action='join' "
                "AND json_extract(arguments,'$.meeting_no')='244000777'")[0][0], 1)
        finally:
            release.set()
            service.store.observe_event = original_observe
            service.store.context = original_context

    def test_drain_deadline_forces_ended_with_dead_bot(self):
        bed, bus = self.bed, self.bed.bus
        bed.authorize('ou_H')
        self.track('ou_H', '244000444')
        _ack, reply = bus.join_says(bed.service, 'ou_H', '上线 244000444')
        session_id, token, event = bed.recorder_args('ou_H', '244000444')
        # kill the bot poller FIRST so generated replies stay pending
        bed.service.stop_polling()
        ws = bed.ingest_connect(session_id, token)
        bed.ingest_start(ws, session_id, token, event=event)
        for seq in range(1, 16):
            bed.ingest_frame(ws, seq)
        bed.drain_acks(ws, 14, timeout=10)
        ws.close()
        pending = []
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not pending:
            pending = http_get_json(
                f'http://127.0.0.1:{bed.ports["api"]}/outbox/pending?limit=10')['rows']
            time.sleep(0.2)
        self.assertTrue(pending, 'no pending reply accumulated')
        # The entire Bot is down: an independent admin request initiates shutdown.
        bed.service.advisor._call('POST',f'/admin/sessions/{session_id}/end',{})
        # drain deadline (3s) forces ended even though IM cannot send
        forced = wait_until(lambda: next(
            s['phase'] == 'ended' for s in self.bed.admin_sessions()
            if s['session_id'] == session_id), timeout=20)
        self.assertTrue(forced)
        row = next(s for s in self.bed.admin_sessions() if s['session_id'] == session_id)
        self.assertEqual(row['drain_forced_reason'], 'drain_deadline')
        states = {r[0] for r in bed.advisor_db_read(
            "SELECT state FROM outbox WHERE session_id=? AND channel='im'",
            (session_id,))}
        self.assertTrue(states <= {'cancelled', 'uncertain'}, states)
        self.assertNotIn('sent', states)  # never faked
        # restart polling: backlog was cancelled, nothing stale is delivered
        bed.service.start_polling()
        bed.service.poll_once()
        states2 = {r[0] for r in bed.advisor_db_read(
            "SELECT state FROM outbox WHERE session_id=? AND channel='im'",
            (session_id,))}
        self.assertEqual(states2, states)


if __name__ == '__main__':
    unittest.main()
