"""Re-entrant sketch changes during creation must never toggle a foreign edit."""

import unittest
import test_windows_sketches as fixtures


class ProfileOwnershipTests(unittest.TestCase):
    def test_an_edit_after_plane_selection_prevents_entry(self):
        for case in (fixtures.WindowsCircleTests, fixtures.WindowsSketchTests):
            with self.subTest(case=case):
                t = case()
                t.setUp()
                other = fixtures.Sketch()
                manager = t.document.SketchManager

                def select(*args):
                    manager.ActiveSketch = other
                    return True

                t.document.features[0].Select2.side_effect = select
                result, feature = t.create()
                self.assertFalse(result["ok"])
                self.assertIsNone(feature)
                self.assertIs(manager.ActiveSketch, other)
                manager.InsertSketch.assert_not_called()
                t.document.ClearSelection2.assert_called_once_with(True)

    def test_existing_profile_after_entry_is_not_owned(self):
        t = fixtures.WindowsCircleTests()
        t.setUp()
        manager = t.document.SketchManager
        other = fixtures.Sketch()
        t.document.features.append(fixtures.Feature(t.document, "old", "ProfileFeature", other))
        manager.InsertSketch.side_effect = lambda update: setattr(manager, "ActiveSketch", other)
        result, feature = t.create()
        self.assertFalse(result["ok"])
        self.assertIsNone(feature)
        self.assertIs(manager.ActiveSketch, other)
        manager.InsertSketch.assert_called_once_with(True)
        manager.CreateCircleByRadius.assert_not_called()
        t.document.ClearSelection2.assert_called_once_with(True)

    def test_success_and_failure_paths_refuse_to_exit_another_edit(self):
        for error in (True, False):
            for change in ("document", "sketch"):
                with self.subTest(error=error, change=change):
                    t = fixtures.WindowsCircleTests()
                    t.setUp()
                    manager = t.document.SketchManager
                    create = manager.CreateCircleByRadius.side_effect
                    other = fixtures.Sketch()

                    def switch(*args):
                        segment = create(*args)
                        if change == "document":
                            t.app.ActiveDoc = object()
                        else:
                            manager.ActiveSketch = other
                        if error:
                            raise RuntimeError("creation failed")
                        return segment

                    manager.CreateCircleByRadius.side_effect = switch
                    result, feature = t.create()
                    self.assertFalse(result["ok"])
                    self.assertTrue(result["editing"])
                    if error:
                        self.assertEqual(result["error"]["message"], "creation failed")
                    self.assertEqual(result["warnings"][-1]["code"], "sketch-cleanup-failed")
                    self.assertIs(manager.ActiveSketch, other if change == "sketch" else feature.specific)
                    manager.InsertSketch.assert_called_once_with(True)
                    t.document.ClearSelection2.assert_called_once_with(True)
