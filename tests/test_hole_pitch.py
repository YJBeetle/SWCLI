import unittest

from swcli.hole_pitch import pitch_frames


def point(x, y):
    return dict(x=x, y=y, z=0)


def plan(target, edge=None, start=(12, 8)):
    rows = [dict(geometry=dict(kind="arc", complete_circle=True, center_mm=point(x, y), radius_mm=1.75))
            for x in (46, 34) for y in (42, 34)]
    rows.append(dict(geometry=edge or dict(kind="line", start_mm=point(50, 30), end_mm=point(50, 50))))
    return pitch_frames(rows, from_xy=start, to_xy=target)


class PitchTests(unittest.TestCase):
    def test_order(self):
        before, mid, final = plan((10, 7))
        self.assertEqual(before[-1], (46, 42))
        self.assertEqual(mid, ((34, 34), (34, 42), (44, 34), (44, 42)))
        self.assertEqual(final, ((34, 34), (34, 41), (44, 34), (44, 41)))

    def test_crossing_despite_safe_endpoints(self):
        with self.assertRaisesRegex(ValueError, "path"):
            plan((22, 8))
        with self.assertRaisesRegex(ValueError, "path"):
            plan((22, 8), dict(kind="arc", complete_circle=False, center_mm=point(51, 42), radius_mm=2))

    def test_intermediate_tangent(self):
        with self.assertRaisesRegex(ValueError, "path"):
            plan((20, 16), dict(kind="line", start_mm=point(52.25, 43.75), end_mm=point(54, 43.75)))
        # The intermediate upper-right center is (54, 42), away from both final rows.

    def test_wrong_initial_pitch(self):
        with self.assertRaisesRegex(ValueError, "initial centers"):
            plan((10, 7), start=(11, 8))

    def test_limits(self):
        for target in ((12, 8), (3.5, 7), (10, -1), (14.25, 8), (True, 7), (float("nan"), 7)):
            with self.subTest(target=target), self.assertRaises(ValueError):
                plan(target)
