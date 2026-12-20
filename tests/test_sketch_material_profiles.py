import math
import unittest

from swcli.sketch_material_profiles import material_profiles


def token(index):
    return f"se-{index:032x}"


def line(contour, segment, start, end):
    return dict(contour_id=token(contour), segment_id=token(segment), kind=0,
                start_mm=start, end_mm=end, length_mm=math.dist(start, end))


def rectangle(contour=1, first_segment=11, x=0, y=0, width=10, height=8):
    points = [(x, y), (x + width, y), (x + width, y + height), (x, y + height)]
    return [line(contour, first_segment + i, a, b) for i, (a, b) in
            enumerate(zip(points, points[1:] + points[:1]))]


def arc_loop():
    start, end, center = (5, 0), (0, -5), (0, 0)
    arc = dict(contour_id=token(2), segment_id=token(21), kind=1, start_mm=start, end_mm=end,
               center_mm=center, radius_mm=5, rotation=1, length_mm=5 * 3 * math.pi / 2)
    return [arc, line(2, 22, end, start)]


def circle(contour, segment, center, radius=1):
    return dict(contour_id=token(contour), segment_id=token(segment), center_mm=center, radius_mm=radius)


def reverse(row):
    oriented = dict(row, start_mm=row["end_mm"], end_mm=row["start_mm"])
    if row["kind"]:
        oriented["rotation"] = -row["rotation"]
    return oriented


class SketchMaterialProfilesTests(unittest.TestCase):
    def test_disjoint_polygon_and_major_arc_with_holes(self):
        rows = rectangle(x=20) + arc_loop()
        circles = [circle(8, 81, (25, 5)), circle(7, 71, (22, 2), .5), circle(9, 91, (0, 0))]
        polygon, curved = material_profiles(rows, circles)
        self.assertEqual(polygon.outer_contour_id, token(1))
        self.assertEqual(polygon.hole_contour_ids, (token(7), token(8)))
        self.assertEqual(polygon.geometry.holes, (((22, 2), .5), ((25, 5), 1)))
        self.assertAlmostEqual(abs(polygon.geometry.signed_area_mm2), 80 - 1.25 * math.pi)
        self.assertAlmostEqual(polygon.geometry.perimeter_mm, 36 + 3 * math.pi)
        self.assertEqual(curved.hole_contour_ids, (token(9),))
        major = next(segment for segment in curved.geometry.segments if segment.center is not None)
        self.assertAlmostEqual(abs(major.sweep), 3 * math.pi / 2)
        self.assertAlmostEqual(major.radius, 5)
        self.assertAlmostEqual(abs(curved.geometry.signed_area_mm2), 25 * (3 * math.pi / 4 + .5) - math.pi)
        self.assertEqual(material_profiles([reverse(row) for row in reversed(rows)], circles[::-1]),
                         (polygon, curved))

    def test_unique_nonexact_join_is_revalidated(self):
        rows = rectangle()
        rows[0] = line(1, 11, (0, 0), (10 - 2e-7, 0))
        profile, = material_profiles(rows[::-1], [])
        self.assertAlmostEqual(abs(profile.geometry.signed_area_mm2), 80, places=5)

    def test_wrong_arc_rotation_length_or_radius_is_rejected(self):
        for change in (dict(rotation=-1), dict(length_mm=5 * math.pi / 2), dict(radius_mm=4)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                arc, chord = arc_loop()
                material_profiles([dict(arc, **change), chord], [])

    def test_open_ambiguous_or_multiple_cycles_under_one_id_are_rejected(self):
        rows = rectangle()
        examples = [rows[:-1], rows + [line(1, 19, (0, 0), (4, 5))],
                    rows + rectangle(first_segment=31, x=20)]
        for example in examples:
            with self.subTest(example=example), self.assertRaises(ValueError):
                material_profiles(example, [])

    def test_boundaries_with_touching_crossing_or_nested_loops_are_rejected(self):
        for x, y, w, h in ((10, 0, 10, 8), (5, 5, 10, 8), (1, 1, 4, 4)):
            with self.subTest(x=x, y=y), self.assertRaises(ValueError):
                material_profiles(rectangle() + rectangle(2, 31, x, y, w, h), [])

    def test_holes_cannot_be_isolated_touching_intersecting_or_nested(self):
        for holes in ([circle(4, 41, (11, 4))], [circle(4, 41, (1, 4))],
                      [circle(4, 41, (3, 3)), circle(5, 51, (4, 3))],
                      [circle(4, 41, (3, 3), 2), circle(5, 51, (3, 3), .5)]):
            with self.subTest(holes=holes), self.assertRaises(ValueError):
                material_profiles(rectangle(), holes)
        with self.assertRaises(ValueError):
            material_profiles([], [circle(4, 41, (3, 3))])

    def test_native_identifiers_must_be_complete_and_unique(self):
        rows = rectangle()
        for malformed in ({**rows[0], "contour_id": "se-" + "A" * 32},
                          {**rows[0], "segment_id": rows[1]["segment_id"]},
                          {**rows[0], "contour_id": token(5)}):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                material_profiles([malformed, *rows[1:]], [])
        for holes in ([circle(1, 41, (3, 3))], [circle(4, 11, (3, 3))],
                      [circle(4, 41, (3, 3)), circle(4, 42, (5, 5))]):
            with self.subTest(holes=holes), self.assertRaises(ValueError):
                material_profiles(rows, holes)

    def test_total_member_limit_is_enforced_before_pairing(self):
        with self.assertRaisesRegex(ValueError, "bounded"):
            material_profiles(rectangle() * 65, [])
