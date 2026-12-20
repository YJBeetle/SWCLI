"""Offline tests for sketch-local disjoint cycles and solved row mapping."""

import copy
import math
import unittest

from swcli.contour_geometry import validate_public_contour
from swcli.polygon_geometry import TOLERANCE_MM
from swcli.sketch_loops import LoopMatch, match_sketch_loops, validate_sketch_loops
from test_contour_geometry import arc, line, point


def polygon(*vertices):
    return dict(start_mm=point(*vertices[0]), segments=[line(*p) for p in vertices[1:] + vertices[:1]])


def box(x, y, w=4, h=3):
    return polygon((x, y), (x + w, y), (x + w, y + h), (x, y + h))


def disk(x, y, r=1):
    return dict(center_mm=point(x, y), radius_mm=r)


def half(x, y, r=4, direction="ccw"):
    return dict(start_mm=point(x - r, y),
                segments=[line(x + r, y), arc(x - r, y, x, y, direction)])


def observations(expected):
    rows, circles = [], []
    for loop in expected.loops:
        for edge in loop.segments:
            row = dict(kind=int(edge.center is not None), start_mm=list(edge.start),
                       end_mm=list(edge.end), length_mm=edge.length)
            if edge.center is not None:
                row.update(center_mm=list(edge.center), radius_mm=edge.radius,
                           rotation=1 if edge.sweep > 0 else -1)
            rows.append(row)
        for center, radius in loop.holes:
            circles.append(dict(center_mm=list(center), radius_mm=radius))
    return rows, circles


class SketchLoopsTests(unittest.TestCase):
    def test_independent_winding_area_perimeter_and_hole_ownership(self):
        first = dict(half(11, -1, 6, "cw"), holes=[disk(13, -3), disk(9, -3, .5)])
        second = dict(box(-10, -4, 8, 6), holes=[disk(-6, -1, 2)])
        third = dict(start_mm=point(0, 9), segments=[
            dict(kind="arc3", through_mm=point(-5, 9), end_mm=point(-5, 4)), line(0, 9)])
        loops = [first, second, third]
        before = copy.deepcopy(loops)
        result = validate_sketch_loops(loops)
        self.assertEqual(loops, before)
        a, b, c = result.loops
        self.assertEqual(a, validate_public_contour("right", **first, profile="mixed"))
        self.assertEqual(c, validate_public_contour("top", **third, profile="mixed"))
        self.assertLess(a.signed_area_mm2, 0)
        self.assertGreater(b.signed_area_mm2, 0)
        self.assertEqual(a.holes, (((13, -3), 1), ((9, -3), .5)))
        self.assertEqual(b.holes, (((-6, -1), 2),))
        self.assertEqual(c.holes, ())
        self.assertAlmostEqual(result.area_mm2, 48 + (18 - 1.25 - 4 + 6.25) * math.pi)
        self.assertAlmostEqual(result.perimeter_mm, 12 + 28 + math.sqrt(50) +
                               (6 + 7 + math.sqrt(12.5)) * math.pi)
        first["holes"][0]["center_mm"]["x"] = 0
        second["segments"][0]["end_mm"]["x"] = 0
        self.assertEqual(a.holes[0][0], (13, -3))
        self.assertEqual(b.segments[0].end, (-2, -4))
        self.assertEqual(validate_sketch_loops(before[::-1]).loops, result.loops[::-1])

    def test_polygon_and_mixed_single_loop_leave_old_contract_untouched(self):
        triangle = polygon((1, 1), (1, 7), (5, 1))
        geometry = validate_sketch_loops((triangle,)).loops[0]
        self.assertEqual(geometry.signed_area_mm2, -12)
        self.assertEqual([s.start for s in geometry.segments], [(1, 1), (1, 7), (5, 1)])
        with self.assertRaises(ValueError):
            validate_public_contour("front", **triangle, profile="mixed")
        with self.assertRaises(ValueError):
            validate_public_contour("front", **half(0, 0))

    def test_disjoint_concave_outlines_with_overlapping_boxes(self):
        concave = polygon((0, 0), (12, 0), (12, 3), (3, 3), (3, 12), (0, 12))
        pocket = half(7, 6, 3)
        block = box(5, 4, 3, 1)
        validate_sketch_loops([pocket, concave, block])
        notch = dict(start_mm=point(-10, 0), segments=[
            line(10, 0), line(10, 12), line(6, 12), arc(-6, 12, 0, 12, "cw"),
            line(-10, 12), line(-10, 0)])
        validate_sketch_loops([notch, box(-2, 8, 4, 3)])

    def test_major_arc_containment_and_clearance_use_curve_not_chord(self):
        major = dict(start_mm=point(5, 0),
                     segments=[arc(0, 5, 0, 0, "cw"), line(5, 0)])
        self.assertAlmostEqual(validate_sketch_loops([major]).loops[0].segments[0].sweep, -1.5 * math.pi)
        validate_sketch_loops([major, box(3, 3, .25, .25)])
        for other in (box(-1, -1, 1, 1), box(-6, -1, 1, 2), box(-6, -1, 2, 2)):
            self.reject_pair(major, other)

    def reject_pair(self, a, b, reason=""):
        for loops in ([a, b], [b, a]):
            with self.subTest(loops=loops), self.assertRaisesRegex(ValueError, f"loops 0 and 1: {reason}"):
                validate_sketch_loops(loops)

    def test_exact_duplicate_shared_corner_partial_overlap_and_interior_crossing(self):
        frame = box(0, 0, 6, 6)
        for other in (frame, box(6, 6), box(6, 2), box(1, 6), box(3, 3),
                      box(-2, 2, 10, 2), half(3, 6, 2), half(6, 0, 2)):
            self.reject_pair(frame, other)
        self.reject_pair(half(0, 0), half(0, 0))
        with self.assertRaisesRegex(ValueError, "loops 0 and 2"):
            validate_sketch_loops([frame, box(100, 100), frame])

    def test_nested_island_inside_hole_and_rays_through_vertices(self):
        self.reject_pair(dict(box(0, 0, 20, 20), holes=[disk(10, 10, 7)]), box(9, 9, 2, 2), "nested")
        # Horizontal ray through the rightmost polygon vertex.
        self.reject_pair(polygon((-10, 0), (0, -10), (10, 0), (0, 10)), box(-1, 0, 2, 2), "nested")
        # The horizontal ray from (0, 0) hits the line/arc join at (6, 0).
        outer = dict(start_mm=point(-6, -4), segments=[
            line(4, -4), line(6, 0), arc(2, 4, 2, 0), line(-6, 4), line(-6, -4)])
        inner = dict(start_mm=point(0, 0), segments=[line(0, 1), arc(0, 0, 0, .5)])
        self.reject_pair(outer, inner, "nested")
        # Tangency at the bottom of a circular notch also needs a new ray.
        notch = dict(start_mm=point(-6, -4), segments=[
            line(10, -4), line(10, 4), line(9, 4), arc(1, 4, 5, 4, "cw"),
            line(-6, 4), line(-6, -4)])
        self.reject_pair(notch, inner, "nested")
        self.reject_pair(half(0, 0, 10), dict(half(0, 2, 3), holes=[disk(0, 3.5, .5)]), "nested")

    def test_oblique_arc_clearance_and_coincident_supports(self):
        # Opposing caps with unequal radii, centers along the (3,4) direction.
        a = dict(start_mm=point(-4, 3), segments=[line(4, -3), arc(-4, 3, 0, 0)])
        for gap in (-.1, 0, 2e-6, 3e-6):
            x, y = (8 + gap) * .6, (8 + gap) * .8
            b = dict(start_mm=point(x - 2.4, y + 1.8), segments=[
                line(x + 2.4, y - 1.8), arc(x - 2.4, y + 1.8, x, y, "cw")])
            if gap <= 2e-6:
                self.reject_pair(a, b)
            else:
                validate_sketch_loops([a, b])
        first = dict(start_mm=point(5, 0), segments=[arc(0, 5, 0, 0), line(5, 0)])
        opposite = dict(start_mm=point(-5, 0), segments=[arc(0, -5, 0, 0), line(-5, 0)])
        self.reject_pair(first, opposite, "coincident arc supports")

    def test_clearances_for_lines_arcs_and_circles_at_large_offsets(self):
        for origin in (0, 999900):
            for gap in (-.5, 0, 1e-6, 2e-6, 3e-6):
                a = half(0, origin)
                b = half(0, origin + 8 + gap, direction="cw")
                pairs = [(a, b), (a, box(-2, origin + 4 + gap)),
                         (box(-2, origin), box(-1, origin + 3 + gap))]
                for first, second in pairs:
                    if gap <= 2e-6:
                        self.reject_pair(first, second)
                    else:
                        validate_sketch_loops([first, second])
                for loop in (dict(a, holes=[disk(0, origin + 3 - gap)]),
                             dict(box(-4, origin, 8, 8), holes=[
                                 disk(0, origin + 2), disk(0, origin + 4 + gap)])):
                    if gap <= 2e-6:
                        with self.subTest(loop=loop), self.assertRaises(ValueError):
                            validate_sketch_loops([loop])
                    else:
                        validate_sketch_loops([loop])

    def test_reject_holes_in_wrong_loop_outside_notch_or_touching(self):
        left = box(0, 0, 10, 10)
        for holes in (None, [], [disk(25, 5)], [disk(10, 5)], [disk(5, 5, 6)],
                      [disk(5, 5), disk(5, 5)], [disk(3, 3, 2), disk(4, 3, .1)],
                      [disk(3, 3, True)], [disk(3, 3, math.nan)], [disk(3, 3)] * 17):
            with self.subTest(holes=holes), self.assertRaisesRegex(ValueError, "loop 0"):
                validate_sketch_loops([dict(left, holes=holes), box(20, 0, 10, 10)])
        concave = polygon((0, 0), (10, 0), (10, 3), (3, 3), (3, 10), (0, 10))
        with self.assertRaises(ValueError):
            validate_sketch_loops([dict(concave, holes=[disk(6, 6)])])

    def test_count_bounds_and_invalid_geometry(self):
        many = [box(10*i, 0) for i in range(16)]
        self.assertEqual(len(validate_sketch_loops(many).loops), 16)
        ring = polygon(*[(20*math.cos(math.tau*i/64), 20*math.sin(math.tau*i/64)) for i in range(64)])
        grid = [disk(x, y) for x in (-6, -2, 2, 6) for y in (-6, -2, 2, 6)]
        validate_sketch_loops([dict(ring, holes=grid)])
        for loops in (None, [], {}, "loops", many + [box(200, 0)]):
            with self.subTest(loops=loops), self.assertRaises(ValueError):
                validate_sketch_loops(loops)
        for invalid in (None, {}, dict(box(0, 0), extra="ignore"), dict(segments=[]),
                        dict(box(0, 0), segments=None), box(999999, 0),
                        polygon((0, 0), (1, 0)), polygon((0, 0), (2, 0), (4, 0), (4, 4)),
                        polygon((0, 0), (3, 4), (3, 0), (0, 4)),
                        polygon((0, 0), (2, 2), (0, 0), (4, 0)),
                        dict(ring, segments=ring["segments"] + [line(20, 0)]),
                        dict(box(0, 0), segments=[line(5, 0), line(5, 3), line(0, 1e-10)]),
                        dict(box(0, 0), segments=[line(5, 0), line(5, 3), dict(line(0, 0), extra=0)]),
                        dict(half(0, 0), segments=[line(4, 0), arc(0, 4, 0, 0)]),
                        dict(half(0, 0), segments=[line(4, 0), arc(-4, .001, 0, 0)]),
                        dict(half(0, 0), segments=[line(4, 0), arc(-4, 0, 0, 1e6)])):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "loop 1"):
                validate_sketch_loops([box(70, 70), invalid])
        for value in (True, None, "1", 10**500, math.nan, math.inf):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_sketch_loops([polygon((0, 0), (value, 0), (0, 2))])


class SketchLoopReadbackTests(unittest.TestCase):
    def setUp(self):
        self.expected = validate_sketch_loops([
            dict(half(0, 0, 6), holes=[disk(2, 2), disk(-2, 2)]),
            dict(box(20, 0, 8, 8), holes=[disk(24, 4, 2)]),
            dict(start_mm=point(45, 0), segments=[arc(40, 5, 40, 0, "cw"), line(45, 0)]),
        ])
        self.rows, self.circles = observations(self.expected)

    def test_preserve_original_observation_indices_for_shuffled_reversed_rows(self):
        rows = [self.rows[k] for k in (7, 3, 0, 5, 1, 4, 2, 6)]
        circles = [self.circles[k] for k in (1, 2, 0)]
        for i in (0, 2, 4, 5, 7):
            row = rows[i]
            row["start_mm"], row["end_mm"] = row["end_mm"], row["start_mm"]
            if row["kind"]:
                row["rotation"] *= -1
        original = copy.deepcopy((rows, circles))
        result = match_sketch_loops(rows, circles, self.expected)
        self.assertEqual(result, (LoopMatch((2, 4), (2, 0)), LoopMatch((6, 1, 5, 3), (1,)),
                                  LoopMatch((7, 0), ())))
        self.assertEqual(original, (rows, circles))

    def test_counts_duplicates_unexpected_owners_and_wrong_orientation(self):
        for rows, circles in (
            (self.rows, None), (None, self.circles), (self.rows[1:], self.circles),
            (self.rows + self.rows[:1], self.circles), (self.rows, self.circles[1:]),
            (self.rows, self.circles * 2), (self.rows, self.circles[:2] + [disk(90, 0)]),
            ([self.rows[3], *self.rows[1:]], self.circles),
            ([*self.rows[:3], self.rows[2], *self.rows[4:]], self.circles),
            (self.rows, [self.circles[1], *self.circles[1:]]),
            (self.rows, [dict(self.circles[0], center_mm=[40, 1]), *self.circles[1:]]),
        ):
            with self.subTest(rows=rows, circles=circles), self.assertRaises(ValueError):
                match_sketch_loops(rows, circles, self.expected)
        for i, updates in ((1, dict(rotation=-1)), (6, dict(rotation=1)),
                           (1, dict(center_mm=[0, .2])), (0, dict(length_mm=1)),
                           (2, dict(start_mm=[0, 0])), (5, dict(end_mm=[0, 0]))):
            rows = self.rows.copy()
            rows[i] = dict(rows[i], **updates)
            with self.subTest(i=i, updates=updates), self.assertRaises(ValueError):
                match_sketch_loops(rows, self.circles, self.expected)

    def test_exact_shape_and_finite_measurements_only(self):
        for invalid in (None, {}, dict(self.rows[0], kind=False), dict(self.rows[0], extra=0),
                        dict(self.rows[0], start_mm=[1, 2, 3]), dict(self.rows[0], end_mm=None),
                        dict(self.rows[1], rotation=True), dict(self.rows[1], rotation=2)):
            index = 1 if invalid and invalid.get("kind") else 0
            rows = self.rows.copy()
            rows[index] = invalid
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                match_sketch_loops(rows, self.circles, self.expected)
        for bad in (True, None, "1", math.nan, math.inf, -math.inf, 10**500):
            for updates in (dict(start_mm=[bad, 0]), dict(end_mm=[-6, bad]),
                            dict(length_mm=bad), dict(center_mm=[0, bad]), dict(radius_mm=bad)):
                rows = self.rows.copy()
                rows[1] = dict(rows[1], **updates)
                with self.subTest(updates=updates), self.assertRaises(ValueError):
                    match_sketch_loops(rows, self.circles, self.expected)
            for invalid in (dict(self.circles[0], radius_mm=bad),
                            dict(self.circles[0], center_mm=[bad, 2])):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    match_sketch_loops(self.rows, [invalid, *self.circles[1:]], self.expected)

    def test_solved_endpoint_mismatch_within_individual_tolerance_is_not_closed(self):
        delta = .75 * TOLERANCE_MM
        self.rows[2]["end_mm"][0] += delta
        match_sketch_loops(self.rows, self.circles, self.expected)
        self.rows[3]["start_mm"][0] -= delta
        with self.assertRaisesRegex(ValueError, "solved endpoints disagree"):
            match_sketch_loops(self.rows, self.circles, self.expected)

    def test_solved_endpoints_must_not_acquire_a_second_mate(self):
        # Both expected joins remain within tolerance, but the two moved
        # endpoints are now only 0.9 tolerances apart across a short line.
        shape = validate_sketch_loops([dict(start_mm=point(0, 0), segments=[
            line(0, 10), arc(2.5e-6, 0, 1.25e-6, 5, "cw"), line(0, 0)])])
        rows, circles = observations(shape)
        match_sketch_loops(rows, circles, shape)
        rows[0]["start_mm"][0] = .8e-6
        rows[1]["end_mm"][0] = 1.7e-6
        with self.assertRaisesRegex(ValueError, "pair uniquely"):
            match_sketch_loops(rows, circles, shape)

    def test_solved_loops_and_holes_must_retain_clearance(self):
        shape = validate_sketch_loops([dict(box(0, 0, 4, 4), holes=[disk(1.0000025, 2)]),
                                       box(4.0000025, 0)])
        rows, circles = observations(shape)
        result = match_sketch_loops(tuple(rows), tuple(circles), shape)
        self.assertEqual(result[1], LoopMatch((4, 5, 6, 7), ()))
        with self.assertRaisesRegex(ValueError, "hole 0"):
            match_sketch_loops(rows, [dict(center_mm=[1.0000019, 2], radius_mm=1)], shape)
        for row in rows[4:]:
            for key in ("start_mm", "end_mm"):
                row[key][0] -= .8 * TOLERANCE_MM
        with self.assertRaisesRegex(ValueError, "loops 0 and 1"):
            match_sketch_loops(rows, circles, shape)
