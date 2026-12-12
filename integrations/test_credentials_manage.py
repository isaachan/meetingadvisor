"""T42: Bot entry mints a combined credential page; the page updates both tokens."""
import unittest
from urllib import request
from urllib.parse import parse_qs, urlencode, urlsplit

from test_bed import TestBed, http_get_json, wait_until

OPENER = request.build_opener(request.ProxyHandler({}))


class CredentialsManageIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.bed = TestBed(nsdp='stub').start()
        self.addCleanup(self.bed.stop)

    def manage_url(self, text):
        card = self.bed.bus.user_says(self.bed.service, 'ou_A', text)
        if card.view['title'] != '授权中心':
            self.bed.service.handle_card('ou_A', card.view['actions'][0]['value'], 'open-center')
            self.assertTrue(wait_until(lambda: any(getattr(m, 'view', None) and m.view['title'] == '授权中心'
                for _, m in self.bed.bus.dms)))
            card = next(m for _, m in reversed(self.bed.bus.dms) if getattr(m, 'view', None) and m.view['title'] == '授权中心')
        return card.view['items'][1]['actions'][0]['url']

    def test_natural_language_opens_both_forms(self):
        url = self.manage_url('凭据管理')
        self.assertIn('/credentials/manage?state=', url)
        page = OPENER.open(url, timeout=5).read().decode()
        self.assertIn('NSDP token', page)
        self.assertIn('Jira PAT', page)
        self.assertIn('https://nsdp.nioint.com/nsdp/access-tokens/', page)
        self.assertIn('com.atlassian.pats.pats-plugin:jira-user-personal-access-tokens', page)
        self.assertNotIn('stub-nsdp-token', page)

    def test_page_updates_nsdp_and_jira(self):
        url = self.manage_url('更新凭据')
        endpoint = url.split('?', 1)[0]
        state = parse_qs(urlsplit(url).query)['state'][0]
        for provider, token in (('nsdp', 'integration-nsdp'), ('jira', 'integration-jira')):
            req = request.Request(
                f'{endpoint}?state={state}',
                data=urlencode({'provider': provider, 'token': token}).encode(),
                method='POST',
                headers={'Content-Type': 'application/x-www-form-urlencoded'})
            with OPENER.open(req, timeout=5) as response:
                page = response.read().decode()
            self.assertIn('已保存', page)
            self.assertNotIn(token, page)
        auth = f'http://127.0.0.1:{self.bed.ports["auth"]}'
        self.assertEqual(
            http_get_json(f'{auth}/credentials/ou_A/token?provider=nsdp')['token'],
            'integration-nsdp')
        self.assertEqual(
            http_get_json(f'{auth}/credentials/ou_A/token?provider=jira')['token'],
            'integration-jira')


if __name__ == '__main__':
    unittest.main()
