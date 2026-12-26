from copy import deepcopy
import hashlib
import json
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli import guide_twelfth
from swcli.hosts import windows_equation_guides as guides, windows_parametric_edits as edits
from swcli.operation_schemas import validate_operation_request
import test_guide_polynomial as previous

probe = previous.probe


def point(t):
    bend = t*(1-t)
    return [.0027 + .002*bend*(1-.03*(4*bend)**5), .03*t, 0.]


class TwelfthGuide(unittest.TestCase):
    def setUp(self):
        self.ring = ring = previous.Polynomial()
        ring.setUp()
        self.addCleanup(ring.doCleanups)
        ring.frame["equations"][0].update(index=0, expression='"bulge"= 2')
        ring.curve.update(xyz=probe.POLYNOMIAL_XYZ, length_m=.030014594719165337)
        ring.doc.GetEquationMgr = NS(GetDisabledEquationCount=0, LinkToFile=False)
        sketch = ring.doc.FeatureByName("guide").GetSpecificFeature2
        sketch.GetSketchPoints2 = [
            NS(_oleobj_=object(), GetRelationsCount=0, X=.0027, Y=y, Z=0.) for y in (0., .03)]
        self.native = sketch.GetSketchSegments[0].GetCurve
        self.native.Evaluate2 = lambda u, order: point(u) if ring.edited else probe._polynomial(u)
        for i, face in enumerate(ring.faces[:20]):
            face.GetClosestPointOn = self.face(i)
        self.write = Mock(side_effect=self.replace)
        for name, value in (("QUARTIC_SOURCE", hashlib.sha256(b"ring").hexdigest()),
                            ("_write_curve", self.write)):
            patcher = patch.object(probe, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def face(self, i):
        def closest(x, y, z):
            r = point(y/.03)[0] if self.ring.edited else probe._polynomial(y/.03)[0]
            angle = i*math.pi/10
            return r*math.cos(angle), y, r*math.sin(angle), 0., 0.
        return closest

    def replace(self, doc, data, before, old, guard, result, *, app):
        self.assertIs(app, self.ring.context.app)
        guard(1)
        self.assertEqual(data["expected_xyz"], old["xyz"])
        self.assertEqual(data["xyz"], ['2.7+"bulge"*t*(1-t)*(1-0.03*(4*t*(1-t))^5)', '30*t', '0*t'])
        self.assertEqual(data["parameter_range"], [0., 1.])
        result.update(attempted=True, may_have_changed=True)
        result["completed"].append("SetEquationParameters2")
        self.ring.edited = True
        self.ring.frame["update_stamp"] = 2
        self.ring.curve = dict(old, xyz=data["xyz"], length_m=.030020)
        self.ring.features[0]["equation_curves"] = [self.ring.curve]

    def run_once(self):
        return probe.run_twelfth(self.ring.context, **self.ring.writer)

    def verify(self, reference):
        return probe.verify_twelfth(self.ring.app, self.ring.doc, reference=reference,
                                    reopened=self.ring.reopened, **self.ring.args)

    def test_expanded_formula_nonuniform_native_parameters_and_omitted_term(self):
        for i in range(101):
            self.assertLess(math.dist(point(i/100), probe._twelfth(i/100)), 1e-14)
        rows = probe._samples(lambda u, order: point(u*u), 0., 1., 0., probe._twelfth)
        self.assertEqual(len(rows), 9)
        self.assertAlmostEqual(rows[4]["point_m"][0], .003185)
        with self.assertRaisesRegex(ValueError, "profile changed"):
            probe._samples(lambda u, order: probe._point(u), 0., 1., 0., probe._twelfth)
        for t in (float("nan"), -.001, 1.1):
            with self.assertRaises(ValueError):
                probe._twelfth(t)

    def test_native_endpoint_noise_and_interior_tolerance(self):
        def evaluate(t, order):
            x, y, z = point(t)
            return [x + (offset if t == .5 else 0), y - (noise if t == 0 else 0), z]

        noise, offset = 7.37e-14, 3.6e-8
        self.assertEqual(len(probe._samples(evaluate, 0., 1., 0., probe._twelfth)), 9)
        for noise, offset in ((2e-9, 0.), (0., 5.1e-7)):
            with self.assertRaises(ValueError):
                probe._samples(evaluate, 0., 1., 0., probe._twelfth)

    def test_writer_and_reader(self):
        report = self.run_once()
        self.assertTrue(report["ok"], report.get("error"))
        self.assertEqual(len(report["after"]["samples"]), 9)
        self.assertEqual(report["before"]["binding"], report["after"]["binding"])
        reference = json.loads(json.dumps(report["after"], allow_nan=False))
        for reader in (False, True):
            if reader:
                self.ring.reopened = self.ring.doc.IsOpenedReadOnly = True
                self.ring.frame["update_stamp"] = 3
                self.ring.faces.reverse()
            result = self.verify(reference)
            self.assertTrue(result["ok"], result.get("error"))
            self.assertFalse(result["native_acceptance"])
            for row, delta in zip(result["samples"], (.067642822265625, .11, .067642822265625)):
                self.assertEqual(row["profile"], "twelfth")
                self.assertEqual(len(row["drift_mm"]), 20)
                for value in row["drift_mm"]:
                    self.assertAlmostEqual(value, delta)
        self.write.assert_called_once()
        self.ring.doc.ForceRebuild3.assert_called_once_with(False)

    def test_missing_high_term_after_rebuild_preserves_write_status(self):
        self.native.Evaluate2 = lambda u, order: probe._point(u) if self.ring.edited else probe._polynomial(u)
        report = self.run_once()
        self.assertFalse(report["ok"])
        self.assertIn("profile changed", report["error"]["message"])
        self.assertTrue(report["may_have_changed"])
        self.assertEqual(report["completed"], ["SetEquationParameters2", "ForceRebuild3"])
        self.write.assert_called_once()

    def test_wrong_variable_locked_points_wrong_hash_and_suppression_block_edit(self):
        for obj, changes in ((self.ring.frame["equations"][0], dict(value=1.5)),
                             (self.ring.curve, dict(locked=[False, True])),
                             (self.ring.features[-2], dict(suppressed=True))):
            with patch.dict(obj, changes):
                self.assertFalse(self.run_once()["attempted"])
        self.ring.writer["copy"].write_bytes(b"other")
        self.assertFalse(self.run_once()["attempted"])
        self.write.assert_not_called()

    def test_wrong_axis_on_reopen(self):
        report = self.run_once()
        self.ring.reopened = self.ring.doc.IsOpenedReadOnly = True
        self.ring.doc.FeatureByName("axis").GetID += 200
        self.assertIn("axis feature ID changed", self.verify(report["after"])["error"]["message"])

    def test_lower_degree_work_surface_rejected_despite_correct_guide(self):
        reference = self.run_once()["after"]
        for i, face in enumerate(self.ring.faces[:20]):
            face.GetClosestPointOn = self.ring.face(i)
        self.ring.stale = True
        result = self.verify(reference)
        self.assertFalse(result["ok"])
        self.assertEqual(result["stage"], "pattern")
        self.assertEqual(result["samples"][-1]["t"], .5)

    def public(self, **options):
        ring = self.ring
        ring.context.operation = "document.set-curve"
        ring.curve["domain_quartiles_m"] = [probe._polynomial(t) for t in (.25, .5, .75)]
        plan = dict(configuration="A", sketch="guide", segment_id=[1, 2],
                    expected_xyz=probe.POLYNOMIAL_XYZ, xyz=probe.TWELFTH_XYZ)

        def write(doc, data, before, old, guard, result, *, app):
            self.replace(doc, dict(data, parameter_range=[0., 1.]), before, old, guard, result, app=app)
            ring.curve["domain_quartiles_m"] = [point(t) for t in (.249825, .5, .750175)]
            ring.curve["endpoints_m"] = [[.0027, -7.37e-14, 0.], [.0027, .03, 0.]]

        with patch.object(edits, "state", probe.state), patch.object(
                edits, "diagnose_active_windows_document",
                lambda **kw: deepcopy(probe.diagnose_active_windows_document(**kw))), patch.object(
                guides, "inspect_sketch_windows", ring.section), patch.object(
                edits, "spline_parameters", lambda _: ring.curve), patch.object(
                edits, "_outputs", probe._outputs), patch.object(edits, "_write_curve", side_effect=write) as setter:
            self.setter = setter
            return edits.edit(ring.context, dict(plan, **options))

    def test_public_request_shape(self):
        plan = dict(configuration="A", sketch="guide", segment_id=[1, 2], xyz=probe.TWELFTH_XYZ,
                    expected_xyz=probe.POLYNOMIAL_XYZ)
        ctx = dict(document_id="d-123456", expected_update_stamp=1, lease_id="l-123456789012")
        validate_operation_request("document.set-curve", plan, **ctx)
        for changes in (dict(restore_before_feature="cut"), dict(parameter_range=[0, 1]),
                        dict(expected_xyz=probe.XYZ), dict(xyz=[probe.TWELFTH_XYZ[0], "31*t", "0*t"]),
                        dict(xyz=[probe.TWELFTH_XYZ[0].replace("bulge", "other"), "30*t", "0*t"]),
                        dict(xyz=[probe.TWELFTH_XYZ[0].replace("^5", "^4"), "30*t", "0*t"])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_operation_request("document.set-curve", dict(plan, **changes), **ctx)

    def test_public_transition_and_followup_variable_refusal(self):
        with patch.object(guide_twelfth, "sample_native", wraps=guide_twelfth.sample_native) as sample:
            result = self.public()
        self.assertTrue(result["ok"], result.get("error"))
        self.setter.assert_called_once()
        self.ring.doc.ForceRebuild3.assert_called_once_with(False)
        self.assertEqual([call.kwargs["edited"] for call in sample.call_args_list], [False, True])
        self.assertEqual(result["completed"], ["SetEquationParameters2", "ForceRebuild3"])
        with self.assertRaisesRegex(ValueError, "degree-12 variable changes"):
            edits._variable_curve_preflight(self.ring.doc, result["parametric"], [dict(name="bulge")])

    def test_reject_before_writing(self):
        for obj, change in ((self.ring.frame["equations"][0], dict(value=1.5)),
                            (self.ring.curve, dict(locked=[False, True])),
                            (self.ring.features[-1], dict(suppressed=True))):
            with patch.dict(obj, change):
                result = self.public()
                self.assertFalse(result["ok"] or result["attempted"] or result["may_have_changed"])
                self.setter.assert_not_called()
        self.ring.context.expected_update_stamp = 2
        self.assertIn("stamp", self.public()["error"]["message"])
        self.setter.assert_not_called()

    def test_unverified_native_domain_refused_before_write(self):
        with patch.object(probe, "_outputs", return_value=(True, 0., 1., False, True)):
            result = self.public()
        self.assertIn("open ring", result["error"]["message"])
        self.setter.assert_not_called()

    def test_missing_high_order_between_quartiles(self):
        def evaluate(t, order):
            if not self.ring.edited:
                return probe._polynomial(t)
            p = point(t)
            if t == .375:
                p[0] += 6e-7
            return p

        self.native.Evaluate2 = evaluate
        result = self.public()
        self.assertIn("profile differs", result["error"]["message"])
        self.assertTrue(result["attempted"] and result["may_have_changed"])
        self.assertEqual(result["completed"], ["SetEquationParameters2", "ForceRebuild3"])
        self.setter.assert_called_once()

    def test_unchanged_faces_fail_after_successful_rebuild(self):
        for i, face in enumerate(self.ring.faces[:20]):
            def closest(x, y, z, angle=i*math.pi/10):
                radius = probe._polynomial(y/.03)[0]
                return radius*math.cos(angle), y, radius*math.sin(angle), 0., 0.
            face.GetClosestPointOn = closest
        result = self.public()
        self.assertIn("surface", result["error"]["message"])
        self.assertTrue(result["may_have_changed"])
        self.setter.assert_called_once()

    def test_axis_identity_change_fails_after_write(self):
        def change(_):
            self.ring.doc.FeatureByName("axis").GetID += 100
            return True

        self.ring.doc.ForceRebuild3.side_effect = change
        result = self.public()
        self.assertIn("binding changed", result["error"]["message"])
        self.assertTrue(result["may_have_changed"])
        self.setter.assert_called_once()

    def test_selection_lease_and_constraints_refusal(self):
        self.ring.context.documents.require_lease.return_value = None
        self.assertFalse(self.public()["attempted"])
        self.ring.context.documents.require_lease.return_value = {"lease_id": "lease"}
        self.ring.doc.SelectionManager.GetSelectedObjectCount2 = lambda _: 1
        self.assertFalse(self.public()["attempted"])
        self.ring.doc.SelectionManager.GetSelectedObjectCount2 = lambda _: 0
        self.ring.doc.FeatureByName("guide").GetSpecificFeature2.GetSketchPoints2[0].GetRelationsCount = 1
        result = self.public()
        self.assertIn("constrained", result["error"]["message"])
        self.assertFalse(result["may_have_changed"])
        self.setter.assert_not_called()

    def test_rebuild_failure_preserves_first_write(self):
        self.ring.doc.ForceRebuild3.return_value = False
        result = self.public()
        self.assertIn("forced rebuild failed", result["error"]["message"])
        self.assertTrue(result["may_have_changed"])
        self.assertEqual(result["completed"], ["SetEquationParameters2"])
        self.setter.assert_called_once()
        self.ring.doc.ForceRebuild3.assert_called_once_with(False)

    def test_guide_scope_changed_after_mutation(self):
        def change(_):
            self.ring.frame["equations"][0]["configuration_option"] = 1
            return True

        self.ring.doc.ForceRebuild3.side_effect = change
        result = self.public()
        self.assertIn("all-configuration", result["error"]["message"])
        self.assertTrue(result["attempted"] and result["may_have_changed"])
