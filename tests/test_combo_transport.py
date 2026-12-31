"""Combo radial-pattern request transport and strict input rejection."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
import unittest
from unittest.mock import patch

from swcli import cli, radial_pattern
from swcli.daemon.server import validate_request
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.sdk import Client
from test_full_circle_routes import CONTEXT, REQUEST_ID, stale_reply


COMBO = dict(axis_origin_mm=[0, 0, 0], axis_direction=[0, 0, 1], axis_radius_mm=30,
             seed_wall_points_mm=[[[[i * 2 + j, k, 1] for j in range(2)]
                                   for i in range(4)] for k in (0, 3)],
             opening_points_mm=[[20, 0, 0], [22, 0, 0]], wall_tolerance_mm=.01,
             expected_after_volume_mm3=1000)
BASE = dict(axis_id="outer-cylinder", seed_ids=["f-000001", "f-000002"],
            geometry_pattern=True, total_instances=3, combo=COMBO)


def combo_with_wall_count(cut_walls):
    combo = deepcopy(COMBO)
    combo["seed_wall_points_mm"][1] = [[[i * 2 + j, 3, 1] for j in range(2)] for i in range(cut_walls)]
    return combo


def args(operation, combo):
    result = ["--request-id", REQUEST_ID, "feature", operation.split(".")[1]]
    if operation == radial_pattern.VERIFY:
        result.append("f-000003")
    return result + ["--axis-id", "outer-cylinder", "--seed-id", "f-000001", "--seed-id", "f-000002",
                     "--geometry-pattern", "on", "--total-instances", "3", "--combo", combo,
                     "--document", CONTEXT["document_id"], "--if-update-stamp", "12",
                     "--lease", CONTEXT["lease_id"], "--json"]


class ComboTransport(unittest.TestCase):
    def test_cli_sdk_mcp_forward_both_operations(self):
        for op in radial_pattern.OPERATIONS:
            for walls in (3, 4):
                params = dict(BASE, combo=combo_with_wall_count(walls))
                if op == radial_pattern.VERIFY:
                    params["feature_id"] = "f-000003"
                validate_operation_request(op, params, **CONTEXT)
                for route in ("cli", "mcp", "sdk.client"):
                    with self.subTest(op=op, route=route, walls=walls), \
                         patch("swcli." + route + ".call_daemon", side_effect=stale_reply) as wire:
                        if route == "cli":
                            with redirect_stdout(io.StringIO()):
                                self.assertEqual(cli.main(args(op, json.dumps(params["combo"]))), 1)
                        elif route == "mcp":
                            result = DaemonBridge().call("execute", dict(operation=op, parameters=params,
                                                                        request_id=REQUEST_ID, **CONTEXT))
                            self.assertEqual(result["error"]["code"], "DocumentUpdateConflict")
                        else:
                            method = getattr(Client().feature, op.split(".")[1].replace("-", "_"))
                            self.assertEqual(method(**params, request_id=REQUEST_ID, **CONTEXT).raw["error"]["code"],
                                             "DocumentUpdateConflict")
                        wire.assert_called_once()
                        self.assertEqual(wire.call_args.args, (op, params))
                        for key, value in dict(CONTEXT, request_id=REQUEST_ID).items():
                            self.assertEqual(wire.call_args.kwargs[key], value)

    def test_wall_count_and_target_face_budget(self):
        for walls, count in ((3, 7), (4, 7), (5, 6), (6, 6)):
            validate_operation_request(radial_pattern.CREATE,
                                       dict(BASE, combo=combo_with_wall_count(walls), total_instances=count), **CONTEXT)
        for walls in (5, 6):
            with self.assertRaisesRegex(ValueError, "64-face"):
                validate_operation_request(radial_pattern.CREATE,
                                           dict(BASE, combo=combo_with_wall_count(walls), total_instances=7), **CONTEXT)
        invalid = combo_with_wall_count(3)
        invalid["seed_wall_points_mm"][0].pop()
        with self.assertRaisesRegex(ValueError, "four loft walls"):
            validate_operation_request(radial_pattern.CREATE, dict(BASE, combo=invalid), **CONTEXT)

    def test_cli_rejects_non_strict_json_without_transport(self):
        invalid = ('{"axis_radius_mm": NaN}', '{"axis_radius_mm": Infinity}',
                   '{"axis_radius_mm": 1, "axis_radius_mm": 2}', '{')
        for op in radial_pattern.OPERATIONS:
            for text in invalid:
                with self.subTest(op=op, text=text), patch("swcli.cli.call_daemon") as wire, \
                     redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    try:
                        code = cli.main(args(op, text))
                    except SystemExit as exc:
                        code = exc.code
                    self.assertNotEqual(code, 0)
                    wire.assert_not_called()

    def test_invalid_combo_rejected_by_daemon_validation(self):
        invalid = []
        for change in (dict(axis_id="e-000001"), dict(geometry_pattern=False), dict(total_instances=8),
                       dict(seed_ids=["f-000001"]), dict(stationary_ids=["f-000003"])):
            invalid.append(dict(deepcopy(BASE), **change))
        for key, value in (("axis_direction", [0, 0, 2]), ("wall_tolerance_mm", .11),
                           ("expected_after_volume_mm3", 0), ("opening_points_mm", [[20, 0, 0], [20, 0, 0]])):
            item = deepcopy(BASE)
            item["combo"][key] = value
            invalid.append(item)
        for op in radial_pattern.OPERATIONS:
            for item in invalid:
                params = deepcopy(item)
                if op == radial_pattern.VERIFY:
                    params["feature_id"] = "f-000003"
                with self.subTest(op=op, params=params):
                    with self.assertRaises((ValueError, TypeError)):
                        validate_operation_request(op, params, **CONTEXT)
                    with self.assertRaises((ValueError, TypeError)):
                        validate_request(dict(api_version="swcli/v1", request_id=REQUEST_ID,
                                              operation=op, parameters=params, **CONTEXT))

    def test_cli_null_cannot_bypass_daemon_contract(self):
        for op in radial_pattern.OPERATIONS:
            with self.subTest(op=op), patch("swcli.cli.call_daemon", side_effect=stale_reply) as wire, \
                 redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                try:
                    code = cli.main(args(op, "null"))
                except (SystemExit, ValueError) as exc:
                    code = getattr(exc, "code", 1)
                self.assertNotEqual(code, 0)
                wire.assert_not_called()
