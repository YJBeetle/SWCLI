"""Reject stale or misbound projections even if the drawing can be exported."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from check_assembly_batch import projection


class AssemblyBatchTests(unittest.TestCase):
    def test_requires_two_centred_expansions_with_same_views(self):
        old = {str(i): [.01, .02, .12, .06] for i in range(6)}
        expanded = [.00975, .02, .12025, .06]
        first = {**old, "1": expanded}
        good = {**first, "2": expanded}
        projection(old, good)
        for bad in (old, first, {**first, "2": [.01, .02, .1205, .06]},
                    {**good, "3": [.01, float("nan"), .12, .06]},
                    {key: value for key, value in good.items() if key != "5"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                projection(old, bad)
