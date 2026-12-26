"""Public scan-solids distance observations and request-bound receipts."""

import copy
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

import test_scan_solids_api as fixtures
from swcli import PROTOCOL_VERSION, cli
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client, ProtocolError


OP = "assembly.scan-solids"
KEY = "distance_observations"


def observations(samples):
    rows = []
    for sample in samples:
        angle = sample["angle_deg"]
        if sample["overlap_mm3"] > 0:
            row = dict(state="overlap", distance_mm=None, points_mm=[])
        elif angle == 0:
            row = dict(state="positive_witness", distance_mm=2, points_mm=[[0, 0, 0], [2, 0, 0]])
        elif angle == 2:
            row = dict(state="zero_witness", distance_mm=0, points_mm=[[1, 0, 0], [1, 0, 0]])
        else:
            row = dict(state="unknown", distance_mm=None, points_mm=[], stage="ClosestDistance",
                       error=dict(type="RuntimeError", message="native distance unavailable"))
        if "sample_index" in sample:
            row["sample_index"] = sample["sample_index"]
        rows.append(dict(row, angle_deg=angle))
    return rows


class SolidDistanceApiTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ScanSolidsApiTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.params = self.fixture.parameters
        self.context = self.fixture.context
        self.report = self.fixture.report
        self.client = Client(session_id="reader")
        self.bridge = DaemonBridge(session_id="reader")

    def argv(self, params):
        keys = {key: key.replace("_", "-") for key in params}
        keys.update(part_document_id="part-document", moving_part_document_id="moving-part-document")
        args = ["--session", "reader", "--request-id", "scan", "assembly", "scan-solids",
                "--document", self.context["document_id"], "--if-update-stamp", "12", "--json"]
        for key, value in params.items():
            if key in ("interference_details", "interference_faces"):
                if value:
                    args.append("--" + keys[key])
            elif key != "observe_distance":
                args.extend((f"--{keys[key]}", value if isinstance(value, str) else json.dumps(value)))
        if params.get("observe_distance"):
            args.append("--observe-distance")
        return args

    def envelope(self, result):
        return dict(api_version=PROTOCOL_VERSION, request_id="scan", duration_ms=1,
                    success=True, result=result)

    def execute(self, params):
        return self.bridge.call("execute", dict(operation=OP, parameters=params, request_id="scan", **self.context))

    def sdk(self, params):
        return self.client.assembly.scan_solids(**params, **self.context, request_id="scan")

    def assert_public_success(self, result):
        wire = self.envelope(result)
        with patch("swcli.cli.call_daemon", return_value=wire) as command, redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(self.argv(self.params)), 0)
            self.assertEqual(json.loads(output.getvalue())[KEY], self.report[KEY])
        with patch("swcli.sdk.client.call_daemon", return_value=wire) as sdk:
            self.assertEqual(self.sdk(self.params).require_result(), result)
        with patch("swcli.mcp.call_daemon", return_value=wire) as mcp:
            self.assertEqual(self.execute(self.params), wire)
        for transport in (command, sdk, mcp):
            transport.assert_called_once()
            self.assertEqual(transport.call_args.args, (OP, self.params))

    def test_adaptive_assembly_axis_probes_interior_and_binds_distance_rows(self):
        from swcli.assembly_motion import scan

        self.params.update(angles_deg=[0, 360], adaptive_depth=2, transition_divisions=1,
                           observe_distance=True, moving_translation_mm=[1, 0, 0])
        self.report.update(scan([0, 360], lambda a: [2.] if a == 180 else [],
                                volume_limit_mm3=3, adaptive_depth=2))
        self.report.update(moving_translation_mm=[1, 0, 0], distance_observations=observations(self.report["samples"]))
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.fixture.host.call_args.kwargs["adaptive_depth"], 2)
        self.assertEqual(result["midpoint_probe_count"], 1)
        self.assertFalse(result["continuous_clearance_verified"])
        self.assertEqual([r["angle_deg"] for r in result[KEY]], [0, 90, 135, 180, 225, 270, 360])
        self.assertEqual(result[KEY][3]["state"], "overlap")
        self.assert_public_success(result)
        self.report.pop("adaptive_depth")
        self.assertFalse(self.fixture.run_scan()["ok"])

    def test_signed_offset_with_assembly_follower_and_moving_translation(self):
        self.params.update(follower_axis=[0, 0, -1], follower_pivot_mm=[0, 0, 0],
                           follower_ratio=-.5, follower_phase_deg=30, follower_offset_mm=-4,
                           observe_distance=True, moving_translation_mm=[0, 0, 2])
        rows = self.report["samples"]
        self.report.update(follower_offset_mm=-4, moving_translation_mm=[0, 0, 2],
                           follower_angles_deg=[30 - r["angle_deg"] / 2 for r in rows],
                           distance_observations=observations(rows))
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.fixture.host.call_args.kwargs["follower_offset_mm"], -4)
        self.assert_public_success(result)
        for key in ("follower_axis", "follower_pivot_mm", "follower_ratio"):
            bad = self.params.copy()
            del bad[key]
            with self.assertRaises(ValueError):
                validate_operation_request(OP, bad, **self.context)
        self.report["follower_offset_mm"] = 4
        self.assertFalse(self.fixture.run_scan()["ok"])

    def test_explicit_follower_angles_hold_reverse_and_bind_reply(self):
        from swcli.assembly_motion import scan

        self.params.update(angles_deg=[180, 90, 0], transition_divisions=1,
                           follower_axis=[0, 0, 1], follower_pivot_mm=[0, 0, 0],
                           follower_schedule_deg=[90, 90, -30], follower_offset_mm=1, observe_distance=True)
        self.report.update(scan([180, 90, 0], lambda a, i: [1.] if a == 180 else [], volume_limit_mm3=3, indexed=True))
        self.report.update(follower_angles_deg=[90, 90, -30], follower_offset_mm=1,
                           distance_observations=observations(self.report["samples"]))
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assert_public_success(result)
        follower = self.fixture.host.call_args.kwargs["follower"]
        self.assertEqual(follower["follower_schedule_deg"], [90, 90, -30])
        self.assertNotIn("follower_ratio", follower)
        altered = dict(result, follower_angles_deg=[90, 90, 30])
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, altered)
        altered["follower_schedule_deg"] = [90, 90, 30]
        wire = self.envelope(altered)
        with patch("swcli.sdk.client.call_daemon", return_value=wire), self.assertRaises(ProtocolError):
            self.sdk(self.params)
        with patch("swcli.cli.call_daemon", return_value=wire), redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(self.argv(self.params)), 1)
            self.assertTrue(json.loads(output.getvalue())["outcome_unknown"])
        with patch("swcli.mcp.call_daemon", return_value=wire):
            self.assertTrue(self.execute(self.params)["outcome_unknown"])

    def test_invalid_schedule_prevents_dispatch(self):
        valid = dict(self.params, transition_divisions=1, follower_axis=[0, 0, 1],
                     follower_pivot_mm=[0, 0, 0], follower_schedule_deg=[0, 45, 0])
        for bad in ([0, 1], [1, 2, 3, 4], [0, 0, True], [0, 0, 3601], [0, float("nan"), 0]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(valid, follower_schedule_deg=bad), **self.context)
        for key, value in (("follower_phase_deg", 0), ("follower_ratio", -1),
                           ("adaptive_depth", 1), ("transition_divisions", 2)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(valid, **{key: value}), **self.context)
        for key in ("follower_axis", "follower_pivot_mm"):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, {k: v for k, v in valid.items() if k != key}, **self.context)

    def test_paired_translation_and_follower_schedules_are_ordered(self):
        from swcli.assembly_motion import scan

        shifts = [[1, 0, 0], [-1, 1, 0], [0, 0, 0]]
        key = "moving_translation_schedule_mm"
        self.params.update(angles_deg=[180, 90, 0], transition_divisions=1,
                           follower_axis=[0, 0, 1], follower_pivot_mm=[0, 0, 0],
                           follower_schedule_deg=[90, 0, 0], moving_translation_schedule_mm=shifts,
                           observe_distance=True)
        self.report.update(scan([180, 90, 0], lambda a, i: [2.] if a else [], volume_limit_mm3=3, indexed=True))
        self.report.update(follower_angles_deg=[90, 0, 0], moving_translation_schedule_mm=copy.deepcopy(shifts),
                           distance_observations=observations(self.report["samples"]))
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assert_public_success(result)
        sent = self.fixture.host.call_args.kwargs[key]
        self.assertEqual(sent, shifts)
        self.assertIsNot(sent[0], shifts[0])
        self.report[key] = shifts[::-1]
        self.assertFalse(self.fixture.run_scan()["ok"])
        del self.report[key]
        self.assertFalse(self.fixture.run_scan()["ok"])
        wire = self.envelope(dict(result, moving_translation_schedule_mm=shifts[::-1]))
        with patch("swcli.sdk.client.call_daemon", return_value=wire), self.assertRaises(ProtocolError):
            self.sdk(self.params)
        with patch("swcli.cli.call_daemon", return_value=wire), redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(self.argv(self.params)), 1)
            self.assertTrue(json.loads(output.getvalue())["outcome_unknown"])
        with patch("swcli.mcp.call_daemon", return_value=wire):
            self.assertTrue(self.execute(self.params)["outcome_unknown"])

    def test_translation_schedule_rejects_ambiguous_or_malformed_inputs(self):
        shifts = [[0, 0, 0], [1000, -1000, .5], [0, 0, 0]]
        valid = dict(self.params, transition_divisions=1, moving_translation_schedule_mm=shifts)
        validate_operation_request(OP, valid, **self.context)
        for rows in (shifts[1:], shifts + [[0, 0, 0]], [0, 1, 2],
                     *([row, *shifts[1:]] for row in ([0, 1], [0, False, 0], [0, float("nan"), 0], [0, 0, 1001]))):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(valid, moving_translation_schedule_mm=rows), **self.context)
        for option in (dict(moving_translation_mm=[0, 0, 0]), dict(transition_divisions=2), dict(adaptive_depth=1)):
            with self.subTest(option=option), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(valid, **option), **self.context)
        self.fixture.gears()
        with self.assertRaises(ValueError):
            validate_operation_request(OP, dict(self.params, transition_divisions=1,
                                       moving_translation_schedule_mm=shifts), **self.context)

    def test_linear_motion_keeps_distinct_samples_at_same_angle(self):
        from swcli.assembly_motion import scan

        shifts = [[x, 0, 0] for x in (0, -2, -3, -1, 0)]
        angles = [0] * len(shifts)
        self.params.update(angles_deg=angles, transition_divisions=1, phase_deg=0,
                           moving_translation_schedule_mm=shifts, observe_distance=True)
        self.report.update(scan(angles, lambda a, i: [i] if i in (1, 2) else [],
                                volume_limit_mm3=3, indexed=True))
        self.report.update(moving_translation_schedule_mm=shifts, distance_observations=observations(self.report["samples"]))
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assert_public_success(result)
        self.assertEqual(result["hit_runs"], [dict(first_index=1, last_index=2, peak_index=2,
                                                  entry_deg=[0, 0], exit_deg=[0, 0])])
        self.assertEqual(result["peak_index"], 2)
        for key in ("samples", KEY):
            for action in ("drop", "swap", "short"):
                bad = copy.deepcopy(result)
                rows = bad[key]
                if action == "drop":
                    del rows[0]["sample_index"]
                elif action == "swap":
                    rows[0], rows[4] = rows[4], rows[0]
                else:
                    rows.pop()
                with self.subTest(key=key, action=action), self.assertRaises(OperationResultInvalid):
                    validate_operation_result(OP, bad)
        del self.params["moving_translation_schedule_mm"]
        with self.assertRaises(ValueError):
            validate_operation_request(OP, self.params, **self.context)

    def test_driver_reversal_and_hold_with_follower_only(self):
        from swcli.assembly_motion import scan

        angles = [0, 180, 180, 0]
        follower = [0, 0, 90, 0]
        self.params.update(angles_deg=angles, transition_divisions=1, follower_schedule_deg=follower,
                           follower_axis=[0, 0, 1], follower_pivot_mm=[0, 0, 0], observe_distance=True)
        self.report.update(scan(angles, lambda a, i: [1.] if i == 1 else [],
                                volume_limit_mm3=3, indexed=True))
        self.report.update(follower_angles_deg=follower, distance_observations=observations(self.report["samples"]))
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assert_public_success(result)
        self.assertEqual([row["angle_deg"] for row in result["samples"]], angles)
        self.assertEqual([row["sample_index"] for row in result[KEY]], list(range(4)))
        self.assertEqual(result["hit_runs"][0]["last_index"], 1)

    def test_interference_pieces_are_optional_and_match_each_sample(self):
        self.params.update(observe_distance=True, interference_details=True)
        self.report[KEY] = observations(self.report["samples"])
        for sample in self.report["samples"]:
            hit = sample["piece_count"] > 0
            pieces = [dict(centroid_mm=[x, 0, 0], volume_mm3=1.) for x in (-1, 1)] if hit else []
            sample.update(piece_count=len(pieces), interference=dict(
                fixed_face_count=int(hit), moving_face_count=2*int(hit), pieces=pieces))
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assert_public_success(result)
        self.assertIs(self.fixture.host.call_args.kwargs["interference_details"], True)
        for change in ("count", "volume", "missing", "empty_faces", "centroid", "disabled"):
            bad = copy.deepcopy(result)
            hit = next(s for s in bad["samples"] if s["piece_count"])
            piece = hit["interference"]["pieces"][0]
            if change == "count":
                hit["piece_count"] = 1
            elif change == "volume":
                piece["volume_mm3"] = .5
            elif change == "missing":
                del hit["interference"]
            elif change == "empty_faces":
                bad["samples"][0]["interference"]["moving_face_count"] = 1
            elif change == "centroid":
                piece["centroid_mm"][0] = float("nan")
            else:
                bad["interference_details"] = False
            with self.subTest(change=change), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)
        self.params.pop("interference_details")
        wire = self.envelope(result)
        with patch("swcli.sdk.client.call_daemon", return_value=wire), self.assertRaises(ProtocolError):
            self.sdk(self.params)
        with patch("swcli.cli.call_daemon", return_value=wire), redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(self.argv(self.params)), 1)
            self.assertTrue(json.loads(output.getvalue())["outcome_unknown"])
        with patch("swcli.mcp.call_daemon", return_value=wire):
            self.assertTrue(self.execute(self.params)["outcome_unknown"])

    def test_face_observations_require_details_and_match_counts(self):
        self.params.update(observe_distance=True, interference_faces=True)
        for extra in ({}, {"interference_details": False}):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.params, **extra), **self.context)
        self.params["interference_details"] = True
        self.report[KEY] = observations(self.report["samples"])
        for sample in self.report["samples"]:
            hit = sample["piece_count"] > 0
            faces = [dict(area_mm2=12., assembly_point_mm=[0, 2, -2], part_point_mm=[0, 2, 3])] if hit else []
            pieces = [dict(centroid_mm=[0, 0, 0], volume_mm3=sample["overlap_mm3"])] if hit else []
            sample["interference"] = dict(fixed_face_count=len(faces), moving_face_count=0,
                                          fixed_faces=faces, moving_faces=[], pieces=pieces)
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assert_public_success(result)
        self.assertIs(self.fixture.host.call_args.kwargs["interference_faces"], True)
        for change in ("missing", "count", "area", "point", "frame", "unexpected"):
            bad = copy.deepcopy(result)
            detail = next(s["interference"] for s in bad["samples"] if s["piece_count"])
            if change == "missing":
                del detail["moving_faces"]
            elif change == "count":
                detail["fixed_faces"].clear()
            elif change == "area":
                detail["fixed_faces"][0]["area_mm2"] = 0
            elif change == "frame":
                detail["fixed_faces"][0]["part_point_mm"][0] += 1e-5
            elif change == "point":
                detail["fixed_faces"][0]["part_point_mm"][0] = float("nan")
            else:
                bad.pop("interference_faces")
            with self.subTest(change=change), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)

    def test_containment_can_have_no_interfering_faces(self):
        self.params["interference_details"] = True
        for sample in self.report["samples"]:
            pieces = [dict(centroid_mm=[0, 0, 0], volume_mm3=sample["overlap_mm3"])] if sample["piece_count"] else []
            sample["interference"] = dict(fixed_face_count=0, moving_face_count=0, pieces=pieces)
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertIsNotNone(result["first_hit_index"])
        for value in (0, 1, "true", None):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.params, interference_details=value), **self.context)

    def test_observation_with_standard_translation(self):
        translation = [2, -3, .25]
        self.params.update(observe_distance=True, moving_translation_mm=translation)
        self.report.update(moving_translation_mm=translation, distance_observations=observations(self.report["samples"]))
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result[KEY], self.report[KEY])
        self.assertEqual({row["state"] for row in result[KEY]},
                         {"positive_witness", "zero_witness", "unknown", "overlap"})
        scanner = self.fixture.host
        scanner.assert_called_once()
        self.assertIs(scanner.call_args.kwargs["observe_distance"], True)
        self.assertEqual(scanner.call_args.kwargs["moving_translation_mm"], translation)
        self.assert_public_success(result)

    def test_observation_with_two_local_gears(self):
        scanner = self.fixture.gears()
        self.params["observe_distance"] = True
        self.report[KEY] = observations(self.report["samples"])
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result[KEY], self.report[KEY])
        scanner.assert_called_once()
        self.assertIs(scanner.call_args.kwargs["observe_distance"], True)
        self.fixture.host.assert_not_called()
        self.assert_public_success(result)

    def test_disabled_or_omitted_option_has_no_distance_report(self):
        for explicit in (False, True):
            if explicit:
                self.params["observe_distance"] = False
            with self.subTest(explicit=explicit):
                result = self.fixture.run_scan()
                self.assertTrue(result["ok"], result)
                self.assertNotIn(KEY, result)
                self.assertFalse(self.fixture.host.call_args.kwargs.get("observe_distance", False))

    def test_invalid_option_is_rejected(self):
        for value in (None, 0, 1, "true", []):
            bad = dict(self.params, observe_distance=value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_operation_request(OP, bad, **self.context)
        with patch("swcli.sdk.client.call_daemon") as sdk, self.assertRaises(ValueError):
            self.sdk(dict(self.params, observe_distance="true"))
        sdk.assert_not_called()
        with (patch("swcli.cli.call_daemon") as command, redirect_stderr(StringIO()),
              self.assertRaises(SystemExit)):
            cli.main(self.argv(self.params) + ["--observe-distance", "false"])
        command.assert_not_called()
        self.fixture.host.assert_not_called()

    def test_distance_receipt_rejects_wrong_sample_geometry_or_unknown_evidence(self):
        self.params["observe_distance"] = True
        self.report[KEY] = observations(self.report["samples"])
        result = self.fixture.run_scan()
        witness = next(i for i, row in enumerate(result[KEY]) if row["state"] == "positive_witness")
        zero = next(i for i, row in enumerate(result[KEY]) if row["state"] == "zero_witness")
        unknown = next(i for i, row in enumerate(result[KEY]) if row["state"] == "unknown")
        overlap = next(i for i, row in enumerate(result[KEY]) if row["state"] == "overlap")
        for stage in ("fixed", "moving"):
            applicable = copy.deepcopy(result)
            applicable[KEY][unknown]["stage"] = stage
            with self.subTest(stage=stage):
                validate_operation_result(OP, applicable)
        cases = (
            (witness, dict(angle_deg=-45)), (witness, dict(distance_mm=-2)),
            (witness, dict(distance_mm=float("nan"))), (witness, dict(distance_mm=0)),
            (witness, dict(points_mm=[[0, 0], [2, 0]])),
            (zero, dict(distance_mm=2)), (zero, dict(points_mm=[])),
            (unknown, dict(stage="unexpected")), (unknown, dict(error=dict(type="RuntimeError"))),
            (unknown, dict(distance_mm=2)), (overlap, dict(points_mm=[[0, 0, 0], [0, 0, 0]])),
        )
        for index, override in cases:
            corrupted = copy.deepcopy(result)
            corrupted[KEY][index].update(override)
            with self.subTest(override=override), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, corrupted)
        for index, field in ((unknown, "error"), (unknown, "stage")):
            corrupted = copy.deepcopy(result)
            del corrupted[KEY][index][field]
            with self.subTest(field=field), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, corrupted)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(result, **{KEY: result[KEY][:-1]}))

    def test_three_entries_do_not_accept_missing_or_unrequested_observations(self):
        self.params["observe_distance"] = True
        self.report[KEY] = observations(self.report["samples"])
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        missing = {k: v for k, v in result.items() if k != KEY}
        for params, forged in ((self.params, missing), (dict(self.params, observe_distance=False), result)):
            wire = self.envelope(forged)
            with self.subTest(requested=params["observe_distance"]):
                with patch("swcli.cli.call_daemon", return_value=wire) as command, redirect_stdout(StringIO()) as output:
                    self.assertEqual(cli.main(self.argv(params)), 1)
                    self.assertTrue(json.loads(output.getvalue())["outcome_unknown"])
                    command.assert_called_once()
                with patch("swcli.sdk.client.call_daemon", return_value=wire) as sdk, self.assertRaises(ProtocolError):
                    self.sdk(params)
                sdk.assert_called_once()
                with patch("swcli.mcp.call_daemon", return_value=wire) as mcp:
                    refused = self.execute(params)
                    self.assertFalse(refused["success"])
                    self.assertTrue(refused["outcome_unknown"])
                    mcp.assert_called_once()
