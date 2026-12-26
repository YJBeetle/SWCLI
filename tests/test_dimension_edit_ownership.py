"""Dimension creation cannot exit another edit or clear its selection."""
import unittest

import test_windows_dimensions as circles
import test_windows_rectangle_dimensions as rectangles


class DimensionEditOwnership(unittest.TestCase):
    def test_foreign_sketch_entered_in_successful_setter_is_not_closed(self):
        for case in (circles.DiameterCreationTests, rectangles.RectangleDimensionTests):
            with self.subTest(case=case):
                t = case()
                t.setUp()
                self.addCleanup(t.doCleanups)
                other = object()
                dimension = t.dimension if case is circles.DiameterCreationTests else t.native["height"]
                original = dimension.SetSystemValue3.side_effect
                clears = []

                def switch(*args):
                    result = original(*args)
                    t.manager.ActiveSketch = other
                    clears.append(t.document.ClearSelection2.call_count)
                    return result

                dimension.SetSystemValue3.side_effect = switch
                result, _ = t.call()
                self.assertFalse(result["ok"])
                self.assertIs(t.manager.ActiveSketch, other)
                self.assertEqual(clears, [t.document.ClearSelection2.call_count])
                t.manager.InsertSketch.assert_not_called()
                self.assertTrue(t.preference)

    def test_foreign_document_during_prompt_suppression_blocks_creation(self):
        for case in (circles.DiameterCreationTests, rectangles.RectangleDimensionTests):
            with self.subTest(case=case):
                t = case()
                t.setUp()
                self.addCleanup(t.doCleanups)
                clears = []

                def switch(flag, value):
                    t.preference = value
                    if not value:
                        t.app.ActiveDoc = object()
                        clears.append(t.document.ClearSelection2.call_count)

                t.app.SetUserPreferenceToggle.side_effect = switch
                result, _ = t.call()
                self.assertFalse(result["ok"])
                self.assertEqual(clears, [t.document.ClearSelection2.call_count])
                t.manager.InsertSketch.assert_not_called()
                self.assertTrue(t.preference)
                if case is circles.DiameterCreationTests:
                    t.document.AddDiameterDimension2.assert_not_called()
                else:
                    t.document.AddHorizontalDimension2.assert_not_called()
