"""Desktop notification feed (CONTRACT_ADVISOR_API §8.7 / v2.26)."""
import json
import unittest
from urllib import parse

from advisor import desktop_feed
from advisor.control import emit
from test_gui_face import GuiFaceBase


class DesktopFeedPureTests(unittest.TestCase):
    def test_markdown_to_text_keeps_structure_without_markup(self):
        raw = ('## 结论\n**先确认**预算口径，再补 `Q3` 数据。\n\n'
               '- 参考 [模板](https://example.com/t)\n')
        self.assertEqual(
            desktop_feed.markdown_to_text(raw),
            '结论\n先确认预算口径，再补 Q3 数据。\n\n- 参考 模板（https://example.com/t）')

    def test_truncate_text_marks_cut(self):
        long = 'x' * (desktop_feed.MAX_TEXT_CHARS + 10)
        cut = desktop_feed.truncate_text(long)
        self.assertEqual(len(cut), desktop_feed.MAX_TEXT_CHARS)
        self.assertTrue(cut.endswith('…'))
        self.assertEqual(desktop_feed.truncate_text('短'), '短')

    def test_cursor_and_limit_parsing(self):
        cursor = desktop_feed.encode_cursor(123, 'abc')
        self.assertEqual(cursor, '123:abc')
        self.assertEqual(desktop_feed.parse_cursor(cursor), (123, 'abc'))
        self.assertIsNone(desktop_feed.parse_cursor(None))
        for bad in ('abc', '123:', ':abc', '12x:abc', ''):
            with self.assertRaises(desktop_feed.CursorError, msg=bad):
                desktop_feed.parse_cursor(bad)
        self.assertEqual(desktop_feed.parse_limit(None), 50)
        self.assertEqual(desktop_feed.parse_limit('1'), 1)
        self.assertEqual(desktop_feed.parse_limit('100'), 100)
        for bad in ('0', '101', 'x', ''):
            with self.assertRaises(desktop_feed.CursorError, msg=bad):
                desktop_feed.parse_limit(bad)

    def test_popup_policy(self):
        now = 1000.0
        self.assertTrue(desktop_feed.popup_allowed('reply', now, now, phase='running'))
        self.assertFalse(desktop_feed.popup_allowed('reply', now, now, phase='paused'))
        self.assertFalse(desktop_feed.popup_allowed('reply', now - 61, now, phase='running'))
        for kind in ('session.running', 'session.ended', 'session.binding_mismatch',
                     'auto_online.created', 'authorization.notice'):
            self.assertTrue(desktop_feed.popup_allowed(kind, now, now), kind)
            self.assertFalse(desktop_feed.popup_allowed(kind, now - 61, now), kind)
        for kind in ('subscription.requested', 'subscription.approved',
                     'operation.failed'):
            self.assertFalse(desktop_feed.popup_allowed(kind, now, now), kind)

    def test_category_mapping(self):
        cases = {
            'reply': 'reply', 'session.running': 'status',
            'session.binding_mismatch': 'status', 'auto_online.created': 'notice',
            'authorization.notice': 'notice', 'subscription.requested': 'subscription',
            'operation.failed': 'operation', 'unknown.kind': 'notice',
        }
        for kind, category in cases.items():
            self.assertEqual(desktop_feed.category_for(kind), category)

    def test_render_notifications(self):
        rendered = desktop_feed.render_notification('session.running', {
            'title': '周会', 'meeting_no': '123456789', 'reason': 'meeting_bound'})
        self.assertEqual(rendered['text'],
                         '《周会》（会议号 123456789）：已确认目标会议，开始服务。')
        self.assertEqual((rendered['title'], rendered['meeting_no']),
                         ('周会', '123456789'))
        ended = desktop_feed.render_notification('session.ended', {
            'title': '周会', 'meeting_no': '123', 'reason': 'meeting_ended'})
        self.assertIn('会议已结束', ended['text'])
        auto = desktop_feed.render_notification('auto_online.created', {
            'title': '周会', 'meeting_no': '123'})
        self.assertIn('已自动上线《周会》', auto['text'])
        switched = desktop_feed.render_notification('auto_online.switched', {
            'title': '评审会', 'meeting_no': '456', 'previous_title': '周会'})
        self.assertIn('已结束「周会」', switched['text'])
        self.assertIn('评审会', switched['text'])
        failed = desktop_feed.render_notification('auto_online.switch_failed', {
            'previous_title': '周会', 'title': '评审会', 'meeting_no': '456'})
        self.assertIn('未能上线', failed['text'])
        auth = desktop_feed.render_notification('authorization.notice',
                                                {'text': '请重新授权 https://auth/x'})
        self.assertEqual(auth['text'], '请重新授权 https://auth/x')
        request = desktop_feed.render_notification('subscription.requested', {
            'subscriber_display': '小B', 'title': '周会', 'meeting_no': '123'})
        self.assertIn('小B 申请接收', request['text'])
        op = desktop_feed.render_notification('operation.failed', {
            'action': 'subscribe', 'error': {'code': 'claim_conflict'}})
        self.assertIn('claim_conflict', op['text'])
        mismatch = desktop_feed.render_notification('session.binding_mismatch', {
            'title': '周会', 'meeting_no': '123',
            'alternatives': [{'title': '评审会', 'meeting_no': '456'}]})
        self.assertIn('「评审会」', mismatch['text'])
        # malformed payload falls back instead of raising
        broken = desktop_feed.render_notification('auto_online.created', '{bad')
        self.assertTrue(broken['text'])

    def test_build_notifications_orders_merges_and_pages(self):
        ns = 10_000_000_000
        replies = [{'uuid': 'b', 'session_id': 's', 'content': '**hi**',
                    'created_ns': ns, 'title': 'T', 'meeting_no': '1',
                    'phase': 'running'}]
        notices = [
            {'uuid': 'a', 'session_id': None, 'kind': 'authorization.notice',
             'payload': json.dumps({'text': 'auth'}), 'created_at': ns / 1e9,
             'session_title': None, 'session_meeting_no': None, 'session_phase': None},
            {'uuid': 'c', 'session_id': 's', 'kind': 'operation.failed',
             'payload': json.dumps({'action': 'end'}), 'created_at': (ns + 1) / 1e9,
             'session_title': 'T', 'session_meeting_no': '1', 'session_phase': 'running'},
        ]
        now = ns / 1e9
        page = desktop_feed.build_notifications(replies, notices, limit=10, now=now)
        self.assertEqual([item['id'] for item in page], ['a', 'b', 'c'])
        self.assertEqual([item['category'] for item in page],
                         ['notice', 'reply', 'operation'])
        self.assertEqual(page[1]['text'], 'hi')
        self.assertTrue(page[1]['popup'])
        self.assertFalse(page[2]['popup'])
        first = page[0]['cursor']
        rest = desktop_feed.build_notifications(
            replies, notices, after=desktop_feed.parse_cursor(first), limit=10, now=now)
        self.assertEqual([item['id'] for item in rest], ['b', 'c'])
        limited = desktop_feed.build_notifications(
            replies, notices, after=desktop_feed.parse_cursor(first), limit=1, now=now)
        self.assertEqual([item['id'] for item in limited], ['b'])


class DesktopFeedHttpTests(GuiFaceBase):
    def reply(self, session_id, content='**结论**\n- 补数据', *, uuid='rp-1',
              at=None, recipients=('ou_A',)):
        moment = self.clock.now if at is None else at
        with self.store.unit_of_work() as tx:
            tx.outbox.save_reply(
                message_uuid=uuid, session_id=session_id, content=content,
                evidence='{}', generation=1, created_ns=int(moment * 1e9),
                context_version=None, recipients=recipients, now=moment)

    def notice(self, kind, payload, *, recipient='ou_A', session_id=None,
               at=None, event_id=None):
        moment = self.clock.now if at is None else at
        with self.store.unit_of_work() as tx:
            return emit(tx, kind, [recipient], payload, session_id=session_id,
                        event_id=event_id, now=moment)

    def feed(self, token, *, after=None, limit=None):
        query = {}
        if after is not None:
            query['after'] = after
        if limit is not None:
            query['limit'] = str(limit)
        path = '/gui/notifications'
        if query:
            path += '?' + parse.urlencode(query)
        status, body = self.get(path, token)
        self.assertEqual(status, 200)
        return body

    def test_reply_and_notifications_projected_for_owner(self):
        _, poll = self.login()
        token = poll['device_token']
        session = self.create_session()
        sid = session['session_id']
        self.reply(sid, uuid='rp-1')
        self.notice('auto_online.created',
                    {'title': '会议 123456789', 'meeting_no': '123456789'},
                    event_id='ev-auto')
        self.notice('subscription.requested',
                    {'subscriber_display': '小B', 'title': '会议 123456789',
                     'meeting_no': '123456789'},
                    session_id=sid, event_id='ev-sub')

        body = self.feed(token)
        by_kind = {}
        for item in body['notifications']:
            by_kind.setdefault(item['kind'], []).append(item)
        reply = by_kind['reply'][0]
        self.assertEqual(reply['category'], 'reply')
        self.assertEqual(reply['session_id'], sid)
        self.assertEqual(reply['title'], '会议 123456789')
        self.assertEqual(reply['meeting_no'], '123456789')
        self.assertEqual(reply['text'], '结论\n- 补数据')
        self.assertTrue(reply['popup'])
        auto = by_kind['auto_online.created'][0]
        self.assertEqual(auto['category'], 'notice')
        self.assertTrue(auto['popup'])
        self.assertIsNone(auto['session_id'])
        sub = by_kind['subscription.requested'][0]
        self.assertEqual(sub['category'], 'subscription')
        self.assertFalse(sub['popup'])
        raw = json.dumps(body, ensure_ascii=False)
        for secret in ('u-x', 'access_token', 'refresh_token', 'stream_token'):
            self.assertNotIn(secret, raw)

    def test_owner_scoping_excludes_other_owners_and_subscribers(self):
        _, poll = self.login()
        token_a = poll['device_token']
        session_a = self.create_session()['session_id']
        session_b = self.api.create_session({
            'owner_open_id': 'ou_B', 'meeting_ref': {'no': '999888777'}})
        sid_b = session_b['session_id']
        self.reply(session_a, 'A answer', uuid='rp-a')
        self.reply(sid_b, 'B answer', uuid='rp-b', recipients=('ou_B',))
        # notification addressed to ou_A but bound to ou_B's session must be hidden
        self.notice('session.running', {'title': 'B会', 'meeting_no': '999888777'},
                    recipient='ou_A', session_id=sid_b, event_id='ev-b-hidden')
        # subscriber-side notices/session events must be hidden
        self.notice('subscription.approved', {'text': 'approved'},
                    recipient='ou_C', session_id=session_a, event_id='ev-c')
        self.notice('session.running', {'title': '会议 123456789'},
                    recipient='ou_C', session_id=session_a, event_id='ev-c-session')

        self.store.register_device('dt-B', 'ou_B', now=self.clock.now)
        self.store.register_device('dt-C', 'ou_C', now=self.clock.now)
        feed_a = self.feed(token_a)['notifications']
        self.assertEqual([item['kind'] for item in feed_a], ['reply'])
        self.assertEqual(feed_a[0]['id'], 'rp-a')
        feed_b = self.feed('dt-B')['notifications']
        self.assertEqual([item['id'] for item in feed_b], ['rp-b'])
        self.assertEqual(self.feed('dt-C')['notifications'], [])

    def test_age_window_retention_and_settled_phases(self):
        _, poll = self.login()
        token = poll['device_token']
        session = self.create_session()
        sid = session['session_id']
        self.assertEqual(self.feed(token),
                         {'notifications': [], 'next_cursor': None})
        now = self.clock.now
        old_cursor = desktop_feed.encode_cursor(int((now - 300) * 1_000_000_000), 'zzz')
        old = now - 120
        self.reply(sid, 'old answer', uuid='rp-old', at=old)
        self.notice('auto_online.created', {'title': '周会', 'meeting_no': '123'},
                    at=old, event_id='ev-old')
        self.notice('subscription.requested',
                    {'subscriber_display': '小B', 'title': '周会', 'meeting_no': '123'},
                    session_id=sid, at=old, event_id='ev-old-sub')
        # older than retention window is dropped
        dropped = now - 700
        self.reply(sid, 'dropped', uuid='rp-dropped', at=dropped)
        # first poll (no cursor) only sees the last 60s
        self.assertEqual(self.feed(token)['notifications'], [])
        body = self.feed(token, after=old_cursor)
        kinds = {item['kind']: item for item in body['notifications']}
        self.assertEqual(set(kinds), {'reply', 'auto_online.created',
                                      'subscription.requested'})
        self.assertFalse(kinds['reply']['popup'])
        self.assertFalse(kinds['auto_online.created']['popup'])
        self.assertFalse(kinds['subscription.requested']['popup'])
        self.assertNotIn('rp-dropped',
                         [item['id'] for item in body['notifications']])

        # running reply pops; paused session turns the same reply silent
        self.reply(sid, 'fresh', uuid='rp-fresh')
        body = self.feed(token, after=body['next_cursor'])
        fresh = [i for i in body['notifications'] if i['id'] == 'rp-fresh'][0]
        self.assertTrue(fresh['popup'])
        cursor = body['next_cursor']
        self.clock.now += 1
        self.store.set_phase(sid, 'paused', now=self.clock.now)
        body = self.feed(token, after=cursor)
        events = {item['kind']: item for item in body['notifications']}
        self.assertIn('session.paused', events)
        self.assertTrue(events['session.paused']['popup'])
        paused_reply = [i for i in self.feed(token)['notifications']
                        if i['id'] == 'rp-fresh'][0]
        self.assertFalse(paused_reply['popup'])

    def test_cursor_pagination_no_duplicates_and_echo_on_empty(self):
        _, poll = self.login()
        token = poll['device_token']
        session = self.create_session()
        sid = session['session_id']
        for index in range(3):
            self.notice('operation.failed',
                        {'action': f'op{index}', 'error': {'code': 'x'}},
                        session_id=sid, event_id=f'ev-{index}')
        page1 = self.feed(token, limit=2)
        self.assertEqual(len(page1['notifications']), 2)
        self.assertIsNotNone(page1['next_cursor'])
        page2 = self.feed(token, after=page1['next_cursor'], limit=2)
        self.assertEqual(len(page2['notifications']), 1)
        ids = ([i['id'] for i in page1['notifications']]
               + [i['id'] for i in page2['notifications']])
        self.assertEqual(len(ids), len(set(ids)))
        empty = self.feed(token, after=page2['next_cursor'])
        self.assertEqual(empty['notifications'], [])
        self.assertEqual(empty['next_cursor'], page2['next_cursor'])

    def test_cancelled_notifications_are_excluded(self):
        _, poll = self.login()
        token = poll['device_token']
        session = self.create_session()
        event_id = self.notice('subscription.requested', {
            'subscriber_display': '小B', 'title': '周会', 'meeting_no': '123'},
            session_id=session['session_id'], event_id='ev-cancel')
        with self.store.unit_of_work() as tx:
            tx.control.cancel_notification(event_id)
        self.assertEqual(self.feed(token)['notifications'], [])

    def test_auth_and_validation_errors(self):
        code, body = self.get_error('/gui/notifications')
        self.assertEqual((code, body['error']['code']), (401, 'bad_token'))
        code, body = self.get_error('/gui/notifications?after=x', 'dt-forged')
        self.assertEqual((code, body['error']['code']), (401, 'bad_token'))
        _, poll = self.login()
        token = poll['device_token']
        for path in ('/gui/notifications?after=bad',
                     '/gui/notifications?after=12:',
                     '/gui/notifications?limit=0',
                     '/gui/notifications?limit=101',
                     '/gui/notifications?limit=x'):
            code, body = self.get_error(path, token)
            self.assertEqual((code, body['error']['code']), (400, 'bad_message'),
                             path)


if __name__ == '__main__':
    unittest.main()
