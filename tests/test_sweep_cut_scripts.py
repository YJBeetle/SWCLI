"""Portable tests of S14 Windows scripts; no daemon, network or CAD is used."""
from copy import deepcopy
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from swcli import sweep_cut
from test_sweep_cut import blocked, CONTEXT, PARAMETERS

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "scripts/ci" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ScriptTests(unittest.TestCase):
    def test_contract_mode_is_blocked_exit_two_without_native_import(self):
        run = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/ci/verify-sweep-cut-public.py")],
                             capture_output=True, text=True, timeout=20)
        self.assertEqual(run.returncode, 2, run.stderr)
        result = json.loads(run.stdout)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertFalse(result["native_acceptance_established"])
        self.assertEqual(result["code"], "SweepCutNativeContractUnverified")

    def test_changed_gate_does_not_implicitly_unlock_refusal_script(self):
        script = load("verify-sweep-cut-public")
        with patch.object(script, "require_native_contract", return_value={}):
            with self.assertRaisesRegex(RuntimeError, "gate changed"):
                script.local_gate()

    def test_false_or_unknown_refusals_rejected(self):
        script = load("verify-sweep-cut-public")
        wire = dict(success=False, result=blocked(), request_id="test-request",
                    error={"code": "SweepCutNativeContractUnverified"})
        for value in ({"success": False}, dict(wire, success=True), dict(wire, request_id=""),
                      dict(wire, error={"code": "WorkerTimeout"}), dict(wire, replayed=True),
                      dict(wire, result=dict(blocked(), ok=True)),
                      dict(wire, result=dict(blocked(), mutation=dict(attempted=True, creation_returned=False, may_have_changed=True)))):
            with self.subTest(value=value), self.assertRaises((ValueError, RuntimeError)):
                script.check_refusal(value)

    def test_retired_refusal_cannot_dispatch_writes(self):
        script = load("verify-sweep-cut-public")
        for surface in ("CLI", "SDK", "MCP"):
            argv = ["verify", "--mode", "public-refusal", "--surface", surface]
            with self.subTest(surface=surface), patch.object(sys, "argv", argv), \
                    patch("swcli.sdk.Client") as client, patch("subprocess.run") as run, \
                    patch("swcli.mcp.DaemonBridge") as bridge, patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(script.main(), 1)
                client.assert_not_called()
                run.assert_not_called()
                bridge.assert_not_called()

    def test_real_cli_emits_result_not_envelope_and_error_exit(self):
        from contextlib import redirect_stdout
        from swcli.cli import main
        stream = io.StringIO()
        with patch("swcli.cli.call_daemon", return_value=dict(success=False, result=blocked(), request_id="test-request", error={"code": "SweepCutNativeContractUnverified"})), redirect_stdout(stream):
            code = main(["feature", "sweep-cut", *PARAMETERS.values(), "--document", CONTEXT["document_id"],
                         "--if-update-stamp", "7", "--lease", CONTEXT["lease_id"], "--json"])
        self.assertEqual(code, 1)
        payload = json.loads(stream.getvalue())
        self.assertEqual(payload["action"], sweep_cut.OPERATION)
        self.assertEqual(payload["error"]["type"], "SweepCutNativeContractUnverified")

    def test_refusal_snapshot_only_accepts_consistent_near_zero_noise(self):
        same = load("verify-sweep-cut-public").same_snapshot
        center = dict(x=0.0, y=5.514537417020185e-16, z=5.0)
        before = dict(inspection=dict(stamp=148), measurement=dict(
            metrics=dict(solid_body_count=1, centroid_mm=center, volume_mm3=12000.0),
            bodies=[dict(centroid_mm=dict(center))]))
        after = deepcopy(before)
        after["measurement"]["metrics"]["centroid_mm"]["y"] = 6.286572655403011e-16
        self.assertFalse(same(before, after))
        after["measurement"]["bodies"][0]["centroid_mm"]["y"] = 6.286572655403011e-16
        saved = deepcopy(after)
        self.assertTrue(same(before, after))
        self.assertEqual(after, saved)
        self.assertFalse(same(before, dict(after, inspection=dict(stamp=149))))
        for axis, value in (("x", 1e-9), ("y", 1e-10), ("z", 5.000000000000001)):
            changed = deepcopy(after)
            for item in (changed["measurement"]["metrics"], changed["measurement"]["bodies"][0]):
                item["centroid_mm"][axis] = value
            self.assertFalse(same(before, changed))
        after["measurement"]["metrics"]["volume_mm3"] += 1e-10
        self.assertFalse(same(before, after))

    def test_tlb_probe_requests_only_declared_members(self):
        script = load("inspect-sweep-cut-tlb")
        self.assertEqual(script.ENUMS["swFeatureNameID_e"], {"swFmSweepCut"})
        self.assertNotIn("Merge", script.MEMBERS["ISweepFeatureData"])
        self.assertIn("IsBossFeature", script.MEMBERS["ISweepFeatureData"])
        self.assertIn("FeatureScope", script.MEMBERS["ISweepFeatureData"])
        self.assertNotIn("swFmSweep", str(script.ENUMS).replace("swFmSweepCut", ""))


if __name__ == "__main__":
    unittest.main()
