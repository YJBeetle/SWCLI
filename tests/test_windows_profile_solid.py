"""Native-like B-rep inputs for the standard-plane profile extrusion verifier."""

from dataclasses import replace
import json
import math
import struct
from types import SimpleNamespace
import unittest

from swcli.contour_geometry import ContourGeometry, Segment
from swcli.hosts.windows_profile_solid import verify_profile_solid


_OK = struct.unpack("<d", struct.pack("<ii", 1, 0))[0]


def native(**properties):
    return SimpleNamespace(_oleobj_=object(), **properties)


def meters(values):
    return tuple(v/1000 for v in values)


def model(point, plane_name):
    u, v, w = point
    if plane_name == "top":
        return u, w, -v
    if plane_name == "right":
        return w, v, -u
    return u, v, w


def plane(point, normal, plane_name="front"):
    return native(IsPlane=True, IsCylinder=False,
                  PlaneParams=(*model(normal, plane_name), *meters(model(point, plane_name))))


def cylinder(center, radius, plane_name="front"):
    return native(IsPlane=False, IsCylinder=True, CylinderParams=(
        *meters(model((*center, 0), plane_name)), *model((0, 0, 1), plane_name), radius/1000))


def circle_edge(center, radius, z, lo, hi, sense, plane_name="front"):
    def point(u):
        return model((center[0]+radius*math.cos(u), center[1]+radius*math.sin(u), z), plane_name)

    curve = native(IsLine=False, IsCircle=True, CircleParams=(
                       *meters(model((*center, z), plane_name)), *model((0, 0, 1), plane_name), radius/1000),
                   Evaluate2=lambda u, order: (*meters(point(u)), _OK),
                   GetLength3=lambda a, b: (b-a)*radius/1000)
    limits = (lo, hi) if sense else (-hi, -lo)
    first, end = (point(lo), point(hi)) if sense else (point(hi), point(lo))
    data = native(CurveType=3002, Sense=sense, StartPoint=meters(first), EndPoint=meters(end),
                  UMinValue=limits[0], UMaxValue=limits[1])
    return native(GetCurve=curve, GetCurveParams3=data,
                  Evaluate2=lambda u, order: (*meters(point(u if sense else -u)), _OK))


def line_edge(start, end, z, plane_name="front"):
    distance = math.dist(start, end)
    direction = tuple((b-a)/distance for a, b in zip(start, end))
    a, b = (meters(model((*p, z), plane_name)) for p in (start, end))
    curve = native(IsLine=True, IsCircle=False, LineParams=(*a, *model((*direction, 0), plane_name)))
    data = native(CurveType=3001, Sense=True, StartPoint=a, EndPoint=b,
                  UMinValue=-distance/2000, UMaxValue=distance/2000)
    return native(GetCurve=curve, GetCurveParams3=data)


def d_shape(*, split=False, holes=()):
    start, end = (0, -10), (0, 10)
    arc = ((Segment(start, (10, 0), (0, 0), math.pi/2),
            Segment((10, 0), end, (0, 0), math.pi/2)) if split else
           (Segment(start, end, (0, 0), math.pi),))
    return ContourGeometry((*arc, Segment(end, start)), 50*math.pi-sum(math.pi*r*r for _, r in holes),
                           20+10*math.pi+sum(math.tau*r for _, r in holes), holes)


def rectangle():
    points = ((-2, 3), (-2, 10), (8, 10), (8, 3))
    return ContourGeometry(tuple(Segment(p, q) for p, q in zip(points, points[1:]+points[:1])), -70, 34)


class Part:
    def __init__(self, geometry, *, depth=7, reverse=False, plane_name="front"):
        self.depth, self.reverse, self.geometry = depth, reverse, geometry
        self.plane_name = plane_name
        area = abs(geometry.signed_area_mm2)
        self.mass = [0.0]*12
        self.mass[3] = area*depth/1e9
        self.mass[4] = (2*area+geometry.perimeter_mm*depth)/1e6
        self.body = native(GetType=0, IsSheetMetal=False, GetMassProperties=lambda density: list(self.mass))
        self.sides = []
        for edge in geometry.segments:
            if edge.center is not None:
                face = self.face(cylinder(edge.center, edge.radius, plane_name), edge.length*depth)
            else:
                dx, dy = (b-a for a, b in zip(edge.start, edge.end))
                orientation = math.copysign(1, geometry.signed_area_mm2)
                normal = (orientation*dy/edge.length, -orientation*dx/edge.length, 0)
                face = self.face(plane((*edge.start, 0), normal, plane_name), edge.length*depth, normal=normal)
            self.sides.append(face)
        self.sides += [self.face(cylinder(center, radius, plane_name), math.tau*radius*depth, flipped=True)
                       for center, radius in geometry.holes]
        self.caps = []
        self.outer_edges = []
        self.hole_edges = []
        depths = (-depth, 0) if reverse else (0, depth)
        for i, z in enumerate(depths):
            normal = (0, 0, 2*i-1)
            cap = self.face(plane((0, 0, z), normal, plane_name), area, normal=normal)
            edges = []
            for segment in geometry.segments:
                if segment.center is None:
                    edge = line_edge(segment.start, segment.end, z, plane_name)
                else:
                    x, y = (a-b for a, b in zip(segment.start, segment.center))
                    lo = math.atan2(y, x)
                    hi = lo+segment.sweep
                    edge = circle_edge(segment.center, segment.radius, z, min(lo, hi), max(lo, hi), bool(i), plane_name)
                edges.append(edge)
            holes = [circle_edge(center, radius, z, 0, math.tau, bool(i), plane_name) for center, radius in geometry.holes]
            for edge, side in zip(edges+holes, self.sides):
                edge.GetTwoAdjacentFaces2 = [side, cap]
            cap.GetLoops = [native(IsOuter=False, GetEdges=[edge]) for edge in reversed(holes)]
            cap.GetLoops.append(native(IsOuter=True, GetEdges=edges[::-1]))
            cap.GetLoopCount = len(cap.GetLoops)
            self.caps.append(cap)
            self.outer_edges.append(edges)
            self.hole_edges.append(holes)
        self.body.GetFaces = [self.caps[1], *self.sides[::-1], self.caps[0]]
        self.body.GetFaceCount = len(self.body.GetFaces)
        self.bodies = [self.body]
        self.document = native(GetType=1, GetBodies2=self.get_bodies, GetSaveFlag=True, GetUpdateStamp=13,
                               ConfigurationManager=native(ActiveConfiguration=native(Name="Default")),
                               SketchManager=native(ActiveSketch=None))
        self.app = native(IsSame=lambda left, right: int(left is right), ActiveDoc=self.document)

    def face(self, surface, area, *, normal=None, flipped=False):
        return native(GetSurface=surface, GetArea=area/1e6, GetBody=self.body,
                      FaceInSurfaceSense=flipped, Normal=None if normal is None else model(normal, self.plane_name))

    def get_bodies(self, body_type, visible_only):
        assert (body_type, visible_only) == (-1, False)
        return self.bodies

    def verify(self, **overrides):
        return verify_profile_solid(self.app, self.document, overrides.get("geometry", self.geometry), self.depth,
                                    reverse=overrides.get("reverse", self.reverse),
                                    plane=overrides.get("plane", self.plane_name))


class ProfileSolidTests(unittest.TestCase):
    def test_d_shape_two_holes_and_reverse_clockwise_rectangle(self):
        holes = (((3, -3), 1), ((4, 3), 1.5))
        for geometry, reverse in ((d_shape(holes=holes), False), (rectangle(), True)):
            with self.subTest(reverse=reverse):
                result = Part(geometry, reverse=reverse).verify()
                self.assertEqual(json.loads(json.dumps(result)), result)
                self.assertEqual(result["solid_body_count"], 1)
                self.assertEqual(result["hole_count"], len(geometry.holes))
                self.assertEqual(result["face_count"], len(geometry.segments)+len(geometry.holes)+2)
                self.assertAlmostEqual(result["volume_mm3"], abs(geometry.signed_area_mm2)*7)
                self.assertAlmostEqual(result["area_mm2"], 2*abs(geometry.signed_area_mm2)+geometry.perimeter_mm*7)

    def test_three_standard_planes_in_both_directions(self):
        geometry = d_shape(holes=(((3, -3), 1), ((4, 3), 1.5)))
        for plane_name, wrong_plane in (("front", "top"), ("top", "right"), ("right", "front")):
            for reverse in (False, True):
                with self.subTest(plane=plane_name, reverse=reverse):
                    part = Part(geometry, reverse=reverse, plane_name=plane_name)
                    self.assertEqual(part.verify()["hole_count"], 2)
                    with self.assertRaises(ValueError):
                        part.verify(reverse=not reverse)
                    with self.assertRaises(ValueError):
                        part.verify(plane=wrong_plane)

    def test_nonstandard_planes_rejected_before_native_observation(self):
        for plane_name in ("oblique", "Front", "top-offset", None, []):
            with self.subTest(plane=plane_name), self.assertRaisesRegex(ValueError, "unsupported extrusion plane"):
                verify_profile_solid(None, None, rectangle(), 7, plane=plane_name)

    def test_tangent_line_arcs_and_sixteen_inner_loops(self):
        capsule = ContourGeometry((
            Segment((0, -2), (6, -2)), Segment((6, -2), (6, 2), (6, 0), math.pi),
            Segment((6, 2), (0, 2)), Segment((0, 2), (0, -2), (0, 0), math.pi),
        ), 24+4*math.pi, 12+4*math.pi)
        self.assertEqual(Part(capsule).verify()["face_count"], 6)
        holes = tuple(((x, y), .2) for x in (2, 3, 4, 5) for y in (-3, -1, 1, 3))
        result = Part(d_shape(holes=holes)).verify()
        self.assertEqual(result["hole_count"], 16)
        self.assertEqual(result["face_count"], 20)

    def test_separately_retained_arcs_on_the_same_support(self):
        self.assertEqual(Part(d_shape(split=True)).verify()["face_count"], 5)

    def test_evaluates_edge_in_its_own_domain_including_negative_sense(self):
        part = Part(d_shape())
        edge = part.outer_edges[0][0]
        edge.GetCurve.Evaluate2 = lambda *a: self.fail("untrimmed curve cannot locate the cap")
        self.assertEqual(part.verify()["face_count"], 4)
        edge.Evaluate2 = lambda u, order: (0., 0., 0., _OK)
        with self.assertRaisesRegex(ValueError, "trim evaluation"):
            part.verify()
        edge.Evaluate2 = lambda u, order: (0., 0., 0., 0.)
        with self.assertRaisesRegex(ValueError, "evaluation failed"):
            part.verify()

    def test_refuses_complementary_same_radius_arc_with_same_endpoints(self):
        part = Part(d_shape())
        other = circle_edge((0, 0), 10, 7, math.pi/2, 3*math.pi/2, True)
        other.GetTwoAdjacentFaces2 = part.outer_edges[1][0].GetTwoAdjacentFaces2
        part.caps[1].GetLoops[-1].GetEdges[-1] = other
        with self.assertRaisesRegex(ValueError, "cap edge does not identify"):
            part.verify()

    def test_extra_body_equal_area_substitution_or_reverse_mismatch(self):
        shape = d_shape()
        part = Part(shape)
        shift = (1, 0)
        translated = tuple(replace(edge, start=tuple(a+b for a, b in zip(edge.start, shift)),
                                   end=tuple(a+b for a, b in zip(edge.end, shift)),
                                   center=None if edge.center is None else (1, 0)) for edge in shape.segments)
        with self.assertRaisesRegex(ValueError, "cap edge"):
            part.verify(geometry=replace(shape, segments=translated))
        with self.assertRaisesRegex(ValueError, "ends"):
            part.verify(reverse=True)
        part.bodies.append(native(GetType=0))
        with self.assertRaisesRegex(ValueError, "bodies"):
            part.verify()

    def test_hole_rim_and_wall_axis_must_belong_to_expected_hole(self):
        part = Part(d_shape(holes=(((3, -3), 1), ((4, 3), 1.5))))
        edge = part.hole_edges[1][0]
        edge.GetTwoAdjacentFaces2 = [part.caps[1], part.sides[-1]]
        with self.assertRaisesRegex(ValueError, "does not span"):
            part.verify()
        edge.GetTwoAdjacentFaces2 = [part.caps[1], part.sides[-2]]
        part.sides[-2].GetSurface = cylinder((3.1, -3), 1)
        with self.assertRaisesRegex(ValueError, "cylindrical side"):
            part.verify()

    def test_invalid_mass_and_changed_document_stamp(self):
        part = Part(rectangle())
        part.mass[4] *= .9
        with self.assertRaisesRegex(ValueError, "mass properties"):
            part.verify()
        part.mass[4] /= .9
        stamps = iter((13, 14))
        part.document.GetUpdateStamp = lambda: next(stamps)
        with self.assertRaisesRegex(ValueError, "changed during verification"):
            part.verify()
