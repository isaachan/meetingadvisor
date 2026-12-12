"""Independent direct model protocol and durable bounded dialogue context."""

import json
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import error, request

from bot.model import DirectModel, ModelUnavailable, validate_intent
from bot.runtime import DialogueStore, ExpiredAction


class ContextTests(unittest.TestCase):
    def test_background_card_refresh_cannot_replace_a_newer_navigation_snapshot(self):
        store = DialogueStore(clock=lambda: 100)
        self.addCleanup(store.close)
        store.enqueue("one", "scope", "actor", "msg", "text", {})
        previous = {"items": [{"id": "meeting-one", "allowed": ["join"]}]}
        store.set_snapshot("scope", 0, previous)
        # User opens the home while a background source-card query is in flight.
        current = {"items": []}
        store.set_snapshot("scope", 0, current)
        refreshed = {"items": [{"id": "meeting-one", "allowed": ["end"]}]}
        self.assertFalse(store.set_snapshot("scope", 0, refreshed, expected_snapshot=previous))
        self.assertEqual(store.context("scope")[1], current)
        self.assertTrue(store.set_snapshot("scope", 0, refreshed, expected_snapshot=current))

    def test_recent_history_persists_but_expires_and_is_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private" / "bot.sqlite3"
            now = [100]
            store = DialogueStore(
                path, clock=lambda: now[0], max_turns=2, max_context_bytes=100
            )
            store.enqueue("one", "scope", "actor", "msg", "text", {})
            for number in range(3):
                store.finish_turn("scope", 0, str(number), "reply")
            self.assertEqual(len(store.context("scope")[0]), 4)
            store.close()
            store = DialogueStore(path, clock=lambda: now[0])
            self.addCleanup(store.close)
            self.assertEqual(len(store.context("scope")[0]), 6)
            now[0] = 7301
            self.assertEqual(store.context("scope")[0], [])

    def test_card_actions_remain_valid_for_two_hours(self):
        now = [100]
        store = DialogueStore(clock=lambda: now[0])
        self.addCleanup(store.close)
        view = {
            "items": [
                {
                    "actions": [
                        {
                            "action": "join",
                            "label": "上线",
                            "arguments": {"meeting_no": "123456789"},
                        }
                    ]
                }
            ]
        }
        card_id = store.save_card("scope", "actor", view)
        token = view["items"][0]["actions"][0]["value"]["token"]
        now[0] = 100 + 7200
        self.assertTrue(store.accept_button("actor", card_id, token, "event-one"))
        now[0] = 100 + 7201
        with self.assertRaises(ExpiredAction):
            store.accept_button("actor", card_id, token, "event-two")

    def test_interrupted_tasks_recover_and_sending_is_uncertain(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private" / "bot.sqlite3"
            store = DialogueStore(path)
            store.enqueue("one", "a", "actor", "msg", "text", {})
            store.claim()
            store.enqueue("two", "b", "other", "msg2", "text", {})
            store.claim()
            store.task_state("two", "sending")
            store.close()
            store = DialogueStore(path)
            self.addCleanup(store.close)
            self.assertEqual(store.claim()["task_id"], "one")
            self.assertEqual(
                store.db.execute(
                    "SELECT state FROM tasks WHERE task_id='two'"
                ).fetchone()[0],
                "uncertain",
            )

    def test_same_dialogue_serialized_other_users_continue(self):
        store = DialogueStore()
        self.addCleanup(store.close)
        store.enqueue("one", "a", "actor", "m", "text", {})
        store.enqueue("two", "a", "actor", "n", "text", {})
        store.enqueue("three", "b", "other", "o", "text", {})
        self.assertEqual(store.claim()["task_id"], "one")
        self.assertEqual(store.claim()["task_id"], "three")
        self.assertIsNone(store.claim())


class DirectModelTests(unittest.TestCase):
    def test_direct_http_request_uses_own_prompt_and_one_bounded_route(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                seen.append(
                    json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                )
                body = json.dumps(
                    {
                        "choices": [
                            {
                                "message": {
                                    "tool_calls": [
                                        {
                                            "function": {
                                                "name": "route_bot",
                                                "arguments": json.dumps(
                                                    {
                                                        "action": "meetings",
                                                        "reply": "**查看会议**",
                                                    }
                                                ),
                                            }
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            model = DirectModel(
                f"http://127.0.0.1:{server.server_port}/v1",
                "test-model",
                "secret",
                opener=request.build_opener(request.ProxyHandler({})),
            )
            result = model.plan("下午有什么会", [], {}, now="2026-11-30T12:00:00+08:00")
            self.assertEqual(result.action, "meetings")
            self.assertEqual(seen[0]["tools"][0]["function"]["name"], "route_bot")
            self.assertIn("唯一职责", seen[0]["messages"][0]["content"])
            self.assertNotIn("secret", json.dumps(seen[0]))
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_rejects_unknown_actions_parameters_and_explanation_topics(self):
        for value in (
            {"action": "shell", "reply": "x"},
            {"action": "join", "reply": "x", "owner": "someone"},
            {"action": "explain", "reply": "x", "topic": "coding"},
            {"action": "meetings", "reply": "x", "start_after": "yesterday"},
        ):
            with self.assertRaises(ModelUnavailable) as caught:
                validate_intent(value)
            self.assertEqual(caught.exception.reason, "invalid_response")

    def _model_against(self, status, body=b"{}"):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return DirectModel(
            f"http://127.0.0.1:{server.server_port}/v1",
            "test-model",
            "secret",
            opener=request.build_opener(request.ProxyHandler({})),
        )

    def test_5xx_is_a_transient_http_failure_with_status(self):
        model = self._model_against(503)
        with self.assertRaises(ModelUnavailable) as caught:
            model.plan("hi", [], {}, now="2026-11-30T12:00:00+08:00")
        exc = caught.exception
        self.assertEqual((exc.reason, exc.status, exc.transient), ("http", 503, True))

    def test_4xx_configuration_error_is_not_transient(self):
        model = self._model_against(401)
        with self.assertRaises(ModelUnavailable) as caught:
            model.plan("hi", [], {}, now="2026-11-30T12:00:00+08:00")
        exc = caught.exception
        self.assertEqual((exc.reason, exc.status, exc.transient), ("http", 401, False))

    def test_timeout_is_reported_as_a_transient_timeout(self):
        class TimeoutOpener:
            def open(self, req, *, timeout):
                raise error.URLError(TimeoutError())

        model = DirectModel(
            "http://127.0.0.1:1/v1", "test-model", "secret", opener=TimeoutOpener()
        )
        with self.assertRaises(ModelUnavailable) as caught:
            model.plan("hi", [], {}, now="2026-11-30T12:00:00+08:00")
        exc = caught.exception
        self.assertEqual((exc.reason, exc.transient), ("timeout", True))

    def test_non_json_body_is_an_invalid_response(self):
        model = self._model_against(200, b"not json")
        with self.assertRaises(ModelUnavailable) as caught:
            model.plan("hi", [], {}, now="2026-11-30T12:00:00+08:00")
        exc = caught.exception
        self.assertEqual((exc.reason, exc.transient), ("invalid_response", False))
