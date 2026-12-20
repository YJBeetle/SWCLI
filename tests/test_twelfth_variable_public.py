"""Host contract tests using an independent synthetic degree-12 evaluator."""
from copy import deepcopy
import unittest
from unittest.mock import Mock, patch

import test_guide_twelfth_variable as private
from swcli.hosts import windows_parametric_edits as host
from swcli.operation_schemas import validate_operation_request


class PublicVariable(unittest.TestCase):
    def setUp(self):
        fixture = self.fixture = private.Variable()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.ring = fixture.ring
        self.ring.context.operation = "document.set-variables"
        self.plan = dict(configuration="A", scope="all-configurations",
                         changes=[dict(name="bulge", expected='"bulge"= 2', value=1.5)])

    def run_edit(self, **kwargs):
        return host.edit(self.ring.context, deepcopy(self.plan), **kwargs)

    def test_verified_edit(self):
        validate_operation_request(self.ring.context.operation, self.plan, document_id="d-123456",
                                   expected_update_stamp=1, lease_id="l-123456789012")
        samples = []
        sample = host.guide_twelfth.sample_native

        def observe(*args, **kwargs):
            rows = sample(*args, **kwargs)
            samples.append(rows)
            return rows

        with patch.object(host.guide_twelfth, "sample_native", side_effect=observe):
            result = self.run_edit()
        self.assertTrue(result["ok"], result.get("error"))
        self.assertTrue(result["attempted"] and result["may_have_changed"])
        self.assertEqual(result["completed"], ["bulge", "ForceRebuild3"])
        self.assertEqual(result["cleanup_errors"], [])
        self.assertEqual([len(rows) for rows in samples], [9, 9])
        self.assertAlmostEqual(samples[1][4]["point_m"][0], .00306375)
        self.assertEqual(result["parametric"]["equations"][0]["value"], 1.5)
        self.fixture.setter.assert_called_once()
        self.ring.doc.ForceRebuild3.assert_called_once_with(False)

    def test_explicit_only(self):
        change, = self.plan["changes"]
        for changes in ([dict(change, value=1)], [dict(change, expected='"bulge" = 2')],
                        [change, change], [dict(change, expected_coefficient=2)]):
            with self.subTest(changes=changes), patch.dict(self.plan, changes=changes):
                self.assertFalse(self.run_edit()["attempted"])
        with patch.dict(self.plan, restore_before_feature="cut"):
            self.ring.frame.update(first_rolled_back_index=1, scope="rolled_back")
            self.assertFalse(self.run_edit()["attempted"])
        self.fixture.setter.assert_not_called()

    def test_block_preview_and_nonisolated(self):
        callback = Mock()
        self.assertFalse(self.run_edit(before_first_write=callback)["attempted"])
        callback.assert_not_called()
        for field, value in (("GetDocumentCount", 2), ("Visible", True)):
            with patch.object(self.ring.app, field, value):
                self.assertFalse(self.run_edit()["attempted"])
        with patch.object(host, "state", return_value=("A", 1, True)):
            self.assertFalse(self.run_edit()["attempted"])
        self.fixture.setter.assert_not_called()

    def test_reject_changed_segment_lease_or_dependency(self):
        for obj, changes in ((self.ring.curve, dict(segment_id=[1, 3])),
                             (self.ring.curve, dict(locked=[True, False])),
                             (self.ring.features[-1], dict(suppressed=True)),
                             (self.ring.frame["equations"][0], dict(configuration_option=1))):
            with patch.dict(obj, changes):
                self.assertFalse(self.run_edit()["attempted"])
        self.ring.context.documents.require_lease.return_value = None
        self.assertFalse(self.run_edit()["attempted"])
        self.fixture.setter.assert_not_called()

    def test_interior_stale_between_quartiles(self):
        native = self.ring.doc.FeatureByName("guide").GetSpecificFeature2.GetSketchSegments[0].GetCurve

        def evaluate(u, order):
            return private.point(u, self.ring.edited and u != .375)

        native.Evaluate2 = evaluate
        result = self.run_edit()
        self.assertIn("guide profile", result["error"]["message"])
        self.assertTrue(result["may_have_changed"])
        self.fixture.setter.assert_called_once()

    def test_lost_axis(self):
        def rebuild(_):
            self.ring.doc.FeatureByName("axis").GetID = 101
            return True

        self.ring.doc.ForceRebuild3.side_effect = rebuild
        result = self.run_edit()
        self.assertIn("binding changed", result["error"]["message"])
        self.assertTrue(result["may_have_changed"])

    def test_stale_faces(self):
        self.fixture.stale_faces = True
        result = self.run_edit()
        self.assertIn("surface", result["error"]["message"])
        self.assertTrue(result["may_have_changed"])
        self.assertEqual(result["completed"], ["bulge", "ForceRebuild3"])

    def test_failed_rebuild(self):
        self.ring.doc.ForceRebuild3.return_value = False
        result = self.run_edit()
        self.assertEqual(result["completed"], ["bulge"])
        self.assertTrue(result["may_have_changed"])
        self.fixture.setter.assert_called_once()
        self.ring.doc.ForceRebuild3.assert_called_once_with(False)

    def test_lost_isolation_after_write(self):
        def write(*args):
            self.fixture.change(*args)
            self.ring.app.GetDocumentCount = 2

        self.fixture.setter.side_effect = write
        result = self.run_edit()
        self.assertEqual(result["completed"], ["bulge"])
        self.assertTrue(result["may_have_changed"])
        self.ring.doc.ForceRebuild3.assert_not_called()

    def test_reject_unobserved_equation_spelling_after_rebuild(self):
        def rebuild(_):
            self.ring.frame["equations"][0]["expression"] = '"bulge"= 15e-1'
            return True

        self.ring.doc.ForceRebuild3.side_effect = rebuild
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertTrue(result["may_have_changed"])

    def test_failure_during_setter(self):
        self.fixture.setter.side_effect = RuntimeError("setter unavailable")
        result = self.run_edit()
        self.assertTrue(result["attempted"] and result["may_have_changed"])
        self.assertEqual(result["completed"], [])
        self.fixture.setter.assert_called_once()
        self.ring.doc.ForceRebuild3.assert_not_called()
