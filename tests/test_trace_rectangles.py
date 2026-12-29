"""Pure-Python native loop doubles, with face traversal deliberately reversed."""
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import patch

from swcli.hosts import windows_trace_rectangles as trace


class Rectangles(unittest.TestCase):
    def setUp(self):
        self.body = object()
        self.app = Obj(IsSame=lambda a, b: int(a is b))
        self.doc = Obj(Extension=object())
        self.rows, self.bindings = [], []
        observe = patch.object(trace, "observe_part_faces_with_handles", side_effect=self.census)
        self.addCleanup(observe.stop)
        observe.start()
        capture = patch.object(trace, "capture_verified_reference", return_value=b"proof")
        self.addCleanup(capture.stop)
        capture.start()

    def census(self, app, doc):
        return dict(ok=True, faces=self.rows, face_count=len(self.rows),
                    observation=dict(unchanged=True)), self.bindings

    def rectangle(self, low=-20, high=20, axis=1, sign=1, level=15):
        def vertex(u, v):
            point = [u / 1000, v / 1000]
            point.insert(axis, level / 1000)
            return Obj(GetPoint=point)

        corners = [vertex(low, 0), vertex(low, 10), vertex(high, 10), vertex(high, 0)]
        edges = [Obj(GetCurve=Obj(IsLine=True), GetStartVertex=a, GetEndVertex=b)
                 for a, b in zip(corners, corners[1:] + corners[:1])]
        face = Obj(GetBody=self.body, GetLoopCount=1, GetLoops=[Obj(IsOuter=True, GetEdges=edges)],
                   GetEdges=edges[::-1])
        normal, point = [0] * 3, [0] * 3
        normal[axis], point[axis] = sign, level
        self.rows.append(dict(surface_kind="plane", area_mm2=(high-low)*10,
                              surface_geometry=dict(plane=dict(outward_normal=normal, point_mm=point))))
        self.bindings.append(Obj(face=face, body=self.body))
        return face

    def observe(self, points=((-10, 15, 5), (10, 15, 5))):
        return trace.observe_rectangles(self.app, self.doc, points)

    def test_one_face_on_negative_z_and_micrometre_grid(self):
        face = self.rectangle(-2.345, 14.678, axis=2, level=-7.002, sign=-1)
        self.assertEqual(self.observe([[0, 3, -7.002], [1, 4, -7.002]]),
                         (self.body, (2, -7002, -1), [(-2345, 0, 14678, 10000)], [face], [0, 0]))

    def test_x_plane_uses_y_z_and_rejects_off_plane_trim(self):
        face = self.rectangle(-4, 17, axis=0, level=2.5)
        points = [[2.5, 0, 5], [2.5, 2, 5]]
        self.assertEqual(self.observe(points)[1:3], ((0, 2500, 1), [(-4000, 0, 17000, 10000)]))
        face.GetEdges[0].GetStartVertex.GetPoint[0] += .000001
        with self.assertRaisesRegex(ValueError, "off plane"):
            self.observe(points)

    def test_gap_cannot_hide_another_face(self):
        self.rectangle(-20, -3)
        self.rectangle(3, 20)
        self.rectangle(-3, 3)
        with self.assertRaisesRegex(ValueError, "unwitnessed"):
            self.observe()

    def test_split_in_witness_order(self):
        right, left = self.rectangle(3, 20), self.rectangle(-20, -3)
        self.rectangle(level=9)
        self.assertEqual(self.observe(), (self.body, (1, 15000, 1),
                         [(-20000, 0, -3000, 10000), (3000, 0, 20000, 10000)], [left, right], [0, 1]))
        self.assertEqual(self.observe([[10, 15, 5], [-10, 15, 5]])[3], [right, left])

    def test_boundary_gap_and_off_grid(self):
        self.rectangle(3, 20)
        self.rectangle(-20, -3)
        for x in (-3, 0, 3, -10.0001, 10, False):
            with self.subTest(x=x), self.assertRaisesRegex(ValueError, "witness"):
                self.observe([[x, 15, 5], [10, 15, 5]])

    def test_wrong_normal_and_ambiguous_interior(self):
        self.rectangle(-20, -3)
        self.rectangle(3, 20, sign=-1)
        with self.assertRaisesRegex(ValueError, "oriented plane"):
            self.observe()
        self.rectangle()
        with self.assertRaisesRegex(ValueError, "witness"):
            self.observe()

    def test_invalid_trims(self):
        for defect in ("extra loop", "inner", "curved", "repeat", "order", "sloped", "area", "owner"):
            self.rows.clear()
            self.bindings.clear()
            face = self.rectangle()
            loop = face.GetLoops[0]
            edges = loop.GetEdges
            if defect == "extra loop":
                face.GetLoopCount = 2
            elif defect == "inner":
                loop.IsOuter = False
            elif defect == "curved":
                edges[1].GetCurve.IsLine = False
            elif defect == "repeat":
                edges[0] = edges[1]
            elif defect == "order":
                edges[0], edges[1] = edges[1], edges[0]
            elif defect == "sloped":
                edges[0].GetStartVertex.GetPoint[0] += .001
            elif defect == "area":
                self.rows[0]["area_mm2"] += .001
            elif defect == "owner":
                face.GetBody = object()
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                self.observe()
