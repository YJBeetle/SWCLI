"""Negative controls for the coupled rectangle and reopened cylinder projection."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from test_linked_partial import arc

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import check_linked_coupling as replay


class CouplingTests(unittest.TestCase):
    def test_reopen_requires_same_pose_and_same_projected_arc(self):
        rear = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, -.005, 1, 0, 0, 0]
        front = rear.copy()
        front[9], front[11] = .006, .025
        a, b = arc(0, 0, True), arc(.006, .030, False)
        original = dict(free=1, matrices=[rear, front], lines=2, poly=a+b)
        reordered = dict(free=0, matrices=[front, rear], lines=2, poly=b+a)
        replay.compare_arcs(original, reordered)
        wrong = deepcopy(reordered)
        wrong["matrices"][0][4] = wrong["matrices"][0][8] = -1
        for frame in (wrong, dict(reordered, poly=b+arc(0, 0, False)), dict(reordered, lines=0)):
            with self.assertRaises(ValueError):
                replay.compare_arcs(original, frame)

    def test_equation_requires_new_height_and_fixed_corner(self):
        replay.check_solution([164, True, [-6, 5, -3, 5.25]], 11)
        replay.check_solution([167, True, [-7, 5, -3, 6]], 12)
        for bounds in ([-7, 5, -3, 5.25], [-7, 5, -3, 7], [-6, 6, -3, 6]):
            with self.assertRaises(ValueError):
                replay.check_solution([167, True, bounds], 12)
