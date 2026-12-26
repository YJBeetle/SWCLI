"""Offline controls for the opt-in two-guide loft-cut fixture."""
from copy import deepcopy
import importlib.util
import inspect
import operator
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

PATH = Path(__file__).resolve().parents[1] / "scripts/ci/make_loft_three_sections.py"
SPEC = importlib.util.spec_from_file_location("dual_guide_fixture", PATH)
fixture = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fixture)


def samples(side):
    # Uneven parameter sampling. Native parameter fractions need not equal t.
    xs = [2.7, 2.9, 2.7] if side == 1 else [1.3, 1.5, 1.3]
    rows = [dict(center_mm=section[:3], point_mm=[x, section[1], 0.])
            for section, x in zip(fixture.SECTIONS, xs)]
    points = [[(x + .7 * side) / 1000, y / 1000, 0.]
              for x, y in ((2.128, 6.), (2.2, 15.), (2.128, 24.))]
    return dict(domain_quartiles_m=points), rows


class DualGuideTests(unittest.TestCase):
    def test_must_opt_in(self):
        param = inspect.signature(fixture.run).parameters["dual_guides"]
        self.assertIs(param.default, False)
        self.assertEqual(param.kind, inspect.Parameter.KEYWORD_ONLY)
        for flag in (1, "true", None):
            with self.assertRaisesRegex(ValueError, "boolean"):
                fixture.run(None, None, None, dual_guides=flag)

    def test_fourth_section_is_independent_of_midpoint_and_quartiles(self):
        self.assertEqual(inspect.signature(fixture.run).parameters["section_count"].default, 3)
        for invalid in (None, True, 4., "4", 2, 9):
            with self.assertRaisesRegex(ValueError, "section_count"):
                fixture.run(None, None, None, section_count=invalid)
        for side in (1, -1):
            curve, rows = samples(side)
            rows.insert(1, dict(center_mm=[2.168, 9., 0.], point_mm=[2.168+side*.7, 9., 0.]))
            sections = fixture.FOUR_SECTIONS
            self.assertEqual(fixture.dual_samples(curve, side, rows[::-1], sections=sections),
                             curve["domain_quartiles_m"])
            for bad in (rows[:1] + rows[2:], [rows[0], rows[2], *rows[2:]],
                        [rows[0], dict(rows[1], point_mm=[2.168-side*.7, 9., 0.]), *rows[2:]]):
                with self.assertRaises(ValueError):
                    fixture.dual_samples(curve, side, bad, sections=sections)
            curve["domain_quartiles_m"][0] = [x/1000 for x in rows[1]["point_mm"]]
            with self.assertRaises(ValueError):
                fixture.dual_samples(curve, side, rows, sections=sections)

    def test_extra_planes_on_both_sides_keep_the_original_midpoint(self):
        for count in range(5, 9):
            sections = fixture.section_layout(count)
            self.assertEqual(len(sections), count)
            for side in (1, -1):
                curve, _ = samples(side)
                rows = [dict(center_mm=[x, y, z], point_mm=[x+side*r, y, z])
                        for x, y, z, r in sections]
                self.assertEqual(fixture.dual_samples(curve, side, rows[::-1], sections=sections),
                                 curve["domain_quartiles_m"])
                rows[-2]["point_mm"][0] += .001
                with self.assertRaises(ValueError):
                    fixture.dual_samples(curve, side, rows, sections=sections)

    def test_scope_experiment_requires_explicit_dual_guides_and_extra_sections(self):
        self.assertIs(inspect.signature(fixture.run).parameters["scope_only"].default, False)
        for count, dual, flag in ((3, True, True), (4, False, True), (8, True, 1)):
            with self.assertRaisesRegex(ValueError, "scope_only"):
                fixture.run(None, None, None, section_count=count, dual_guides=dual, scope_only=flag)

    def test_scope_ray_checks_the_stock_and_both_walls_at_each_station(self):
        points = [(.0029, .015, 0.), (.00286, .009, 0.)]
        raw = [v for i, (x, y, _) in enumerate(points)
               for code, xpos in ((17, -.005), (33, x-.001398), (17, x+.000002), (33, .005))
               for v in (0, i, code, xpos, y, 0., 1., 0., 0.)]
        for pair in fixture.wall_offsets(points, 8, raw):
            for offset in pair:
                self.assertAlmostEqual(offset, .002)
        for index, value in ((0, 1), (37, 0), (38, 33), (39, -.006), (40, .008),
                             (48, .001), (57, .003), (70, float("nan"))):
            bad = raw.copy()
            bad[index] = value
            with self.assertRaises(ValueError):
                fixture.wall_offsets(points, 8, bad)
        for invalid in (raw[:-1], None):
            with self.assertRaises(ValueError):
                fixture.wall_offsets(points, 8, invalid)

    @patch("swcli.hosts.windows_dimensions._variant", side_effect=lambda kind, value: value)
    def test_scope_only_needs_both_projections_and_the_independent_ray(self, _variant):
        guides = [(object(), [[x, .015, 0.]]) for x in (.0029, .0015)]
        for positive, negative, wall in ((2., 2., 2.), (5., 2., 2.), (2., 5., 2.), (2., 2., 5.)):
            face, doc, target = Mock(), Mock(), object()
            face.GetClosestPointOn.side_effect = [
                [.0029+positive*1e-6, .015, 0.], [.0015+negative*1e-6, .015, 0.]]
            doc.Extension.RayIntersections.return_value = 4
            xs = (-.005, .0015+wall*1e-6, .0029+wall*1e-6, .005)
            doc.GetRayIntersectionsPoints = Mock(spec=[])
            doc.GetRayIntersectionsPoints.return_value = [
                v for code, x in zip((17, 33, 17, 33), xs)
                for v in (0, 0, code, x, .015, 0., 1., 0., 0.)]
            if max(positive, negative, wall) < 4.:
                values = fixture.scope_distances(doc, target, [face], guides, Mock())
                for (distance,) in values:
                    self.assertAlmostEqual(distance, .002)
            else:
                with self.assertRaisesRegex(ValueError, "scope fixture envelope"):
                    fixture.scope_distances(doc, target, [face], guides, Mock())
            doc.Extension.RayIntersections.assert_called_once_with(
                (target,), (-.010, .015, 0.), (1., 0., 0.), 5, 1e-8, 1e-7, True)
            doc.GetRayIntersectionsPoints.assert_called_once_with()

    def test_both_sides_and_reversed_native_domain(self):
        for side in (1, -1):
            curve, rows = samples(side)
            points = curve["domain_quartiles_m"]
            self.assertEqual(fixture.dual_samples(curve, side, rows), points)
            reverse = dict(domain_quartiles_m=points[::-1])
            self.assertEqual(fixture.dual_samples(reverse, side, rows[::-1]), points)

    def test_each_intersection_must_be_on_requested_side(self):
        for side in (1, -1):
            curve, rows = samples(side)
            for i in range(3):
                bad = deepcopy(rows)
                bad[i] = samples(-side)[1][i]
                with self.assertRaisesRegex(ValueError, "wrong side"):
                    fixture.dual_samples(curve, side, bad)

    def test_missing_or_wrong_off_section_samples(self):
        for side in (1, -1):
            curve, rows = samples(side)
            for i in (0, 2):
                for bad in (curve["domain_quartiles_m"][1], samples(-side)[0]["domain_quartiles_m"][i],
                            [0., .006, float("nan")]):
                    wrong = deepcopy(curve)
                    wrong["domain_quartiles_m"][i] = bad
                    with self.assertRaises(ValueError):
                        fixture.dual_samples(wrong, side, rows)
            with self.assertRaises(ValueError):
                fixture.dual_samples(dict(domain_quartiles_m=[]), side, rows)

    def test_each_guide_sample_needs_a_cut_face(self):
        for side in (1, -1):
            points = samples(side)[0]["domain_quartiles_m"]
            face = Mock()
            face.GetClosestPointOn.side_effect = points
            self.assertEqual(fixture.boundary_distances([face], points), [0., 0., 0.])
            for i in range(3):
                bad = deepcopy(points)
                bad[i][0] += 1e-6
                face.GetClosestPointOn.side_effect = bad
                with self.assertRaisesRegex(ValueError, "absent.*distances_mm="):
                    fixture.boundary_distances([face], points)

    def test_native_sources_must_match_one_to_one_in_order(self):
        a, b = object(), object()
        fixture.verify_ordered_sources([a, b], [a, b], operator.is_)
        for actual in ([a], [a, a], [b, a], [a, object()]):
            with self.assertRaises(ValueError):
                fixture.verify_ordered_sources(actual, [a, b], operator.is_)
        with self.assertRaises(ValueError):
            fixture.verify_ordered_sources([a, b], [a, b], lambda *_: True)

    def test_scope_must_bind_only_target_in_both_phases(self):
        target, control = object(), object()
        final = dict(target=(target, {}), control=(control, {}))
        fixture.verify_target(target, [control, target], final, operator.is_)
        for scoped, rollback in ((control, [target, control]), (target, [target, target]),
                                 (target, [control, object()]), (target, [target]),
                                 (target, [target, control, object()])):
            with self.assertRaises(ValueError):
                fixture.verify_target(scoped, rollback, final, operator.is_)
