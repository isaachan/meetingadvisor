"""Routing acceptance table of the disposable Bot LLM probe (no network)."""
import contextlib
import importlib.util
import io
import os
import unittest
from pathlib import Path
from unittest import mock

from bot.model import Intent, ModelUnavailable

SPEC = importlib.util.spec_from_file_location(
    "probe_bot_llm", Path(__file__).with_name("probe-bot-llm.py"))
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


class ScriptedModel:
    def __init__(self, actions):
        self.actions = list(actions)
        self.calls = []

    def plan(self, text, history, snapshot, **kwargs):
        self.calls.append((text, history, snapshot))
        action = self.actions.pop(0)
        if isinstance(action, Exception):
            raise action
        return Intent(action)


def run(actions, cases=probe.ROUTING_CASES):
    lines = []
    model = ScriptedModel(actions)
    code = probe.run_routing(model, probe.DiagnosticOpener(), cases, out=lines.append)
    return code, lines, model


class RoutingTableTests(unittest.TestCase):
    def test_table_covers_plain_explicit_switch_and_ambiguous_phrases(self):
        cases = probe.ROUTING_CASES
        expects = {case["expect"] for case in cases if case["strict"]}
        self.assertTrue({"join", "supervisor_join", "supervisor_status", "supervisor_end",
                         "end", "meetings"} <= expects)
        self.assertEqual(len({case["text"] for case in cases}), len(cases))
        switched = [case for case in cases if case.get("history")]
        self.assertEqual({(case["history"] is probe.SUPERVISOR_CONTEXT, case["expect"])
                          for case in switched},
                         {(True, "join"), (False, "supervisor_join")})
        snapshot_case = next(case for case in cases if case.get("snapshot"))
        self.assertEqual((snapshot_case["expect"], snapshot_case["strict"]), ("join", True))
        self.assertEqual(len([case for case in cases if not case["strict"]]), 5)
        titled = next(case for case in cases if "Supervisor 复盘会" in case["text"])
        self.assertEqual((titled["expect"], titled["strict"]), ("join", True))

    def test_verdicts_separate_strict_failures_from_ambiguous_deviations(self):
        strict = {"text": "x", "expect": "join", "strict": True}
        ambiguous = {"text": "y", "expect": "join", "strict": False}
        self.assertEqual(probe.evaluate(strict, "join"), "PASS")
        self.assertEqual(probe.evaluate(strict, "supervisor_join"), "FAIL")
        self.assertEqual(probe.evaluate(ambiguous, "supervisor_join"), "REVIEW")

    def test_all_expected_actions_pass(self):
        code, lines, model = run(case["expect"] for case in probe.ROUTING_CASES)
        self.assertEqual(code, 0)
        self.assertEqual(len(model.calls), len(probe.ROUTING_CASES))
        self.assertEqual(sum(line.startswith(("FAIL", "REVIEW")) for line in lines), 0)

    def test_strict_mismatch_fails_and_ambiguous_mismatch_needs_review(self):
        actions = [case["expect"] for case in probe.ROUTING_CASES]
        actions[0] = "supervisor_join"
        code, lines, _ = run(actions)
        self.assertEqual(code, 1)
        self.assertEqual(sum(line.startswith("FAIL") for line in lines), 1)
        actions = [case["expect"] for case in probe.ROUTING_CASES]
        actions[-1] = "supervisor_join"
        code, lines, _ = run(actions)
        self.assertEqual(code, 3)
        self.assertEqual(sum(line.startswith("REVIEW") for line in lines), 1)

    def test_model_failure_is_reported_as_failure(self):
        actions = [case["expect"] for case in probe.ROUTING_CASES]
        actions[2] = ModelUnavailable("down")
        code, lines, _ = run(actions)
        self.assertEqual(code, 1)
        self.assertIn("<unavailable>", "".join(lines))

    def test_history_and_snapshot_reach_the_model_unchanged(self):
        case = {"text": "上线 987654321", "history": probe.SUPERVISOR_CONTEXT,
                "snapshot": probe.SUPERVISOR_SNAPSHOT, "expect": "join", "strict": True}
        _, _, model = run(["join"], [case])
        self.assertEqual(model.calls, [("上线 987654321", probe.SUPERVISOR_CONTEXT,
                                        probe.SUPERVISOR_SNAPSHOT)])
        self.assertEqual(probe.SUPERVISOR_SNAPSHOT["items"][0]["allowed"], ["supervisor_join"])

    def test_missing_credentials_fail_fast_without_requests(self):
        env = {name: "" for name in ("BOT_LLM_BASE_URL", "BOT_LLM_MODEL", "BOT_LLM_API_KEY")}
        for argv in ([], ["--routing"]):
            with mock.patch.dict(os.environ, env), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(probe.main(argv), 2)


if __name__ == "__main__":
    unittest.main()
