"""Wire-level public API checks for the restricted guide edit and flange chamfer."""

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from simple_hole_fakes import Fixture
from test_fillet_contract import success as fillet_result
from test_parametric_edits import TWELFTH
from swcli import PROTOCOL_VERSION, cli
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.sdk import Client
from swcli.sdk.runtime import ProtocolError


CURVE = "document.set-curve"
CHAMFER = "feature.chamfer"
EDGE = {"entity_id": "e-ab12cd", "distance_mm": 2}
CTX = dict(document_id="d-ab12cd", expected_update_stamp=8, lease_id="l-ab12cd34ef56")
SESSION = "api-test"
REQUEST = "r-write-api"


def response(result):
    answer = dict(api_version=PROTOCOL_VERSION, request_id=REQUEST, duration_ms=1,
                  success=result["ok"], result=result)
    if not result["ok"]:
        answer["error"] = dict(code=result["error"]["type"], message=result["error"]["message"])
    return answer


def success_receipts():
    chamfer = fillet_result()
    chamfer.pop("radius_mm")
    chamfer["feature"].update(name="Chamfer1", type="Chamfer")
    chamfer.update(action=CHAMFER, **EDGE, before_volume_mm3=4337.145310754717,
                   after_volume_mm3=4157.027331948902, verification=dict(
                       passed=True, distance_mm=2, second_distance_mm=2, edge_count=1,
                       tangent_propagation=False, target="flanged-hub-outer-rim"))
    document = dict(Fixture().public({})["document"], path="C:/tmp/guide.SLDPRT",
                    modified=True, update_stamp=12)
    profile = dict(segment_id=TWELFTH["segment_id"], xyz=TWELFTH["xyz"], parameter_range=[0, 1],
                   angle_range=False, rotation_and_offsets=[0, 0, 0], locked=[False, False],
                   endpoints_m=[[.0027, 0, 0], [.0027, .03, 0]], length_m=.03004)
    curve = dict(ok=True, action=CURVE, document=document, session_id=SESSION, needs_rebuild=0,
                 diagnostics=chamfer["diagnostics"], attempted=True, may_have_changed=True,
                 restored=True, completed=["SetEquationParameters2", "ForceRebuild3"], cleanup_errors=[],
                 parametric=dict(configuration=TWELFTH["configuration"], update_stamp=12,
                                 first_rolled_back_index=None, scope="tree_end",
                                 equations=[dict(index=0, expression='"bulge" = 2', value=2,
                                                 global_variable=True, configuration_option=2)],
                                 features=[dict(index=4, name=TWELFTH["sketch"], kind="3DProfileFeature",
                                                rolled_back=False, suppressed=False, equation_curves=[profile])]))
    return ((CURVE, TWELFTH, curve), (CHAMFER, EDGE, chamfer))


def cli_args(operation, parameters):
    command = (["document", "set-curve", "--plan", json.dumps(parameters)] if operation == CURVE else
               ["feature", "chamfer", parameters["entity_id"], "--distance-mm", str(parameters["distance_mm"])])
    return ["--session", SESSION, "--request-id", REQUEST, *command, "--document", CTX["document_id"],
            "--if-update-stamp", str(CTX["expected_update_stamp"]), "--lease", CTX["lease_id"], "--json"]


class ParametricFlangeApiTests(unittest.TestCase):
    def call_all(self, operation, parameters, mock_reply, expected):
        client = Client(session_id=SESSION)
        method = client.document.set_curve if operation == CURVE else client.feature.chamfer
        with patch("swcli.cli.call_daemon", **mock_reply) as command, redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(cli.main(cli_args(operation, parameters)), 0 if expected["ok"] else 1)
            self.assertEqual(json.loads(stream.getvalue()), dict(expected, request_id=REQUEST))
        with patch("swcli.mcp.call_daemon", **mock_reply) as bridge:
            answer = DaemonBridge(session_id=SESSION).call(
                "execute", dict(operation=operation, parameters=parameters, request_id=REQUEST, **CTX))
            self.assertEqual(answer, response(expected))
        for transport in (command, bridge):
            transport.assert_called_once()
            self.assertEqual(transport.call_args.args, (operation, parameters))
            for key, value in dict(CTX, session_id=SESSION, request_id=REQUEST).items():
                self.assertEqual(transport.call_args.kwargs[key], value)
        with patch("swcli.sdk.client.call_daemon", **mock_reply) as sdk:
            if expected["ok"]:
                self.assertEqual(method(**parameters, **CTX, request_id=REQUEST).result, expected)
                sdk.assert_called_once()
                self.assertEqual(sdk.call_args.args, (operation, parameters))
                for key, value in dict(CTX, session_id=SESSION, request_id=REQUEST).items():
                    self.assertEqual(sdk.call_args.kwargs[key], value)
            else:
                with self.assertRaises(ValueError):
                    method(**parameters, **CTX, request_id=REQUEST)
                sdk.assert_not_called()

    def test_success_receipts_through_three_public_entries(self):
        for operation, parameters, result in success_receipts():
            with self.subTest(operation=operation):
                self.call_all(operation, parameters, dict(return_value=response(result)), result)

    def test_invalid_requests_are_refused_at_the_validation_boundary(self):
        unsupported_curve = dict(TWELFTH, xyz=[TWELFTH["xyz"][0].replace("^5", "^6"), "30*t", "0*t"])
        for operation, parameters, state in (
            (CURVE, unsupported_curve, dict(attempted=False, may_have_changed=False, completed=[])),
            (CHAMFER, dict(EDGE, distance_mm=2.1), dict(
                mutation=dict(attempted=False, creation_returned=False, may_have_changed=False))),
        ):
            expected = dict(ok=False, action=operation, cleanup_errors=[],
                            error=dict(type="ValueError", message="unsupported write input"), **state)

            def daemon(op, values, **request):
                with self.assertRaises(ValueError):
                    validate_operation_request(op, values, **{key: request[key] for key in CTX})
                return response(expected)

            with self.subTest(operation=operation):
                self.call_all(operation, parameters, dict(side_effect=daemon), expected)

    def test_sdk_rejects_forged_success_without_resubmitting(self):
        client = Client(session_id=SESSION)
        (_, _, curve), (_, _, chamfer) = success_receipts()
        wrong_stock = dict(chamfer, verification=dict(chamfer["verification"],
                                                      target="cross-drilled-hub-outer-rim"))
        for method, parameters, forged in (
            (client.document.set_curve, TWELFTH, dict(curve, completed=[])),
            (client.document.set_curve, TWELFTH, dict(curve, restored=False)),
            (client.feature.chamfer, EDGE, wrong_stock),
        ):
            with self.subTest(operation=forged["action"]), patch(
                    "swcli.sdk.client.call_daemon", return_value=response(forged)) as daemon:
                with self.assertRaises(ProtocolError):
                    method(**parameters, **CTX, request_id=REQUEST)
                daemon.assert_called_once()
