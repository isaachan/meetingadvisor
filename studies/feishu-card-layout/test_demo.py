"""Offline transport and CLI tests; no credentials or real Feishu requests."""

from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
import unittest
from unittest.mock import patch
from urllib import error

import demo


def response(payload):
    return BytesIO(json.dumps(payload).encode())


class SendTests(unittest.TestCase):
    @patch("demo.request.urlopen")
    def test_both_cards_use_real_api_envelopes_and_link_only_buttons(self, urlopen):
        for card_id in ("A1", "A2"):
            with self.subTest(card_id=card_id):
                urlopen.reset_mock()
                urlopen.side_effect = [
                    response({"code": 0, "tenant_access_token": "t-test"}),
                    response({"code": 0, "data": {"message_id": "om_test"}}),
                ]
                self.assertEqual(demo.send_card("cli_test", "secret", "ou_test", card_id),
                                 "om_test")
                auth, send = [call.args[0] for call in urlopen.call_args_list]
                self.assertEqual(auth.full_url,
                                 demo.API + "/auth/v3/tenant_access_token/internal")
                self.assertEqual(json.loads(auth.data),
                                 {"app_id": "cli_test", "app_secret": "secret"})
                self.assertEqual(send.full_url,
                                 demo.API + "/im/v1/messages?receive_id_type=open_id")
                self.assertEqual(send.get_header("Authorization"), "Bearer t-test")
                payload = json.loads(send.data)
                self.assertEqual(payload["receive_id"], "ou_test")
                self.assertEqual(payload["msg_type"], "interactive")
                self.assertTrue(payload["uuid"])
                card = json.loads(payload["content"])
                self.assertEqual(card["schema"], "2.0")
                self.assertNotIn("elements", card)  # v1 top-level form is invalid here.
                self.assertIn(card_id, card["body"]["elements"][-1]["content"])
                self.assertNotIn('"callback"', payload["content"])
                self.assertNotIn("secret", payload["content"])

    @patch("demo.request.urlopen")
    def test_auth_failure_is_not_followed_by_send_and_redacts_secret(self, urlopen):
        urlopen.return_value = response({"code": 10015, "msg": "wrong app secret: secret"})
        with self.assertRaises(RuntimeError) as caught:
            demo.send_card("cli_test", "secret", "ou_test", "A1")
        self.assertIn("10015", str(caught.exception))
        self.assertNotIn("secret", str(caught.exception))
        self.assertEqual(urlopen.call_count, 1)

    @patch("demo.request.urlopen")
    def test_http_send_failure_redacts_token_without_retry(self, urlopen):
        body = response({"code": 99991663, "msg": "bad token t-test"})
        urlopen.side_effect = [
            response({"code": 0, "tenant_access_token": "t-test"}),
            error.HTTPError(demo.API, 403, "Forbidden", {}, body),
        ]
        with self.assertRaises(RuntimeError) as caught:
            demo.send_card("cli_test", "secret", "ou_test", "A2")
        self.assertIn("HTTP 403", str(caught.exception))
        self.assertNotIn("t-test", str(caught.exception))
        self.assertEqual(urlopen.call_count, 2)

    @patch("demo.request.urlopen")
    def test_timeout_does_not_retry_a_possibly_delivered_message(self, urlopen):
        urlopen.side_effect = [
            response({"code": 0, "tenant_access_token": "t-test"}), TimeoutError(),
        ]
        with self.assertRaisesRegex(RuntimeError, "未自动重试"):
            demo.send_card("cli_test", "secret", "ou_test", "A1")
        self.assertEqual(urlopen.call_count, 2)

    @patch("demo.request.urlopen", return_value=BytesIO(b"not-json"))
    def test_invalid_response_does_not_print_raw_body(self, urlopen):
        with self.assertRaisesRegex(RuntimeError, "JSONDecodeError"):
            demo.send_card("cli_test", "secret", "ou_test", "A1")

    @patch("demo.request.urlopen")
    def test_missing_message_id_is_not_reported_as_success(self, urlopen):
        urlopen.side_effect = [
            response({"code": 0, "tenant_access_token": "t-test"}),
            response({"code": 0, "data": {}}),
        ]
        with self.assertRaisesRegex(RuntimeError, "确认是否已收到卡片"):
            demo.send_card("cli_test", "secret", "ou_test", "A1")


class CliTests(unittest.TestCase):
    @patch("demo.request.urlopen")
    def test_dry_run_needs_no_credentials_and_never_connects(self, urlopen):
        for card_id in ("A1", "A2"):
            out = StringIO()
            with redirect_stdout(out):
                self.assertEqual(demo.main(["--card-id", card_id, "--dry-run"]), 0)
            self.assertEqual(json.loads(out.getvalue())["schema"], "2.0")
        urlopen.assert_not_called()

    @patch("demo.request.urlopen")
    def test_invalid_recipient_is_rejected_before_network(self, urlopen):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as caught:
            demo.main(["--app-id", "cli_test", "--app-secret", "secret",
                       "--open-id", "oc_group", "--card-id", "A1"])
        self.assertEqual(caught.exception.code, 2)
        urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
