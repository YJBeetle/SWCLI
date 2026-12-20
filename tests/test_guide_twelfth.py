import hashlib
import json
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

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

    def replace(self, doc, data, before, old, guard, result):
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

    def test_public_contract_closed(self):
        with self.assertRaises(ValueError):
            validate_operation_request("document.set-curve", dict(
                configuration="A", sketch="guide", segment_id=[1, 2], xyz=probe.TWELFTH_XYZ,
                expected_xyz=probe.POLYNOMIAL_XYZ), document_id="d-123456", expected_update_stamp=1,
                lease_id="l-123456789012")
