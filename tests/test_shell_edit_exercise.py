"""Portable checks for the explicit Windows exercise; never connect to a host."""

from pathlib import Path
import runpy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_shell_edit_contract import success, CONTEXT, PARAMS, TOKEN
from swcli import shell_edit as contract

MODULE = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/ci/verify-shell-edit-public.py"))
Exercise = MODULE["ShellEditSmoke"]


class ShellEditExerciseTests(unittest.TestCase):
    def fixture(self):
        smoke = Exercise.__new__(Exercise)
        smoke.endpoint = "127.0.0.1:18495"
        smoke.session = "test-no-network"
        smoke.request_timeout_seconds = 120
        smoke.record = {"events": []}
        smoke.renew = Mock(return_value=CONTEXT["lease_id"])
        smoke.checkpoint = Mock()
        return smoke

    def test_cli_route_validates_native_result(self):
        smoke = self.fixture()
        smoke.write = Mock(return_value=success())
        self.assertEqual(smoke.route("cli", contract.EDIT, PARAMS, CONTEXT["document_id"], 12), success())
        smoke.write.assert_called_once()
        self.assertEqual(smoke.write.call_args.args[:5], ("feature", "set-shell-thickness", "f-ab12cd", "--thickness-mm", 3))

    def test_sdk_and_mcp_routes_record_real_surface_and_validate(self):
        namespace = Exercise.route.__globals__
        for route in ("sdk", "mcp"):
            for operation, params in ((contract.EDIT, PARAMS), (contract.VERIFY, {"readback_reference": TOKEN})):
                with self.subTest(route=route, operation=operation):
                    smoke = self.fixture()
                    response = dict(success=True, result=success(operation))
                    method = Mock(return_value=SimpleNamespace(raw=response))
                    client = SimpleNamespace(feature=SimpleNamespace(set_shell_thickness=method, verify_shell_opening=method))
                    bridge = SimpleNamespace(call=Mock(return_value=response))
                    with patch.dict(namespace, Client=Mock(return_value=client), DaemonBridge=Mock(return_value=bridge)):
                        self.assertEqual(smoke.route(route, operation, params, CONTEXT["document_id"], 12), success(operation))
                    self.assertEqual(smoke.record["events"][0]["state"], "completed")
                    self.assertEqual(smoke.record["events"][0]["surface"], route)
                    (method if route == "sdk" else bridge.call).assert_called_once()

    def test_uncertain_failure_preserves_document_not_cleanup_discard(self):
        smoke = self.fixture()
        smoke.owned = {"unsafe": "session", "safe": "session"}
        smoke.possibly_modified = "unsafe"
        with patch.object(MODULE["base"].ModelingSmoke, "cleanup") as cleanup:
            smoke.cleanup()
        self.assertEqual(smoke.owned, {"safe": "session"})
        self.assertEqual(smoke.record["preserved_document_id"], "unsafe")
        cleanup.assert_called_once()

    def test_main_refuses_nonwindows_without_git_or_host_calls(self):
        with patch.object(MODULE["sys"], "platform", "darwin"), \
                patch.object(MODULE["subprocess"], "check_output") as command:
            with self.assertRaisesRegex(RuntimeError, "Windows-only"):
                MODULE["main"](["--phase", "save", "--product-sha", "0" * 40])
            command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
