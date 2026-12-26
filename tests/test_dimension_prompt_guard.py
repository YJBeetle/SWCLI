"""An indeterminate SOLIDWORKS prompt must not be coerced to False."""

from contextlib import contextmanager
import unittest
from unittest.mock import Mock, call

import test_windows_dimensions as circles
import test_windows_rectangle_dimensions as rectangles


@contextmanager
def fixture(case):
    t = case()
    t.setUp()
    try:
        yield t
    finally:
        t.doCleanups()


class PromptGuardTests(unittest.TestCase):
    def test_unknown_initial_or_changed_before_write_never_sets_preference(self):
        for readings in ([None], [0], [1], ["false"], [True, None], [True, False]):
            with self.subTest(readings=readings), fixture(circles.DiameterCreationTests) as t:
                t.app.GetUserPreferenceToggle = Mock(side_effect=readings)
                result, handle = t.call()
                self.assertIsNone(handle)
                self.assertEqual(result["error"]["type"], "DimensionObservationUnavailable")
                t.app.SetUserPreferenceToggle.assert_not_called()
                t.document.AddDiameterDimension2.assert_not_called()
                if len(readings) == 1:
                    t.edit_call.assert_not_called()

    def test_unknown_suppression_blocks_creation_and_restores_known_original(self):
        with fixture(circles.DiameterCreationTests) as t:
            t.app.GetUserPreferenceToggle = Mock(side_effect=[True, True, None, True])
            result, _ = t.call()
            self.assertEqual(result["error"]["type"], "DimensionObservationUnavailable")
            self.assertEqual(t.app.SetUserPreferenceToggle.call_args_list, [call(10, False), call(10, True)])
            t.document.AddDiameterDimension2.assert_not_called()
            self.assertTrue(t.preference)

    def test_unknown_restore_readback_retains_partial_dimension_and_primary_error(self):
        for fail in (True, False):
            with self.subTest(fail=fail), fixture(circles.DiameterCreationTests) as t:
                t.app.GetUserPreferenceToggle = Mock(side_effect=[True, True, False, None])
                if fail:
                    t.document.AddDiameterDimension2.side_effect = RuntimeError("create failed")
                result, handle = t.call()
                self.assertFalse(result["ok"])
                self.assertEqual(result["warnings"][0]["code"], "dimension-preference-restore-failed")
                self.assertEqual(t.app.SetUserPreferenceToggle.call_count, 2)
                if fail:
                    self.assertEqual(result["error"]["message"], "create failed")
                else:
                    self.assertIs(handle, t.dimension)
                    self.assertEqual(result["error"]["type"], "DimensionCleanupFailed")

    def test_disabled_prompt_is_not_written(self):
        for case in (circles.DiameterCreationTests, rectangles.RectangleDimensionTests):
            with self.subTest(case=case), fixture(case) as t:
                t.preference = False
                result, _ = t.call()
                self.assertTrue(result["ok"], result)
                t.app.SetUserPreferenceToggle.assert_not_called()

    def test_rectangle_rechecks_before_second_dimension(self):
        with fixture(rectangles.RectangleDimensionTests) as t:
            t.app.GetUserPreferenceToggle.side_effect = [True, True, False, False, None, True]
            result, handles = t.call()
            self.assertEqual(result["error"]["type"], "DimensionObservationUnavailable")
            self.assertEqual(set(handles), {"width"})
            t.document.AddVerticalDimension2.assert_not_called()
            self.assertTrue(t.preference)
