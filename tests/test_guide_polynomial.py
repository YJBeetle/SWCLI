from copy import deepcopy
import hashlib
import importlib.util
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli.hosts import windows_equation_guides as guides, windows_parametric_edits as edits
from swcli.operation_schemas import validate_operation_request
from swcli.revolve_geometry import STANDARD_REVOLVE_FRAMES

spec = importlib.util.spec_from_file_location(
    "guide_polynomial", Path(__file__).resolve().parents[1] / "scripts/diagnostics/guide_domain.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def radius(t, edited):
    u = t*(1-t)
    return .0027 + .002*u*(1-u if edited else 1.)


class Polynomial(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        source, copy = (Path(folder.name)/name for name in ("source.sldprt", "copy.sldprt"))
        source.write_bytes(b"ring")
        copy.write_bytes(b"ring")
        self.edited = self.reopened = self.stale = False
        self.curve = dict(segment_id=[1, 2], xyz=probe.XYZ, parameter_range=[0., 1.], length_m=.0302,
                          rotation_and_offsets=[0., 0., 0.], locked=[False, False], angle_range=False,
                          endpoints_m=[[.0027, 0., 0.], [.0027, .03, 0.]])
        self.features = [dict(name=name, kind=kind, suppressed=False, rolled_back=False, index=i)
                         for i, (name, kind) in enumerate((("guide", "3DProfileFeature"), ("cut", "BlendCut"),
                                                         ("axis", "3DProfileFeature"), ("pattern", "CirPattern")))]
        self.features[0]["equation_curves"] = [self.curve]
        self.frame = dict(configuration="A", scope="tree_end", update_stamp=1, features=self.features,
                          equations=[dict(global_variable=True, expression='"bulge" = 2',
                                          configuration_option=2, value=2)])
        native = NS(_oleobj_=object(), Evaluate2=lambda u, order: [radius(u, self.edited), .03*u, 0.])
        guide = NS(Name="guide", _oleobj_=object(), GetTypeName2="3DProfileFeature", GetID=81,
                   GetSpecificFeature2=NS(GetSketchSegments=[NS(_oleobj_=object(), GetCurve=native)]))
        profiles = [NS(_oleobj_=object(), GetTypeName2="ProfileFeature", GetID=i) for i in (79, 80)]
        loft = NS(GetParents=[guide, *profiles], GetID=82)
        self.faces = [NS(_oleobj_=object(), GetClosestPointOn=self.face(i)) for i in range(23)]
        body = NS(_oleobj_=object(), GetFaces=self.faces, GetFaceCount=23)
        self.doc = NS(GetPathName=str(copy), GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
                      SelectionManager=NS(GetSelectedObjectCount2=lambda _: 0), SketchManager=NS(ActiveSketch=None),
                      GetBodies2=lambda *_: [body], ForceRebuild3=Mock(return_value=True),
                      FeatureByName={"guide": guide, "cut": loft, "axis": NS(GetID=95), "pattern": NS(GetID=96)}.__getitem__)
        self.app = NS(GetProcessID=17, GetDocumentCount=1, Visible=False, ActiveDoc=self.doc,
                      IsSame=lambda a, b: int(a is b))
        entry = NS(document=self.doc)
        registry = Mock()
        registry.resolve.return_value = entry
        self.context = NS(app=self.app, documents=registry, document_id="doc", entry=entry, session_id="session",
                          lease_id="lease", expected_update_stamp=1)
        self.args = dict(pid=17, copy=copy, configuration="A", sketch="guide")
        self.writer = dict(**self.args, source=source, segment_id=[1, 2])
        self.write = Mock(side_effect=self.edit)
        for name, value in dict(
                RING=hashlib.sha256(b"ring").hexdigest(), _write_curve=self.write,
                state=lambda doc: ("A", self.frame["update_stamp"], self.edited and not self.reopened),
                inspect_sketch_windows=self.section, spline_parameters=lambda segment: self.curve,
                _outputs=lambda *_: (True, 0., 1., False, False),
                diagnose_active_windows_document=lambda **kw: dict(
                    ok=True, diagnostics=dict(healthy=True, truncated=False), needs_rebuild=0,
                    parametric={**self.frame, "features": self.features})).items():
            patcher = patch.object(probe, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def section(*, sketch_feature, **kw):
        transform = list(STANDARD_REVOLVE_FRAMES["top"])
        transform[11] = 0. if sketch_feature.GetID == 79 else -.03
        return dict(ok=True, editing=False, geometry_complete=True, unit="millimeter",
                    coordinate_system="sketch-local", model_to_sketch_transform=transform,
                    sketch=dict(absorbed=True, owner=dict(name="cut", type="BlendCut")),
                    segments=[dict(construction=False, geometry=dict(kind="arc", complete_circle=True,
                                  radius_mm=.2, center_mm=dict(x=2.5, y=0., z=0.)))])

    def face(self, index):
        def closest(x, y, z):
            r = radius(y/.03, self.edited and not self.stale) if index < 20 else 1.
            angle = index*math.pi/10
            return r*math.cos(angle), y, r*math.sin(angle), 0., 0.
        return closest

    def edit(self, doc, data, before, old, guard, result, *, app):
        self.assertIs(app, self.context.app)
        guard(1)
        self.assertEqual(data["xyz"], ['2.7+"bulge"*t*(1-t)*(1-t*(1-t))', '30*t', '0*t'])
        self.assertEqual(data["parameter_range"], [0., 1.])
        result.update(attempted=True, may_have_changed=True)
        result["completed"].append("SetEquationParameters2")
        self.edited = True
        self.frame["update_stamp"] = 2
        self.curve = dict(old, xyz=data["xyz"], length_m=.0301)
        self.features[0]["equation_curves"] = [self.curve]

    def writer_reference(self):
        report = probe.run_polynomial(self.context, **self.writer)
        self.assertTrue(report["ok"], report.get("error"))
        self.assertEqual(len(report["baseline_samples"]), 3)
        return json.loads(json.dumps(report["after"], allow_nan=False))

    def verify(self, reference):
        return probe.verify_polynomial(self.app, self.doc, reference=reference, reopened=self.reopened, **self.args)

    def test_original_surface_to_quartic_writer_and_reader(self):
        reference = self.writer_reference()
        for reader in (False, True):
            if reader:
                self.reopened = self.doc.IsOpenedReadOnly = True
                self.frame["update_stamp"] = 3
                self.faces.reverse()
            result = self.verify(reference)
            self.assertTrue(result["ok"], result.get("error"))
            for row, expected in zip(result["samples"], (-.0703125, -.125, -.0703125)):
                self.assertEqual(len(row["drift_mm"]), 20)
                for drift in row["drift_mm"]:
                    self.assertAlmostEqual(drift, expected)
                for distance, _ in row["control"]:
                    self.assertAlmostEqual(distance, abs(expected))
        self.write.assert_called_once()
        self.doc.ForceRebuild3.assert_called_once_with(False)

    def test_stale_surfaces_after_successful_expression_readback(self):
        reference = self.writer_reference()
        self.stale = True
        result = self.verify(reference)
        self.assertFalse(result["ok"])
        self.assertEqual(result["stage"], "pattern")
        self.assertIn("outside", result["error"]["message"])

    def test_baseline_position_and_reference_must_be_original(self):
        reference = self.writer_reference()
        reference["baseline_m"][0].reverse()
        self.assertIn("invalid measured baseline", self.verify(reference)["error"]["message"])
        reference["equations"][0]["value"] = 1
        self.assertIn("equations changed", self.verify(reference)["error"]["message"])

    def test_missing_face_blocks_writer(self):
        self.faces.pop()
        result = probe.run_polynomial(self.context, **self.writer)
        self.assertFalse(result["attempted"])
        self.assertEqual(result["stage"], "baseline")
        self.write.assert_not_called()

    def public(self, **changes):
        self.context.operation = "document.set-curve"
        self.doc.GetEquationMgr = NS(GetDisabledEquationCount=0, LinkToFile=False)
        self.curve["domain_quartiles_m"] = [[radius(t, False), .03*t, 0.] for t in (.21, .5, .77)]

        def write(doc, data, before, old, guard, result, *, app):
            self.edit(doc, dict(data, parameter_range=[0., 1.]), before, old, guard, result, app=app)
            self.curve["domain_quartiles_m"] = [[radius(t, True), .03*t, 0.] for t in (.21, .5, .77)]

        plan = dict(configuration="A", sketch="guide", segment_id=[1, 2],
                    xyz=probe.POLYNOMIAL_XYZ, expected_xyz=probe.XYZ)
        with patch.object(edits, "state", probe.state), patch.object(
                edits, "diagnose_active_windows_document",
                lambda **kw: deepcopy(probe.diagnose_active_windows_document(**kw))), patch.object(
                guides, "inspect_sketch_windows", self.section), patch.object(
                edits, "_write_curve", side_effect=write) as setter:
            self.setter = setter
            return edits.edit(self.context, dict(plan, **changes))

    def test_public_quartic_succeeds_once_and_readback_preserves_variable(self):
        result = self.public()
        self.assertTrue(result["ok"], result.get("error"))
        self.setter.assert_called_once()
        self.doc.ForceRebuild3.assert_called_once_with(False)
        self.assertEqual(result["completed"], ["SetEquationParameters2", "ForceRebuild3"])
        self.assertEqual(result["parametric"]["features"][0]["equation_curves"][0]["xyz"],
                         probe.POLYNOMIAL_XYZ)
        with self.assertRaisesRegex(ValueError, "preserve both endpoints"):
            guides.bindings(self.app, self.doc, self.frame, {"bulge"})

    def test_quartic_variable_rejected_even_without_visible_loft(self):
        self.curve["xyz"] = probe.POLYNOMIAL_XYZ
        frame = dict(self.frame, features=self.features[:1])
        with self.assertRaisesRegex(ValueError, "quartic guide variable"):
            edits._variable_curve_preflight(self.doc, frame, [dict(name="bulge")])

    def test_ambiguous_case_variant_rejected(self):
        self.frame["equations"].append(dict(self.frame["equations"][0], expression='"Bulge" = 2'))
        result = self.public()
        self.assertIn("ambiguous guide variable", result["error"]["message"])
        self.setter.assert_not_called()

    def test_postwrite_identity_and_samples_must_match(self):
        def change(top_only):
            self.doc.FeatureByName("pattern").GetID = 200
            return True
        self.doc.ForceRebuild3.side_effect = change
        result = self.public()
        self.assertIn("binding changed", result["error"]["message"])
        self.assertTrue(result["may_have_changed"])

    def test_stale_guide_interior_rejected_after_rebuild(self):
        def stale(top_only):
            self.curve["domain_quartiles_m"][1][0] = radius(.5, False)
            return True
        self.doc.ForceRebuild3.side_effect = stale
        result = self.public()
        self.assertIn("guide profile differs", result["error"]["message"])
        self.assertTrue(result["may_have_changed"])

    def test_surface_mismatch_after_rebuild_keeps_write_status(self):
        self.stale = True
        result = self.public()
        self.assertFalse(result["ok"])
        self.assertIn("surface", result["error"]["message"])
        self.assertTrue(result["attempted"] and result["may_have_changed"])
        self.assertEqual(result["completed"], ["SetEquationParameters2", "ForceRebuild3"])
        self.setter.assert_called_once()

    def test_original_surface_required_before_selection(self):
        self.faces.pop()
        result = self.public()
        self.assertIn("23-face", result["error"]["message"])
        self.assertFalse(result["attempted"] or result["may_have_changed"])
        self.setter.assert_not_called()

    def test_wrong_or_derived_variable_blocks_edit(self):
        original = self.frame["equations"][0]
        for change in (dict(value=1), dict(expression='"bulge" = "other" + 1'), dict(configuration_option=1),
                       dict(global_variable=False)):
            self.frame["equations"] = [dict(original, **change)]
            result = self.public()
            self.assertFalse(result["attempted"] or result["ok"] or result["may_have_changed"])
            self.setter.assert_not_called()

    def test_original_segment_and_locks_required(self):
        for change in (dict(locked=[True, False]), dict(segment_id=[1, 3]), dict(parameter_range=[-.01, 1.])):
            with patch.dict(self.curve, change):
                result = self.public()
                self.assertIn("unsupported curve state", result["error"]["message"])
                self.assertFalse(result["attempted"] or result["may_have_changed"])
                self.setter.assert_not_called()

    def test_wrong_tree_or_stamp_blocks_write(self):
        self.context.expected_update_stamp = 9
        self.assertFalse(self.public()["attempted"])
        self.context.expected_update_stamp = 1
        self.features[-1]["suppressed"] = True
        self.assertFalse(self.public()["attempted"])
        self.setter.assert_not_called()

    def test_public_request_rejects_other_mappings(self):
        plan = dict(configuration="A", sketch="guide", segment_id=[1, 2], xyz=probe.POLYNOMIAL_XYZ,
                    expected_xyz=probe.XYZ)
        ctx = dict(document_id="d-123456", expected_update_stamp=1, lease_id="l-123456789012")
        validate_operation_request("document.set-curve", plan, **ctx)
        for change in (dict(xyz=[probe.POLYNOMIAL_XYZ[0].replace("bulge", "other"), "30*t", "0*t"]),
                       dict(xyz=[probe.POLYNOMIAL_XYZ[0], "40*t", "0*t"]),
                       dict(xyz=[probe.POLYNOMIAL_XYZ[0]+"+0", "30*t", "0*t"]),
                       dict(xyz=probe.XYZ, expected_xyz=probe.POLYNOMIAL_XYZ),
                       dict(restore_before_feature="cut"), dict(expected_range=[0., 1.], parameter_range=[0., .9])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_operation_request("document.set-curve", dict(plan, **change), **ctx)


class QuarticVariable(unittest.TestCase):
    """Use the same simulated ring, starting after the previous set-curve save."""

    def setUp(self):
        ring = self.ring = Polynomial()
        ring.setUp()
        self.addCleanup(ring.doCleanups)
        ring.context.operation = "document.set-variables"
        ring.frame["equations"][0].update(index=0, expression='"bulge"= 2')
        ring.curve.update(xyz=probe.POLYNOMIAL_XYZ, length_m=.030014594719165337,
                          domain_quartiles_m=self.samples(2))
        self.plan = dict(configuration="A", scope="all-configurations",
                         changes=[dict(name="bulge", expected='"bulge"= 2', value=1.5)])
        self.manager = NS(GetDisabledEquationCount=0, LinkToFile=False,
                          _oleobj_=NS(InvokeTypes=Mock(side_effect=self.write)))
        ring.doc.GetEquationMgr = self.manager
        sketch = ring.doc.FeatureByName("guide").GetSpecificFeature2
        sketch.GetSketchPoints2 = [
            NS(_oleobj_=object(), GetRelationsCount=0, X=.0027, Y=y, Z=0.) for y in (0., .03)]
        self.stale_guide = self.stale_faces = False
        for i, face in enumerate(ring.faces[:20]):
            face.GetClosestPointOn = self.face(i)

    @staticmethod
    def samples(value):
        return [[.0027+.001*value*t*(1-t)*(1-t*(1-t)), .03*t, 0.] for t in (.25, .5, .75)]

    def face(self, index):
        def closest(x, y, z):
            bend = (y/.03)*(1-y/.03)
            value = 1.5 if self.ring.edited and not self.stale_faces else 2.
            radius = .0027 + .001*value*bend*(1-bend)
            angle = index*math.pi/10
            return radius*math.cos(angle), y, radius*math.sin(angle), 0., 0.
        return closest

    def write(self, *args):
        self.assertEqual(args[-2:], (0, '"bulge" = 1.5'))
        self.ring.edited = True
        self.ring.frame["update_stamp"] = 2
        self.ring.frame["equations"][0].update(value=1.5, expression='"bulge"= 1.5')
        if not self.stale_guide:
            self.ring.curve.update(length_m=.030008, domain_quartiles_m=self.samples(1.5))

    def edit(self):
        with patch.object(edits, "state", probe.state), patch.object(
                edits, "diagnose_active_windows_document",
                lambda **kw: deepcopy(probe.diagnose_active_windows_document(**kw))), patch.object(
                guides, "inspect_sketch_windows", self.ring.section), patch.object(
                edits, "equations", lambda _: deepcopy(self.ring.frame["equations"])):
            return edits.edit(self.ring.context, self.plan)

    def test_single_equation_write_preserves_quartic(self):
        result = self.edit()
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["completed"], ["bulge", "ForceRebuild3"])
        self.manager._oleobj_.InvokeTypes.assert_called_once()
        self.ring.doc.ForceRebuild3.assert_called_once_with(False)
        self.assertEqual(self.ring.curve["xyz"], probe.POLYNOMIAL_XYZ)
        self.assertEqual(self.ring.curve["segment_id"], [1, 2])

    def test_wrong_prior_target_scope_batch_rejected(self):
        plan = deepcopy(self.plan)
        single, = plan["changes"]
        for modifications in (dict(scope="active"), dict(changes=[single, single]),
                              dict(changes=[dict(single, expected='"bulge" = 2')]),
                              dict(changes=[dict(single, value=1)]),
                              dict(changes=[dict(single, expected_coefficient=2)])):
            self.plan = dict(plan, **modifications)
            result = self.edit()
            self.assertFalse(result["ok"] or result["attempted"] or result["may_have_changed"])
        self.manager._oleobj_.InvokeTypes.assert_not_called()

    def test_unrelated_equation_and_constrained_endpoint_block_write(self):
        self.ring.frame["equations"].append(dict(index=1, expression='"other" = 0', value=0, global_variable=True))
        self.assertFalse(self.edit()["attempted"])
        self.ring.frame["equations"].pop()
        self.ring.doc.FeatureByName("guide").GetSpecificFeature2.GetSketchPoints2[0].GetRelationsCount = 1
        result = self.edit()
        self.assertIn("constrained", result["error"]["message"])
        self.manager._oleobj_.InvokeTypes.assert_not_called()

    def test_stale_curve_despite_equation_readback(self):
        self.stale_guide = True
        result = self.edit()
        self.assertIn("guide profile differs", result["error"]["message"])
        self.assertTrue(result["attempted"] and result["may_have_changed"])

    def test_stale_surfaces_despite_curve_readback(self):
        self.stale_faces = True
        result = self.edit()
        self.assertIn("surface", result["error"]["message"])
        self.assertTrue(result["attempted"] and result["may_have_changed"])
        self.assertEqual(result["completed"], ["bulge", "ForceRebuild3"])

    def test_segment_replacement_after_rebuild(self):
        def rebuild(_):
            self.ring.curve["segment_id"] = [1, 4]
            return True

        self.ring.doc.ForceRebuild3.side_effect = rebuild
        result = self.edit()
        self.assertIn("unsupported curve state", result["error"]["message"])
        self.assertTrue(result["may_have_changed"])
