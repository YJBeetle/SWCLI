"""Distance mate unit, solve, and no-write boundary controls."""
from types import SimpleNamespace
import unittest

from swcli.assembly_mate_contracts import CREATE, DELETE, OPERATION
from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result

import test_assembly_mate_creation as fixture


class DistanceMateTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixture.AssemblyMateCreationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.doc = self.fx.doc
        self.values = dict(self.fx.values("distance", 0), distance_mm=7.5)
        self.gap_m = .0075

        def solve(draft):
            self.assertEqual(draft.code, 5)
            self.assertEqual(draft.Distance, .0075)
            self.assertIs(draft.IsAdvancedMate, False)
            self.assertIs(draft.FlipDimension, False)
            self.assertEqual(draft.MateAlignment, 0)
            draft.code = 0
            feature = self.fx.create_native(draft)
            feature.GetTypeName2 = "MateDistanceDim"
            feature.GetDefinition = draft
            feature.GetSpecificFeature2.Type = 5
            for rows in self.fx.mates.returned:
                rows[0].Type = 5
            anchor, floating = self.fx.mates.f.components
            pose = list(anchor.Transform2.ArrayData)
            pose[9] = self.gap_m
            floating.Transform2 = SimpleNamespace(ArrayData=pose)
            return feature

        self.doc.CreateMate.side_effect = solve

    def test_distance_stage_solve_and_readonly_observation(self):
        result = self.fx.call(CREATE, self.values)
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["mate"]["distance_mm"], result["mate"]["solved_distance_mm"]), (7.5, 7.5))
        self.doc.CreateMateData.assert_called_once_with(5)
        self.doc.EditRebuild3.assert_called_once()
        self.doc.Save3.assert_not_called()
        self.doc.GetSaveFlag = False
        self.doc.IsOpenedReadOnly = True
        observed = self.fx.call(OPERATION, {}, expected_update_stamp=8)
        self.assertEqual(observed["mates"][0], result["mate"])

    def test_readonly_rejects_limit_and_flipped_definitions(self):
        result = self.fx.call(CREATE, self.values)
        self.assertTrue(result["ok"], result)
        definition = self.fx.mates.features[0].GetDefinition
        self.doc.GetSaveFlag = False
        self.doc.IsOpenedReadOnly = True
        for flag in ("IsAdvancedMate", "FlipDimension"):
            setattr(definition, flag, True)
            with self.subTest(flag=flag), self.assertRaisesRegex(AssemblyTargetObservationError, "non-flipped"):
                self.fx.call(OPERATION, {}, expected_update_stamp=8)
            setattr(definition, flag, False)
        self.doc.Save3.assert_not_called()

    def test_false_solve_preserves_native_attempt_without_verified_mate(self):
        self.gap_m = .008
        result = self.fx.call(CREATE, self.values)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["type"], "MateSolveFailed")
        self.assertTrue(all(result["mutation"].values()))
        self.assertNotIn("mate", result)
        self.doc.Save3.assert_not_called()

    def test_distance_request_range_and_shape(self):
        context = {k: v for k, v in self.fx.context.items() if k != "session_id"}
        for value in (0, 100.1, float("nan"), True, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_operation_request(CREATE, dict(self.values, distance_mm=value), **context)
        with self.assertRaisesRegex(ValueError, "distance_mm"):
            validate_operation_request(CREATE, dict(self.values, kind="coincident"), **context)
        with self.assertRaisesRegex(ValueError, "distance_mm"):
            validate_operation_request(CREATE, {k: v for k, v in self.values.items() if k != "distance_mm"}, **context)
        self.doc.CreateMateData.assert_not_called()
        self.doc.CreateMate.assert_not_called()

    def test_result_rejects_mismatched_gap_and_distance_delete_remains_closed(self):
        result = self.fx.call(CREATE, self.values)
        for bad, message in (({"solved_distance_mm": 9}, "distances differ"),
                             ({"distance_mm": float("nan")}, "not finite UTF-8 JSON")):
            with self.subTest(bad=bad), self.assertRaisesRegex(OperationResultInvalid, message):
                validate_operation_result(CREATE, dict(result, mate=dict(result["mate"], **bad)))
        self.doc.GetSaveFlag = False
        snapshot = self.fx.call("assembly.mates.targets", {}, expected_update_stamp=8)
        deleted = self.fx.call(DELETE, dict(snapshot_id=snapshot["snapshot_id"], mate_id=result["mate"]["mate_id"]),
                               expected_update_stamp=8)
        self.assertEqual(deleted["error"]["type"], "UnsupportedAssemblyMateScope")
        self.assertFalse(deleted["mutation"]["attempted"])
