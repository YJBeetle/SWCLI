"""Portable geometry and safety checks for the private three-section fixture."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

PATH = Path(__file__).resolve().parents[1] / "scripts/ci/make_loft_three_sections.py"
SPEC = importlib.util.spec_from_file_location("make_loft_three_sections", PATH)
fixture = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fixture)


class ThreeSectionFixtureTests(unittest.TestCase):
    def test_native_crossings_must_hit_each_section_in_order(self):
        points = [(.0027, 0., 0.), (.0029, .015, 0.), (.0027, .030, 0.)]
        fixture.verify_crossings(fixture.SECTIONS, points)
        for bad in (points[::-1], [points[0], points[0], points[2]],
                    [points[0], (.0027, .015, 0.), points[2]],
                    [points[0], (.0029, .0151, 0.), points[2]]):
            with self.subTest(points=bad), self.assertRaises(ValueError):
                fixture.verify_crossings(fixture.SECTIONS, bad)

    def test_ambiguous_section_rejected(self):
        sections = (fixture.SECTIONS[0], fixture.SECTIONS[0], fixture.SECTIONS[2])
        with self.assertRaises(ValueError):
            fixture.verify_crossings(sections, [(.0027, 0., 0.), (.0027, 0., 0.), (.0027, .03, 0.)])

    def test_roles_use_analytic_cylinders(self):
        target = (0., 0., 0., 0., 1., 0., .005)
        control = (.03, 0., 0., 0., 1., 0., .002)
        self.assertEqual(fixture.cylinder_role([target])[0], "target")
        self.assertEqual(fixture.cylinder_role([control])[0], "control")
        for bad in ([], [target, target], [target, control], [(.03, 0., 0., 1., 0., 0., .002)]):
            with self.subTest(cylinders=bad), self.assertRaises(ValueError):
                fixture.cylinder_role(bad)

    def test_control_requires_unchanged_geometry(self):
        control = dict(faces=3, edges=3, mass=[.03, .0075, 0., 1e-7], cylinder=(.03, .002))
        fixture.verify_control(control, dict(control))
        for key, value in (("faces", 4), ("edges", 4), ("mass", [.03, .0075, 0., 2e-7]),
                           ("cylinder", (.03, .003))):
            with self.subTest(key=key), self.assertRaises(ValueError):
                fixture.verify_control(control, dict(control, **{key: value}))

    def test_output_must_be_new(self):
        with tempfile.TemporaryDirectory() as directory:
            existing = Path(directory) / "existing.SLDPRT"
            existing.touch()
            # Validation occurs before any native document creation.
            with self.assertRaisesRegex(ValueError, "new absolute"):
                fixture.run(None, existing, lambda **event: None)


if __name__ == "__main__":
    unittest.main()
