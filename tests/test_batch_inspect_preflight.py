"""The documented feature reference must check offline across all three frontends."""

from contextlib import ExitStack, redirect_stdout
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from swcli.cli import main
from swcli.mcp import DaemonBridge
from swcli.sdk import check_batch, parse_batch_plan


def documented_plan():
    page = Path(__file__).resolve().parents[1] / "docs/design/batch-check.md"
    return json.loads(page.read_text(encoding="utf-8").split("```json\n", 1)[1].split("```", 1)[0])


def cli(plan, *, as_json=True):
    raw = io.TextIOWrapper(io.BytesIO(json.dumps(plan).encode("utf-8")))
    with patch.object(sys, "stdin", raw), redirect_stdout(io.StringIO()) as output:
        status = main(["batch-check", "-", *(["--json"] if as_json else [])])
    return status, json.loads(output.getvalue()) if as_json else output.getvalue()


class InspectPreflightTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {}, clear=True))
        for target in ("socket.socket", "subprocess.Popen", "swcli.sdk.client.Client.__init__",
                       "swcli.sdk.client.call_daemon", "swcli.cli.call_daemon", "swcli.mcp.call_daemon",
                       "swcli.cli.translate_parameter_paths"):
            forbidden = stack.enter_context(patch(target, side_effect=AssertionError(target)))
            self.addCleanup(forbidden.assert_not_called)
        manager = stack.enter_context(patch("swcli.mcp.DaemonManager")).return_value
        self.addCleanup(lambda: self.assertEqual(manager.mock_calls, []))
        self.bridge = DaemonBridge()
        self.plan = documented_plan()

    def test_four_steps_share_the_same_offline_report(self):
        before = deepcopy(self.plan)
        expected = dict(action="batch.check", ok=True, offline=True, executed=False,
                        live_state_checked=False, step_count=4, steps=[
            dict(step=1, operation="sketch.rectangle", stamp_source="initial", bindings=[]),
            dict(step=2, operation="feature.extrude", stamp_source="previous", bindings=[
                dict(parameter="sketch_id", step=1, field="sketch.sketch_id")]),
            dict(step=3, operation="feature.inspect", stamp_source="previous", bindings=[
                dict(parameter="feature_id", step=2, field="feature.feature_id")]),
            dict(step=4, operation="document.save", stamp_source="previous", bindings=[]),
        ])
        self.assertEqual(check_batch(parse_batch_plan(self.plan)), expected)
        self.assertEqual(cli(self.plan), (0, expected))
        status, summary = cli(self.plan, as_json=False)
        self.assertEqual(status, 0)
        self.assertIn("feature_id <- step 2 feature.feature_id", summary)
        self.assertNotIn("f-000000", summary)
        reply = self.bridge.call("batch_check", {"plan": self.plan})
        self.assertTrue(reply["success"])
        self.assertEqual(reply["result"], expected)
        self.assertEqual(self.plan, before)

    def assert_refused(self, plan):
        with self.assertRaises(ValueError):
            check_batch(parse_batch_plan(plan))
        status, error = cli(plan)
        self.assertEqual((status, error["error"]["type"]), (2, "InvalidBatch"))
        self.assertIs(error["executed"], False)
        self.assertIs(error["live_state_checked"], False)
        reply = self.bridge.call("batch_check", {"plan": plan})
        self.assertIs(reply["success"], False)
        self.assertIs(reply["outcome_unknown"], False)

    def test_only_the_immediately_preceding_boss_can_be_inspected(self):
        for binding in ("f-abc123", {"$ref": {"step": 1, "field": "sketch.sketch_id"}},
                        {"$ref": {"step": 2, "field": "feature.name"}},
                        {"$ref": {"step": 2, "field": "feature.feature_id.extra"}},
                        {"$ref": {"step": 2, "field": "feature.feature_id"}, "default": "f-abc123"},
                        *({"$ref": {"step": n, "field": "feature.feature_id"}} for n in (1, 2.0, 3, 4))):
            with self.subTest(binding=binding):
                plan = deepcopy(self.plan)
                plan[2]["parameters"]["feature_id"] = binding
                self.assert_refused(plan)

    def test_inspection_must_use_the_chained_stamp_and_stay_read_only(self):
        for change in (dict(expected_update_stamp=0), dict(operation="feature.set-depth")):
            with self.subTest(change=change):
                plan = deepcopy(self.plan)
                plan[2].update(change)
                self.assert_refused(plan)
        self.assert_refused(self.plan[:2] + [self.plan[3], self.plan[2]])
