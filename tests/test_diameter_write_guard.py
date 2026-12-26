"""Interactive changes between observing a diameter and its native writes."""

import unittest
from unittest.mock import Mock

import test_windows_dimensions as fixtures


class DiameterWriteGuardTests(unittest.TestCase):
    def setUp(self):
        self.case = t = fixtures.DiameterObservationTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.document.EditRebuild3 = Mock(return_value=True)

    def test_drift_during_downstream_measurement_prevents_native_write(self):
        t = self.case
        doc = t.document
        for obj, key, value in (
            (doc.ConfigurationManager.ActiveConfiguration, "Name", "Other"),
            (t.app, "ActiveDoc", object()),
            (doc, "GetUpdateStamp", 18),
            (doc, "GetUpdateStamp", True),
            (doc, "IsOpenedReadOnly", True),
            (doc, "IsOpenedViewOnly", True),
            (t.dimension, "DrivenState", 1),
            (t.dimension, "ReadOnly", 1),
            (t.dimension, "IsDesignTableDimension", True),
            (t.manager, "ActiveSketch", object()),
        ):
            with self.subTest(key=key, value=value):
                previous = getattr(obj, key)

                def switch(*args):
                    setattr(obj, key, value)
                    return ()

                doc.GetBodies2 = switch
                try:
                    result = t.set()
                    self.assertFalse(result["ok"], result)
                    self.assertNotIn("native_status", result)
                    t.dimension.SetSystemValue3.assert_not_called()
                    doc.EditRebuild3.assert_not_called()
                    self.assertEqual(t.radius, .005)
                finally:
                    setattr(obj, key, previous)

    def test_scope_change_after_setter_blocks_rebuild_and_preserves_evidence(self):
        t = self.case

        def switch(*args):
            t.set_value(*args)
            t.document.ConfigurationManager.ActiveConfiguration.Name = "Other"
            return 0

        t.dimension.SetSystemValue3.side_effect = switch
        result = t.set()
        self.assertFalse(result["ok"])
        self.assertEqual(result["native_status"], 0)
        self.assertIn("modification may have happened", result["error"]["message"])
        t.document.EditRebuild3.assert_not_called()
        t.dimension.SetSystemValue3.assert_called_once()

    def test_setter_exception_does_not_hide_possible_change(self):
        t = self.case

        def lost(*args):
            t.set_value(*args)
            raise RuntimeError("reply lost")

        t.dimension.SetSystemValue3.side_effect = lost
        result = t.set()
        self.assertFalse(result["ok"])
        self.assertNotIn("native_status", result)
        self.assertIn("reply lost; modification may have happened", result["error"]["message"])
        t.document.EditRebuild3.assert_not_called()
        t.dimension.SetSystemValue3.assert_called_once()
