"""Pure plan checks must not open a transport, create lease data or simulate execution."""

import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from swcli.cli import main
from swcli.sdk import BatchStep, check_batch, parse_batch_plan
from swcli.sdk.batch_check import MAX_BATCH_BYTES

MODEL = [
    dict(operation="sketch.rectangle", parameters=dict(plane="front", width_mm=40, height_mm=30)),
    dict(operation="feature.extrude", parameters=dict(
        sketch_id={"$ref": dict(step=1, field="sketch.sketch_id")}, depth_mm=10)),
    dict(operation="document.save"),
]
PROPERTIES = [
    dict(operation="document.property-add", parameters=dict(name="A", value="private text")),
    dict(operation="document.property-set", expected_update_stamp=0, parameters=dict(
        name="B", expected_value="old", value={"$ref": dict(step=1, field="property.evaluated_value")})),
    dict(operation="document.save"),
]


class BatchCheckTests(unittest.TestCase):
    def setUp(self):
        for target in ("socket.socket", "subprocess.Popen", "swcli.cli.translate_parameter_paths",
                       "swcli.sdk.client.Client.__init__", "swcli.sdk.client.call_daemon",
                       "swcli.cli.call_daemon", "uuid.uuid4"):
            guard = patch(target, side_effect=AssertionError(target))
            guard.start()
            self.addCleanup(guard.stop)

    def command(self, plan, *, options=(), as_json=True):
        raw = plan if isinstance(plan, bytes) else json.dumps(plan).encode()
        with patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw))), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            status = main([*options, "batch-check", "-", *(["--json"] if as_json else [])])
        return status, json.loads(output.getvalue()) if as_json else output.getvalue()

    def test_model_summary(self):
        before = deepcopy(MODEL)
        result = check_batch(parse_batch_plan(MODEL))
        self.assertEqual(MODEL, before)
        self.assertEqual(result, dict(
            action="batch.check", ok=True, offline=True, executed=False, live_state_checked=False, step_count=3,
            steps=[
                dict(step=1, operation="sketch.rectangle", stamp_source="initial", bindings=[]),
                dict(step=2, operation="feature.extrude", stamp_source="previous", bindings=[
                    dict(parameter="sketch_id", step=1, field="sketch.sketch_id")]),
                dict(step=3, operation="document.save", stamp_source="previous", bindings=[]),
            ]))
        self.assertEqual(self.command(MODEL, options=["--endpoint", "invalid"]), (0, result))
        code, text = self.command(MODEL[:2], as_json=False)
        self.assertEqual(code, 0)
        self.assertIn("No requests sent", text)
        self.assertIn("sketch_id <- step 1 sketch.sketch_id", text)
        self.assertNotIn("s-000000", text)

    def test_properties_file_and_sdk(self):
        result = check_batch([BatchStep(**s) for s in PROPERTIES])
        self.assertEqual(result["steps"][1]["bindings"],
                         [dict(parameter="value", step=1, field="property.evaluated_value")])
        self.assertEqual(result["steps"][1]["stamp_source"], "explicit")
        self.assertNotIn("private text", json.dumps(result))
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as output:
            path = Path(tmp) / "计划.json"
            path.write_text(json.dumps(PROPERTIES), encoding="utf-8-sig")
            self.assertEqual(main(["batch-check", str(path), "--json"]), 0)
            self.assertEqual(json.loads(output.getvalue()), result)
        self.assertEqual(check_batch([BatchStep("document.property-add", {"name": "A", "value": "a"})]
                                     * 256)["step_count"], 256)

    def test_reference_and_schema_refusals(self):
        invalid = [MODEL[:1], MODEL[1:], MODEL + MODEL[-1:], MODEL[:1] + PROPERTIES,
                   [dict(operation="document.inspect")], [dict(operation="batch")]]
        for key, value in (("plane", "top"), ("width_mm", 0), ("height_mm", True), ("extra", 4)):
            plan = deepcopy(MODEL)
            plan[0]["parameters"][key] = value
            invalid.append(plan)
        for value in ("s-123456", {"$ref": {"step": True, "field": "sketch.sketch_id"}},
                      {"$ref": {"step": 2, "field": "sketch.sketch_id"}},
                      {"$ref": {"step": 1, "field": "property.evaluated_value"}}):
            plan = deepcopy(MODEL)
            plan[1]["parameters"]["sketch_id"] = value
            invalid.append(plan)
        invalid.append([MODEL[0], dict(MODEL[1], expected_update_stamp=3)])
        for parameter in (dict(configuration="B"), dict(expected_value=None),
                          dict(value={"$ref": {"step": 2, "field": "property.evaluated_value"}}),
                          dict(value={"$ref": {"step": 1, "field": "sketch.sketch_id"}})):
            plan = deepcopy(PROPERTIES)
            plan[1]["parameters"].update(parameter)
            invalid.append(plan)
        for plan in invalid:
            with self.subTest(plan=plan):
                with self.assertRaises(ValueError):
                    check_batch(parse_batch_plan(plan))
                code, response = self.command(plan)
                self.assertEqual(code, 2)
                self.assertIs(response["executed"], False)
                self.assertIs(response["live_state_checked"], False)
                self.assertNotIn("receipts", response)

    def test_strict_input_and_limits(self):
        for raw in [b'[{"operation":"document.save","operation":"document.save"}]',
                    b'[{"operation":"document.save","expected_update_stamp":null}]',
                    b'[{"operation":"document.save","lease_id":"secret"}]',
                    b'[{"operation":"document.save","expected_update_stamp":1e999}]',
                    b'[{"operation":"document.save","parameters":{"path":"never"}}]',
                    b' ' * (MAX_BATCH_BYTES + 1), b'\xff', b'{}', [], MODEL[:1] * 257]:
            self.assertEqual(self.command(raw)[0], 2)
        self.assertEqual(self.command(MODEL, options=["--request-id", "unused"])[0], 2)
        for bad in [[], [object()], [BatchStep("document.save", expected_update_stamp=False)],
                    [BatchStep("document.property-add", {"name": "P", "value": "x"*MAX_BATCH_BYTES})],
                    [BatchStep("document.property-add", {"name": "P", "value": float("nan")})]]:
            with self.assertRaises(ValueError):
                check_batch(bad)
