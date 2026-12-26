"""Offline negative controls for the isolated native full-circle probe."""
import math
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

probe = run_path(str(Path(__file__).resolve().parents[1] / "scripts/ci/verify_full_circle.py"))
centers = probe["ring_centers"]
verify = probe["verify_centers"]


class FullCircleProbeTests(unittest.TestCase):
    def test_translated_quarter_turn_without_closing_duplicate(self):
        expected = centers((2, 3), (2, 8), 4, 1, 8)
        verify([(7, 3), (2, 8), (-3, 3), (2, -2)], expected)
        for bad in (expected[:-1], expected + expected[:1], [expected[0]] + expected[:-1]):
            with self.assertRaises(ValueError):
                verify(bad, expected)

    def test_geometric_preconditions(self):
        for count, radius, outer in ((True, 1, 10), (1, 1, 10), (30, 2, 20),
                                     (20, 1, 11), (20, math.nan, 15), (2, 0, 15)):
            with self.subTest(count=count, radius=radius), self.assertRaises(ValueError):
                centers((0, 0), (10, 0), count, radius, outer)

    def test_settings_use_total_angle(self):
        for n in (7, 20, 30):
            settings = probe["full_settings"](n)
            self.assertEqual(settings["TotalInstances"], n)
            self.assertIs(settings["EqualSpacing"], True)
            self.assertEqual(settings["Spacing"], math.tau)

    def test_definition_release_and_rebound_axis(self):
        check = probe["verify_definition"]
        seed, axis = object(), object()
        data = SimpleNamespace(**probe["full_settings"](20), Axis=axis, PatternFeatureArray=[seed],
                               AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=Mock(),
                               GetPatternFeatureCount=1, GetPatternFaceCount=0, GetPatternBodyCount=0,
                               GetSkippedItemCount=0)
        feature = SimpleNamespace(GetTypeName2="CirPattern", GetDefinition=data)
        app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        with patch.dict(check.__globals__, _null_dispatch=lambda: None,
                        resolve_verified_reference=lambda ext, ref: axis):
            def run():
                check(app, SimpleNamespace(Extension=object()), feature, seed, b"id", 20, Mock())
            run()
            for field, value in (("Axis", object()), ("PatternFeatureArray", [object()]),
                                 ("GetSkippedItemCount", 1), ("EqualSpacing", False),
                                 ("Spacing", math.tau / 20), ("TotalInstances", 20.0)):
                original = getattr(data, field)
                setattr(data, field, value)
                with self.subTest(field=field), self.assertRaises(ValueError):
                    run()
                setattr(data, field, original)
            self.assertEqual(data.ReleaseSelectionAccess.call_count, 7)
