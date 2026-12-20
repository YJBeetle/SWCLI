import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from swcli import cli
from swcli.hosts import windows_linked_diameter as host
from swcli.linked_diameter import preflight, verify_graph
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client

OP = "sketch.link-diameter"
CTX = dict(document_id="d-abc123", expected_update_stamp=12, lease_id="l-abc123abc123")
A, B, C = ("se-" + ch*32 for ch in "abc")
PARAMS = dict(sketch_id="s-abc123", mode="create", segment_ids=[A, B], from_mm=3., diameter_mm=4.)


def receipt():
    return dict(**PARAMS, action=OP, ok=True, session_id="test", attempted=True, may_have_changed=True,
                setter_attempted=True, added_pairs=1, cleanup_errors=[], native_name="D1@Sketch1",
                configuration="Default", rebuilt=True, centers_mm=[[0, 0], [5, 0]], diameters_mm=[4., 4.],
                document=dict(title="P", path="", type=1, modified=True, update_stamp=16,
                              document_id=CTX["document_id"], active=True, current=True))


def circle(token, x):
    return dict(references=dict(segment=token), geometry=dict(kind="arc", complete_circle=True,
                center_mm=dict(x=x, y=0), radius_mm=1.5))


class LinkedDiameterTests(unittest.TestCase):
    def test_cli_sdk_and_mcp(self):
        args = cli.build_parser().parse_args(["sketch", "link-diameter", "s-abc123", "--mode", "create",
            "--segment-ids", json.dumps([A, B]), "--from-mm", "3", "--diameter-mm", "4",
            "--document", CTX["document_id"], "--if-update-stamp", "12", "--lease", CTX["lease_id"], "--json"])
        self.assertEqual(cli._typed_operation(args), (OP, PARAMS, True, *CTX.values()))
        response = dict(api_version="swcli/v1", request_id="link-1", duration_ms=5, success=True, result=receipt())
        with patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            Client(session_id="test").sketch.link_diameter(**PARAMS, **CTX, request_id="link-1")
            DaemonBridge(session_id="test").call("execute", dict(operation=OP, parameters=PARAMS,
                                                               request_id="link-1", **CTX))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, PARAMS))

    def test_context_and_request_rejections(self):
        for override in (dict(segment_ids=[A, A]), dict(segment_ids=[A]), dict(segment_ids=[A, "bad"]),
                         dict(from_mm=True), dict(diameter_mm=3), dict(mode="auto"), dict(diameter_mm=1e9)):
            with self.subTest(override=override), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(PARAMS, **override), **CTX)
        for key in CTX:
            with self.assertRaises(ValueError):
                validate_operation_request(OP, PARAMS, **dict(CTX, **{key: None}))

    def test_clearance_and_complete_binding(self):
        rows = [circle(B, 5), circle(A, 0)]
        self.assertEqual(preflight(rows, PARAMS), [[0, 0], [5, 0]])
        for values in (dict(from_mm=2.), dict(diameter_mm=5.), dict(segment_ids=[C, A])):
            with self.assertRaises(ValueError):
                preflight(rows, dict(PARAMS, **values))
        for extra in (circle(C, 10), dict(geometry=dict(kind="line", start_mm=dict(x=-2, y=-3),
                                                      end_mm=dict(x=-2, y=3))),
                      dict(geometry=dict(kind="arc", center_mm=dict(x=-4, y=0), radius_mm=2))):
            with self.assertRaises(ValueError):
                preflight(rows + [extra], PARAMS)

    def test_only_original_driver_with_all_direct_links(self):
        pair = dict(kind="equal_radius", first=B, second=A)
        dim = dict(kind="diameter", segment=A, diameter_mm=3, configuration="P0B", native_name="D1",
                   driven_state=2, read_only=False)
        self.assertEqual(verify_graph([pair, dim], [A, B], 3, "P0B"), "D1")
        for rows in ([pair], [dim], [pair, dict(dim, segment=B)], [pair, dict(dim, read_only=True)],
                     [pair, dict(dim, driven_state=1)], [pair, dict(dim, configuration="P0A")],
                     [dict(pair, second=C), dim]):
            with self.assertRaises(ValueError):
                verify_graph(rows, [A, B], 3, "P0B")

    def test_receipt_and_partial_mutation(self):
        original = receipt()
        validate_operation_result(OP, original)
        for change in (dict(added_pairs=0), dict(diameters_mm=[4, 3]), dict(attempted=False),
                       dict(setter_attempted=False), dict(centers_mm=[[1, 1], [2, 2]]),
                       dict(cleanup_errors=["prompt"]), dict(rebuilt=False)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(original, **change))
        failed = dict(original, ok=False, error=dict(type="Rejected", message="partial"),
                      setter_attempted=False, cleanup_errors=["exit"])
        validate_operation_result(OP, failed)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(failed, attempted=False, may_have_changed=False))

    def test_prompt_restored_on_first_error(self):
        state = [True]
        app = NS(GetUserPreferenceToggle=lambda k: state[-1],
                 SetUserPreferenceToggle=lambda k, value: state.append(value))
        def fail(*args):
            self.assertFalse(state[-1])
            raise RuntimeError("first")
        cleanup = []
        with self.assertRaisesRegex(RuntimeError, "first"):
            host._diameter(app, NS(AddDiameterDimension2=fail), (0, 0, 0), cleanup, lambda: None)
        self.assertEqual(state, [True, False, True])
        self.assertEqual(cleanup, [])
        app.SetUserPreferenceToggle = lambda k, value: state.append(False)
        with self.assertRaisesRegex(RuntimeError, "first"):
            host._diameter(app, NS(AddDiameterDimension2=fail), (0, 0, 0), cleanup, lambda: None)
        self.assertIn("prompt not restored", cleanup[0])

    def test_worker_finalization_keeps_partial_write(self):
        from swcli.daemon import server
        response = {}
        failure = dict(receipt(), ok=False, cleanup_errors=["restore dimension prompt: failed"],
                       error=dict(type="RuntimeError", message="first error"))
        server._preserve_link_receipt(response, failure, RuntimeError("late failure"))
        partial = response["result"]
        validate_operation_result(OP, partial)
        self.assertEqual(partial["error"]["message"], "first error")
        self.assertEqual(partial["added_pairs"], 1)
        self.assertTrue(partial["may_have_changed"])
        self.assertEqual(len(partial["cleanup_errors"]), 2)
        server._preserve_link_receipt(response, dict(receipt(), document={}), RuntimeError("invalid result"))
        validate_operation_result(OP, response["result"])
        self.assertTrue(response["result"]["may_have_changed"])
        self.assertEqual(response["result"]["added_pairs"], 1)

    def test_worker_retires_after_unrestored_prompt_and_refuses_attached_create(self):
        check_dimension_worker(self, OP, PARAMS, receipt())


def check_dimension_worker(self, operation, params, success):
    from contextlib import nullcontext
    from unittest.mock import Mock
    from swcli.daemon import server

    req = dict(request_id="link-1", operation=operation, parameters=params, **CTX)
    app = NS(GetProcessID=1234, RevisionNumber="33.5.0")
    failure = dict(success, ok=False, cleanup_errors=["restore dimension prompt: failed"],
                   error=dict(type="RuntimeError", message="first error"))
    for owned in (False, True):
        client, responses, lifecycle = Mock(), Mock(), Mock()
        with patch.dict("sys.modules", {"pythoncom": Mock(), "win32com": Mock(client=client),
                                         "win32com.client": client}), \
                patch.object(server, "acquire_resident_app", return_value=(app, owned)), \
                patch.object(server, "wait_windows_host_ready", return_value=0), \
                patch.object(server, "_describe_app", return_value={"process_id": 1234}), \
                patch.object(server, "_wait_for_worker_request", side_effect=[req, None]) as wait, \
                patch.object(server, "native_api_sequence", return_value=nullcontext()), \
                patch.object(server, "execute_operation", return_value=failure) as execute:
            server._worker_main(Mock(), responses, lifecycle, False, 120, not owned)
        responses.put.assert_called_once()
        reply = responses.put.call_args.args[0]
        self.assertFalse(reply["success"])
        if owned:
            execute.assert_called_once()
            self.assertEqual(reply["result"]["error"]["message"], "first error")
            self.assertEqual(wait.call_count, 1)
            self.assertEqual(lifecycle.put.call_args.args[0]["event"], "host-disconnected")
        else:
            execute.assert_not_called()
            self.assertIn("hidden worker", reply["error"]["message"])
