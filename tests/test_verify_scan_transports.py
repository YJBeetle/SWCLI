"""Portable tests for the transport verifier. No CAD or daemon is contacted."""
import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from swcli.cli import build_parser, _typed_operation

PATH = Path(__file__).resolve().parents[1] / "scripts/ci/verify_scan_transports.py"
SPEC = importlib.util.spec_from_file_location("verify_scan_transports", PATH)
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)


class ScanTransportTests(unittest.TestCase):
    def setUp(self):
        self.context = dict(document_id="d-abc234", expected_update_stamp=12)
        self.params = dict(
            part_document_id="d-abc235", part_update_stamp=11,
            moving_part_document_id="d-abc236", moving_part_update_stamp=10,
            fixed_component="固定件-1", moving_component="转子-2",
            angles_deg=[0, 1], driver_gear=dict(teeth=20, axis=[1, 0, 0], pivot_mm=[0, 0, 0], phase_deg=0),
            follower_gear=dict(teeth=30, axis=[0, 1, 0], pivot_mm=[0, 0, 0], phase_deg=0),
            follower_offset_mm=1.2, observe_distance=True, interference_details=True)

    def test_cli_arguments_round_trip(self):
        args = build_parser().parse_args(gate.cli_arguments(self.params, self.context))
        self.assertEqual(_typed_operation(args), (gate.OP, self.params, True, "d-abc234", 12, None))

    def test_isolated_bootstrap_uses_this_checkout(self):
        proc = subprocess.run([*gate.prefix(), "assembly", "scan-solids", "--help"],
                              capture_output=True, timeout=30, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(b"--follower-gear", proc.stdout)
        self.assertIn(b"--observe-distance", proc.stdout)

    def test_equivalence_rejects_shape_and_boolean_changes(self):
        self.assertTrue(gate.equivalent({"x": [1., 2.]}, {"x": [1., 2. + 1e-10]}))
        for a, b in ((True, 1), ([1], [1, 2]), ({"a": 1}, {"b": 1}),
                     (float("nan"), float("nan")), (1., 1.01)):
            self.assertFalse(gate.equivalent(a, b))

    def test_stale_cli_failure_has_no_session(self):
        result = dict(action=gate.OP, ok=False, error=dict(type="DocumentUpdateConflict", message="changed"))
        gate.check_result(result, self.params, self.context, "reader", "id", rejected=True)
        with self.assertRaises(ValueError):
            gate.check_result(dict(result, samples=[]), self.params, self.context, "reader", "id", rejected=True)

    def test_invalid_preconditions_do_not_launch_clients(self):
        for endpoint in ("localhost:1234", "127.0.0.1:0", "127.0.0.1:65536", "10.0.0.1:1234"):
            record = {}
            with patch.object(gate, "run_cli") as cli, self.assertRaises(ValueError):
                gate.verify(endpoint, "reader", self.params, self.context, record)
            cli.assert_not_called()
            self.assertFalse(record["success"])
            self.assertEqual(record["first_error"]["type"], "ValueError")

    def test_transport_sequence_and_comparison(self):
        # Stub the native result validator here to exercise orchestration only.
        def cli(endpoint, session, params, ctx, rid, event):
            rejected = ctx["expected_update_stamp"] != 12
            event["exit_code"] = int(rejected)
            result = dict(action=gate.OP, ok=not rejected, request_id=rid)
            if rejected:
                result["error"] = dict(type="DocumentUpdateConflict", message="changed")
            else:
                result["samples"] = [dict(angle_deg=0, overlap_mm3=1)]
                if params.get("observe_distance"):
                    result.update(observe_distance=True, distance_observations=[dict(state="overlap")])
            return result

        class FakeStdio:
            def __init__(self, endpoint, session, event):
                self.event = event

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.event["exit_code"] = 0

            def send(self, message):
                pass

            def request(self, method, params, ident):
                if method == "initialize":
                    return dict(serverInfo=dict(name="swcli"))
                if method == "tools/list":
                    return dict(tools=[dict(name="execute")])
                args = params["arguments"]
                payload = cli("", "", args["parameters"], args, args["request_id"], {})
                rid = payload.pop("request_id")
                if payload["ok"]:
                    return dict(structuredContent=dict(request_id=rid, success=True, result=payload))
                return dict(isError=True, structuredContent=dict(request_id=rid, success=False,
                            error=dict(code="DocumentUpdateConflict", message="changed")))

        with patch.object(gate, "run_cli", side_effect=cli), patch.object(gate, "Stdio", FakeStdio), \
             patch.object(gate, "check_result"), patch.object(gate, "check_wire"):
            record = gate.verify("127.0.0.1:1234", "reader", self.params, self.context, {})
        self.assertTrue(record["success"])
        self.assertEqual(len(record["comparisons"]), 4)
        self.assertEqual(len(record["events"]), 7)

    def test_failure_retains_first_error_and_does_not_continue(self):
        record = {}
        with patch.object(gate, "run_cli", side_effect=RuntimeError("failed")) as cli:
            with self.assertRaisesRegex(RuntimeError, "failed"):
                gate.verify("127.0.0.1:1234", "reader", self.params, self.context, record)
        cli.assert_called_once()
        self.assertEqual(record["first_error"], dict(type="RuntimeError", message="failed"))
        self.assertFalse(record["success"])


if __name__ == "__main__":
    unittest.main()
