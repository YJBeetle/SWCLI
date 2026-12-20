import importlib.util
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "guide_domain_reopen", Path(__file__).resolve().parents[1] / "scripts/diagnostics/guide_domain.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class Face:
    _oleobj_ = object()

    def __init__(self, index):
        self.index = index
        self.calls = 0

    def GetClosestPointOn(self, x, y, z):
        self.calls += 1
        if self.index >= 20:
            return (1., y, 0., 0., 0.)
        t = y/.03
        r = probe._point(t)[0]
        angle = self.index*math.pi/10
        return (r*math.cos(angle), y, r*math.sin(angle), 0., 0.)


class InspectRing(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name)/"copy.SLDPRT"
        path.touch()
        self.faces = [Face(i) for i in range(23)]
        body = NS(_oleobj_=object(), GetFaces=self.faces, GetFaceCount=23)
        self.doc = NS(GetPathName=str(path), GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
                      SelectionManager=NS(GetSelectedObjectCount2=lambda _: 0), SketchManager=NS(ActiveSketch=None),
                      GetBodies2=lambda *_: [body])
        self.app = NS(GetProcessID=17, GetDocumentCount=1, Visible=False, ActiveDoc=self.doc)
        self.curve = dict(segment_id=[1, 2], xyz=probe.XYZ, parameter_range=[-.01, 1.],
                          rotation_and_offsets=[0., 0., 0.], locked=[False, False], angle_range=False, length_m=.031)
        self.binding = dict(guide=81, loft=82, pattern=96, sections=(79, 80),
                            circles={79: (2.5, 0., 0., .2), 80: (2.5, 30., 0., .2)})
        self.observation = dict(curve=self.curve, binding=self.binding)
        reference = json.loads(json.dumps(dict(stamp=254, **self.observation)))
        self.args = dict(pid=17, copy=path, configuration="A", sketch="guide", reference=reference, reopened=False)
        self.frame = dict(configuration="A", update_stamp=254, scope="tree_end")
        self.dirty = True
        for name, value in dict(
                state=lambda doc: ("A", self.frame["update_stamp"], self.dirty),
                _observe=lambda *args: self.observation,
                diagnose_active_windows_document=lambda **kw: dict(
                    ok=True, diagnostics=dict(healthy=True, truncated=False), needs_rebuild=0,
                    parametric=self.frame)).items():
            patcher = patch.object(probe, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def verify(self, **kw):
        return probe.verify_extended(self.app, self.doc, **{**self.args, **kw})

    def test_writer_and_fresh_reader_each_scan_every_face(self):
        for reopened in (False, True):
            if reopened:
                self.doc.IsOpenedReadOnly = True
                self.frame["update_stamp"] = 255
                self.dirty = False
                self.faces.reverse()
            result = self.verify(reopened=reopened)
            self.assertTrue(result["ok"], result.get("error"))
            self.assertFalse(result["native_acceptance"])
            self.assertEqual(result["state_before"], result["state_after"])
            self.assertEqual([s["t"] for s in result["samples"]], [.25, .5, .75])
            for row in result["samples"]:
                self.assertEqual(len(set(index for _, index in row["hits"])), 20)
                self.assertLess(max(err for err, _ in row["hits"]), 1e-12)
                self.assertAlmostEqual(min(err for err, _ in row["control"]), row["t"]*(1-row["t"]))
                self.assertEqual(row["points"][0]["query_m"], probe._point(row["t"]))
            json.dumps(result, allow_nan=False)
        self.assertTrue(all(face.calls == 240 for face in self.faces))

    def test_wrong_stamp_open_mode_dirty_or_identity_blocks_samples(self):
        self.assertFalse(self.verify(reopened=True)["ok"])
        self.doc.IsOpenedReadOnly = True
        self.assertFalse(self.verify(reopened=True)["ok"])
        self.doc.IsOpenedReadOnly = False
        self.frame["update_stamp"] += 1
        self.assertFalse(self.verify()["ok"])
        self.frame["update_stamp"] -= 1
        self.binding["circles"][79] = (2.5, 0., 0., .21)
        self.assertIn("profile geometry", self.verify()["error"]["message"])
        self.binding["sections"] = (80, 79)
        self.assertIn("assignment", self.verify()["error"]["message"])
        self.assertEqual(sum(face.calls for face in self.faces), 0)

    def test_extra_face_on_negative_control_is_detected(self):
        self.faces[-1].GetClosestPointOn = lambda x, y, z: (.0028875, y, 0., 0., 0.)
        result = self.verify()
        self.assertIn("bulge=1", result["error"]["message"])
        self.assertEqual(len(result["samples"]), 1)

    def test_same_face_cannot_explain_twenty_cuts(self):
        self.faces[0].GetClosestPointOn = lambda x, y, z: (x, y, z, 0., 0.)
        self.assertIn("assignment", self.verify()["error"]["message"])

    def test_a_missing_cut_and_invalid_distant_face_both_fail(self):
        self.faces[0].GetClosestPointOn = lambda x, y, z: (x+.00002, y, z, 0., 0.)
        self.assertIn("outside", self.verify()["error"]["message"])
        self.faces[-1].GetClosestPointOn = lambda x, y, z: (1., y, z, 0., float("nan"))
        self.assertIn("coordinates", self.verify()["error"]["message"])

    def test_state_drift_does_not_mask_first_error(self):
        def broken(*_):
            self.frame["update_stamp"] += 1
            raise ValueError("native failure")

        self.faces[-1].GetClosestPointOn = broken
        result = self.verify()
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["message"], "native failure")
        self.assertEqual(result["cleanup_errors"], ["document changed during inspection"])

    def test_state_change_alone_fails(self):
        def drift(*_):
            self.frame["update_stamp"] += 1

        with patch.object(probe, "_pattern_samples", drift):
            result = self.verify()
        self.assertFalse(result["ok"])
        self.assertEqual(result["stage"], "final-state")
