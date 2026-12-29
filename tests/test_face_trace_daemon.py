"""Read-only witness traces on a background part through the resident daemon."""
from unittest.mock import patch

from swcli import face_trace
from test_multibody_references import MultibodyFixture


class FaceTraceDaemon(MultibodyFixture):
    def setUp(self):
        super().setUp()
        self.doc.IsOpenedReadOnly = True
        self.doc.IsOpenedViewOnly = False
        self.stamp = 12
        self.doc.GetUpdateStamp = lambda: self.stamp
        self.points = [[-10, 15, 5], [10, 15, 5]]
        self.body = self.bodies[0]
        self.whole = (self.body, (1, 15000, 1), [(-20000, 0, 20000, 10000)], self.body.faces[:1], [0, 0])
        self.split = (self.body, (1, 15000, 1), [(-20000, 0, 0, 10000), (0, 0, 20000, 10000)],
                      self.body.faces, [0, 1])
        handler = patch("swcli.daemon.face_trace.observe_rectangles", return_value=self.whole)
        self.observe = handler.start()
        self.addCleanup(handler.stop)
        self.trace = self.start_patch("windows_face_lineage._resolve_native", side_effect=self.resolve_native)

    def run_trace(self, **kwargs):
        return self.call(face_trace.OP, dict(witness_mm=self.points, **kwargs), expected_update_stamp=self.stamp)

    def snapshot(self):
        result = self.run_trace()
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["observation"]["unchanged"])
        self.assertEqual(result["face_indices"], [0, 0])
        self.stamp += 1
        self.observe.reset_mock()
        return result["reference"]

    def test_split_then_merge(self):
        token = self.snapshot()
        self.observe.return_value = self.split
        split = self.run_trace(reference=token)
        self.assertTrue(split["ok"], split)
        self.assertEqual(split["relation"], "split")
        self.assertEqual(split["face_indices"], [0, 1])
        self.assertEqual(split["native_status"], [0])
        self.assertEqual(split["native_matches"], [0])
        self.stamp += 1
        self.observe.return_value = self.whole
        self.trace.side_effect = [(self.body.faces[0], 0), (None, 1)]
        merged = self.run_trace(reference=split["reference"])
        self.assertTrue(merged["ok"], merged)
        self.assertEqual(merged["relation"], "merge")
        self.assertEqual(merged["native_status"], [0, 1])
        self.assertEqual(merged["native_matches"], [0, -1])
        self.app.ActivateDoc3.assert_not_called()

    def test_scope_rejected_before_resolution(self):
        token = self.snapshot()
        self.doc.GetPathName = lambda: r"C:\models\elsewhere.SLDPRT"
        self.resolution.reset_mock()
        result = self.run_trace(reference=token)
        self.assertFalse(result["ok"])
        self.resolution.assert_not_called()
        self.observe.assert_not_called()

    def test_different_body(self):
        token = self.snapshot()
        self.observe.return_value = (self.bodies[1], *self.split[1:])
        result = self.run_trace(reference=token)
        self.assertFalse(result["ok"])
        self.assertIn("body identity", result["error"]["message"])
        self.assertNotIn("reference", result)
        self.trace.assert_not_called()

    def test_scope_restrictions(self):
        for name, value in (("GetSaveFlag", True), ("IsOpenedReadOnly", False),
                            ("IsOpenedViewOnly", True), ("GetConfigurationCount", 2)):
            old = getattr(self.doc, name)
            setattr(self.doc, name, value)
            result = self.run_trace()
            self.assertFalse(result["ok"], name)
            setattr(self.doc, name, old)
        self.observe.assert_not_called()

    def test_drift_drops_staged_reference(self):
        def drift(*args):
            self.stamp += 1
            return self.whole
        self.observe.side_effect = drift
        result = self.run_trace()
        self.assertFalse(result["ok"])
        self.assertFalse(result["observation"]["unchanged"])
        self.assertNotIn("reference", result)

    def test_preserve_boundary_error(self):
        self.observe.side_effect = ValueError("witness lies on trim boundary")
        result = self.run_trace()
        self.assertEqual(result["error"]["type"], "ValueError")
        self.assertIn("boundary", result["error"]["message"])
        self.assertTrue(result["observation"]["unchanged"])

    def test_asymmetric_body_identity(self):
        token = self.snapshot()
        self.observe.return_value = (self.bodies[1], *self.split[1:])
        self.app.IsSame = lambda a, b: int(a is b or a is self.body and b is self.bodies[1])
        result = self.run_trace(reference=token)
        self.assertFalse(result["ok"])
        self.trace.assert_not_called()

    def test_mode_changed_during_read(self):
        def drift(*args):
            self.doc.IsOpenedReadOnly = False
            return self.whole
        self.observe.side_effect = drift
        result = self.run_trace()
        self.assertFalse(result["observation"]["unchanged"])
        self.assertNotIn("reference", result)

    def test_failed_body_resolution_stops_before_observing(self):
        token = self.snapshot()
        self.resolution.side_effect = lambda ext, ref: (self.body, 1)
        result = self.run_trace(reference=token)
        self.assertFalse(result["ok"])
        self.observe.assert_not_called()
        self.trace.assert_not_called()
