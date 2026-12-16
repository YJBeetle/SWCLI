"""Check instance ordering, exact edge ownership and sequential profile geometry."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import check_linked_reopen as replay


class LinkedReopenTests(unittest.TestCase):
    def test_instance_order_uses_native_mapping(self):
        a, b = dict(name="a", transform=[1]), dict(name="b", transform=[2])
        swapped = [{"instance": 1}, {"instance": 0}]
        self.assertTrue(replay.matching_instances([a, b], [b, a], swapped))
        self.assertFalse(replay.matching_instances([a, b], [a, b], swapped))
        self.assertFalse(replay.matching_instances([a, b], [b, a], swapped[:1] * 2))
        self.assertFalse(replay.matching_instances([a, b], [b, dict(a, transform=[2])], swapped))

    def test_right_size_wrong_center_or_stale_height(self):
        actual = dict(width_mm=11, height_mm=8, bounds_mm=[-5.5, -4, 5.5, 4])
        replay.profile(actual, 11, 8)
        for invalid in (dict(height_mm=6), dict(bounds_mm=[-5, -4, 6, 4])):
            with self.assertRaises(ValueError):
                replay.profile({**actual, **invalid}, 11, 8)

    def test_visibility_requires_a_fresh_total_mapping(self):
        from swcli.hosts.drawing_visibility import DrawingVisibilityChanged, visible_edge_indices

        row = dict(name="root/a", owner="a", groups=["root/a"], components=["a", "b"],
                   visible=[[1, 1]], component=[[1, 1], [0, 0]], reverse=[1, 1])
        one = [("root/a", "a")]
        self.assertEqual(visible_edge_indices(one, [row], ["a", "b"]), (0,))
        extra = dict(row, groups=["root/a", "root/b"], visible=[[1, 1], [0, 0]])
        for old, rows in ((one, [extra]), (one, [dict(row, visible=[[0, 0]])]),
                          (one * 2, [row, row]), (one * 2, [extra, extra])):
            with self.assertRaises(DrawingVisibilityChanged):
                visible_edge_indices(old, rows, ["a", "b"])

    def test_visible_edges_require_unique_same_instance_matches(self):
        names = ["a", "b"]
        groups = [dict(name="root/" + n, edges=[dict(drawing="ab", asm="cd", owner=n)] * (i+1))
                  for i, n in enumerate(names)]
        rows = []
        for i, n in enumerate(["a", "b", "b"]):
            rows.append(dict(name="root/" + n, owner=n, reverse=[1, 1],
                             components=["b", "a"], groups=["root/b", "root/b", "root/a"],
                             component=[[int(n == k)] * 2 for k in ("b", "a")],
                             visible=[[int(j == 2-i)] * 2 for j in range(3)]))
        replay.verify_edges(groups, rows, names)
        for key, bad in (("owner", "a"), ("reverse", [True, True]), ("reverse", [0, 1]),
                         ("component", [[0, 0], [1, 1]]), ("visible", rows[1]["visible"]),
                         ("visible", [[1, 1], [2, 2], [0, 0]]), ("visible", [[1, 1]] * 3)):
            altered = deepcopy(rows)
            altered[2][key] = bad
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                replay.verify_edges(groups, altered, names)
