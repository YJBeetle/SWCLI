"""Replay must distinguish motion, enumeration order and fixed corners."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import check_linked_motion as replay


class MotionTests(unittest.TestCase):
    def test_solved_bounds_distinguish_fixed_points(self):
        for h, v, expected in (
            ("right", "bottom", [-6, -3, 5, 5]),
            ("left", "top", [-5, -5, 6, 3]),
            ("center", "center", [-5.5, -4, 5.5, 4]),
        ):
            self.assertEqual(replay.anchored_bounds(11, 8, h, v), expected)

    def test_mapping_survives_reordering_but_rejects_wrong_pose(self):
        before = [dict(name=n, transform=[0.] * 16) for n in ("a", "b")]
        after = deepcopy(before[::-1])
        after[0]["transform"][10] = .010
        order = [{"instance": 1}, {"instance": 0}]
        replay.movement(before, after, order)
        for mapping in (order[::-1], [order[0]] * 2, [{"instance": True}, order[1]]):
            with self.assertRaises(ValueError):
                replay.movement(before, after, mapping)
        for index, axis, value in ((0, 10, 0.), (1, 10, .010), (0, 9, .001), (1, 0, .01)):
            bad = deepcopy(after)
            bad[index]["transform"][axis] = value
            with self.assertRaises(ValueError):
                replay.movement(before, bad, order)
