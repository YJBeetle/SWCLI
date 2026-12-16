"""Projection data cannot replace native identity or second-step control reads."""
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import check_linked_partial as replay


def arc(x, z, clipped):
    dy = math.sqrt(.004**2 - .003**2) if clipped else 0
    end = x + (.003 if clipped else .004)
    start, finish = [end, dy, z], [end, -dy, z]
    return [1, 12, x, 0, z, *start, *finish, 0, 0, 1, 0, 0, -1, 1, -1, 0, 3,
            *start, x-.004, 0, z, *finish]


class PartialTests(unittest.TestCase):
    def test_rear_arc_must_end_on_both_circles(self):
        front = arc(.006, .03, False)
        rear = arc(0, 0, True)
        replay.projection(dict(lines=2, poly=front + rear), True)
        wrong_side = rear.copy()
        wrong_side[-6] = .004
        for invalid in (front + front, front + arc(0, 0, False), front + wrong_side,
                        rear + front[:-1], rear + front + [0], rear + arc(.007, .03, False)):
            with self.assertRaises(ValueError):
                replay.projection(dict(lines=2, poly=invalid), True)

    def test_no_late_write_or_cross_request_trace(self):
        def event(call, phase):
            return dict(operation="dimension.set", worker_pid=41, request_id="height",
                        sequence=1, call=call, phase=phase)
        start, end = event("dimension.set", "begin"), event("dimension.set", "end")
        replay.check_calls([start, end], "height", 41, False)
        for extra in (dict(start, worker_pid=42), dict(start, request_id="width"),
                      event("Dimension.SetSystemValue3", "begin"), event("EditRebuild3", "end")):
            with self.assertRaises(ValueError):
                replay.check_calls([start, extra, end], "height", 41, False)
