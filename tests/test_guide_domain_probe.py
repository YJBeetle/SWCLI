import hashlib
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli.operation_schemas import validate_operation_request

spec = importlib.util.spec_from_file_location(
    "guide_domain", Path(__file__).resolve().parents[1] / "scripts/diagnostics/guide_domain.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class GuideDomain(unittest.TestCase):
    def test_public_contract_still_refuses(self):
        with self.assertRaises(ValueError):
            validate_operation_request("document.set-curve", dict(
                configuration="A", sketch="guide", segment_id=[1, 2], xyz=probe.XYZ,
                expected_xyz=probe.XYZ, expected_range=[0, 1], parameter_range=[-.01, 1]),
                document_id="d-123456", expected_update_stamp=1, lease_id="l-123456789012")

    def test_interior_section_with_nonlinear_parameterization(self):
        def point(u, order):
            self.assertEqual(order, 0)
            return probe._point(-.01 + 1.01*((u-4)/6)**2)

        circles = {1: (2.5, 0., 0., .2), 2: (2.5, 30., 0., .2)}
        with self.assertRaises(ValueError):
            probe._bind_ends([point(4, 0), point(10, 0)], circles)
        rows = probe._samples(point, 4., 10., -.01)
        self.assertEqual([r["target"] for r in rows], [0, .25, .5, .75, 1])
        self.assertGreater(rows[0]["u"], 4)
        points = [rows[0]["point_m"], rows[-1]["point_m"]]
        self.assertEqual(probe._bind_ends(points, circles), (1, 2))
        with self.assertRaises(ValueError):
            probe._bind_ends(points, {**circles, 1: (2.49, 0., 0., .2)})

    def test_reject_wrong_limits_distortion_discontinuity_and_unreadable_sample(self):
        def distorted(u, order):
            p = probe._point(u)
            if .49 < u < .51:
                p[0] += .0001
            return p

        for evaluate in (distorted, lambda u, _: probe._point(max(0, u)),
                         lambda u, _: probe._point(.1 if 0 <= u < .1 else u),
                         lambda u, _: [float("nan"), 0., 0.]):
            with self.subTest(evaluate=evaluate), self.assertRaises(ValueError):
                probe._samples(evaluate, -.01, 1., -.01)

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        source, copy = (Path(folder.name)/n for n in ("source.sldprt", "copy.sldprt"))
        for path in (source, copy):
            path.write_bytes(b"ring")
        self.args = dict(source=source, copy=copy, pid=17, configuration="A", sketch="guide", segment_id=[1, 2])
        self.doc = NS(GetPathName=str(copy), GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
                      SelectionManager=NS(GetSelectedObjectCount2=lambda _: 0), SketchManager=NS(ActiveSketch=None),
                      ForceRebuild3=Mock(return_value=True))
        entry = NS(document=self.doc)
        registry = Mock()
        registry.resolve.return_value = entry
        self.context = NS(app=NS(GetProcessID=17, GetDocumentCount=1, Visible=False), documents=registry,
                          document_id="doc", entry=entry, session_id="session", lease_id="lease",
                          expected_update_stamp=1)
        self.stamp = 1
        self.bindings = [1, 1]

        def edit(doc, data, before, old, guard, result, *, app):
            self.assertIs(app, self.context.app)
            guard(1)
            self.assertEqual(data["parameter_range"], [-.01, 1.])
            result.update(attempted=True, may_have_changed=True)
            result["completed"].append("SetEquationParameters2")
            self.stamp = 2

        self.write = Mock(side_effect=edit)
        for name, value in dict(
                RING=hashlib.sha256(b"ring").hexdigest(), _write_curve=self.write,
                state=lambda doc: ("A", self.stamp, self.stamp == 2),
                _observe=lambda *a: dict(binding=self.bindings[self.stamp-1], curve=dict(length_m=self.stamp)),
                diagnose_active_windows_document=lambda **kw: dict(
                    ok=True, diagnostics=dict(healthy=True, truncated=False), needs_rebuild=0,
                    parametric=dict(scope="tree_end", update_stamp=self.stamp, features=[], equations=[]))).items():
            patcher = patch.object(probe, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_once_only_and_public_acceptance_stays_false(self):
        result = probe.run(self.context, **self.args)
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["native_acceptance"])
        self.assertEqual(result["completed"], ["SetEquationParameters2", "ForceRebuild3"])
        self.doc.ForceRebuild3.assert_called_once_with(False)
        self.assertFalse(probe.run(self.context, **self.args)["ok"])
        self.write.assert_called_once()

    def test_copy_lease_pid_stamp_and_visibility_before_mutation(self):
        for args in (dict(copy=self.args["source"]), dict(pid=18), dict(configuration="B")):
            self.assertFalse(probe.run(self.context, **{**self.args, **args})["attempted"])
        self.context.app.Visible = True
        self.assertFalse(probe.run(self.context, **self.args)["attempted"])
        self.context.app.Visible = False
        self.context.documents.require_lease.return_value = None
        self.assertFalse(probe.run(self.context, **self.args)["attempted"])
        self.write.assert_not_called()

    def test_changed_binding_does_not_get_a_retry(self):
        self.bindings[1] = 3
        result = probe.run(self.context, **self.args)
        self.assertFalse(result["ok"])
        self.assertTrue(result["may_have_changed"])
        self.assertEqual(result["stage"], "verify")
        self.assertEqual(result["failure_state"]["stamp"], 2)
        self.write.assert_called_once()

    def test_rebuild_failure_retains_first_error(self):
        self.doc.ForceRebuild3.return_value = False
        result = probe.run(self.context, **self.args)
        self.assertEqual(result["error"]["message"], "forced rebuild failed")
        self.assertEqual(result["completed"], ["SetEquationParameters2"])
        self.assertTrue(result["failure_state"]["dirty"])
        self.doc.ForceRebuild3.assert_called_once_with(False)


class ObserveGuide(unittest.TestCase):
    def test_native_curve_bound_to_original_profiles_after_extension(self):
        from swcli.revolve_geometry import STANDARD_REVOLVE_FRAMES

        native = NS(_oleobj_=object(), Evaluate2=lambda u, order: probe._point(u))
        segment = NS(_oleobj_=object(), GetCurve=native)
        guide = NS(_oleobj_=object(), GetTypeName2="3DProfileFeature", GetID=1,
                   GetSpecificFeature2=NS(GetSketchSegments=[segment]))
        profiles = [NS(_oleobj_=object(), GetTypeName2="ProfileFeature", GetID=i) for i in (2, 3)]
        loft = NS(GetParents=[guide, *profiles], GetID=4)
        doc = NS(FeatureByName={"guide": guide, "cut": loft, "pattern": NS(GetID=5)}.__getitem__)
        app = NS(IsSame=lambda a, b: int(a is b))
        curve = dict(segment_id=[1, 2], xyz=probe.XYZ, parameter_range=[-.01, 1.],
                     rotation_and_offsets=[0., 0., 0.], locked=[False, False], angle_range=False, length_m=.031)
        features = [dict(name=name, kind=kind, suppressed=False, rolled_back=False) for name, kind in (
            ("guide", "3DProfileFeature"), ("cut", "BlendCut"), ("axis", "3DProfileFeature"),
            ("pattern", "CirPattern"))]
        features[0]["equation_curves"] = [curve]
        frame = dict(features=features, equations=[dict(
            global_variable=True, expression='"bulge" = 2', configuration_option=2, value=2)])
        data = dict(sketch="guide", segment_id=[1, 2], parameter_range=[-.01, 1.])

        def section(*, sketch_feature, **kw):
            transform = list(STANDARD_REVOLVE_FRAMES["top"])
            transform[11] = 0. if sketch_feature is profiles[0] else -.03
            return dict(ok=True, editing=False, geometry_complete=True, unit="millimeter",
                        coordinate_system="sketch-local", model_to_sketch_transform=transform,
                        sketch=dict(absorbed=True, owner=dict(name="cut", type="BlendCut")),
                        segments=[dict(construction=False, geometry=dict(kind="arc", complete_circle=True,
                                      radius_mm=.2, center_mm=dict(x=2.5, y=0., z=0.)))])

        with patch.object(probe, "inspect_sketch_windows", section), patch.object(
                probe, "spline_parameters", return_value=curve), patch.object(
                probe, "_outputs", return_value=(True, -.01, 1., False, False)):
            observation = probe._observe(app, doc, frame, data, True)
            self.assertEqual(observation["binding"]["sections"], (2, 3))
            for change in (dict(locked=[True, False]), dict(segment_id=[1, 3])):
                features[0]["equation_curves"] = [dict(curve, **change)]
                with self.assertRaisesRegex(ValueError, "unsupported curve state"):
                    probe._observe(app, doc, frame, data, True)
