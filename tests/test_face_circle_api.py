"""Public contract for creating a circle on a registered planar face."""

import copy
import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from simple_hole_fakes import CTX, Fixture
from swcli import cli
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client


OPERATION = "sketch.circle-on-face"
PARAMETERS = {"entity_id": "e-abc123", "center_mm": [2.0, 1.0, 10.0], "radius_mm": 3.0}
SESSION = "agent"
REQUEST_ID = "r-face-circle"


def success_result():
    document = Fixture().public({})["document"]
    document.update(update_stamp=1, modified=True)
    return dict(
        PARAMETERS,
        action=OPERATION,
        ok=True,
        document=document,
        session_id=SESSION,
        center_sketch_mm=[2.0, 1.0, 0.0],
        sketch_id="s-abc123",
        support_verified=True,
        update_stamp=1,
        mutation={"attempted": True, "may_have_changed": True},
        cleanup_errors=[],
    )


class FaceCircleApiTests(unittest.TestCase):
    def test_cli_sdk_and_mcp_forward_same_parameters_and_context(self):
        result = success_result()
        answer = dict(api_version="swcli/v1", request_id=REQUEST_ID, success=True,
                      duration_ms=1, result=result)
        request = dict(CTX, request_id=REQUEST_ID)
        with patch("swcli.cli.call_daemon", return_value=answer) as command, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main([
                "--session", SESSION, "--request-id", REQUEST_ID,
                "sketch", "circle-on-face", PARAMETERS["entity_id"],
                "--center-mm", "2", "1", "10", "--radius-mm", "3",
                "--document", CTX["document_id"], "--if-update-stamp", "0",
                "--lease", CTX["lease_id"], "--json",
            ]), 0)
            self.assertEqual(json.loads(output.getvalue()), dict(result, request_id=REQUEST_ID))
        with patch("swcli.sdk.client.call_daemon", return_value=answer) as sdk:
            self.assertEqual(
                Client(session_id=SESSION).sketch.circle_on_face(**PARAMETERS, **request).result,
                result,
            )
        with patch("swcli.mcp.call_daemon", return_value=answer) as mcp:
            self.assertEqual(
                DaemonBridge(session_id=SESSION).call(
                    "execute", dict(request, operation=OPERATION, parameters=PARAMETERS),
                ),
                answer,
            )
        for transport in (command, sdk, mcp):
            transport.assert_called_once()
            self.assertEqual(transport.call_args.args, (OPERATION, PARAMETERS))
            for key, value in dict(request, session_id=SESSION).items():
                self.assertEqual(transport.call_args.kwargs[key], value)

    def test_request_rejects_invalid_parameters_and_context(self):
        validate_operation_request(OPERATION, PARAMETERS, **CTX)
        for key in PARAMETERS:
            missing = {name: value for name, value in PARAMETERS.items() if name != key}
            with self.subTest(missing=key), self.assertRaises(ValueError):
                validate_operation_request(OPERATION, missing, **CTX)
        invalid = [
            dict(PARAMETERS, entity_id="s-abc123"),
            dict(PARAMETERS, entity_id="e-abc123\n"),
            dict(PARAMETERS, center_mm=[2.0, 1.0]),
            dict(PARAMETERS, center_mm=[2.0, 1.0, 10.0, 0.0]),
            dict(PARAMETERS, center_mm=[2.0, True, 10.0]),
            dict(PARAMETERS, center_mm=[2.0, 1.0, float("nan")]),
            dict(PARAMETERS, center_mm=[2.0, 1.0, float("inf")]),
            *(dict(PARAMETERS, radius_mm=radius) for radius in
              (0.0, -3.0, 1e-6, True, float("nan"), float("inf"))),
            dict(PARAMETERS, support_verified=True),
        ]
        for parameters in invalid:
            with self.subTest(parameters=parameters), self.assertRaises(ValueError):
                validate_operation_request(OPERATION, parameters, **CTX)
        for key in CTX:
            missing = {name: value for name, value in CTX.items() if name != key}
            with self.subTest(missing_context=key), self.assertRaises(ValueError):
                validate_operation_request(OPERATION, PARAMETERS, **missing)
        for context in (
            dict(CTX, document_id="active"),
            dict(CTX, lease_id="l-invalid"),
            dict(CTX, expected_update_stamp=-1),
            dict(CTX, expected_update_stamp=True),
        ):
            with self.subTest(context=context), self.assertRaises(ValueError):
                validate_operation_request(OPERATION, PARAMETERS, **context)

    def test_success_receipt_requires_attested_support_and_mutation(self):
        result = success_result()
        validate_operation_result(OPERATION, result)
        for key in result:
            invalid = copy.deepcopy(result)
            del invalid[key]
            with self.subTest(missing=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OPERATION, invalid)
        for invalid in (
            dict(result, support_verified=False),
            dict(result, center_sketch_mm=[2.0, 1.0, 1.0]),
            dict(result, document=dict(result["document"], modified=False)),
            dict(result, document=dict(result["document"], update_stamp=0)),
            dict(result, mutation={"attempted": False, "may_have_changed": True}),
            dict(result, mutation={"attempted": True}),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OPERATION, invalid)

    def test_failure_receipt_requires_mutation_and_cleanup_evidence(self):
        for changed in (False, True):
            result = dict(
                ok=False,
                action=OPERATION,
                error={"type": "NativeFailure", "message": "circle unavailable"},
                mutation={"attempted": changed, "may_have_changed": changed},
                cleanup_errors=[],
            )
            validate_operation_result(OPERATION, result)
            for key in ("mutation", "cleanup_errors"):
                invalid = dict(result)
                del invalid[key]
                with self.subTest(changed=changed, missing=key):
                    with self.assertRaises(OperationResultInvalid):
                        validate_operation_result(OPERATION, invalid)
            for invalid in (
                dict(result, sketch_id="s-abc123"),
                dict(result, support_verified=True),
                dict(result, mutation={"attempted": True, "may_have_changed": False}),
            ):
                with self.subTest(invalid=invalid), self.assertRaises(OperationResultInvalid):
                    validate_operation_result(OPERATION, invalid)

    def test_postwrite_stamp_conflict_retires_faces_without_publishing_sketch(self):
        from unittest.mock import Mock
        from swcli.daemon import face_circle_operations as operation

        context = Mock(expected_update_stamp=144)
        registry = context.documents
        registry.resolve.return_value = context.entry
        registry.describe.side_effect = [
            dict(active=True, update_stamp=144), dict(active=True, update_stamp=147),
        ]

        def create(*args):
            args[-1]["mutation"].update(attempted=True, may_have_changed=True)
            return object(), [2, 1, 0], 146

        with patch.object(operation, "_state", return_value=({"configuration": "Default"}, None, None)), \
                patch("swcli.daemon.operations._observe_entities", return_value=({"ok": True}, {})), \
                patch("swcli.daemon.operations._register_entities"), \
                patch.object(operation, "create_circle", side_effect=create) as write:
            result = operation.run(context, PARAMETERS)
        write.assert_called_once()
        self.assertFalse(result["ok"])
        self.assertIn("update stamp changed", str(result["error"]))
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertNotIn("sketch_id", result)
        registry.register_sketch.assert_not_called()
        context.entry.entities.retire_scope.assert_called_once_with()
