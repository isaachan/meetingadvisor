"""Request correlation and actionable failures in the integration IM helper."""
import unittest
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5

from bot.render import OutboundMessage
from bot.runtime import DialogueStore
from test_bed import FakeImBus


class FakeImBusTests(unittest.TestCase):
    def setUp(self):
        self.store = DialogueStore()
        self.addCleanup(self.store.close)
        self.bus = FakeImBus()

    def service(self, respond):
        def handle(actor, text, message_id):
            self.store.enqueue(message_id, actor, actor, message_id, 'text', {'text': text})
            respond(actor, message_id)
        return SimpleNamespace(store=self.store, handle_message=handle)

    @staticmethod
    def result_id(message_id, actor):
        operation = str(uuid5(NAMESPACE_URL, 'bot-operation:' + message_id))
        return str(uuid5(NAMESPACE_URL, f'bot:operation:{operation}:{actor}'))

    def test_skips_processing_ack_and_other_requests_replies(self):
        def respond(actor, mid):
            self.bus.send_reply(mid, '正在处理\n请等待')
            self.bus.send_reply('old-message', '当前状态\n上一条请求')
            self.bus.send_reply(mid, '操作结果\n本次结果')

        result = self.bus.user_says(self.service(respond), 'ou_A', '测试', prepare=False)
        self.assertEqual(result, '操作结果\n本次结果')

    def test_matches_operation_result_instead_of_late_dm_for_same_actor(self):
        def respond(actor, mid):
            self.bus.send_dm(actor, OutboundMessage('上线成功\n旧结果',
                             delivery_id=self.result_id('old-message', actor)))
            self.bus.send_dm('ou_B', OutboundMessage('操作未完成\n别人的结果',
                             delivery_id=self.result_id(mid, actor)))
            self.bus.send_dm(actor, OutboundMessage('上线成功\n本次结果',
                             delivery_id=self.result_id(mid, actor)))

        result = self.bus.join_says(self.service(respond), 'ou_A', '上线 244000333')[1]
        self.assertEqual(result, '上线成功\n本次结果')

    def test_timeout_reports_stale_task_and_durable_control_state(self):
        seen = []

        def diagnostics(operation, actor):
            seen.append((operation, actor))
            return {'operations': [], 'notifications': []}

        self.bus = FakeImBus(diagnostics=diagnostics)

        def respond(actor, mid):
            self.store.task_state(mid, 'stale')
            self.bus.send_reply('other-request', '当前状态\n无关回复')
            self.bus.send_dm(actor, OutboundMessage('上线成功\n过期结果',
                             delivery_id='previous-operation'))

        with self.assertRaises(AssertionError) as caught:
            self.bus.join_says(self.service(respond), 'ou_A', '上线 244000333', timeout=0.01)
        message = str(caught.exception)
        self.assertIn('No terminal reply', message)
        self.assertIn('message_id=om-in-1 actor=ou_A', message)
        self.assertIn('"state": "stale"', message)
        self.assertIn('"operations": []', message)
        self.assertIn('other-request', message)
        self.assertIn('previous-operation', message)
        self.assertNotIn('过期结果', message)  # diagnostics contain titles, not message bodies
        self.assertEqual(seen, [(str(uuid5(NAMESPACE_URL, 'bot-operation:om-in-1')), 'ou_A')])

    def test_processing_ack_alone_is_a_timeout_not_a_result(self):
        self.bus = FakeImBus(diagnostics=lambda *args: {
            'operations': [{'action': 'end', 'state': 'succeeded'}],
            'notifications': [{'state': 'uncertain', 'error': 'delivery_unknown'}]})

        def respond(actor, mid):
            self.store.task_state(mid, 'done')
            self.bus.send_reply(mid, '正在处理\n请等待')

        with self.assertRaisesRegex(AssertionError, 'delivery_unknown'):
            self.bus.user_says(self.service(respond), 'ou_A', '测试', timeout=0.01)

    def test_diagnostic_failure_preserves_primary_timeout(self):
        def unavailable(*args):
            raise OSError('database unavailable')

        self.bus = FakeImBus(diagnostics=unavailable)
        service = self.service(lambda *args: None)
        with self.assertRaisesRegex(AssertionError, 'diagnostics_error.*OSError'):
            self.bus.user_says(service, 'ou_A', '测试', timeout=0.01)

    def test_card_wait_ignores_another_requests_reply_with_same_title(self):
        def respond(actor, mid):
            self.bus.send_reply('other-request', '当前状态\n别人的状态')
            self.bus.send_reply(mid, '当前状态\n本次状态')

        result = self.bus.card_says(self.service(respond), 'ou_A', '状态', '当前状态')
        self.assertEqual(result, '当前状态\n本次状态')


if __name__ == '__main__':
    unittest.main()
