"""Personal credential reads and invalidation (CONTRACT_AUTH §8/§9).

The legacy one-shot submit pages are gone; the combined manage page is now the
only write path. Tokens must never appear in pages.
"""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib import error, request

from auth.api import build_server
from auth.config import FeishuAppCredentials
from auth.service import AuthService

APP = FeishuAppCredentials('cli_test', 'sec_test')
OPENER = request.build_opener(request.ProxyHandler({}))  # bypass macOS system proxy


class PersonalCredentialTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.service = AuthService(APP, Path(self.tmp.name), base_url='https://auth.internal')
        self.server = build_server(self.service, host='127.0.0.1', port=0)
        self.port = self.server.server_address[1]
        import threading
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.tmp.cleanup)

    def url(self, path):
        return f'http://127.0.0.1:{self.port}{path}'

    def post_json(self, path, body):
        req = request.Request(self.url(path), data=json.dumps(body).encode(), method='POST',
                              headers={'Content-Type': 'application/json'})
        with OPENER.open(req, timeout=5) as response:
            return response.status, json.loads(response.read())

    def get(self, path):
        with OPENER.open(request.Request(self.url(path)), timeout=5) as response:
            return response.status, response.read().decode('utf-8')

    def test_read_without_submission_is_not_authorized(self):
        with self.assertRaises(error.HTTPError) as caught:
            self.get('/credentials/ou_A/token?provider=nsdp')
        self.assertEqual(caught.exception.code, 404)
        self.assertEqual(json.loads(caught.exception.read())['error']['code'], 'not_authorized')

    def test_invalidate_deletes_and_is_idempotent(self):
        # direct store write for setup brevity
        self.service.nsdp_store.write('ou_A', 'nsdp-secret-1', now=1.0)
        status, payload = self.post_json('/credentials/ou_A/invalidate', {'provider': 'nsdp'})
        self.assertEqual((status, payload['ok']), (200, True))
        with self.assertRaises(error.HTTPError) as caught:
            self.get('/credentials/ou_A/token?provider=nsdp')
        self.assertEqual(caught.exception.code, 404)
        status, _ = self.post_json('/credentials/ou_A/invalidate', {'provider': 'nsdp'})
        self.assertEqual(status, 200)

    def test_jira_read_and_invalidate_are_isolated(self):
        self.service.jira_store.write('ou_A', 'jira-secret-1', now=1.0)
        status, payload = self.get('/credentials/ou_A/token?provider=jira')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)['token'], 'jira-secret-1')
        for url in ('/credentials/ou_B/token?provider=jira',
                    '/credentials/ou_A/token?provider=nsdp'):
            with self.assertRaises(error.HTTPError) as caught:
                self.get(url)
            self.assertEqual(caught.exception.code, 404)
        self.post_json('/credentials/ou_A/invalidate', {'provider': 'jira'})
        with self.assertRaises(error.HTTPError) as caught:
            self.get('/credentials/ou_A/token?provider=jira')
        self.assertEqual(caught.exception.code, 404)

    def test_feishu_read_still_works_without_provider_param(self):
        with self.assertRaises(error.HTTPError) as caught:
            self.get('/credentials/ou_A/token')
        self.assertEqual(caught.exception.code, 404)  # feishu path unchanged

    def test_unknown_provider_rejected(self):
        with self.assertRaises(error.HTTPError) as caught:
            self.get('/credentials/ou_A/token?provider=unknown')
        self.assertEqual(caught.exception.code, 400)

    def test_removed_one_shot_endpoints_are_gone(self):
        for path in ('/nsdp/submit?state=x', '/jira/submit?state=x'):
            with self.assertRaises(error.HTTPError) as caught:
                self.get(path)
            self.assertEqual(caught.exception.code, 404)
        with self.assertRaises(error.HTTPError) as caught:
            self.post_json('/token-submissions/start',
                           {'open_id': 'ou_A', 'provider': 'nsdp'})
        self.assertEqual(caught.exception.code, 404)


if __name__ == '__main__':
    unittest.main()
