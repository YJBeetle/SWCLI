"""Explicit single-solid material changes remain separate from a first boss."""
from copy import deepcopy
from contextlib import redirect_stdout
from io import StringIO
import math
import unittest
from unittest.mock import patch

from swcli import cli
from swcli.hosts.windows_profile_material import axes_for, _model_m, _point_in_sketch, blind_cut
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.sdk import Client, ProtocolError, check_batch, parse_batch_plan
from test_batch_profile import plan
from test_profile_extrusion_api import Case, CALL, CTX, SKETCH, DOC, OWNER, OP, envelope


def response(case, mode, gap):
    result = case.run()
    result.update(material=mode, support_distance_mm=gap)
    p = result["geometry_verification"]
    p.update(before_volume_mm3=50000., before_area_mm2=10000., before_face_count=6)
    effective = result["depth_mm"]-gap
    p["volume_mm3"] = 50000.+(-1 if mode == "cut" else 1)*result["profile"]["net_area_mm2"]*effective
    p["area_mm2"] = 10000.+result["profile"]["perimeter_mm"]*effective
    p["face_count"] = 6+1+p["outer_segment_count"]+2*p["hole_count"]
    if mode == "cut":
        result["feature"].update(type="Cut", native_type="Cut", kind="cut-extrude")
        result["definition"].pop("merge")
        result["definition"].update(reverse_direction=False, feature_scope=True)
    else:
        result["definition"].update(merge=True)
    return result


class MaterialTests(unittest.TestCase):
    def test_frame_round_trip_and_orientation(self):
        frame = [0, 0, 1, 0, 1, 0, -1, 0, 0, .002, .004, -.009, 1, 0, 0, 0]
        axes = axes_for(frame)
        p = [17, -3, 6]
        self.assertLess(math.dist(_point_in_sketch([1000*v for v in _model_m(p, axes)], axes), p), 1e-10)
        for i, value in ((2, -1), (1, 0.25), (12, .5), (10, math.nan)):
            with self.assertRaises(ValueError):
                axes_for(frame[:i]+[value]+frame[i+1:])

    def test_cut_direction_and_no_retry(self):
        from unittest.mock import Mock
        manager = Mock()
        blind_cut(manager, 8, True)
        args = manager.FeatureCut4.call_args.args
        self.assertEqual(args[:7], (True, False, False, 0, 0, .008, 0.))
        self.assertEqual(args[17:20], (False, True, True))
        manager.FeatureCut4.assert_called_once()

    def test_bad_distance_or_mode_never_sent(self):
        params = Case().params
        for extra in (dict(material="merge"), dict(support_distance_mm=0),
                      *(dict(material="add", support_distance_mm=g) for g in (True, -1, 5.5, 7., math.nan))):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(params, **extra), **CTX)
        steps = plan()
        steps[-1]["parameters"].update(material="cut")
        check_batch(parse_batch_plan(steps))
        report = check_batch(parse_batch_plan(steps+[dict(operation="document.save"), dict(operation="batch.verify-reopen")]))
        self.assertEqual(report["steps"][-1]["stamp_source"], "reopened")

    def test_receipt_is_bound_to_mode_and_stock(self):
        for mode in ("add", "cut"):
            case = Case()
            actual = response(case, mode, 1.)
            validate_operation_result(OP, actual)
            for k in ("before_volume_mm3", "before_area_mm2", "before_face_count", "face_count"):
                wrong = deepcopy(actual)
                wrong["geometry_verification"][k] += 1
                with self.assertRaises(OperationResultInvalid):
                    validate_operation_result(OP, wrong)
            with patch("swcli.sdk.client.call_daemon", return_value=envelope(actual, request_id=CALL["request_id"])):
                with self.assertRaises(ProtocolError):
                    Client(session_id=OWNER).feature.extrude_profile(**case.params, **CALL)

    def test_all_transports(self):
        for mode in ("add", "cut"):
            case = Case()
            params = dict(case.params, material=mode, support_distance_mm=1.)
            raw = envelope(response(case, mode, 1.), request_id=CALL["request_id"])
            args = ["--session", OWNER, "--request-id", CALL["request_id"], "feature", "extrude-profile",
                    SKETCH, "--profile-id", params["profile_id"], "--depth-mm", "5.5", "--reverse",
                    "--material", mode, "--support-distance-mm", "1", "--document", DOC,
                    "--if-update-stamp", "12", "--lease", CTX["lease_id"], "--json"]
            with patch("swcli.cli.call_daemon", return_value=deepcopy(raw)) as cmd, redirect_stdout(StringIO()) as out:
                self.assertEqual(cli.main(args), 0, out.getvalue())
            with patch("swcli.sdk.client.call_daemon", return_value=deepcopy(raw)) as sdk:
                Client(session_id=OWNER).feature.extrude_profile(**params, **CALL).require_result()
            with patch("swcli.mcp.call_daemon", return_value=deepcopy(raw)) as mcp:
                self.assertTrue(DaemonBridge(session_id=OWNER).call("execute", dict(operation=OP, parameters=params, **CALL))["success"])
            for mock in (cmd, sdk, mcp):
                self.assertEqual(mock.call_args.args, (OP, params))
