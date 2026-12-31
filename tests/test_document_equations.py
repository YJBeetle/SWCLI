"""Leased active-document equation dispatch and request-bound transport checks."""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock, patch

from swcli import cli
from swcli.daemon.operations import execute_operation, DocumentUpdateConflict
from swcli.daemon.documents import DocumentLeaseConflict
from swcli.daemon.server import _error_response, _success_response, _preserve_restore_receipt
from swcli.equation_edit import READ, SET, validate_reply
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.sdk import Client, ProtocolError
import test_feature_observation_operations as features


PARAMS = dict(configuration="Default", name="长度", expected='"长度" = 10',
              expression='"长度" = 6 * 2', expected_value=12)
ROWS = [dict(index=0, expression='"a" = 1', global_variable=True, configuration_option=2, value=1),
        dict(index=1, expression=PARAMS["expected"], global_variable=True, configuration_option=2, value=10)]


class DocumentEquations(unittest.TestCase):
    def setUp(self):
        self.f = f = features.FeatureObservationOperationTests()
        f.setUp()
        f.app.ActiveDoc = f.document
        f.document.GetPathName = lambda: r"C:\test.sldasm"
        f.document.GetType = lambda: 2
        self.ctx = dict(document_id=f.entry.document_id, expected_update_stamp=0,
                        lease_id=f.registry.active_lease(f.entry)["lease_id"])
        self.request = dict(self.ctx, request_id="once", session_id="writer", operation=SET, parameters=PARAMS)

    def run_host(self, op=SET, **changes):
        f = self.f
        def execute(context, values):
            self.assertIs(context.entry, f.entry)
            result = dict(ok=True, action=op, configuration="Default", equations=ROWS)
            if op == SET:
                f.document.GetSaveFlag = lambda: True
                f.document.GetUpdateStamp = lambda: 1
                result.update(attempted=True, may_have_changed=True, rebuilt=True, needs_rebuild=0,
                              before_equations=ROWS, equations=[ROWS[0], dict(ROWS[1], value=12,
                                                                            expression=values["expression"])])
            return result
        self.host = Mock(side_effect=execute)
        with patch.dict(sys.modules, {"swcli.hosts.windows_equation_edit": SimpleNamespace(execute=self.host)}):
            return execute_operation(f.app, op, PARAMS if op == SET else {}, documents=f.registry,
                                     session_id="writer", **dict(self.ctx, **changes))

    def test_guards(self):
        for op, values in [(READ, {}), (SET, PARAMS)]:
            for changes in (dict(lease_id=None), dict(document_id="active"), dict(expected_update_stamp=True)):
                with self.assertRaises(ValueError):
                    validate_operation_request(op, values, **dict(self.ctx, **changes))
        for changes in (dict(name="other"), dict(expression="6 * 2"), dict(expected=PARAMS["expression"]),
                        dict(configuration=" "), dict(expected_value=float("nan"))):
            with self.assertRaises(ValueError):
                validate_operation_request(SET, dict(PARAMS, **changes), **self.ctx)
        with self.assertRaises(DocumentUpdateConflict):
            self.run_host(expected_update_stamp=2)
        self.host.assert_not_called()
        with self.assertRaises(DocumentLeaseConflict):
            self.run_host(READ, lease_id="l-aaaaaaaaaaaa")
        self.host.assert_not_called()
        self.f.app.ActiveDoc = self.f.other
        result = self.run_host()
        self.host.assert_not_called()
        self.f.app.ActivateDoc3.assert_not_called()
        validate_operation_result(SET, result)
        self.assertEqual((result["ok"], result["attempted"], result["may_have_changed"]), (False, False, False))
        for key in ("attempted", "may_have_changed"):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(SET, {k: v for k, v in result.items() if k != key})

    def test_unavailable_descriptor_preserves_attempt(self):
        with patch("swcli.daemon.operations._with_document", side_effect=RuntimeError("descriptor")):
            failure = self.run_host()
        response = _error_response("once", "OperationFailed", "descriptor")
        response["result"] = failure
        validate_reply(SET, response, self.request)
        self.assertFalse(failure["ok"])
        self.assertTrue(failure["attempted"] and failure["may_have_changed"])
        self.assertEqual(failure["error"]["message"], "descriptor")

    def test_restore_retains_mutation(self):
        response = _error_response("once", "NativeCommandRestoreFailed", "failed")
        _preserve_restore_receipt(response, self.request, self.run_host())
        self.assertFalse(response["result"]["ok"])
        self.assertTrue(response["result"]["attempted"] and response["result"]["may_have_changed"])
        self.assertNotIn("equations", response["result"])

    def test_only_global_rows_participate_in_target_lookup(self):
        good = deepcopy(self.run_host())
        for key in ("before_equations", "equations"):
            good[key][0].update(global_variable=False, expression="Suppress = 1")
        validate_reply(SET, _success_response("once", good), self.request)
        for key in ("before_equations", "equations"):
            good[key][0].update(global_variable=True, expression='"长度" = 1')
        with self.assertRaisesRegex(ValueError, "precondition mismatch"):
            validate_reply(SET, _success_response("once", good), self.request)

    def test_mismatches(self):
        read = self.run_host(READ)
        with self.assertRaises(ValueError):
            validate_reply(READ, _success_response("once", read), dict(self.request, expected_update_stamp=1))
        good = self.run_host()
        for path, value in [(("configuration",), "other"), (("rebuilt",), False), (("attempted",), False),
                            (("may_have_changed",), False), (("needs_rebuild",), 1), (("session_id",), "other"),
                            (("document", "document_id"), "d-aaaaaa"), (("document", "active"), False),
                            (("document", "modified"), False), (("equations", 1, "index"), 0),
                            (("equations", 1, "value"), 13), (("equations", 1, "expression"), '"长度"=12'),
                            (("before_equations", 1, "expression"), '"长度"=11'), (("equations", 0, "value"), 2)]:
            bad = deepcopy(good)
            # Keep sibling rows independent when simulating transport corruption.
            bad["equations"] = deepcopy(bad["equations"])
            target = bad
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises((ValueError, OperationResultInvalid)):
                validate_reply(SET, _success_response("once", bad), self.request)

    def test_transports(self):
        for op, params in ((READ, {}), (SET, PARAMS)):
            result = self.run_host(op)
            for value in (result, dict(result, session_id="wrong")):
                reply = _success_response("once", value)
                with patch("swcli.cli.call_daemon", return_value=reply) as c, \
                        patch("swcli.sdk.client.call_daemon", return_value=reply) as s, \
                        patch("swcli.mcp.call_daemon", return_value=reply) as m:
                    args = ["--session", "writer", "--request-id", "once", "document", op.split(".")[1],
                            "--document", self.ctx["document_id"], "--if-update-stamp", "0",
                            "--lease", self.ctx["lease_id"], "--json"]
                    for key, item in params.items():
                        args.extend(["--" + key.replace("_", "-"), str(item)])
                    with redirect_stdout(io.StringIO()) as output:
                        code = cli.main(args)
                    payload = json.loads(output.getvalue())
                    mcp = DaemonBridge(session_id="writer").call(
                        "execute", dict(operation=op, parameters=params, request_id="once", **self.ctx))
                    sdk = Client(session_id="writer")
                    if value is result:
                        self.assertEqual(code, 0, payload)
                        self.assertEqual(mcp, reply)
                        self.assertEqual(sdk.execute(op, params, request_id="once", **self.ctx).raw, reply)
                    else:
                        self.assertEqual(code, 1)
                        self.assertFalse(payload["ok"] or mcp["success"])
                        with self.assertRaises(ProtocolError):
                            sdk.execute(op, params, request_id="once", **self.ctx)
                    for wire in (c, m, s):
                        self.assertEqual(wire.call_args.args, (op, params))
                        for key, item in self.ctx.items():
                            self.assertEqual(wire.call_args.kwargs[key], item)
