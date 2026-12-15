"""Join requires Feishu and Jira but not NSDP."""
import unittest

from test_bed import TestBed, http_get_json


class JoinCredentialTests(unittest.TestCase):
    def setUp(self):
        self.bed = TestBed(fast=True, nsdp='stub', auto_personal_tokens=False).start()
        self.addCleanup(self.bed.stop)

    def join(self):
        return self.bed.bus.join_says(self.bed.service, 'ou_A', '上线 123456789')[1]

    def test_missing_links_then_join_without_nsdp(self):
        reply = self.join()
        self.assertEqual([a['label'] for a in reply.view['actions']], ['开通会参谋'])
        for expected in ('OAuth', 'Jira', 'NSDP'):
            self.assertIn(expected, reply)
        self.assertNotIn('/nsdp/submit', reply)
        self.assertEqual(http_get_json(
            f'http://127.0.0.1:{self.bed.ports["api"]}/sessions?owner_open_id=ou_A')['sessions'], [])

        self.bed.authorize('ou_A')
        reply = self.join()
        self.assertNotIn('授权飞书', reply)
        self.assertNotIn('/nsdp/submit', reply)
        self.assertEqual([a['label'] for a in reply.view['actions']], ['开通会参谋'])

        self.bed.token_submit('ou_A', 'jira', 'stub-jira-token')
        reply = self.join()
        self.assertIn('已上线', reply)
        self.assertIn('请确保会参谋客户端已开启', reply)
        self.assertFalse(self.bed.advisor_db_read(
            "SELECT 1 FROM session_materials WHERE body LIKE '%\"kind\":\"nsdp\"%'"))


if __name__ == '__main__':
    unittest.main()
