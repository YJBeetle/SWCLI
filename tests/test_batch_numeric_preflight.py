"""Z26 product checks: no CAD, no native receipts, all refusals before transport."""

from contextlib import ExitStack, redirect_stdout
from copy import deepcopy
from decimal import localcontext
import io
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from swcli.cli import main, translate_parameter_paths
from swcli.mcp import DaemonBridge, tool_definitions
from swcli.sdk import BatchStep, Client, check_batch, parse_batch_json, parse_batch_plan
from swcli.sdk.batch_check import MAX_BATCH_BYTES

CONTEXT = dict(document_id="d-aaaaaa", lease_id="l-aaaaaaaaaaaa", expected_update_stamp=1)


def model(operation="sketch.rectangle", parameters=None, depth=10):
    return [dict(operation=operation, parameters=parameters or dict(plane="front", width_mm=40, height_mm=30)),
            dict(operation="feature.extrude", parameters=dict(
                sketch_id={"$ref": dict(step=1, field="sketch.sketch_id")}, depth_mm=depth))]


def polygon(points=((0, 0), (10, 0), (10, 10), (0, 10))):
    return model("sketch.polygon", dict(plane="front", vertices_mm=[dict(x=x, y=y) for x, y in points]))


def capsule(x=0, y=0):
    return model("sketch.contour", dict(plane="front", start_mm=dict(x=x-10, y=y-5), segments=[
        dict(kind="line", end_mm=dict(x=x+10, y=y-5)),
        dict(kind="arc", end_mm=dict(x=x+10, y=y+5), center_mm=dict(x=x+10, y=y), direction="ccw"),
        dict(kind="line", end_mm=dict(x=x-10, y=y+5)),
        dict(kind="arc", end_mm=dict(x=x-10, y=y-5), center_mm=dict(x=x-10, y=y), direction="ccw"),
    ]))


def cli(raw, command="batch-check"):
    argv = [command, "-", "--json"]
    if command == "batch":
        argv += ["--document", CONTEXT["document_id"], "--lease", CONTEXT["lease_id"], "--if-update-stamp", "1"]
    with patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw))), redirect_stdout(io.StringIO()) as out:
        code = main(argv)
    return code, json.loads(out.getvalue())


def invalid_geometry():
    for field in ("width_mm", "height_mm", "depth_mm"):
        for value in (0, -1, True, "10", 1e-12, 2e-6, 1000000.001, 1e300, 10**400):
            plan = model()
            plan[1 if field == "depth_mm" else 0]["parameters"][field] = value
            yield f"{field}={value!r}", plan
    # Nondegenerate is stricter than just checking each dimension's interval.
    yield "tolerance-ambiguous-square", model(parameters=dict(plane="front", width_mm=3e-6, height_mm=3e-6))
    for x in (5e-324, -5e-324, 1000000.001, -1000000.001):
        yield f"polygon-coordinate={x}", polygon(((x, 0), (10, 0), (10, 10), (0, 10)))
    for shift in (999989, -999989):
        yield f"capsule-envelope={shift}", capsule(x=shift)
    for shift, arc in ((999985, 1), (-999985, 3)):
        plan = capsule(x=shift)
        plan[0]["parameters"]["segments"][arc]["center_mm"]["y"] = 1e-16
        yield f"capsule-rounded-radius={shift}", plan
    for axis in ("x", "y"):
        plan = capsule()
        plan[0]["parameters"]["segments"][1]["center_mm"][axis] = 5e-324
        yield "capsule-center-underflow-" + axis, plan
    yield "self-intersection", polygon(((0, 0), (10, 10), (0, 10), (10, 0)))
    yield "collinear", polygon(((0, 0), (10, 0), (20, 0)))
    yield "duplicate-close", polygon(((0, 0), (10, 0), (10, 10), (0, 0)))


class NumericPreflightTests(unittest.TestCase):
    def setUp(self):
        self.guards = ExitStack()
        self.addCleanup(self.guards.close)
        # Patch the native/transport boundary, not the code being tested.
        for target in ("socket.socket", "subprocess.Popen", "os.system",
                       "swcli.sdk.client.call_daemon", "swcli.sdk.client.Client._dispatch",
                       "swcli.cli.call_daemon", "swcli.cli.translate_parameter_paths",
                       "swcli.mcp.call_daemon", "swcli.mcp.DaemonManager.start", "swcli.mcp.DaemonManager.status"):
            self.guards.enter_context(patch(target, side_effect=AssertionError("forbidden: " + target)))
        self.bridge = DaemonBridge(session_id="z26-offline")
        self.client = Client(session_id="z26-offline")

    def assert_rejected(self, plan):
        before = deepcopy(plan)
        with self.assertRaises(ValueError):
            check_batch(parse_batch_plan(plan))
        code, report = cli(json.dumps(plan).encode())
        self.assertEqual(code, 2)
        self.assertEqual(report["error"]["type"], "InvalidBatch")
        self.assertFalse(report["executed"])
        self.assertFalse(report["live_state_checked"])
        self.assertNotIn("steps", report)
        self.assertNotIn("receipts", report)
        response = self.bridge.call("batch_check", dict(plan=plan))
        self.assertFalse(response["success"])
        self.assertFalse(response["outcome_unknown"])
        self.assertNotIn("result", response)
        # Reference executor shares the guard; never reaches dispatch or native.
        with self.assertRaises(ValueError):
            self.client.execute_batch(parse_batch_plan(plan), **CONTEXT)
        # Unlike batch-check, the execution CLI intentionally visits path
        # translation. Run the real translator; these plans contain no paths.
        with patch("swcli.cli.translate_parameter_paths", wraps=translate_parameter_paths):
            code, refused = cli(json.dumps(plan).encode(), "batch")
        self.assertEqual(code, 2)
        self.assertEqual(refused["error"]["type"], "InvalidBatch")
        self.assertEqual(refused["receipts"], [])
        self.assertEqual(plan, before)

    def test_geometric_refusals_all_entrypoints_and_executor(self):
        for name, plan in invalid_geometry():
            with self.subTest(name=name):
                self.assert_rejected(plan)

    def test_positive_boundaries_winding_and_unchanged_input(self):
        plans = [model(), polygon(), polygon(((0, 0), (0, 10), (10, 10), (10, 0))),
                 polygon(((0, 0), (10, 0), (10, 10), (5, 5), (0, 10))), capsule(),
                 capsule(x=999985), capsule(x=-999985), capsule(y=999995), capsule(y=-999995),
                 polygon(((999990, 0), (1e6, 0), (1e6, 10), (999990, 10))),
                 model(parameters=dict(plane="front", width_mm=1e6, height_mm=30)),
                 model(parameters=dict(plane="front", width_mm=1e-5, height_mm=1e-5)),
                 model(depth=1e6), model(depth=math.nextafter(2e-6, math.inf))]
        for plan in plans:
            with self.subTest(plan=plan):
                before = deepcopy(plan)
                checked = check_batch(parse_batch_plan(plan))
                self.assertEqual(cli(json.dumps(plan).encode()), (0, checked))
                self.assertEqual(self.bridge.call("batch_check", dict(plan=plan))["result"], checked)
                self.assertTrue(checked["offline"])
                self.assertFalse(checked["executed"])
                self.assertFalse(checked["live_state_checked"])
                self.assertNotIn("native_accepted", checked)
                self.assertNotIn("estimate", checked)
                self.assertEqual(before, plan)

    def test_original_float_tokens_are_rejected_before_rounding(self):
        template = json.dumps(model()).encode()
        for token in (b"1000000.00000000001", b"40.00000000000000001", b"1e-5000",
                      b"1e999", b"NaN", b"Infinity", b"-Infinity"):
            raw = template.replace(b'"width_mm": 40', b'"width_mm": ' + token)
            with self.subTest(token=token):
                with self.assertRaises(ValueError):
                    parse_batch_json(raw)
                self.assertEqual(cli(raw)[0], 2)
                self.assertEqual(cli(raw, "batch")[0], 2)
        raw = json.dumps(polygon()).encode().replace(b'"x": 0', b'"x": 1e-5000', 1)
        with self.assertRaises(ValueError):
            parse_batch_json(raw)
        self.assertEqual(cli(raw)[0], 2)

    def test_benign_tokens_bom_unicode_and_exact_integer_stamps(self):
        raw = json.dumps(model()).encode().replace(b'"width_mm": 40', b'"width_mm": 4.000e1')
        self.assertEqual(cli(b"\xef\xbb\xbf" + raw)[0], 0)
        self.assertEqual(check_batch(parse_batch_json(raw.decode())), check_batch(parse_batch_plan(model())))
        plan = model()
        plan[0]["expected_update_stamp"] = 2**53 + 1
        self.assertEqual(parse_batch_json(json.dumps(plan))[0].expected_update_stamp, 2**53 + 1)
        self.assertEqual(cli(json.dumps(plan).encode())[0], 0)
        plan = [dict(operation="document.property-add", parameters=dict(name="中文", value="50.000000000000001"))]
        self.assertEqual(cli(json.dumps(plan, ensure_ascii=False).encode())[0], 0)
        with localcontext() as context:
            context.prec = 2
            self.assertEqual(cli(raw)[0], 0)
            self.assertEqual(cli(json.dumps(capsule(x=999985)).encode())[0], 0)

    def test_decoded_values_cannot_recover_tokens_and_do_not_infer_units(self):
        raw = json.dumps(model()).replace('"width_mm": 40', '"width_mm": 1000000.00000000001')
        with self.assertRaises(ValueError):
            parse_batch_json(raw)
        decoded = json.loads(raw)
        self.assertEqual(decoded[0]["parameters"]["width_mm"], 1e6)
        self.assertTrue(check_batch(parse_batch_plan(decoded))["ok"])
        self.assertTrue(self.bridge.call("batch_check", dict(plan=decoded))["success"])
        # 0.01 mm is valid; there is no evidence it was intended to mean 0.01 m.
        self.assertTrue(check_batch(parse_batch_plan(model(depth=0.01)))["ok"])

    def test_strict_bytes_size_surrogates_duplicates_and_structure(self):
        raw = json.dumps(model()).encode()
        exact = raw + b" " * (MAX_BATCH_BYTES - len(raw))
        self.assertEqual(cli(exact)[0], 0)
        for value in (exact + b" ", b"\xff", b'[{"operation":"x","operation":"y"}]',
                      b'[{"operation":"document.property-add","parameters":{"name":"x","value":"\\ud800"}}]',
                      b"[" * 1500, b"{}", b"[]", b"true", b"null", json.dumps(model() * 129).encode()):
            with self.subTest(prefix=value[:50]):
                with self.assertRaises(ValueError):
                    parse_batch_json(value)
                self.assertEqual(cli(value)[0], 2)
        for value in (None, 12, {}, bytearray(raw)):
            with self.assertRaises(ValueError):
                parse_batch_json(value)

    def test_nonfinite_decoded_objects_and_cycles(self):
        for value in (float("nan"), float("inf"), -float("inf")):
            plan = model(depth=value)
            with self.assertRaises(ValueError):
                check_batch(parse_batch_plan(plan))
            self.assertFalse(self.bridge.call("batch_check", dict(plan=plan))["success"])
            with self.assertRaises(ValueError):
                self.client.execute_batch(parse_batch_plan(plan), **CONTEXT)
        params = {}
        params["cycle"] = params
        with self.assertRaises(ValueError):
            check_batch([BatchStep("document.property-add", params)])

    def test_unsupported_parameters_and_bindings_stay_closed(self):
        for mutate in (lambda p: p[0]["parameters"].update(unit="m"),
                       lambda p: p[0]["parameters"].update(plane="top"),
                       lambda p: p[1]["parameters"].update(reverse=True),
                       lambda p: p[1]["parameters"].update(merge=False),
                       lambda p: p[1]["parameters"]["sketch_id"]["$ref"].update(step=True),
                       lambda p: p[1]["parameters"]["sketch_id"]["$ref"].update(step=2),
                       lambda p: p[1]["parameters"]["sketch_id"]["$ref"].update(field="sketch.name"),
                       lambda p: p[1].update(expected_update_stamp=1)):
            plan = model()
            mutate(plan)
            self.assert_rejected(plan)
        for operation in ("sketch.circle", "feature.two-hole-plate", "feature.sweep"):
            plan = model()
            plan[0]["operation"] = operation
            self.assert_rejected(plan)

    def test_mcp_remains_inline_and_discloses_token_boundary(self):
        tool = next(t for t in tool_definitions() if t["name"] == "batch_check")
        self.assertIn("original JSON token", tool["description"])
        self.assertFalse(self.bridge.call("batch_check", dict(plan="file.json"))["success"])
        self.assertFalse(self.bridge.call("batch_check", dict(plan=model(), unit="m"))["success"])

    def test_cli_file_and_pure_sdk_do_not_create_clients_or_identifiers(self):
        with patch("swcli.sdk.client.Client.__init__", side_effect=AssertionError("client")), \
                patch("uuid.uuid4", side_effect=AssertionError("identifier")):
            checked = check_batch(parse_batch_json(json.dumps(model())))
            self.assertTrue(checked["ok"])
            with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as out:
                path = Path(tmp) / "离线计划.json"
                path.write_text(json.dumps(model()), encoding="utf-8-sig")
                self.assertEqual(main(["batch-check", str(path), "--json"]), 0)
                self.assertEqual(json.loads(out.getvalue()), checked)


if __name__ == "__main__":
    unittest.main()
