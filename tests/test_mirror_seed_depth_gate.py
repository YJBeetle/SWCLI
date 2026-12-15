"""Portable checks of Windows gate routing; no COM or daemon is contacted."""

from pathlib import Path
from runpy import run_path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from test_mirror_seed_depth import VALUES, wire
from swcli.mirror_seed_depth import OPERATION

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ci" / "verify-mirror-seed-depth.py"
MODULE = run_path(str(SCRIPT))
Gate = MODULE["MirrorSeedDepthGate"]


class MirrorSeedDepthGateTests(unittest.TestCase):
    def gate(self, route):
        gate = Gate.__new__(Gate)
        gate.route = route
        gate.endpoint = "127.0.0.1:18495"
        gate.session = "m15-gate-test"
        gate.request_timeout_seconds = 45
        gate.record = dict(events=[])
        gate.leases = {"d-ab12cd": "l-ab12cd34ef56"}
        gate.renew = Mock()
        gate.command = Mock(return_value=dict(document=dict(update_stamp=12)))
        gate.write = Mock(return_value=wire())
        gate.checkpoint = Mock()
        return gate

    def test_cli_gate_has_exact_mirror_depth_and_cas(self):
        gate = self.gate("cli")
        self.assertEqual(gate.invoke(OPERATION, VALUES, "d-ab12cd"), wire())
        gate.write.assert_called_once_with("feature", "set-mirror-seed-depth", VALUES["feature_id"],
            "--mirror", VALUES["mirror_id"], "--depth-mm", 6, "--if-update-stamp", 12,
            document="d-ab12cd", expected_error=None)

    def test_sdk_gate_really_uses_typed_method_not_cli(self):
        gate = self.gate("sdk")
        client = Mock()
        client.feature.set_mirror_seed_depth.return_value = NS(raw=dict(success=True, result=wire()))
        with patch.dict(Gate.invoke.__globals__, Client=Mock(return_value=client)):
            self.assertEqual(gate.invoke(OPERATION, VALUES, "d-ab12cd"), wire())
        client.feature.set_mirror_seed_depth.assert_called_once_with(**VALUES, document_id="d-ab12cd",
            expected_update_stamp=12, lease_id="l-ab12cd34ef56")
        gate.write.assert_not_called()

    def test_mcp_gate_preserves_negative_stamp_and_first_error(self):
        gate = self.gate("mcp")
        bridge = Mock()
        bridge.call.return_value = dict(success=False, error=dict(code="DocumentUpdateConflict", message="old stamp"))
        with patch.dict(Gate.invoke.__globals__, DaemonBridge=Mock(return_value=bridge)):
            gate.invoke(OPERATION, VALUES, "d-ab12cd", stamp=11, expected_error="DocumentUpdateConflict")
        bridge.call.assert_called_once_with("execute", dict(operation=OPERATION, parameters=VALUES,
            document_id="d-ab12cd", expected_update_stamp=11, lease_id="l-ab12cd34ef56"))
        gate.command.assert_not_called()
        gate.write.assert_not_called()
        self.assertEqual(gate.record["events"][0]["result"]["error"]["message"], "old stamp")

    def test_native_script_refuses_non_windows_without_loading_com(self):
        main = MODULE["main"]
        with patch.object(main.__globals__["sys"], "platform", "darwin"), self.assertRaises(SystemExit):
            main(["--route", "cli", "--source-head", "b" * 40])


if __name__ == "__main__":
    unittest.main()
