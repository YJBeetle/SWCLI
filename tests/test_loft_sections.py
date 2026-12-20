"""Bounded native curve-to-plane intersections and ordered circular sections."""
import math
import sys
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

from swcli import loft_sections
from swcli.hosts import windows_loft_sections as native


class IntersectionTests(unittest.TestCase):
    def intersect(self, hit, point, parameters, surface_uv):
        surface = Obj(_oleobj_=object(), _FlagAsMethod=Mock())
        modeler = Obj(CreatePlanarSurface2=Mock(return_value=surface))

        def fill(curve, bounds, xyz, t, uv):
            self.assertEqual((curve, bounds.vt, bounds.value), ("curve", 8197, (1., 0., 0., 1., 2., 0.)))
            self.assertEqual([out.vt for out in (xyz, t, uv)], [16396] * 3)
            xyz.value, t.value, uv.value = point, parameters, surface_uv
            return hit

        surface.IntersectCurve2 = fill
        modules = {
            "pythoncom": Obj(VT_ARRAY=8192, VT_R8=5, VT_BYREF=16384, VT_VARIANT=12),
            "win32com": Obj(), "win32com.client": Obj(VARIANT=lambda vt, value: Obj(vt=vt, value=value)),
            "win32com.client.dynamic": Obj(DumbDispatch=lambda obj: surface),
        }
        with patch.dict(sys.modules, modules):
            out = native._intersect(modeler, "curve", [1., 0., 0., 1., 2., 0.], .6)
        self.assertEqual([v.value for v in modeler.CreatePlanarSurface2.call_args.args],
                         [(0., .6, 0.), (0., 1., 0.), (1., 0., 0.)])
        return out

    def test_dispatch_preserves_point_and_native_parameter(self):
        self.assertEqual(self.intersect(True, (1., .6, 0.), (.37,), (.12, .54)), ([1., .6, 0.], .37))

    def test_require_one_unambiguous_point_without_coercion(self):
        for raw in ((True, (), (), ()), (False, (1, 2, 3), (.25,), (.1, .2)),
                    (1, (1, 2, 3), (.2,), (.3, .4)), (True, (1, 2, 3)*2, (.2, .3), (0, 1)*2),
                    (True, None, (.25,), (0., 1.)), (True, (1, 2, 3), (.2, .3), (0, 1)),
                    (True, (1, math.nan, 3), (.3,), (0, 1)), (True, (1, 2, 3), (True,), (0, 1)),
                    (True, (1, 2, 3), (.3,), (0, math.inf))):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.intersect(*raw)

    def test_multiple_intermediate_sections_in_descending_guide_direction(self):
        names = {2: "q", 4: "r", 3: "s", 1: "p"}
        circles = {i: (0., i, 0., 1.) for i in names}
        frame = dict(endpoints_m=[[.001, .004, 0.], [.001, .001, 0.]])
        curve = Obj(Evaluate2=lambda u, n: (.001, (10-u) / 1000, 0.))
        with patch.object(native, "_native_guide", return_value=(None, curve, 6., 9.)), patch.object(
                native, "_intersect", side_effect=[([.001, y/1000, 0.], 10.-y) for y in (4, 3, 2, 1)]) as probe:
            hits = native.crossings(None, None, frame, names, circles)
        self.assertEqual([row["profile"] for row in hits], ["r", "s", "q", "p"])
        self.assertEqual([args.args[3] for args in probe.call_args_list], [.004, .003, .002, .001])
        for args in probe.call_args_list:
            self.assertEqual(args.args[2], [.001, .004, 0., .001, .001, 0.])
        loft_sections.validate_crossings(["p", "q", "s", "r"], hits[::-1], frame["endpoints_m"])
        for field, bad in (("center_mm", [0., 4., 0.]), ("radius_mm", .999), ("parameter", 8.5)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                altered = [hits[0], dict(hits[1], **{field: bad}), *hits[2:]]
                loft_sections.validate_crossings(["r", "s", "q", "p"], altered, frame["endpoints_m"])

    def test_reject_extra_or_missing_intersection_rows(self):
        for count in (2, loft_sections.MAX_SECTIONS + 1):
            rows = [dict(profile=str(i), parameter=i, point_mm=[1, i, 0], center_mm=[0, i, 0], radius_mm=1)
                    for i in range(count)]
            with self.assertRaises(ValueError):
                loft_sections.validate_crossings([r["profile"] for r in rows], rows,
                                                 [[.001, 0., 0.], [.001, (count-1)/1000, 0.]])
