import unittest
from types import SimpleNamespace
from unittest.mock import patch

from swcli import cli
from swcli.hosts.windows_dimension_pitch import _quiet_input
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client

OP = "sketch.dimension-pitch"
CTX = dict(document_id="d-abc123", expected_update_stamp=12, lease_id="l-abc123abc123")
PARAMS = dict(sketch_id="s-abc123", anchor_id="se-" + "a"*32, pitch_x_mm=12., pitch_y_mm=8.)


def receipt():
    return dict(**PARAMS, action=OP, ok=True, session_id="test", may_have_changed=True,
                added_alignments=4, added_dimensions=4, drivers=["dx", "dy"],
                configuration="Default", cleanup_errors=[], diameter_mm=3.5,
                centers_mm=[[34, 34], [34, 42], [46, 34], [46, 42]],
                document=dict(title="P", path="", type=1, modified=True, update_stamp=16,
                              document_id=CTX["document_id"], active=True, current=True))


class DimensionPitchTests(unittest.TestCase):
    def test_clients(self):
        args = cli.build_parser().parse_args(["sketch", "dimension-pitch", "s-abc123", "--anchor-id",
            PARAMS["anchor_id"], "--pitch-x-mm", "12", "--pitch-y-mm", "8", "--document", CTX["document_id"],
            "--if-update-stamp", "12", "--lease", CTX["lease_id"], "--json"])
        self.assertEqual(cli._typed_operation(args), (OP, PARAMS, True, *CTX.values()))
        response = dict(api_version="swcli/v1", request_id="grid", duration_ms=5, success=True, result=receipt())
        with patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            Client(session_id="test").sketch.dimension_pitch(**PARAMS, **CTX, request_id="grid")
            DaemonBridge(session_id="test").call("execute", dict(operation=OP, parameters=PARAMS,
                                                               request_id="grid", **CTX))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, PARAMS))

    def test_input(self):
        for override in (dict(anchor_id="bad"), dict(pitch_x_mm=True), dict(pitch_y_mm=float("nan")),
                         dict(from_y_mm=7), dict(pitch_x_mm=-1), dict(pitch_y_mm=10001)):
            with self.subTest(override=override), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(PARAMS, **override), **CTX)
        for key in CTX:
            with self.assertRaises(ValueError):
                validate_operation_request(OP, PARAMS, **dict(CTX, **{key: None}))

    def test_progress_and_dimensions(self):
        validate_operation_result(OP, receipt())
        for update in (dict(added_dimensions=3), dict(added_alignments=2), dict(drivers=["x", "x"]),
                       dict(diameter_mm=8.), dict(pitch_x_mm=9.), dict(cleanup_errors=["failed"])):
            with self.subTest(update=update), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(receipt(), **update))
        failure = dict(receipt(), ok=False, error=dict(type="ValueError", message="failed"), added_dimensions=2)
        validate_operation_result(OP, failure)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(failure, may_have_changed=False))

    def test_prompt_failure(self):
        for original in (False, True):
            state = [original]
            app = SimpleNamespace(GetUserPreferenceToggle=lambda k: state[-1],
                                  SetUserPreferenceToggle=lambda k, value: state.append(value))
            cleanup = []
            with self.assertRaisesRegex(RuntimeError, "first"):
                with _quiet_input(app, cleanup):
                    self.assertFalse(state[-1])
                    raise RuntimeError("first")
            self.assertEqual(state, [True, False, True] if original else [False])
            self.assertEqual(cleanup, [])
        app.SetUserPreferenceToggle = lambda k, value: state.append(False)
        with self.assertRaisesRegex(RuntimeError, "first"):
            with _quiet_input(app, cleanup):
                raise RuntimeError("first")
        self.assertIn("not restored", cleanup[0])

    def test_hidden_owned_worker_and_prompt_cleanup(self):
        from test_linked_diameter import check_dimension_worker
        check_dimension_worker(self, OP, PARAMS, receipt())
