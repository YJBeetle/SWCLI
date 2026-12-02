"""Portable contract checks for the public exact revolve angle mutation."""
import math
from types import SimpleNamespace
import unittest

from swcli.cli import _typed_operation, build_parser
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.revolve_geometry import offset_rectangle_expectation

OPERATION = "feature.set-revolve-angle"
FEATURE = "f-revolv"
CONTEXT = dict(document_id="d-abc123", expected_update_stamp=12, lease_id="l-abcdefghjkmn")


class RevolveAnglePublicTests(unittest.TestCase):
    def test_cli_and_schema_require_exact_target_and_context(self):
        args = build_parser().parse_args([
            "feature", "set-revolve-angle", FEATURE, "--angle-deg", "90",
            "--document", "d-abc123", "--if-update-stamp", "12", "--lease", "l-abcdefghjkmn", "--json",
        ])
        parameters = dict(feature_id=FEATURE, angle_deg=90)
        self.assertEqual(_typed_operation(args), (OPERATION, parameters, True, *CONTEXT.values()))
        validate_operation_request(OPERATION, parameters, **CONTEXT)
        with self.assertRaises(ValueError):
            validate_operation_request(OPERATION, dict(parameters, angle_deg=45), **CONTEXT)
        for field in CONTEXT:
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_operation_request(OPERATION, parameters, **{**CONTEXT, field: None})

    def test_success_receipt_requires_coherent_angles_and_mutation(self):
        def observed(angle):
            return dict(definition=dict(cleanup_errors=[], angle_rad=math.radians(angle), reverse=False,
                                        kind=0, boss=True, thin=False, merge=True, axis_type=10, contour_count=0,
                                        axis_matches=True, axis_points_mm=[[0, -5, 0], [0, 15, 0]]),
                        metrics=offset_rectangle_expectation(angle),
                        diagnostics=dict(healthy=True, issues=[], issue_count=0, scanned_feature_count=22,
                                         truncated=False, limit=500))

        receipt = dict(ok=True, action=OPERATION, feature_id=FEATURE, before=observed(120), after=observed(90),
                       document=dict(title="Part", path="", type=1, modified=True, update_stamp=14),
                       mutation=dict(setter_attempted=True, commit_attempted=True, committed=True))
        validate_operation_result(OPERATION, receipt)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OPERATION, dict(receipt, after=observed(120)))
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OPERATION, dict(receipt, mutation=dict(receipt["mutation"], committed=False)))

    def test_sdk_and_mcp_catalog_can_target_revolve_handles(self):
        from unittest.mock import Mock

        from swcli.operation_schemas import OPERATION_CATALOG
        from swcli.sdk._generated import FeatureOperations

        client = Mock()
        feature = FeatureOperations(client)
        feature.set_revolve_angle(feature_id=FEATURE, angle_deg=90, **CONTEXT)
        client._execute.assert_called_once_with(
            OPERATION, dict(feature_id=FEATURE, angle_deg=90), request_id=None, **CONTEXT)
        self.assertEqual(OPERATION_CATALOG[OPERATION].parameters["properties"]["angle_deg"]["const"], 90)
        args = build_parser().parse_args(["feature", "list", "--revolves", "--document", "d-abc123", "--json"])
        self.assertEqual(_typed_operation(args)[1], dict(max_features=1000, revolves=True))

    def test_cli_feature_list_envelope_passes_daemon_parser(self):
        import io
        import json
        from contextlib import redirect_stdout
        from unittest.mock import MagicMock, patch

        from swcli import PROTOCOL_VERSION
        from swcli.cli import main
        from swcli.daemon.server import validate_request

        received = []
        connection = MagicMock()
        connection.__enter__.return_value = connection
        reader = io.BytesIO()
        connection.makefile.return_value = reader

        def receive(payload):
            request = validate_request(json.loads(payload))
            received.append(request)
            response = dict(api_version=PROTOCOL_VERSION, request_id=request["request_id"], success=False,
                            duration_ms=0, error=dict(code="FixtureTransportStop", message="request accepted"))
            reader.write(json.dumps(response).encode() + b"\n")
            reader.seek(0)

        connection.sendall.side_effect = receive
        with patch("swcli.daemon.client.socket.create_connection", return_value=connection), redirect_stdout(io.StringIO()) as output:
            main(["--endpoint", "127.0.0.1:18495", "feature", "list", "--revolves",
                  "--document", "d-abc123", "--json"])
        self.assertEqual(len(received), 1, output.getvalue())
        self.assertEqual(received[0]["operation"], "feature.list")
        self.assertEqual(received[0]["parameters"], {"max_features": 1000, "revolves": True})
        with self.assertRaisesRegex(ValueError, "unsupported document.diagnose parameters"):
            validate_request(dict(received[0], operation="document.diagnose"))

    def test_generated_sdk_and_mcp_capability_schema_use_right_operation(self):
        from unittest.mock import Mock, patch

        from jsonschema import Draft202012Validator
        from swcli import PROTOCOL_VERSION
        from swcli.daemon.server import WorkerManager
        from swcli.mcp import DaemonBridge
        from swcli.sdk._generated import DocumentOperations, FeatureOperations

        client = Mock()
        FeatureOperations(client).list(revolves=True, document_id="d-abc123")
        self.assertEqual(client._execute.call_args.args, ("feature.list", {"revolves": True}))
        with self.assertRaises(TypeError):
            DocumentOperations(client).diagnose(revolves=True)
        manager = Mock()
        manager.health.return_value = {}
        def capability(operation, parameters, **context):
            self.assertEqual(operation, "daemon.capabilities")
            return dict(api_version=PROTOCOL_VERSION, request_id=context["request_id"], success=True, duration_ms=0,
                        result=WorkerManager.capabilities(manager, operation=parameters["operation"]))

        with patch("swcli.mcp.call_daemon", side_effect=capability):
            bridge = DaemonBridge()
            for operation, accepted in (("feature.list", True), ("document.diagnose", False)):
                with self.subTest(operation=operation):
                    response = bridge.call("capabilities", {"operation": operation})
                    self.assertTrue(response["success"], response)
                    schema = response["result"]["operation_schemas"][operation]
                    self.assertEqual(Draft202012Validator(schema).is_valid({"revolves": True}), accepted)


    def test_daemon_handler_normalizes_native_axis_points_even_after_failure(self):
        from unittest.mock import Mock, patch

        from swcli.daemon.operations import OperationContext, feature_set_revolve_angle
        from swcli.hosts.windows_feature_inspection import _FeatureError

        def observation(angle):
            return dict(definition=dict(cleanup_errors=[], angle_rad=math.radians(angle), reverse=False,
                                        kind=0, boss=True, thin=False, merge=True, axis_type=10, contour_count=0,
                                        axis_matches=True, axis_points_mm=[(0.0, -5.0, 0.0), (0.0, 15.0, 0.0)]),
                        metrics=offset_rectangle_expectation(angle),
                        diagnostics=dict(healthy=True, issues=[], issue_count=0, scanned_feature_count=22,
                                         truncated=False, limit=500))

        entry = SimpleNamespace(document=object(), entities=Mock())
        documents = Mock()
        context = OperationContext(app=object(), operation=OPERATION, documents=documents, session_id="test",
                                   entry=entry, **CONTEXT)
        for succeeds in (True, False):
            with self.subTest(succeeds=succeeds):
                def native_edit(app, document, feature, *, expected_update_stamp, angle_deg, evidence):
                    evidence["before"] = observation(120)
                    evidence["mutation"] = dict(setter_attempted=True, commit_attempted=True, committed=True)
                    if not succeeds:
                        raise _FeatureError("ModelInvalid", "first native rebuild error")
                    evidence["after"] = observation(90)

                with patch("swcli.hosts.windows_revolve_angle_edit.edit_offset_revolve_angle", side_effect=native_edit):
                    receipt = feature_set_revolve_angle(context, dict(feature_id=FEATURE, angle_deg=90))
                receipt["document"] = dict(title="Part", path="", type=1, modified=True, update_stamp=14)
                validate_operation_result(OPERATION, receipt)
                self.assertEqual(receipt["ok"], succeeds)
                self.assertTrue(all(receipt["mutation"].values()))
                self.assertEqual(receipt["before"]["definition"]["axis_points_mm"], [[0, -5, 0], [0, 15, 0]])
                if succeeds:
                    self.assertEqual(receipt["after"]["definition"]["axis_points_mm"], [[0, -5, 0], [0, 15, 0]])
                else:
                    self.assertEqual(receipt["error"], dict(type="ModelInvalid", message="first native rebuild error"))
