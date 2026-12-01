"""Public shell admission and evidence across the existing transports."""

import unittest
from unittest.mock import patch

from swcli.cli import _typed_operation, build_parser
from swcli.daemon.documents import DocumentLeaseConflict
from swcli.daemon.entities import EntityNotFound, EntityReferenceStale
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.daemon.shell_results import shell_result
from swcli.hosts.windows_entity_observation import FaceBinding
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client

from test_fillet_contract import success
import test_fillet_operations

OPERATION = "feature.shell"
PARAMETERS = {"entity_id": "e-ab12cd", "thickness_mm": 2}
CONTEXT = {"document_id": "d-ab12cd", "expected_update_stamp": 12, "lease_id": "l-ab12cd34ef56"}


def native_success():
    return {
        "ok": True, "action": OPERATION, "before_volume_mm3": 12000, "cleanup_errors": [],
        "mutation": {"attempted": True, "feature_identified": True, "may_have_changed": True},
        "feature": {"name": "Shell1", "type": "Shell"},
        "definition": {"thickness_m": .002, "direction": 0, "direction_raw": False,
                       "removed_faces": 1, "multiple_thickness_faces": 0, "opening_face_verified": True},
        "geometry": {"volume_mm3": 4512, "rim_loop_count": 2, "faces": {"body_count": 1}},
        "diagnostics": success()["diagnostics"],
    }


class ShellContractTests(unittest.TestCase):
    def test_cli_and_request(self):
        args = build_parser().parse_args([
            "feature", "shell", "e-ab12cd", "--thickness-mm", "2", "--document", "d-ab12cd",
            "--if-update-stamp", "12", "--lease", "l-ab12cd34ef56", "--json",
        ])
        self.assertEqual(_typed_operation(args), (OPERATION, PARAMETERS, True, *CONTEXT.values()))
        validate_operation_request(OPERATION, PARAMETERS, **CONTEXT)
        for key, value in (("thickness_mm", True), ("thickness_mm", 1), ("thickness_mm", float("nan")),
                           ("entity_id", "Top"), ("direction", "outward")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_operation_request(OPERATION, dict(PARAMETERS, **{key: value}), **CONTEXT)
        for key, value in (("document_id", "active"), ("expected_update_stamp", None), ("lease_id", None)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_operation_request(OPERATION, PARAMETERS, **dict(CONTEXT, **{key: value}))

    def test_sdk_and_mcp_forward_same_typed_request(self):
        result = shell_result(native_success())
        result.update(PARAMETERS)
        result["feature"]["feature_id"] = "f-ab12cd"

        def response(operation, parameters, **kwargs):
            self.assertEqual((operation, parameters), (OPERATION, PARAMETERS))
            self.assertEqual({key: kwargs[key] for key in CONTEXT}, CONTEXT)
            return {"api_version": "swcli/v1", "success": True, "request_id": kwargs["request_id"],
                    "duration_ms": 0, "result": result}

        with patch("swcli.sdk.client.call_daemon", side_effect=response) as sdk:
            Client().feature.shell(**PARAMETERS, **CONTEXT, request_id="shell-check")
            sdk.assert_called_once()
        with patch("swcli.mcp.call_daemon", side_effect=response) as mcp:
            reply = DaemonBridge(session_id="shell-test").call(
                "execute", {"operation": OPERATION, "parameters": PARAMETERS, **CONTEXT,
                            "request_id": "shell-check"},
            )
            mcp.assert_called_once()
            self.assertEqual(reply["result"], result)

    def test_result_requires_consistent_native_evidence(self):
        result = shell_result(native_success())
        result.update(PARAMETERS)
        result["feature"]["feature_id"] = "f-ab12cd"
        validate_operation_result(OPERATION, result)
        for field, value in (("direction", "outward"), ("rim_loop_count", 1), ("thickness_mm", 3),
                             ("opening_face_verified", False)):
            with self.subTest(field=field), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OPERATION, dict(
                    result, verification=dict(result["verification"], **{field: value})))
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OPERATION, dict(result, after_volume_mm3=12000))


class ShellDaemonTests(unittest.TestCase):
    def test_face_scope_lease_stamp_and_mutation_retirement(self):
        fixture = test_fillet_operations.FilletOperationTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        binding = FaceBinding(object(), fixture.binding.body, b"face")
        face = fixture.entry.entities.register_faces([binding], configuration="Default", update_stamp=12)[0]
        lease = fixture.documents.acquire_lease(fixture.entry, session_id="writer", ttl_seconds=60)

        def call(token=face, session="writer", stamp=12):
            return execute_operation(fixture.app, OPERATION, dict(PARAMETERS, entity_id=token),
                documents=fixture.documents, document_id=fixture.entry.document_id, session_id=session,
                expected_update_stamp=stamp, lease_id=lease["lease_id"])

        with (
            patch("swcli.daemon.shell_results.require_supported_shell_host") as host,
            patch("swcli.daemon.operations._observe_entities",
                  return_value=(fixture.observation, [binding])) as observe,
            patch("swcli.hosts.windows_shells.create_box_shell_windows_with_handle",
                  return_value=(native_success(), fixture.feature)) as adapter,
        ):
            for error, kwargs in (
                (EntityNotFound, {"token": fixture.token}),
                (DocumentUpdateConflict, {"stamp": 13}),
                (DocumentLeaseConflict, {"session": "other"}),
            ):
                with self.subTest(error=error), self.assertRaises(error):
                    call(**kwargs)
            host.side_effect = RuntimeError("unsupported host")
            with self.assertRaisesRegex(RuntimeError, "unsupported host"):
                call()
            host.side_effect = None
            fixture.activate.assert_not_called()
            observe.assert_not_called()
            adapter.assert_not_called()

            result = call()
            observe.assert_called_once()
            self.assertEqual(observe.call_args.args[1], "face")
            adapter.assert_called_once_with(app=fixture.app, document=fixture.doc, binding=binding, thickness_mm=2)
            validate_operation_result(OPERATION, result)
            self.assertIs(fixture.app.ActiveDoc, fixture.other)
            self.assertIs(fixture.documents.resolve_feature(fixture.entry, result["feature"]["feature_id"]),
                          fixture.feature)
            with self.assertRaises(EntityReferenceStale):
                call()
