"""Mock IDispatch collection and fail-closed checks; no native qualification."""
import json
import math
import struct
import sys
from pathlib import Path
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import patch

from swcli.hosts import windows_sweep_engineering as win
from swcli.sweep_cut import AFTER_VOLUME, SweepCutRejected


def dispatch(**kwargs):
    return Obj(_oleobj_=True, **kwargs)


def packed(x):
    return struct.unpack("<d", struct.pack("<ii", x, 32763))[0]


def arc(row):
    curve = Obj(IsCircle=True, CircleParams=row["params"], GetLength3=lambda a, b: row["length"])
    return dispatch(GetCurve=curve, GetCurveParams3=Obj(UMinValue=row["low"], UMaxValue=row["high"]))


def edge(row):
    samples = {p["u"]: p for p in row["samples"]}

    def evaluate(u, order):
        if order != 0:
            raise AssertionError("unexpected derivative")
        p = samples[u]
        return [x/1000 for x in p["xyz_mm"]] + [packed(p["packed_status"][0])]

    a, b = row["edge_range"]
    params = Obj(Sense=row["sense"], UMinValue=a, UMaxValue=b, CurveType=row["kind"],
                 StartPoint=[x/1000 for x in row["start_mm"]], EndPoint=[x/1000 for x in row["end_mm"]])
    curve = Obj(IsCircle=row["is_circle"], IsLine=row["is_line"], Evaluate2=evaluate,
                GetLength3=lambda lo, hi: row["length_mm"]/1000)
    return dispatch(GetCurve=curve, GetCurveParams3=params)


def fixture(census, rings, before, after):
    """Adapt either archived native readings or generated test measurements."""
    body = dispatch(GetEdges=[arc(r) for r in rings] + [dispatch(GetCurve=Obj(IsCircle=False))],
                    GetFaces=[])
    for row in census["faces"]:
        surface = Obj(IsPlane=row["plane"], IsCylinder=row["cylinder"])
        face = dispatch(GetBody=body, GetSurface=surface, GetArea=row["area_mm2"]/1e6)
        if row["plane"]:
            frame = row["frame"]
            normal = frame["surface_normal"]
            face.Normal = frame["outward_normal"]
            face.FaceInSurfaceSense = math.dist(face.Normal, normal) > 1
            surface.PlaneParams = list(normal) + [x/1000 for x in frame["point_mm"]]
        if row.get("role"):
            port = census["ports"][row["role"]]
            face.GetLoops = [dispatch(IsOuter=f, GetEdges=[] if f else [edge(e) for e in port["edges"]])
                             for f in port["outer_flags"]]
        body.GetFaces.append(face)
    doc = Obj(ConfigurationManager=Obj(ActiveConfiguration=Obj(Name="Default")),
              SketchManager=Obj(ActiveSketch=None), GetUpdateStamp=142, GetSaveFlag=True,
              GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
              GetBodies2=lambda kind, visible: [body], selected=2)
    doc.SelectionManager = Obj(GetSelectedObjectCount2=lambda mark: doc.selected)
    doc.calls = []

    def measure(accuracy, status, selected):
        doc.calls.append((accuracy, status.value, selected))
        record = before if doc.selected else after
        status.value = record["status"]
        return record["raw"]

    doc.Extension = Obj(GetMassProperties2=measure)
    app = Obj(IsSame=lambda x, y: int(x is y), ActiveDoc=doc)
    return app, doc, body


def observations():
    with patch.object(sys, "path", [str(Path(__file__).resolve().parent), *sys.path]):
        from test_sweep_cut_engineering import evidence
    census, rings, before, after = evidence(-.225)
    # Negative parameter mapping for the entry as recorded by the workstation.
    entry = census["ports"]["entry"]["edges"][0]
    entry["sense"] = False
    for i, sample in enumerate(entry["samples"]):
        sample["u"] = -math.tau + math.tau*(i/128)
    return census, rings, before, after


class WindowsEngineering(unittest.TestCase):
    def setUp(self):
        stub = patch.object(win, "_status", side_effect=lambda: Obj(value=-2147483000))
        stub.start()
        self.addCleanup(stub.stop)
        self.app, self.doc, self.body = fixture(*observations())

    def create(self):
        self.before = win.before_mass(self.app, self.doc)
        self.doc.selected = 0
        self.doc.GetUpdateStamp = 146

    def verify(self):
        return win.verify_after(self.app, self.doc, self.body, self.before)

    def test_writer_and_clean_reader(self):
        self.create()
        result = self.verify()
        self.assertEqual(set(result), {"volume_mm3", "volume_delta_mm3", "design_peak_mm",
                                       "residual_peak_mm", "fitted_radius_mm"})
        self.assertTrue(all(type(v) is float for v in result.values()))
        json.dumps(result, allow_nan=False)
        self.assertAlmostEqual(result["volume_mm3"], AFTER_VOLUME-.225)
        self.assertAlmostEqual(result["design_peak_mm"], .00231)
        self.assertAlmostEqual(result["volume_delta_mm3"], -.225)
        self.doc.IsOpenedReadOnly, self.doc.GetSaveFlag = True, False
        self.assertEqual(result, win.verify_after(self.app, self.doc, self.body, None))
        self.assertEqual(self.doc.calls, [(2, -2147483000, False)] * 3)

    def test_no_downgrade_to_reader(self):
        self.create()
        for attr, value in (("IsOpenedReadOnly", False), ("GetSaveFlag", True),
                            ("IsOpenedViewOnly", True), ("selected", 1)):
            with self.subTest(member=attr), self.assertRaises(SweepCutRejected):
                self.doc.IsOpenedReadOnly, self.doc.IsOpenedViewOnly = True, False
                self.doc.GetSaveFlag, self.doc.selected = False, 0
                setattr(self.doc, attr, value)
                win.verify_after(self.app, self.doc, self.body, None)

    def test_no_source_selection(self):
        self.doc.selected = 0
        with self.assertRaises(SweepCutRejected):
            win.before_mass(self.app, self.doc)
        self.assertEqual(self.doc.calls, [])

    def test_mass_status_must_be_written(self):
        self.doc.Extension.GetMassProperties2 = lambda *args: [0.]*13
        with self.assertRaisesRegex(SweepCutRejected, "mass status"):
            win.before_mass(self.app, self.doc)

    def test_mass_read_cannot_change_state(self):
        self.create()
        old = self.doc.Extension.GetMassProperties2

        def measure(*args):
            self.doc.GetUpdateStamp += 1
            return old(*args)

        self.doc.Extension.GetMassProperties2 = measure
        with self.assertRaisesRegex(SweepCutRejected, "changed document"):
            self.verify()

    def test_missing_ring(self):
        self.create()
        self.body.GetEdges.pop(0)
        with self.assertRaisesRegex(SweepCutRejected, "analytic"):
            self.verify()

    def test_foreign_face(self):
        self.create()
        self.body.GetFaces[0].GetBody = dispatch()
        with self.assertRaisesRegex(SweepCutRejected, "wrong port body"):
            self.verify()

    def test_multiple_bodies(self):
        self.create()
        self.doc.GetBodies2 = lambda kind, visible: [self.body, dispatch()]
        with self.assertRaisesRegex(SweepCutRejected, "body census"):
            self.verify()

    def test_edge_evaluation_status(self):
        self.create()
        self.body.GetFaces[0].GetLoops[0].GetEdges[0].GetCurve.Evaluate2 = lambda *a: [0., 0., 0., packed(0)]
        with self.assertRaisesRegex(SweepCutRejected, "Evaluate2 status"):
            self.verify()

    def test_face_read_changes_stamp(self):
        self.create()
        face = self.body.GetFaces[0]
        area = face.GetArea

        def read():
            self.doc.GetUpdateStamp += 1
            return area

        face.GetArea = read
        with self.assertRaisesRegex(SweepCutRejected, "observation state changed"):
            self.verify()
