from copy import deepcopy
import json
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import test_guide_twelfth as old
from scripts.diagnostics import guide_twelfth_variable as probe


def point(t, edited):
    q = t*(1-t)
    return [.0027 + (.0015 if edited else .002)*q*(1-.03*(4*q)**5), .03*t, 0.]


class Variable(unittest.TestCase):
    def setUp(self):
        case = old.TwelfthGuide()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.ring = ring = case.ring
        ring.curve.update(xyz=list(probe.profile.AFTER), length_m=.03002155,
                          domain_quartiles_m=[point(t, False) for t in (.25, .5, .75)])
        case.native.Evaluate2 = lambda u, order: point(u*u, ring.edited)
        self.stale_faces = False
        for i, face in enumerate(ring.faces[:20]):
            face.GetClosestPointOn = self.face(i)
        self.setter = Mock(side_effect=self.change)
        ring.doc.GetEquationMgr._oleobj_ = NS(InvokeTypes=self.setter)
        for obj, name, value in [
                (probe, "SOURCE", old.probe.RING),
                (probe.host, "state", old.probe.state),
                (probe.host, "diagnose_active_windows_document",
                 lambda **kw: deepcopy(old.probe.diagnose_active_windows_document(**kw))),
                (probe.host, "spline_parameters", lambda _: ring.curve),
                (probe.host, "equations", lambda _: deepcopy(ring.frame["equations"])),
                (probe.host, "_outputs", old.probe._outputs),
                (old.guides, "inspect_sketch_windows", ring.section)]:
            mock = patch.object(obj, name, value)
            mock.start()
            self.addCleanup(mock.stop)

    def face(self, i):
        def closest(x, y, z):
            r = point(y/.03, self.ring.edited and not self.stale_faces)[0]
            return r*math.cos(i*math.pi/10), y, r*math.sin(i*math.pi/10), 0., 0.
        return closest

    def change(self, *args):
        self.assertEqual(args, (8, 0, 4, (24, 0), ((3, 1), (8, 1)), 0, '"bulge" = 1.5'))
        ring = self.ring
        ring.edited = True
        ring.frame["update_stamp"] = 2
        ring.frame["equations"][0].update(expression='"bulge"= 1.5', value=1.5)
        ring.curve.update(length_m=.030012, domain_quartiles_m=[point(t, True) for t in (.25, .5, .75)])

    def write(self):
        return probe.run(self.ring.context, **self.ring.writer)

    def reader(self):
        result = self.write()
        self.assertTrue(result["ok"], result)
        self.setter.assert_called_once()
        self.ring.doc.ForceRebuild3.assert_called_once_with(False)
        for phase in ("before", "after"):
            self.assertEqual(len(result[phase]["samples"]), 9)
            self.assertEqual(len(result[phase]["pattern"]), 60)
        self.assertAlmostEqual(result["after"]["pattern"][20]["shift_mm"], -.12125)
        ring = self.ring
        ring.args["copy"].write_bytes(b"saved")
        ring.reopened = ring.doc.IsOpenedReadOnly = True
        ring.app.GetProcessID = 18
        ring.faces.reverse()
        return dict(ring.args, pid=18, reference=json.loads(json.dumps(result["reference"], allow_nan=False)),
                    saved_sha256=probe._sha(ring.args["copy"]))

    def test_reopened(self):
        args = self.reader()
        result = probe.verify(self.ring.app, self.ring.doc, **args)
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["state_before"], result["state_after"])
        self.assertFalse(result["attempted"])
        self.assertFalse(result["native_acceptance"])

    def test_stale_reader_or_baseline(self):
        args = self.reader()
        for changes in (dict(pid=17), dict(saved_sha256=probe.SOURCE),
                        dict(reference=dict(args["reference"], baseline_m=[]))):
            self.assertFalse(probe.verify(self.ring.app, self.ring.doc, **dict(args, **changes))["ok"])

    def test_stale_faces(self):
        self.stale_faces = True
        result = self.write()
        self.assertIn("distance", result["error"]["message"])
        self.assertTrue(result["may_have_changed"])

    def test_refreshed_document_proxy(self):
        from unittest.mock import Mock
        for values in ((1, 1), (0, 1), (1, 2), (True, 1)):
            app = Mock()
            app.IsSame.side_effect = values
            self.assertIs(probe._same_document(app, object(), object()), all(
                type(x) is int and x == 1 for x in values))

    def test_only_observed_saved_spellings(self):
        row = dict(expression='"bulge" = 1.5', configuration_option=2)
        saved = dict(row, expression='"bulge"= 1.5')
        self.assertEqual(probe._saved_equations([row]), saved)
        self.assertNotEqual(probe._saved_equations([dict(row, configuration_option=1)]), saved)
        for expr in ('"bulge"= 1.50', '"bulge"= 1+0.5', '"bul ge"= 1.5'):
            with self.assertRaises(ValueError):
                probe._saved_equations([dict(row, expression=expr)])

    def test_bad_lease(self):
        self.ring.context.documents.require_lease.return_value = None
        self.assertFalse(self.write()["attempted"])
        self.setter.assert_not_called()

    def test_wrong_source(self):
        self.ring.writer["source"].write_bytes(b"foreign")
        self.assertFalse(self.write()["attempted"])
        self.setter.assert_not_called()

    def test_bad_equation(self):
        self.ring.frame["equations"][0]["configuration_option"] = 1
        self.assertFalse(self.write()["attempted"])
        self.setter.assert_not_called()

    def test_rebuild_failure(self):
        self.ring.doc.ForceRebuild3.return_value = False
        result = self.write()
        self.assertTrue(result["may_have_changed"])
        self.assertEqual(result["stage"], "rebuild")
        self.assertEqual(result["completed"], ["bulge"])
        self.setter.assert_called_once()
