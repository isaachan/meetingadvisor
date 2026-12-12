"""Provider-scoped credential pages: isolated links, reusable saves, no token echo."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib import error, parse, request

from auth.api import build_server
from auth.config import FeishuAppCredentials
from auth.service import AuthService

APP = FeishuAppCredentials('cli_test', 'sec_test')
OPENER = request.build_opener(request.ProxyHandler({}))  # bypass macOS system proxy


class ManagePageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.service = AuthService(APP, Path(self.tmp.name), base_url='https://auth.internal')
        self.server = build_server(self.service, host='127.0.0.1', port=0)
        self.port = self.server.server_address[1]
        import threading
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def url(self, path):
        return f'http://127.0.0.1:{self.port}{path}'

    def post_json(self, path, body):
        req = request.Request(self.url(path), data=json.dumps(body).encode(), method='POST',
                              headers={'Content-Type': 'application/json'})
        with OPENER.open(req, timeout=5) as response:
            return response.status, json.loads(response.read())

    def post_form(self, path, fields):
        data = parse.urlencode(fields).encode()
        req = request.Request(self.url(path), data=data, method='POST',
                              headers={'Content-Type': 'application/x-www-form-urlencoded'})
        with OPENER.open(req, timeout=5) as response:
            return response.status, response.read().decode('utf-8')

    def post_form_json(self, path, fields):
        data = parse.urlencode(fields).encode()
        req = request.Request(self.url(path), data=data, method='POST',
                              headers={'Content-Type': 'application/x-www-form-urlencoded',
                                       'Accept': 'application/json'})
        try:
            with OPENER.open(req, timeout=5) as response:
                return response.status, json.loads(response.read())
        except error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def get(self, path):
        with OPENER.open(request.Request(self.url(path)), timeout=5) as response:
            return response.status, response.read().decode('utf-8')

    def start(self, open_id='ou_A', provider='nsdp'):
        status, payload = self.post_json('/credentials/manage/start', {'open_id': open_id, 'provider': provider})
        self.assertEqual(status, 200)
        self.assertTrue(payload['manage_url'].startswith(
            'https://auth.internal/credentials/manage?state='))
        return payload

    def test_each_page_shows_only_its_provider_and_apply_link(self):
        for provider, label, other, apply in (
                ('nsdp', 'NSDP token', 'Jira', 'https://nsdp.nioint.com/nsdp/access-tokens/'),
                ('jira', 'Jira PAT', 'NSDP', 'com.atlassian.pats.pats-plugin:jira-user-personal-access-tokens')):
            with self.subTest(provider=provider):
                path = self.start(provider=provider)['manage_url'][len('https://auth.internal'):]
                status, page = self.get(path)
                self.assertEqual(status, 200)
                self.assertEqual(page.count('<form '), 1)
                self.assertIn(label, page)
                self.assertIn(apply, page)
                self.assertNotIn(other, page)
                self.assertIn('返回飞书授权中心', page)
                self.assertIn('可选' if provider == 'nsdp' else '必需', page)

    def test_independent_links_save_and_keep_the_other_provider_unchanged(self):
        paths = {p: self.start(provider=p)['manage_url'][len('https://auth.internal'):]
                 for p in ('nsdp', 'jira')}
        self.assertNotEqual(parse.parse_qs(parse.urlsplit(paths['nsdp']).query)['state'],
                            parse.parse_qs(parse.urlsplit(paths['jira']).query)['state'])
        for provider in ('nsdp', 'jira'):
            status, page = self.post_form(paths[provider], {'provider': provider, 'token': provider + '-secret-1'})
            self.assertEqual(status, 200)
            self.assertIn('已保存', page)
            self.assertNotIn(provider + '-secret-1', page)
        self.post_form(paths['jira'], {'provider': 'jira', 'token': 'jira-secret-2'})
        for provider, token in (('nsdp', 'nsdp-secret-1'), ('jira', 'jira-secret-2')):
            self.assertEqual(json.loads(self.get('/credentials/ou_A/token?provider=' + provider)[1])['token'], token)

    def test_page_marks_configured_provider_with_badge_and_dots(self):
        path = self.start()['manage_url'][len('https://auth.internal'):]
        _, page = self.get(path)
        self.assertIn('data-provider="nsdp" hidden', page)
        self.assertIn('placeholder="粘贴 NSDP token"', page)
        self.post_form(path, {'provider': 'nsdp', 'token': 'nsdp-secret-1'})
        _, page = self.get(path)
        self.assertNotIn('data-provider="nsdp" hidden', page)
        self.assertIn('placeholder="••••••••••••"', page)
        self.assertNotIn('nsdp-secret-1', page)

    def test_json_submit_reports_only_bound_provider_without_echoing_token(self):
        for provider in ('nsdp', 'jira'):
            path = self.start(provider=provider)['manage_url'][len('https://auth.internal'):]
            status, payload = self.post_form_json(path, {'provider': provider, 'token': provider + '-secret-1'})
            self.assertEqual(status, 200)
            self.assertEqual(payload, {'saved': provider, 'configured': {provider: True}})
            self.assertNotIn(provider + '-secret-1', json.dumps(payload))

    def test_provider_tampering_is_rejected_without_writes(self):
        for provider, other in (('nsdp', 'jira'), ('jira', 'nsdp')):
            path = self.start(provider=provider)['manage_url'][len('https://auth.internal'):]
            tampered = path.replace('provider=' + provider, 'provider=' + other)
            # Alter the form only, the URL only, or both; the state is authoritative.
            for url, form_provider in ((path, other), (tampered, provider), (tampered, other)):
                with self.subTest(url=url, form_provider=form_provider):
                    status, payload = self.post_form_json(url, {'provider': form_provider, 'token': 'secret-token'})
                    self.assertEqual(status, 400)
                    self.assertNotIn('secret-token', json.dumps(payload))
            with self.assertRaises(error.HTTPError) as caught:
                self.get(tampered)
            self.assertEqual(caught.exception.code, 400)
        self.assertEqual(self.service.credential_status('ou_A'), {'feishu': False, 'jira': False, 'nsdp': False})

    def test_link_cannot_change_target_user(self):
        path = self.start(open_id='ou_A')['manage_url'][len('https://auth.internal'):]
        self.post_form(path + '&open_id=ou_B', {'provider': 'nsdp', 'token': 'secret-token'})
        self.assertEqual(self.service.get_nsdp_token('ou_A')['token'], 'secret-token')
        self.assertFalse(self.service.credential_status('ou_B')['nsdp'])

    def test_provider_is_required_and_old_generic_states_are_rejected(self):
        for body in ({'open_id': 'ou_A'}, {'open_id': 'ou_A', 'provider': 'other'}):
            with self.assertRaises(error.HTTPError) as caught:
                self.post_json('/credentials/manage/start', body)
            self.assertEqual(caught.exception.code, 400)
        path = self.start()['manage_url'][len('https://auth.internal'):].replace('&provider=nsdp', '')
        with self.assertRaises(error.HTTPError) as caught:
            self.get(path)
        self.assertEqual(caught.exception.code, 400)
        self.assertEqual(self.post_form_json(path, {'provider': 'nsdp', 'token': 'secret-token'})[0], 400)
        entry = self.service.states.issue('ou_A', 'credentials:manage', 'https://auth.internal/credentials/manage', '')
        path = '/credentials/manage?state=' + entry['state'] + '&provider=nsdp'
        self.assertEqual(self.post_form_json(path, {'provider': 'nsdp', 'token': 'secret-token'})[0], 400)

    def test_json_invalid_token_returns_message_without_echo(self):
        path = self.start()['manage_url'][len('https://auth.internal'):]
        status, payload = self.post_form_json(path, {'provider': 'nsdp',
                                                     'token': 'has space'})
        self.assertEqual(status, 400)
        self.assertIn('格式无效', payload['error'])
        self.assertNotIn('has space', json.dumps(payload))

    def test_state_survives_repeated_updates_within_ttl(self):
        path = self.start()['manage_url'][len('https://auth.internal'):]
        self.post_form(path, {'provider': 'nsdp', 'token': 'first-token'})
        status, _ = self.post_form(path, {'provider': 'nsdp', 'token': 'second-token'})
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(self.get('/credentials/ou_A/token?provider=nsdp')[1])['token'],
            'second-token')

    def test_unknown_state_is_rejected(self):
        with self.assertRaises(error.HTTPError) as caught:
            self.get('/credentials/manage?state=nope&provider=nsdp')
        self.assertEqual(caught.exception.code, 400)
        with self.assertRaises(error.HTTPError) as caught:
            self.post_form('/credentials/manage?state=nope&provider=nsdp',
                           {'provider': 'nsdp', 'token': 'nsdp-secret-1'})
        self.assertEqual(caught.exception.code, 400)

    def test_invalid_token_shows_error_and_saves_nothing(self):
        path = self.start()['manage_url'][len('https://auth.internal'):]
        with self.assertRaises(error.HTTPError) as caught:
            self.post_form(path, {'provider': 'nsdp', 'token': 'has space'})
        self.assertEqual(caught.exception.code, 400)
        self.assertNotIn('has space', caught.exception.read().decode('utf-8'))
        with self.assertRaises(error.HTTPError) as caught:
            self.get('/credentials/ou_A/token?provider=nsdp')
        self.assertEqual(caught.exception.code, 404)

    def test_unknown_provider_is_rejected(self):
        path = self.start()['manage_url'][len('https://auth.internal'):]
        with self.assertRaises(error.HTTPError) as caught:
            self.post_form(path, {'provider': 'other', 'token': 'nsdp-secret-1'})
        self.assertEqual(caught.exception.code, 400)

    def test_start_rejects_invalid_open_id(self):
        with self.assertRaises(error.HTTPError) as caught:
            self.post_json('/credentials/manage/start', {'open_id': 'bad'})
        self.assertEqual(caught.exception.code, 400)

    def test_state_ttl_expiry(self):
        manage = self.start()
        path = manage['manage_url'][len('https://auth.internal'):]
        self.service.states.clock = lambda: manage['expires_at'] + 1  # past TTL
        with self.assertRaises(error.HTTPError) as caught:
            self.get(path)
        self.assertEqual(caught.exception.code, 400)
        status, payload = self.post_form_json(path, {'provider': 'nsdp', 'token': 'secret-token'})
        self.assertEqual(status, 400)
        self.assertNotIn('secret-token', json.dumps(payload))
