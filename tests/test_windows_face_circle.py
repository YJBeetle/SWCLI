import math
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.hosts import windows_face_circle as host


class SupportTests(TestCase):
    def setUp(self):
        self.app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        self.edge = object()
        self.loop = SimpleNamespace(GetEdgeCount=1, GetEdges=[self.edge], IsOuter=True)
        self.face = SimpleNamespace(GetLoopCount=1, GetLoops=[self.loop],
                                    GetEdgeCount=1, GetEdges=[self.edge])
        self.row = dict(curve_kind="circle", length_mm=math.tau*8,
                        curve_geometry=dict(circle=dict(radius_mm=8)),
                        parameter_data=dict(u_min_native=-math.tau, u_max_native=0,
                                            start_point_mm=[10, 1, 10], end_point_mm=[10, 1, 10]))

    def observe(self):
        with mock.patch.object(host, "_geometry", return_value=dict(surface_kind="plane", surface_geometry={})), \
             mock.patch.object(host, "edge_shape", return_value=self.row):
            return host.circular_support(self.app, self.face)

    def test_one_complete_outer_circle(self):
        loop, = self.observe()["loops"]
        self.assertIs(loop["full_circle_verified"], True)
        self.assertIs(loop["outer"], True)
        self.assertEqual(loop["edge"], self.row)

    def test_complete_loop_and_edge_census(self):
        for patch in (dict(GetLoopCount=2), dict(GetEdgeCount=2),
                      dict(GetEdgeCount=2, GetEdges=[self.edge, object()]),
                      dict(GetEdges=[object()]), dict(GetEdgeCount=True)):
            with self.subTest(patch=patch), mock.patch.dict(vars(self.face), patch), self.assertRaises(ValueError):
                self.observe()

    def test_asymmetric_edge_identity(self):
        other = object()
        self.face.GetEdges = [other]
        self.app.IsSame = lambda a, b: int(a is other)
        with self.assertRaises(ValueError):
            self.observe()

    def test_arc_or_inconsistent_native_trim(self):
        for patch in (dict(length_mm=1.), dict(curve_kind="line")):
            with mock.patch.dict(self.row, patch), self.assertRaises(ValueError):
                self.observe()
        for patch in (dict(u_min_native=-math.pi), dict(end_point_mm=[-6, 1, 10])):
            with mock.patch.dict(self.row["parameter_data"], patch), self.assertRaises(ValueError):
                self.observe()
