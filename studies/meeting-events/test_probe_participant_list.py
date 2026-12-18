import contextlib
from email.message import Message
import io
import json
import socket
import ssl
import unittest
from unittest.mock import patch
from urllib import error

import probe_participant_list as probe
from poll_user import SCOPE, authorize, exchange_credentials, network_diagnostic


class ParticipantListProbeTest(unittest.TestCase):
    def test_token_exchange_explains_tls_cause_without_dumping_credentials(self):
        reason = ssl.SSLCertVerificationError(1, 'private-request-url')
        reason.verify_code = 19
        reason.verify_message = 'self-signed certificate in certificate chain'
        with patch('poll_user.request.urlopen', side_effect=error.URLError(reason)):
            with self.assertRaisesRegex(RuntimeError, 'TLS 证书校验失败') as caught:
                exchange_credentials('private-code', 'private-verifier',
                                     'http://127.0.0.1/callback', 'app', 'private-secret')
        message = str(caught.exception)
        self.assertIn('verify_code=19', message)
        self.assertIn('self-signed certificate in certificate chain', message)
        self.assertIn('.venv-local/bin/python', message)
        self.assertNotIn('private-', message)

    def test_target_network_error_also_explains_tls_cause(self):
        reason = ssl.SSLCertVerificationError(1, 'certificate verify failed')
        with patch.object(probe.request, 'urlopen', side_effect=error.URLError(reason)):
            with self.assertRaisesRegex(RuntimeError, 'participant_list.*TLS 证书校验失败'):
                probe.fetch(probe.TARGET, 'secret')
        diagnostic = network_diagnostic(error.URLError(socket.gaierror(-2, 'private-address')))
        self.assertIn('gaierror', diagnostic)
        self.assertIn('errno=-2', diagnostic)
        self.assertNotIn('private-address', diagnostic)

    def test_http_denial_retains_scope_evidence(self):
        body = {'code': 99991672, 'msg': 'Access denied',
                'error': {'permission_violations': [{'scope': 'required:scope'}]}}
        response = error.HTTPError('url', 403, 'Forbidden', Message(),
                                   io.BytesIO(json.dumps(body).encode()))
        with patch.object(probe.request, 'urlopen', side_effect=response):
            with self.assertRaises(probe.ProbeError) as caught:
                probe.fetch(probe.TARGET, 'secret')
        self.assertEqual(caught.exception.response, body)
        self.assertEqual(caught.exception.http_status, 403)
        self.assertEqual(probe.denial_kind(caught.exception), 'scope_or_identity_denied')

    def test_non_json_error_is_not_access_success(self):
        response = error.HTTPError('url', 502, 'Bad Gateway', Message(), io.BytesIO(b'<html>'))
        with patch.object(probe.request, 'urlopen', side_effect=response):
            with self.assertRaises(probe.ProbeError) as caught:
                probe.fetch(probe.TARGET, 'secret')
        self.assertEqual(probe.denial_kind(caught.exception), 'request_failed')

    def test_scope_exchange_records_actual_grant_and_omits_refresh_token(self):
        response = io.BytesIO(json.dumps({'access_token': 'u-secret', 'refresh_token': 'r-secret',
                                         'scope': 'wanted:scope extra:scope'}).encode())
        with patch('poll_user.request.urlopen', return_value=response) as post:
            result = exchange_credentials('code', 'verifier', 'http://127.0.0.1/callback',
                                          'app', 'secret', scope='wanted:scope')
        self.assertEqual(result, {'access_token': 'u-secret',
                                  'granted_scopes': ['wanted:scope', 'extra:scope']})
        self.assertEqual(json.loads(post.call_args.args[0].data)['scope'], 'wanted:scope')

    def test_existing_authorize_still_returns_only_token(self):
        with patch('poll_user.authorize_credentials', return_value={
                'access_token': 'u-token', 'granted_scopes': [SCOPE]}) as login:
            self.assertEqual(authorize('app', 'secret', 8767), 'u-token')
        login.assert_called_once_with('app', 'secret', 8767)

    def test_success_pages_keep_duplicate_user_device_rows(self):
        results = [(200, {'code': 0, 'data': {'participants': [
            {'user_id': 'ou_A', 'device': 'windows', 'phone': 'private'}],
            'has_more': True, 'page_token': 'next'}}),
            (200, {'code': 0, 'data': {'participants': [
                {'user_id': 'ou_A', 'device': 'ios'}], 'has_more': False}})]
        stdout = io.StringIO()
        with patch.object(probe, 'fetch', side_effect=results) as fetch, \
                contextlib.redirect_stdout(stdout):
            self.assertEqual(probe.probe('secret', {'meeting_no': '123456789'}), 0)
        rows = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual(rows[-1]['participant_count'], 2)
        self.assertTrue(rows[-1]['complete'])
        self.assertEqual(rows[0]['participants'][0], {'user_id': 'ou_A', 'device': 'windows'})
        self.assertEqual(rows[1]['participants'][0]['device'], 'ios')
        self.assertEqual(fetch.call_args_list[1].args[2]['page_token'], 'next')

    def test_pagination_cap_and_invalid_cursor_are_not_complete(self):
        result = (200, {'code': 0, 'data': {'participants': [], 'has_more': True,
                                          'page_token': 'same'}})
        stdout = io.StringIO()
        with patch.object(probe, 'fetch', return_value=result), contextlib.redirect_stdout(stdout):
            self.assertEqual(probe.probe('secret', {}, max_pages=1), 1)
            with self.assertRaisesRegex(RuntimeError, '分页'):
                probe.probe('secret', {})
        self.assertFalse(json.loads(stdout.getvalue().splitlines()[1])['complete'])

    def test_emit_removes_echoed_tokens(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            probe.emit('error', secrets=('u-secret',), response={'msg': 'Bearer u-secret'})
        self.assertNotIn('u-secret', stdout.getvalue())
        self.assertIn('<redacted>', stdout.getvalue())

    def test_direct_target_needs_no_auxiliary_scope_or_app_credentials(self):
        stdout = io.StringIO()
        with patch.dict('os.environ', {'FEISHU_USER_ACCESS_TOKEN': 'u-secret'}, clear=True), \
                patch('sys.argv', ['probe', '123456789', '--start-time', '100']), \
                patch.object(probe.time, 'time', return_value=200), \
                patch.object(probe, 'fetch', return_value=(200, {'code': 0, 'data': {
                    'participants': [], 'has_more': False}})) as fetch, \
                contextlib.redirect_stdout(stdout):
            self.assertEqual(probe.main(), 0)
        fetch.assert_called_once()
        self.assertEqual(fetch.call_args.args[0], probe.TARGET)
        self.assertEqual(fetch.call_args.args[2]['meeting_status'], 1)
        self.assertEqual(fetch.call_args.args[2]['user_id_type'], 'open_id')
        context = json.loads(stdout.getvalue().splitlines()[0])
        self.assertIsNone(context['granted_scopes'])
        self.assertNotIn('u-secret', stdout.getvalue())

    def test_auxiliary_denial_is_marked_separately(self):
        stdout = io.StringIO()
        exc = probe.ProbeError('/vc/v1/bots/user_active_meeting', 403, {'code': 99991679})
        with patch.dict('os.environ', {'FEISHU_USER_ACCESS_TOKEN': 'u-secret'}, clear=True), \
                patch('sys.argv', ['probe', '123456789']), \
                patch.object(probe, 'fetch', side_effect=exc), contextlib.redirect_stdout(stdout):
            self.assertEqual(probe.main(), 1)
        self.assertFalse(json.loads(stdout.getvalue().splitlines()[-1])['target_called'])

    def test_tenant_token_query_uses_target_without_user_login(self):
        stdout = io.StringIO()
        with patch.dict('os.environ', {'FEISHU_TENANT_ACCESS_TOKEN': 't-secret'}, clear=True), \
                patch('sys.argv', ['probe', '123456789', '--identity', 'tenant',
                                   '--start-time', '100', '--end-time', '180', '--status', 'ended']), \
                patch.object(probe, 'fetch', return_value=(200, {'code': 0, 'data': {
                    'participants': [], 'has_more': False}})) as fetch, \
                contextlib.redirect_stdout(stdout):
            self.assertEqual(probe.main(), 0)
        self.assertEqual(fetch.call_args.args[1], 't-secret')
        self.assertEqual(fetch.call_args.args[2]['meeting_status'], 2)

    def test_scope_flag_cannot_claim_to_change_existing_token(self):
        with patch.dict('os.environ', {'FEISHU_USER_ACCESS_TOKEN': 'u-secret'}, clear=True), \
                patch('sys.argv', ['probe', '123456789', '--scope', 'wanted:scope']), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            probe.main()
        self.assertEqual(caught.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
