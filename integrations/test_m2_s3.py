"""Plan-4.2/4.3 acceptance: S3 subscription scenarios end to end on the bed.

Fan-out forward-only, revoke stops bleeding, organizer+subscriber both
receive, ended/draining refuse subscriptions, idempotent reapply, denied
reapply walks a fresh approval — REQUIREMENTS S3 boundaries one by one.
"""
import time
import unittest
from urllib import request

from test_bed import TestBed, http_get_json, message_title, wait_until

OPENER = request.build_opener(request.ProxyHandler({}))


class S3SubscriptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bed = TestBed(fast=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.bed.stop()

    def open_and_stream(self, meeting_no, frames=12, owner='ou_A'):
        """Returns (session_id, token, event) after streaming frames."""
        bed, bus = self.bed, self.bed.bus
        bed.authorize(owner)
        _, reply = bus.join_says(bed.service, owner, f'上线 {meeting_no}')
        self.assertIn('已上线', reply)
        session_id, token, event = bed.recorder_args(owner, meeting_no)
        if frames:
            ws = bed.ingest_connect(session_id, token)
            bed.ingest_start(ws, session_id, token, event=event)
            for seq in range(1, frames + 1):
                bed.ingest_frame(ws, seq)
            bed.drain_acks(ws, frames - 2, timeout=10)
            ws.close()
        return session_id, token, event

    def reply_rows(self, session_id, recipient):
        return self.bed.advisor_db_read(
            "SELECT uuid,generation,state FROM outbox WHERE session_id=? AND kind='reply' "
            "AND channel='im' AND recipient_id=?", (session_id, recipient))

    def wait_delivery(self, session_id, recipient, *, after_generation=-1, timeout=30):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for uuid, generation, state in sorted(
                    (row for row in self.reply_rows(session_id, recipient)
                     if row[2] == 'sent' and row[1] > after_generation),
                    key=lambda row: row[1]):
                if any(getattr(message, 'delivery_id', '') == uuid
                       for message in self.bed.bus.dms_to(recipient)):
                    return uuid, generation
            time.sleep(0.1)
        self.fail(f'no delivered reply for {recipient} after generation {after_generation}: '
                  f'rows={self.reply_rows(session_id, recipient)}; '
                  f'dms={self.bed.bus.dms_to(recipient)[-3:]}')

    def stream_more(self, session_id, token, event, start, count):
        bed = self.bed
        ws = bed.ingest_connect(session_id, token)
        bed.ingest_start(ws, session_id, token, event=event, resume=True,
                         first_sequence=start)
        for seq in range(start, start + count):
            bed.ingest_frame(ws, seq)
        bed.drain_acks(ws, start + count - 2, timeout=10)
        ws.close()

    def tearDown(self):
        # A subscription holds the applicant's single claim until the session
        # ends; wait for ended so the next case starts with a free applicant.
        bus = self.bed.bus
        for s in self.bed.admin_sessions():
            if s['phase'] in ('running', 'draining'):
                try:
                    bus.user_says(self.bed.service, s['owner_open_id'], '结束会议')
                except Exception:
                    pass
        self.assertTrue(wait_until(
            lambda: all(s['phase'] == 'ended' for s in self.bed.admin_sessions()),
            timeout=20), 'sessions did not end')
        self.assertEqual(self.bed.advisor_db_read(
            'SELECT COUNT(*) FROM session_claims WHERE active=1')[0][0], 0)

    def subscribe(self, applicant, owner, meeting_no):
        """Subscribe as ``applicant``; the request number lives in the owner's
        approval DM (``同意 #N``), not in the applicant's own reply."""
        self.bed.authorize(applicant)
        before = len(self.bed.bus.dms_to(owner))
        reply = self.bed.bus.user_says(self.bed.service, applicant,
                                       f'我想收到会议 {meeting_no} 的信息')
        self.assertIn('订阅申请', reply)
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            new=self.bed.bus.dms_to(owner)[before:]
            for message in new:
                card=getattr(message,'view',None)
                if card and card.get('title')=='订阅申请':
                    return reply,card['actions'][0]['arguments']['request_no']
            time.sleep(.02)
        self.fail(f'no approval request reached owner {owner}: {new}')

    def test_full_s3_flow_forward_only_and_revoke(self):
        bed, bus = self.bed, self.bed.bus
        session_id, token, event = self.open_and_stream('444000444')

        # 小B subscribes; organizer gets the approval request (#rN in its DM)
        _reply_b, request_no = self.subscribe('ou_B', 'ou_A', '444000444')
        approval = [t for t in bus.dms_to('ou_A') if message_title(t)=='订阅申请'
                    and t.view['actions'][0]['arguments']['request_no']==request_no]
        self.assertTrue(approval, f'approval request missing: {bus.dms_to("ou_A")[-2:]}')
        self.assertIn('444000444', approval[0])

        # first decision (before approval) reached only 小A
        first_uuid, first_generation = self.wait_delivery(session_id, 'ou_A')
        first_message = next(message for message in bus.dms_to('ou_A')
                             if getattr(message, 'delivery_id', '') == first_uuid)
        self.assertIn('（会议号 444000444）', str(first_message))
        self.assertEqual(
            [row for row in self.reply_rows(session_id, 'ou_B')
             if row[1] == first_generation], [],
            '小B must not receive before approval (forward-only)')

        # approve -> next decision reaches both
        approved = bus.user_says(bed.service, 'ou_A', f'同意 #{request_no}')
        self.assertIn('已批准', approved)
        self.stream_more(session_id, token, event, 13, 9)
        _a_uuid, a_generation = self.wait_delivery(
            session_id, 'ou_A', after_generation=first_generation)
        try:
            b_uuid, _b_generation = self.wait_delivery(
                session_id, 'ou_B', after_generation=first_generation)
        except AssertionError:
            import sqlite3
            api = f'http://127.0.0.1:{bed.ports["api"]}'
            status = http_get_json(f'{api}/sessions/{session_id}/status')
            pending = http_get_json(f'{api}/outbox/pending?limit=50')['rows']
            db = sqlite3.connect(f'{bed.tmp}/advisor/adviser.sqlite3')
            db.row_factory = sqlite3.Row
            outbox_rows = [dict(r) for r in db.execute(
                'SELECT channel,recipient_id,state,generation FROM outbox ORDER BY created_ns')]
            jobs = [dict(r) for r in db.execute(
                'SELECT job_id,generation,state FROM jobs ORDER BY created_ns')]
            session_row = dict(db.execute(
                'SELECT generation,decided_generation,phase,error,retry_at FROM sessions '
                'WHERE session_id=?', (session_id,)).fetchone())
            context_count = db.execute(
                'SELECT count(*) FROM context WHERE session_id=?', (session_id,)).fetchone()[0]
            self.fail(f'小B did not receive; approve={approved!r}; '
                      f'dmsB={bus.dms_to("ou_B")[-3:]}; subs={status["subscriptions"]}; '
                      f'pending={[r["recipient_open_id"] for r in pending]}; '
                      f'session={session_row}; context={context_count}; '
                      f'outbox={outbox_rows}; jobs={jobs}')

        b_message = next(message for message in bus.dms_to('ou_B')
                         if getattr(message, 'delivery_id', '') == b_uuid)
        self.assertIn('（会议号 444000444）', str(b_message))

        # revoke -> no new 小B reply row or delivery; 小A still receives
        b_rows_before = {row[0]: row[2] for row in self.reply_rows(session_id, 'ou_B')}
        b_delivered_before = {getattr(message, 'delivery_id', '')
                              for message in bus.dms_to('ou_B')
                              if getattr(message, 'delivery_id', '') in b_rows_before}
        bus.user_says(bed.service, 'ou_A', f'撤销 #{request_no}')
        self.stream_more(session_id, token, event, 22, 9)
        _a_uuid, revoked_generation = self.wait_delivery(
            session_id, 'ou_A', after_generation=a_generation)
        b_rows_after = self.reply_rows(session_id, 'ou_B')
        self.assertEqual(
            [row for row in b_rows_after if row[0] not in b_rows_before], [],
            f'小B has a new reply row after revoke: {b_rows_after}')
        b_delivered_after = {getattr(message, 'delivery_id', '')
                             for message in bus.dms_to('ou_B')
                             if getattr(message, 'delivery_id', '') in {r[0] for r in b_rows_after}}
        self.assertEqual(b_delivered_after - b_delivered_before, set(),
                         f'小B received a reply after revoke: {b_delivered_after}')
        for uuid, state in b_rows_before.items():
            if state in ('pending', 'sending'):
                current = next((row[2] for row in b_rows_after if row[0] == uuid), None)
                self.assertEqual(current, 'cancelled',
                                 f'小B pending reply was not cancelled: {uuid}={current}')
        self.assertEqual(
            [row for row in b_rows_after
             if row[1] >= revoked_generation and row[2] in ('pending', 'sending')], [],
            f'小B still has unresolved post-revoke work: {b_rows_after}')
        # owner-revoked is terminal for the old row; a new request is allowed
        _reply_b, next_no = self.subscribe('ou_B', 'ou_A', '444000444')
        self.assertGreater(next_no, request_no)
        self.assertEqual(bed.advisor_db_read(
            'SELECT state FROM subscriptions WHERE request_no=?', (next_no,))[0][0],
            'requested')
        bus.user_says(bed.service, 'ou_A', '结束会议')

    def test_denied_reapply_walks_fresh_approval(self):
        bed, bus = self.bed, self.bed.bus
        self.open_and_stream('555000555', frames=0, owner='ou_C')
        _reply_b, first_no = self.subscribe('ou_B', 'ou_C', '555000555')
        bus.user_says(bed.service, 'ou_C', f'拒绝 #{first_no}')
        _reply_b, second_no = self.subscribe('ou_B', 'ou_C', '555000555')
        self.assertGreater(second_no, first_no)
        result = bus.user_says(bed.service, 'ou_C', f'同意 #{second_no}')
        self.assertIn('已批准', result)
        bus.user_says(bed.service, 'ou_C', '结束会议')

    def my_subscriptions_card(self, open_id):
        card = self.bed.bus.card_says(self.bed.service, open_id, '状态', '当前状态')
        self.assertIsNotNone(card, f'no subscriptions card for {open_id}')
        return card.view

    def test_my_subscriptions_hides_ended_session(self):
        bed, bus = self.bed, self.bed.bus
        self.open_and_stream('888000888', frames=0, owner='ou_G')
        _reply_h, request_no = self.subscribe('ou_H', 'ou_G', '888000888')
        bus.user_says(bed.service, 'ou_G', f'同意 #{request_no}')

        card = self.my_subscriptions_card('ou_H')
        texts = [item['text'] for item in card['items']]
        self.assertTrue(any('888000888' in text for text in texts), card)
        labels = [action['label'] for item in card['items'] for action in item['actions']]
        self.assertIn('退订', labels)

        bus.user_says(bed.service, 'ou_G', '结束会议')
        wait_until(
            lambda: all(s['phase'] == 'ended' for s in bed.admin_sessions()),
            timeout=20)

        card = self.my_subscriptions_card('ou_H')
        self.assertEqual(card['items'], [])
        self.assertEqual(card['text'], '当前没有上线的会议或订阅。')

    def test_ended_session_refuses_subscription(self):
        bed, bus = self.bed, self.bed.bus
        self.open_and_stream('666000666', frames=0, owner='ou_D')
        bus.user_says(bed.service, 'ou_D', '结束会议')
        self.assertTrue(wait_until(
            lambda: all(s['phase'] == 'ended' for s in bed.admin_sessions()),
            timeout=20), 'session did not end')
        reply = bus.user_says(bed.service, 'ou_B', '我想收到会议 666000666 的信息')
        self.assertIn('未找到该会议或申请', reply)

    def test_pending_request_can_be_withdrawn_then_reapplied(self):
        bed, bus = self.bed, self.bed.bus
        self.open_and_stream('777000777', frames=0, owner='ou_E')
        _first, first_no = self.subscribe('ou_F', 'ou_E', '777000777')
        withdrawn = bus.user_says(bed.service, 'ou_F', '取消订阅 777000777')
        self.assertIn('已撤回待审批申请', withdrawn)
        _second, second_no = self.subscribe('ou_F', 'ou_E', '777000777')
        self.assertGreater(second_no, first_no)
        self.assertEqual(bed.advisor_db_read(
            'SELECT state FROM subscriptions WHERE request_no=?', (first_no,))[0][0],
            'subscriber_cancelled')
        bus.user_says(bed.service, 'ou_E', '结束会议')


if __name__ == '__main__':
    unittest.main()
