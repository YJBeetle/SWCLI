"""Exercise native identity, detached math and controls without launching CAD."""
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
from unittest import TestCase, mock

from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError as Refusal
from swcli.hosts.windows_entity_geometry import EntityGeometryUnavailable
import test_assembly_mate_operations as fixture


CI = Path(__file__).resolve().parents[1] / "scripts/ci"
with mock.patch.object(sys, "path", [str(CI), *sys.path]):
    from gate_support import component_transform as preview
    from gate_support import concentric_fixture as generation

spec = importlib.util.spec_from_file_location("component_gate", CI / "verify-component-transform.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class TransformTests(TestCase):
    def setUp(self):
        self.f = fixture.MateListTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.addCleanup(self.no_mutation)
        self.f.group.GetFirstSubFeature = None
        self.f.all_features = self.f.top
        self.parts = self.f.f.components
        self.fixed, self.moving = self.parts
        for i, item in enumerate(self.parts):
            item.IsSpeedPak = False
            item.persist = bytes([i + 1])
            item.GetMates.return_value = None
            item.SetTransformAndSolve2 = mock.Mock(side_effect=AssertionError("unexpected move"))
        self.resolve = self.f.f.extension.GetObjectByPersistReference3
        self.resolve.side_effect = lambda ref, _: (self.parts[ref.value[0]-1], 0)
        self.f.f.modules["pythoncom"].VT_R8 = 5
        self.f.f.modules["pythoncom"].VT_DISPATCH = 9
        self.math = NS(_FlagAsMethod=mock.Mock(),
                       CreatePoint=lambda a: NS(MultiplyTransform=lambda t: self.multiply(a.value, t.ArrayData)),
                       CreateTransform=mock.Mock(side_effect=lambda a: NS(ArrayData=a.value)))
        self.f.app.GetMathUtility = lambda: self.math
        self.args = dict(assembly_path=self.f.asm.GetPathName, source_path=self.f.part.GetPathName,
                         expected_stamp=7, configuration="Default",
                         component_names=self.f.f.names)

    def no_mutation(self):
        self.f.app.ActivateDoc3.assert_not_called()
        self.f.asm.Save3.assert_not_called()
        self.f.asm.CreateMate.assert_not_called()
        self.f.asm.CreateMateData.assert_not_called()
        for item in self.parts:
            item.SetTransformAndSolve2.assert_not_called()

    def multiply(self, p, t):
        return NS(ArrayData=[sum(p[j]*t[3*j+i] for j in range(3)) + t[9+i] for i in range(3)])

    def observe(self, **changes):
        args = dict(self.args, source_document=self.f.part, source_configuration="Default",
                    target=self.moving.Name2, translation_mm=(5., -2., 1.), rotation_z_deg=90.)
        return preview.observe(self.f.app, self.f.asm, **{**args, **changes})

    def test_rotation_at_translated_origin_and_reopen_by_old_references(self):
        result, old = self.observe()
        self.assertFalse(result["write_authorized"])
        self.assertFalse(result["public_acceptance"])
        self.assertFalse(result["prior_references_checked"])
        self.assertEqual(result["current_points_m"][0], [.02, 0, 0])
        self.assertEqual(result["proposed_points_m"][0], [.025, -.002, .001])
        self.assertAlmostEqual(result["proposed_points_m"][1][1], .008)
        self.assertAlmostEqual(result["proposed_points_m"][2][0], .015)
        self.assertEqual(self.moving.Transform2.ArrayData[9:12], [.02, 0, 0])
        json.dumps(result, allow_nan=False)
        self.f.asm.stamp_reader.return_value = 8
        self.moving.persist = b"\x02new"
        self.f.asm.GetComponents.side_effect = lambda _: self.parts[::-1]
        again, _ = self.observe(expected_stamp=8, previous=old)
        self.assertTrue(again["prior_references_checked"])
        self.assertEqual(self.resolve.call_count, 6)
        self.assertNotEqual(result["reference_sha256"], again["reference_sha256"])

    def test_noncommuting_root_rotation_and_translation_only(self):
        # The current local Y axis points along root Z. Root Z rotation preserves it.
        self.moving.Transform2.ArrayData[:9] = [1,0,0, 0,0,1, 0,-1,0]
        result, _ = self.observe(rotation_z_deg=-90, translation_mm=[0, 0, 0])
        for actual, expected in zip(result["proposed_transform"][:9], [0,-1,0, 0,0,1, -1,0,0]):
            self.assertAlmostEqual(actual, expected)
        result, _ = self.observe(rotation_z_deg=0)
        self.assertEqual(result["proposed_transform"][:9], self.moving.Transform2.ArrayData[:9])

    def test_invalid_request_and_stale_before_catalog(self):
        for changes in (dict(expected_stamp=True), dict(expected_stamp=8), dict(target="missing"),
                        dict(rotation_z_deg=181), dict(rotation_z_deg=float("inf")),
                        dict(rotation_z_deg=False), dict(translation_mm=[101, 0, 0]),
                        dict(translation_mm=[0, 0]), dict(translation_mm=[0, float("nan"), 0]),
                        dict(translation_mm=[0, 0, 0], rotation_z_deg=0), dict(component_names=["a", "A"])):
            with self.subTest(changes=changes), self.assertRaises((Refusal, EntityGeometryUnavailable)):
                self.observe(**changes)
        self.f.asm.GetComponents.assert_not_called()

    def test_unsafe_assembly_or_wrong_instance(self):
        for obj, name, value in (
            (self.f.app, "ActiveDoc", self.f.part), (self.f.asm, "IsOpenedReadOnly", False),
            (self.f.asm, "GetSaveFlag", True), (self.f.asm.Extension, "NeedsRebuild2", 1),
            (self.f.asm.SelectionManager, "GetSelectedObjectCount2", lambda _: 1),
            (self.f.part, "IsOpenedViewOnly", True), (self.moving, "IsVirtual", True),
            (self.moving, "IsSpeedPak", True), (self.moving, "GetSuppression2", 1),
            (self.moving, "GetModelDoc2", lambda: NS(**vars(self.f.part))),
            (self.moving, "ReferencedConfiguration", "peer"), (self.moving, "IsFixed", True),
        ):
            with self.subTest(member=name), mock.patch.object(obj, name, value), self.assertRaises(Refusal):
                self.observe()
        for changes in (dict(target=self.fixed.Name2), dict(component_names=self.f.f.names[::-1]),
                        dict(source_document=object()), dict(source_configuration="peer"), dict(configuration="peer")):
            with self.subTest(changes=changes), self.assertRaises(Refusal):
                self.observe(**changes)
        self.resolve.assert_not_called()
        self.math.CreateTransform.assert_not_called()

    def test_tree_or_either_instance_mate_vetoes_preview(self):
        for item in self.parts:
            item.GetMates.return_value = (object(),)
            with self.assertRaisesRegex(Refusal, "component has mates"):
                self.observe()
            item.GetMates.return_value = ()
        self.f.all_features = self.f.top + self.f.features
        self.f.group.GetFirstSubFeature = self.f.features[0]
        with self.assertRaisesRegex(Refusal, "mated assembly"):
            self.observe()
        self.resolve.assert_not_called()
        self.math.CreateTransform.assert_not_called()

    def test_mirror_scale_shear_nonunit_and_nonfinite_refused_on_both(self):
        for item in self.parts:
            for index, value in ((0,-1), (12,2), (1,.000001), (4,1.5), (10,float("inf")), (5, True)):
                pose = item.Transform2.ArrayData.copy()
                pose[index] = value
                with self.subTest(index=index), mock.patch.object(item.Transform2, "ArrayData", pose), \
                        self.assertRaises((Refusal, EntityGeometryUnavailable)):
                    self.observe()
        self.math.CreateTransform.assert_not_called()

    def test_identity_drift_even_when_names_and_stamps_match(self):
        _, prior = self.observe()
        with self.assertRaisesRegex(Refusal, "wrong persistent instance"):
            self.observe(previous=prior._replace(references=prior.references[::-1]))
        with self.assertRaisesRegex(Refusal, "request or fixture"):
            self.observe(previous=prior, rotation_z_deg=10)
        self.moving.Transform2.ArrayData[9] = .021
        with self.assertRaisesRegex(Refusal, "reopened pose"):
            self.observe(previous=prior)
        Path(self.args["source_path"]).write_bytes(b"different")
        with self.assertRaisesRegex(Refusal, "request or fixture"):
            self.observe(previous=prior)

    def test_native_math_and_postconditions_are_independent(self):
        self.math.CreateTransform.side_effect = lambda _: self.moving.Transform2
        with self.assertRaisesRegex(Refusal, "native transform differs"):
            self.observe()
        with mock.patch.object(self, "multiply", return_value=NS(ArrayData=[0,0,0])), \
                self.assertRaisesRegex(Refusal, "basis point"):
            self.observe()

        def drift(a):
            self.fixed.Transform2.ArrayData[10] = .03
            return NS(ArrayData=a.value)

        self.math.CreateTransform.side_effect = drift
        with self.assertRaisesRegex(Refusal, "instance changed"):
            self.observe()

    def test_generated_controls_and_same_fixture_reopen(self):
        row = {}
        _, old = gate.check(self.f.app, self.f.asm, self.f.part, "free", self.args, row, None)
        self.assertEqual(set(row), {"stale", "swapped", "fixed"})
        result, _ = gate.check(self.f.app, self.f.asm, self.f.part, "free", self.args, {}, old)
        self.assertTrue(result["prior_references_checked"])
        self.f.all_features = self.f.top + self.f.features
        self.f.group.GetFirstSubFeature = self.f.features[0]
        refusal, _ = gate.check(self.f.app, self.f.asm, self.f.part, "mated", self.args, {}, None)
        self.assertTrue(refusal["refused"])

    def test_supervised_scenario_generates_pair_before_readonly_observation(self):
        case, saved, opened, mated = self.run_scenario(gate.probe)
        self.assertEqual(mated, [0])
        self.assertEqual(saved, ["cylinder.SLDPRT", "free.SLDASM", "mated.SLDASM"])
        self.assertEqual(opened.count("cylinder.SLDPRT"), 6)
        self.assertEqual(self.math.CreateTransform.call_count, 2)
        for label in ("free", "mated"):
            for phase in ("initial", "reopen"):
                row = json.loads((self.f.f.folder / f"{label}-{phase}.json").read_text())
                self.assertEqual(row["remaining_after_assembly_close"], 0)
                if label == "free":
                    self.assertEqual(row["result"]["prior_references_checked"], phase == "reopen")
                else:
                    self.assertTrue(row["result"]["refused"])

    def test_original_concentric_probe_still_uses_both_mates_and_reopens(self):
        def observation(app, doc, *, component_names, expected_stamp, expected_alignment, previous=None, **kw):
            if expected_stamp != 7:
                raise Refusal("stale update stamp")
            if component_names != self.f.f.names:
                raise Refusal("expected fixed and floating instances in that order")
            anti = int(expected_alignment == "anti-aligned")
            return dict(alignment=expected_alignment, native_alignment=anti, signed_dot=1-2*anti,
                        offset_mm=0, assembly_sha256=expected_alignment, assembly={"configuration": "Default"},
                        source_sha256="same", source_configuration="Default", source_cylinder={},
                        prior_references_checked=previous == expected_alignment, write_authorized=False), expected_alignment

        with mock.patch.object(generation, "observe", side_effect=observation) as reads:
            case, saved, _, mated = self.run_scenario(generation.probe)
        self.assertEqual(saved, ["cylinder.SLDPRT", "aligned.SLDASM", "anti-aligned.SLDASM"])
        self.assertEqual(mated, [0, 1])
        self.assertEqual(case["comparison"]["signed_dots"], [1, -1])
        self.assertEqual(reads.call_count, 12)
        self.math.CreateTransform.assert_not_called()

    def run_scenario(self, probe):
        output = self.f.f.folder
        self.f.app.GetDocumentCount = 0
        self.f.app.CloseDoc = mock.Mock()
        saved, opened, mated = [], [], []
        source, assembly = self.f.part, self.f.asm

        def save(path, document):
            saved.append(Path(path).name)
            Path(path).write_bytes(b"generated")
            return dict(ok=True, save_errors=0, save_warnings=0)

        def open_document(path, *, app, mode, read_only):
            self.assertEqual((app, mode, read_only), (self.f.app, "resolved", True))
            opened.append(Path(path).name)
            doc = source if Path(path).suffix == ".SLDPRT" else assembly
            doc.GetPathName = path
            if doc is source:
                for part in self.parts:
                    part.GetPathName = path
            return dict(ok=True, api_errors=0), doc

        def add(*, z_mm, **kw):
            i = int(z_mm / 30)
            return dict(ok=True, component_count_after=i + 1,
                        component=dict(name=self.parts[i].Name2, configuration="Default"))

        def mate(app, part, asm, index, call):
            mated.append(index)
            self.f.all_features = self.f.top + self.f.features
            self.f.group.GetFirstSubFeature = self.f.features[0]
            return self.f.f.names

        case, live = {}, {}
        with mock.patch.multiple(generation,
                create_part_windows_with_handle=lambda **kw: (dict(ok=True), source),
                create_circle_sketch_windows_with_handle=lambda **kw: (dict(ok=True), object()),
                extrude_sketch_windows_with_handle=lambda **kw: (dict(ok=True), object()),
                create_assembly_windows_with_handle=lambda **kw: (dict(ok=True), assembly),
                add_part_component_windows=add, create_mate=mate,
                open_windows_document_with_handle=open_document, save_as_native_windows=save):
            probe(self.f.app, output, None, "front", False, lambda _, fn: fn(), case, {}, live)
        self.assertTrue(case["success"])
        self.assertIsNone(live["document"])
        return case, saved, opened, mated
