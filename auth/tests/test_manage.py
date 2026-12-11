"""Combined credential management page (T42): one link, two providers, no status."""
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
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.tmp.cleanup)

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

    def start(self, open_id='ou_A'):
        status, payload = self.post_json('/credentials/manage/start', {'open_id': open_id})
        self.assertEqual(status, 200)
        self.assertTrue(payload['manage_url'].startswith(
            'https://auth.internal/credentials/manage?state='))
        return payload

    def test_page_shows_both_forms_and_apply_links_without_token(self):
        manage = self.start()
        path = manage['manage_url'][len('https://auth.internal'):]
        status, page = self.get(path)
        self.assertEqual(status, 200)
        self.assertIn('凭据管理', page)
        self.assertIn('NSDP token', page)
        self.assertIn('Jira PAT', page)
        self.assertIn('https://nsdp.nioint.com/nsdp/access-tokens/', page)
        self.assertIn('com.atlassian.pats.pats-plugin:jira-user-personal-access-tokens', page)
        self.assertNotIn('nsdp-secret', page)

    def test_both_providers_can_be_saved_through_the_same_link(self):
        path = self.start()['manage_url'][len('https://auth.internal'):]
        status, page = self.post_form(path, {'provider': 'nsdp', 'token': 'nsdp-secret-1'})
        self.assertEqual(status, 200)
        self.assertIn('已保存 NSDP token', page)
        self.assertNotIn('nsdp-secret-1', page)
        status, page = self.post_form(path, {'provider': 'jira', 'token': 'jira-secret-1'})
        self.assertEqual(status, 200)
        self.assertIn('已保存 Jira PAT', page)
        self.assertNotIn('jira-secret-1', page)
        self.assertEqual(
            json.loads(self.get('/credentials/ou_A/token?provider=nsdp')[1])['token'],
            'nsdp-secret-1')
        self.assertEqual(
            json.loads(self.get('/credentials/ou_A/token?provider=jira')[1])['token'],
            'jira-secret-1')

    def test_page_marks_configured_provider_with_badge_and_dots(self):
        path = self.start()['manage_url'][len('https://auth.internal'):]
        _, page = self.get(path)
        self.assertIn('data-provider="nsdp" hidden', page)
        self.assertIn('data-provider="jira" hidden', page)
        self.assertIn('placeholder="粘贴 NSDP token"', page)
        self.post_form(path, {'provider': 'nsdp', 'token': 'nsdp-secret-1'})
        _, page = self.get(path)
        self.assertNotIn('data-provider="nsdp" hidden', page)
        self.assertIn('data-provider="jira" hidden', page)
        self.assertIn('placeholder="••••••••••••"', page)
        self.assertNotIn('nsdp-secret-1', page)

    def test_json_submit_reports_configured_without_echoing_token(self):
        path = self.start()['manage_url'][len('https://auth.internal'):]
        status, payload = self.post_form_json(path, {'provider': 'nsdp',
                                                     'token': 'nsdp-secret-1'})
        self.assertEqual(status, 200)
        self.assertEqual(payload['saved'], 'nsdp')
        self.assertEqual(payload['configured'], {'nsdp': True, 'jira': False})
        self.assertNotIn('nsdp-secret-1', json.dumps(payload))
        status, payload = self.post_form_json(path, {'provider': 'jira',
                                                     'token': 'jira-secret-1'})
        self.assertEqual(status, 200)
        self.assertEqual(payload['configured'], {'nsdp': True, 'jira': True})
        self.assertNotIn('jira-secret-1', json.dumps(payload))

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
            self.get('/credentials/manage?state=nope')
        self.assertEqual(caught.exception.code, 400)
        with self.assertRaises(error.HTTPError) as caught:
            self.post_form('/credentials/manage?state=nope',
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
