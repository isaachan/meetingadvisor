"""T64: Bot links open isolated provider pages backed by the real auth service."""
import unittest
from urllib import error, request
from urllib.parse import urlencode

from test_bed import TestBed, http_get_json, wait_until

OPENER = request.build_opener(request.ProxyHandler({}))


class CredentialsManageIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.bed = TestBed(nsdp='stub').start()
        self.addCleanup(self.bed.stop)

    def manage_urls(self, text):
        card = self.bed.bus.user_says(self.bed.service, 'ou_A', text)
        if card.view['title'] != '授权中心':
            self.bed.service.handle_card('ou_A', card.view['actions'][0]['value'], 'open-center')
            self.assertTrue(wait_until(lambda: any(getattr(m, 'view', None) and m.view['title'] == '授权中心'
                for _, m in self.bed.bus.dms)))
            card = next(m for _, m in reversed(self.bed.bus.dms) if getattr(m, 'view', None) and m.view['title'] == '授权中心')
        return {p: card.view['items'][i]['actions'][0]['url'] for p, i in (('jira', 1), ('nsdp', 2))}

    def test_natural_language_opens_independent_pages(self):
        urls = self.manage_urls('凭据管理')
        for provider, label, other, apply in (
                ('jira', 'Jira PAT', 'NSDP', 'com.atlassian.pats.pats-plugin:jira-user-personal-access-tokens'),
                ('nsdp', 'NSDP token', 'Jira', 'https://nsdp.nioint.com/nsdp/access-tokens/')):
            url = urls[provider]
            self.assertIn('/credentials/manage?state=', url)
            self.assertIn('&provider=' + provider, url)
            page = OPENER.open(url, timeout=5).read().decode()
            self.assertEqual(page.count('<form '), 1)
            self.assertIn(label, page)
            self.assertIn(apply, page)
            self.assertNotIn(other, page)
            self.assertNotIn('stub-' + provider + '-token', page)

    def test_pages_update_their_own_tokens(self):
        urls = self.manage_urls('更新凭据')
        for provider, token in (('nsdp', 'integration-nsdp'), ('jira', 'integration-jira')):
            req = request.Request(
                urls[provider], data=urlencode({'provider': provider, 'token': token}).encode(),
                method='POST', headers={'Content-Type': 'application/x-www-form-urlencoded'})
            with OPENER.open(req, timeout=5) as response:
                page = response.read().decode()
                self.assertIn('provider=' + provider, response.url)
            self.assertIn('已保存', page)
            self.assertIn('返回飞书授权中心', page)
            self.assertNotIn(token, page)
        auth = f'http://127.0.0.1:{self.bed.ports["auth"]}'
        for provider in ('nsdp', 'jira'):
            self.assertEqual(http_get_json(f'{auth}/credentials/ou_A/token?provider={provider}')['token'],
                             'integration-' + provider)

    def test_cross_provider_write_is_rejected_and_tokens_unchanged(self):
        self.bed.authorize('ou_A')
        urls = self.manage_urls('授权中心')
        for url in (urls['jira'], urls['jira'].replace('provider=jira', 'provider=nsdp')):
            req = request.Request(url, data=urlencode({'provider': 'nsdp', 'token': 'wrong-token'}).encode(),
                                  method='POST', headers={'Content-Type': 'application/x-www-form-urlencoded'})
            with self.assertRaises(error.HTTPError) as caught:
                OPENER.open(req, timeout=5)
            self.assertEqual(caught.exception.code, 400)
        auth = f'http://127.0.0.1:{self.bed.ports["auth"]}'
        for provider in ('nsdp', 'jira'):
            self.assertEqual(http_get_json(f'{auth}/credentials/ou_A/token?provider={provider}')['token'],
                             'stub-' + provider + '-token')

    def test_missing_jira_and_runtime_notices_link_to_correct_page(self):
        from advisor.auth_client import HttpAuthClient
        from advisor.nsdp import NsdpService
        from types import SimpleNamespace
        auth = f'http://127.0.0.1:{self.bed.ports["auth"]}'
        api = f'http://127.0.0.1:{self.bed.ports["api"]}'
        self.bed.authorize('ou_A')
        req = request.Request(auth + '/credentials/ou_A/invalidate',
                              data=b'{"provider":"jira"}', method='POST',
                              headers={'Content-Type': 'application/json'})
        OPENER.open(req, timeout=5).close()
        req = request.Request(api + '/sessions',
                              data=b'{"owner_open_id":"ou_A","meeting_ref":{"no":"123456789"}}',
                              method='POST', headers={'Content-Type': 'application/json', 'X-Idempotency-Key': 't64-missing-jira'})
        with self.assertRaises(error.HTTPError) as caught:
            OPENER.open(req, timeout=5)
        import json
        payload = json.loads(caught.exception.read())
        self.assertEqual(caught.exception.code, 409, payload)
        missing = payload['error']['missing_credentials']
        jira = next(item for item in missing if item['provider'] == 'jira')
        self.assertIn('&provider=jira', jira['manage_url'])
        self.assertNotIn('NSDP', OPENER.open(jira['manage_url'], timeout=5).read().decode())

        notices = []
        notifier = NsdpService(HttpAuthClient(auth), SimpleNamespace(
            insert_owner_notice=lambda *args, **kw: notices.append(args[2])))
        notifier.notify_owner('session', 'ou_A')
        notifier.notify_jira_owner('session', 'ou_A')
        self.assertEqual(len(notices), 2)
        for text, provider, other in ((notices[0], 'nsdp', 'Jira'), (notices[1], 'jira', 'NSDP')):
            url = text.splitlines()[-1]
            self.assertIn('&provider=' + provider, url)
            self.assertNotIn(other, OPENER.open(url, timeout=5).read().decode())


if __name__ == '__main__':
    unittest.main()
