import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from swcli.hosts import windows_circular_patterns as native


def hole(x, y):
    return dict(surface_kind="cylinder", area_mm2=16 * math.pi, surface_geometry=dict(
        cylinder=dict(axis_point_mm=(x, y, 0), axis_direction=(0, 0, 1), radius_mm=2)))


class CircularPatternGeometryTests(unittest.TestCase):
    def test_exact_seed_and_two_instances(self):
        seed = (-19, -12)
        first = (-30 + (11 * math.sqrt(3) - 3) / 2, -15 + (11 + 3 * math.sqrt(3)) / 2)
        second = (-30 + (11 - 3 * math.sqrt(3)) / 2, -15 + (11 * math.sqrt(3) + 3) / 2)
        self.assertEqual(native.verify_fixture_geometry([hole(*seed)], 18000 - 16 * math.pi, 1), [seed])
        self.assertEqual(
            native.verify_fixture_geometry([hole(*first), hole(*seed), hole(*second)], 18000 - 48 * math.pi, 3),
            [second, first, seed],
        )
        opposite = (-30 + (11 * math.sqrt(3) + 3) / 2, -15 + (3 * math.sqrt(3) - 11) / 2)
        for centers in ([seed, first, first], [seed, first], [seed, first, opposite], [seed, first, second, seed]):
            with self.subTest(centers=centers), self.assertRaisesRegex(RuntimeError, "centers or volume"):
                native.verify_fixture_geometry([hole(*center) for center in centers], 18000 - 48 * math.pi, 3)


    def test_axis_requires_native_identity_and_persistent_reference(self):
        lines = sorted(native._BOX_LINES)
        rows = [
            dict(curve_kind="line",
                 parameter_data=dict(start_point_mm=start, end_point_mm=end,
                                     curve_and_edge_same_direction=True),
                 curve_geometry=dict(line=dict(direction=(0, 0, 1))))
            for start, end in lines
        ]
        body = object()
        handles = [SimpleNamespace(edge=object(), body=body, reference=index)
                   for index in range(len(rows))]
        axis_index = lines.index(native.AXIS_EDGE_MM)
        axis = handles[axis_index]
        other = handles[(axis_index + 1) % len(handles)]
        with patch.object(native, "_same", side_effect=lambda app, a, b: a is b), \
                patch.object(native, "capture_verified_reference", return_value=axis.reference) as capture:
            self.assertTrue(native.verify_fixture_axis(None, None, axis, rows, handles))
            rows[axis_index]["parameter_data"]["curve_and_edge_same_direction"] = False
            self.assertFalse(native.verify_fixture_axis(None, None, axis, rows, handles))
            with self.assertRaisesRegex(RuntimeError, "exact calibrated vertical edge"):
                native.verify_fixture_axis(None, None, other, rows, handles)
            capture.return_value = other.reference
            with self.assertRaisesRegex(RuntimeError, "exact calibrated vertical edge"):
                native.verify_fixture_axis(None, None, axis, rows, handles)
