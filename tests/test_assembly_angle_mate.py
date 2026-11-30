"""Directed angle creation, solve, reference identity and read-only controls."""
import math
from types import SimpleNamespace
import unittest

from swcli.assembly_mate_contracts import CREATE, DELETE, OPERATION
from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result

import test_assembly_mate_create_gate as gate_fixture
import test_assembly_mate_creation as fixture


class AngleMateTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixture.AssemblyMateCreationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.doc = self.fx.doc
        self.native = self.fx.mates.f
        self.reference = self.native.resolved[1]
        surface = self.native.source_faces[1].GetSurface()
        surface.IsPlane, surface.IsCylinder = True, False
        surface.PlaneParams = (0, 0, 1, 0, 0, .02)
        for face in (self.native.source_faces[1], *self.native.resolved[1::2],
                     *self.native.mapped[1::2], *(rows[1] for rows in self.native.body_faces)):
            face.Normal = (0, 0, 1)
        self.set_rotation(90)
        self.values = dict(self.fx.values("angle"), angle_deg=35, reference_face_index=1)
        self.solution = 35
        self.wrong_reference = False

        def solve(draft):
            self.assertEqual(draft.code, 6)
            self.assertAlmostEqual(draft.Angle, math.radians(35))
            self.assertIs(draft.ReferenceEntity, self.reference)
            self.assertIs(draft.IsAdvancedMate, False)
            self.assertIs(draft.FlipDimension, False)
            self.assertEqual(draft.MateAlignment, 0)
            draft.code = 0
            feature = self.fx.create_native(draft)
            feature.GetTypeName2 = "MatePlanarAngleDim"
            feature.GetDefinition = draft
            tree = feature.GetSpecificFeature2
            first, second = tuple(tree.MateEntity(i) for i in range(2))
            direction = SimpleNamespace(ReferenceComponent=self.native.components[0], Reference=self.reference)
            tree.Type = 6
            tree.GetMateEntityCount = 3
            tree.refs = [direction, second, first]
            tree.MateEntity = lambda i: tree.refs[i]
            for i, rows in enumerate(self.fx.mates.returned):
                actual = rows[0]
                actual.Type = 6
                actual.GetMateEntityCount = 3
                actual.refs.insert(i, direction)
                actual.MateEntity.side_effect = lambda j, actual=actual: actual.refs[j]
            if self.wrong_reference:
                draft.ReferenceEntity = self.native.resolved[3]
            self.set_rotation(self.solution)
            return feature

        self.doc.CreateMate.side_effect = solve

    def set_rotation(self, degrees):
        radians = math.radians(degrees)
        c, s = math.cos(radians), math.sin(radians)
        self.native.components[1].Transform2 = SimpleNamespace(ArrayData=[c, s, 0, -s, c, 0, 0, 0, 1,
                                                                           0, 0, 0, 1, 0, 0, 0])

    def test_precise_native_angle_solve_and_readonly(self):
        result = self.fx.call(CREATE, self.values)
        self.assertTrue(result["ok"], result)
        row = result["mate"]
        self.assertAlmostEqual(row["angle_deg"], 35)
        self.assertAlmostEqual(row["solved_angle_deg"], 35)
        self.assertEqual(row["direction_reference"],
                         dict(component_name="anchor-1", face_index=1, surface_kind="plane"))
        self.doc.CreateMateData.assert_called_once_with(6)
        self.doc.EditRebuild3.assert_called_once()
        self.doc.Save3.assert_not_called()
        self.doc.GetSaveFlag = False
        self.doc.IsOpenedReadOnly = True
        definition = self.fx.mates.features[0].GetDefinition
        definition.faces = tuple(reversed(definition.faces))
        listed = self.fx.call(OPERATION, {}, expected_update_stamp=8)
        self.assertEqual(listed["mates"], [row])

    def test_mirrored_solution_preserves_partial_mutation_and_discards_verified_result(self):
        self.solution = -35
        receipt = self.fx.call(CREATE, self.values)
        self.assertEqual(receipt["error"]["type"], "MateSolveFailed")
        self.assertTrue(all(receipt["mutation"].values()))
        self.assertNotIn("mate", receipt)
        self.doc.Save3.assert_not_called()

    def test_wrong_native_reference_is_rejected_after_create(self):
        self.wrong_reference = True
        receipt = self.fx.call(CREATE, self.values)
        self.assertFalse(receipt["ok"])
        self.assertIn("distinct plane on the fixed instance", receipt["error"]["message"])
        self.assertTrue(receipt["mutation"]["may_have_changed"])
        self.doc.Save3.assert_not_called()

    def test_wrong_side_refuses_before_create_mate_data(self):
        self.set_rotation(-90)
        values = dict(self.fx.values("angle"), angle_deg=35, reference_face_index=1)
        receipt = self.fx.call(CREATE, values)
        self.assertEqual(receipt["error"]["type"], "MateTargetMismatch")
        self.assertFalse(receipt["mutation"]["may_have_changed"])
        self.doc.CreateMateData.assert_not_called()

    def test_definition_drift_and_verification_contract(self):
        success = self.fx.call(CREATE, self.values)
        row = success["mate"]
        with self.assertRaisesRegex(OperationResultInvalid, "signed solved mate angles differ"):
            validate_operation_result(CREATE, dict(success, mate=dict(row, solved_angle_deg=145)))
        self.doc.GetSaveFlag = False
        snapshot = self.fx.call("assembly.mates.targets", {}, expected_update_stamp=8)
        refused = self.fx.call(DELETE, dict(snapshot_id=snapshot["snapshot_id"], mate_id=row["mate_id"]),
                               expected_update_stamp=8)
        self.assertEqual(refused["error"]["type"], "UnsupportedAssemblyMateScope")
        self.assertFalse(refused["mutation"]["attempted"])
        self.doc.IsOpenedReadOnly = True
        self.fx.mates.features[0].GetDefinition.FlipDimension = True
        with self.assertRaisesRegex(AssemblyTargetObservationError, "unflipped angle"):
            self.fx.call(OPERATION, {}, expected_update_stamp=8)
        self.doc.Save3.assert_not_called()

    def reopen(self):
        result = self.fx.call(CREATE, self.values)
        self.assertTrue(result["ok"], result)
        self.doc.GetSaveFlag = False
        self.doc.IsOpenedReadOnly = True
        return self.fx.mates.features[0]

    def test_missing_typed_endpoint_and_reference_are_rejected(self):
        definition = self.reopen().GetDefinition
        original = definition.faces
        definition.faces = original[:1]
        with self.assertRaisesRegex(AssemblyTargetObservationError, "must have two EntitiesToMate"):
            self.fx.call(OPERATION, {}, expected_update_stamp=8)
        definition.faces = original
        definition.ReferenceEntity = None
        with self.assertRaisesRegex(AssemblyTargetObservationError, "angle definition direction is missing"):
            self.fx.call(OPERATION, {}, expected_update_stamp=8)

    def test_duplicate_typed_endpoint_and_implied_direction_are_rejected(self):
        definition = self.reopen().GetDefinition
        fixed, floating = definition.faces
        definition.faces = (fixed, fixed)
        with self.assertRaisesRegex(AssemblyTargetObservationError, "different planned instance"):
            self.fx.call(OPERATION, {}, expected_update_stamp=8)
        definition.faces = (fixed, floating)
        definition.ReferenceEntity = fixed
        with self.assertRaisesRegex(AssemblyTargetObservationError, "distinct plane on the fixed instance"):
            self.fx.call(OPERATION, {}, expected_update_stamp=8)

    def test_implied_third_entity_and_wrong_third_face_are_rejected(self):
        tree = self.reopen().GetSpecificFeature2
        tree.GetMateEntityCount = 2
        with self.assertRaisesRegex(AssemblyTargetObservationError, "native count was 2"):
            self.fx.call(OPERATION, {}, expected_update_stamp=8)
        tree.GetMateEntityCount = 3
        tree.refs[0] = SimpleNamespace(
            ReferenceComponent=self.native.components[1], Reference=self.native.resolved[3])
        with self.assertRaisesRegex(AssemblyTargetObservationError, "differ from the typed endpoints and direction"):
            self.fx.call(OPERATION, {}, expected_update_stamp=8)

    def test_component_duplicate_and_incorrect_native_owner_are_rejected(self):
        self.reopen()
        actual = self.fx.mates.returned[1][0]
        original = actual.refs[1]
        actual.refs[1] = actual.refs[2]
        with self.assertRaisesRegex(AssemblyTargetObservationError, "IMate2 repeats an entity"):
            self.fx.call(OPERATION, {}, expected_update_stamp=8)
        actual.refs[1] = SimpleNamespace(
            ReferenceComponent=self.native.components[1], Reference=original.Reference)
        with self.assertRaisesRegex(AssemblyTargetObservationError, "reference component disagrees"):
            self.fx.call(OPERATION, {}, expected_update_stamp=8)
        self.doc.Save3.assert_not_called()

    def test_request_validation_checks_exact_kind_and_reference(self):
        context = {k: v for k, v in self.fx.context.items() if k != "session_id"}
        for change in (dict(angle_deg=float("nan")), dict(angle_deg=90), dict(angle_deg=0),
                       dict(reference_face_index=0), dict(reference_face_index=True),
                       dict(kind="coincident"), dict(distance_mm=7.5)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_operation_request(CREATE, dict(self.values, **change), **context)
        for field in ("angle_deg", "reference_face_index"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                validate_operation_request(CREATE, {k: v for k, v in self.values.items() if k != field}, **context)
        self.doc.CreateMateData.assert_not_called()


class AngleGateTests(unittest.TestCase):
    def test_fixture_controls_and_signed_reopen_check(self):
        gate = gate_fixture.creation
        stem = gate.ANGLE_SOURCE.removesuffix(".SLDPRT")

        def plane(index, axis, sign, coordinate):
            normal, point = [0, 0, 0], [0, 0, 0]
            normal[axis], point[axis] = sign, coordinate
            return dict(index=index, exact_native_owner=True, geometry=dict(
                surface_kind="plane", surface_geometry=dict(plane=dict(outward_normal=normal, point_mm=point))))

        faces = [plane(n, axis, sign, coordinate) for n, (axis, sign, coordinate) in enumerate(
            ((0, 1, 50), (0, -1, -50), (1, 1, 25), (1, -1, -25), (2, 1, 20), (2, -1, 0)))]
        source = "C:/fixture/" + gate.ANGLE_SOURCE
        state = dict(readonly=True, modified=False, view_only=False, path=source, configuration="Default")
        rows = [dict(faces=faces, source_state=state, name=f"{stem}-{i+1}", fixed=i == 0,
                     transform=[1,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0]) for i in range(2)]
        census = dict(components=rows)
        endpoints = gate.selection(census, "angle", source, "Default")
        baseline, ref, wrong = gate._angle_baseline(census, "angle")
        self.assertEqual(baseline, {"initial_signed_angle_deg": 90})
        self.assertEqual([row["face_index"] for row in (*endpoints, ref, wrong)], [0, 2, 4, 1])
        params = gate._parameters("angle", "mc-" + "1" * 64, endpoints, ref)
        self.assertEqual((params["angle_deg"], params["reference_face_index"]), (35, 4))
        parser = gate_fixture.cli.build_parser()
        argv = ["assembly", "mates", "create", "angle", "--angle-deg", "35", "--reference-face-index", "4",
                "--snapshot-id", params["snapshot_id"], "--fixed-face-index", "0", "--floating-face-index", "2",
                "--document", "d-000000", "--if-update-stamp", "7", "--lease", "l-000000000000", "--json"]
        self.assertEqual(gate_fixture.cli._typed_operation(parser.parse_args(argv))[1], params)
        row = dict(kind="angle", alignment="aligned", endpoints=endpoints, name="Angle1",
                   angle_deg=35, solved_angle_deg=35, direction_reference=ref)
        self.assertEqual(gate._mate_definition(row, "angle", endpoints, ref), row)
        for changed in (dict(solved_angle_deg=-35), dict(solved_angle_deg=145), dict(direction_reference=wrong)):
            with self.subTest(changed=changed), self.assertRaises(RuntimeError):
                gate._mate_definition(dict(row, **changed), "angle", endpoints, ref)
