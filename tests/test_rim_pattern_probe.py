"""Private probe geometry and identity controls, no native application."""
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from scripts.ci import probe_rim_pattern_235 as probe


def circle(x, y, z, r):
    return NS(center_mm=[x, y, z], radius_mm=r, axis_direction=(0, 0, 1))


class Geometry(unittest.TestCase):
    def setUp(self):
        self.app = NS(IsSame=lambda a, b: int(a is b))
        self.rows, self.handles = [], []
        self.geom = patch.object(probe, "observe_edge_geometry", lambda e: dict(
            curve_kind="circle", curve_geometry=dict(circle=vars(e)),
            parameter_data=dict(u_min_native=0., u_max_native=math.tau,
                                start_point_mm=[0, 0, 0], end_point_mm=[0, 0, 0])))
        self.geom.start()
        self.addCleanup(self.geom.stop)

    def build(self, n, finished=True):
        low, high = [], []

        def face(kind, area, edges, **values):
            item = NS(GetEdgeCount=len(edges), GetEdges=edges)
            self.handles.append(NS(face=item))
            self.rows.append(dict(surface_kind=kind, area_mm2=area, surface_geometry={kind: values}))
            return NS(GetFaceCount=1, GetFaces=[item])

        def bore(x, y, r, depth):
            a, b = circle(x, y, 0, r), circle(x, y, depth, r)
            low.append(a)
            high.append(b)
            return face("cylinder", math.tau*r*depth, [a, b],
                        radius_mm=r, axis_point_mm=[x, y, 0], axis_direction=(0, 0, 1))

        bore(2, 1, 30, 6)
        fixed = bore(13, 4, 1, 6)
        self.bevel = None
        for i in range(n):
            theta = math.radians(360*i/7)
            vector = complex(-4, 20)*complex(math.cos(theta), math.sin(theta))
            x, y = 2+vector.real, 1+vector.imag
            cut = bore(x, y, 1.5, 5.5 if finished else 6)
            if finished:
                rim = circle(x, y, 6, 2)
                bevel = face("cone", math.pi*3.5/math.sqrt(2), [rim, high[-1]],
                             axis_point_mm=[x, y, 6], axis_direction=(0, 0, -1), half_angle_rad=math.pi/4)
                high[-1] = rim
                if i == 0:
                    self.bevel = bevel
            if i == 0:
                self.cuts = [cut, fixed]
        face("plane", math.pi*(899-2.25*n), low, point_mm=[2, 1, 0], outward_normal=[0, 0, -1])
        face("plane", math.pi*(899-(4 if finished else 2.25)*n), high, point_mm=[2, 1, 6], outward_normal=[0, 0, 1])
        self.n = n
        loss = 2.25*5.5+(4+3+2.25)/6 if finished else 2.25*6
        self.volume = math.pi*(899*6-n*loss)

    def observe(self):
        p = patch.multiple(probe.radial,
                           observe_part_faces_with_handles=lambda *_: (dict(ok=True, faces=self.rows), self.handles),
                           _volume=lambda _: self.volume)
        with p:
            return probe._geometry(self.app, None, self.cuts, self.bevel, self.n)

    def test_stock(self):
        self.build(1, False)
        _, edge, cut, spec = self.observe()
        self.assertIs(cut, self.cuts[0])
        self.assertEqual(edge.center_mm, [-2, 21, 6])
        self.assertFalse(spec["cones"])

    def test_seed(self):
        self.build(1)
        self.assertEqual(self.observe()[3]["face_count"], 6)

    def test_repeated(self):
        self.build(7)
        self.handles.reverse()
        self.rows.reverse()
        after = self.observe()[3]
        self.assertEqual(after["face_count"], 18)
        self.assertEqual(len(after["cones"]), 7)

    def test_reject_displaced_last_cone(self):
        self.build(7)
        self.rows[-3]["surface_geometry"]["cone"]["axis_point_mm"][1] += .05
        with self.assertRaisesRegex(ValueError, "cone"):
            self.observe()

    def test_reject_wrong_owner(self):
        self.build(7)
        self.bevel.GetFaces = [self.handles[5].face]
        with self.assertRaisesRegex(RuntimeError, "identity"):
            self.observe()

    def test_reject_coincident_unrelated_rim(self):
        self.build(7)
        self.handles[3].face.GetEdges[1] = circle(-2, 21, 5.5, 1.5)
        with self.assertRaisesRegex(ValueError, "match"):
            self.observe()

    def test_reject_partial_wall(self):
        self.build(7)
        self.rows[1]["area_mm2"] -= .1
        with self.assertRaisesRegex(ValueError, "cylinder"):
            self.observe()

    def test_reject_wrong_volume(self):
        self.build(7)
        self.volume -= .1
        with self.assertRaisesRegex(ValueError, "volume"):
            self.observe()

    def definition(self, foreign=False, distance=.0005):
        self.build(1, False)
        edge = self.cuts[0].GetFaces[0].GetEdges[1]
        data = NS(AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=Mock(spec=lambda: None),
                  Type=2, EqualDistance=False, TangentPropagation=False, GetEdgeCount=1, GetFaceCount=0,
                  LoopCount=0, GetEdgeChamferDistance=lambda i: .0005 if i == 0 else distance,
                  Edges=[circle(-2, 21, 6, 1.5) if foreign else edge])
        doc = NS(SelectionManager=NS(GetSelectedObjectCount2=lambda _: 0))
        self.addCleanup(data.ReleaseSelectionAccess.assert_called_once)
        with patch.object(probe.radial, "_null_dispatch", return_value=None):
            probe._definition(self.app, doc, NS(GetDefinition=data), self.cuts[0],
                              dict(action="private", mutation={}, cleanup_errors=[]), lambda **kw: None)

    def test_definition(self):
        self.definition()

    def test_wrong_target_even_if_coincident_releases(self):
        with self.assertRaisesRegex(ValueError, "match"):
            self.definition(foreign=True)

    def test_wrong_second_distance_releases(self):
        with self.assertRaisesRegex(ValueError, "definition"):
            self.definition(distance=.00045)
