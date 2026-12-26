"""Native failure paths must preserve the first refusal and never retry."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from swcli import cut_end
from swcli.daemon import cut_end as daemon
from swcli.hosts import windows_cut_end as host


def evidence():
    return dict(mutation=dict.fromkeys(cut_end.MUTATION_KEYS, False), cleanup_errors=[])


class CutEndAccessTests(unittest.TestCase):
    def setUp(self):
        self.doc, self.cut, self.face, self.data = Mock(), Mock(), Mock(), Mock()
        self.data.AccessSelections.return_value = True
        self.data.SetEndCondition.return_value = None
        self.data.SetEndConditionReference.return_value = None
        self.data.SetDepth.return_value = None
        self.data.SetChangeToConfigurations.return_value = True
        self.data.ReleaseSelectionAccess = Mock(spec=lambda: None, return_value=None)
        self.result = evidence()
        for name in ("_null_dispatch", "_empty_variant"):
            p = patch.object(host, name, return_value=None)
            p.start()
            self.addCleanup(p.stop)

    def edit(self, guard=lambda: None):
        with host._access(self.data, self.doc, self.result, writing=True):
            host._commit(None, self.doc, self.cut, self.data, self.face, 2.0, self.result, guard)

    def test_unknown_access_does_not_release(self):
        for raw in (False, 1, None):
            self.data.AccessSelections.return_value = raw
            with self.assertRaisesRegex(RuntimeError, "access was not confirmed"):
                self.edit()
            self.assertTrue(self.result["mutation"]["may_have_changed"])
            self.assertFalse(self.result["selection_released"])
        self.data.ReleaseSelectionAccess.assert_not_called()
        self.data.SetEndCondition.assert_not_called()

    def test_failure_before_commit_releases_and_preserves_first_error(self):
        self.data.SetDepth.side_effect = RuntimeError("first")
        self.data.ReleaseSelectionAccess.side_effect = RuntimeError("also failed")
        with self.assertRaisesRegex(RuntimeError, "first"):
            self.edit()
        self.cut.ModifyDefinition.assert_not_called()
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.assertEqual(self.result["cleanup_errors"], [dict(stage="ReleaseSelectionAccess", error="also failed")])
        self.assertFalse(self.result["selection_released"])
        self.assertFalse(self.result["mutation"]["commit_attempted"])

    def test_staged_target_or_lease_change_prevents_commit(self):
        guard = Mock(side_effect=[None, RuntimeError("lease changed")])
        with patch.object(host, "_definition"), self.assertRaisesRegex(RuntimeError, "lease changed"):
            self.edit(guard)
        self.data.SetEndCondition.assert_called_once_with(True, 5)
        self.data.SetEndConditionReference.assert_called_once_with(True, self.face)
        self.data.SetDepth.assert_called_once_with(True, .002)
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.assertTrue(self.result["selection_released"])
        self.cut.ModifyDefinition.assert_not_called()

    def test_ambiguous_commit_never_releases_or_repeats(self):
        self.cut.ModifyDefinition.side_effect = RuntimeError("RPC refused")
        with patch.object(host, "_definition"), self.assertRaisesRegex(RuntimeError, "RPC refused"):
            self.edit()
        self.cut.ModifyDefinition.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_not_called()
        self.assertTrue(self.result["mutation"]["commit_attempted"])
        self.assertFalse(self.result["mutation"]["committed"])
        self.assertFalse(self.result["selection_released"])

    def test_false_commit_is_not_success(self):
        self.cut.ModifyDefinition.return_value = False
        with patch.object(host, "_definition"), self.assertRaisesRegex(RuntimeError, "uncertain"):
            self.edit()
        self.data.ReleaseSelectionAccess.assert_not_called()
        self.assertFalse(self.result["mutation"]["committed"])

    def test_ordinary_verify_releases_once_and_never_commits(self):
        with host._access(self.data, self.doc, self.result, writing=False):
            pass
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.assertTrue(self.result["selection_released"])
        self.cut.ModifyDefinition.assert_not_called()

    def test_staged_reference_requires_written_type_and_exact_identity(self):
        app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        self.data.GetEndCondition.return_value = 5
        self.data.GetDepth.return_value = .002
        self.data.GetReverseOffset.return_value = self.data.GetTranslateSurface.return_value = False
        with patch.object(host, "_selection_scope", return_value=dict(
                affected_scope="all-rollback-solids", auto_select=False)):
            for kind, face in ((-1, None), (3, object()), (4, self.face)):
                with patch.object(host, "_get_reference", return_value=(kind, face)), self.assertRaises(RuntimeError):
                    host._definition(app, self.doc, self.data, self.face, through=False, offset=2)
            with patch.object(host, "_get_reference", return_value=(3, self.face)):
                host._definition(app, self.doc, self.data, self.face, through=False, offset=2)
                self.data.GetReverseOffset.return_value = True
                with self.assertRaises(RuntimeError):
                    host._definition(app, self.doc, self.data, self.face, through=False, offset=2)

    def test_saved_offset_only_sets_depth(self):
        self.cut.ModifyDefinition.return_value = True
        with patch.object(host, "_definition") as check:
            host._commit(None, self.doc, self.cut, self.data, self.face, 1.25, self.result, Mock(), reedit=True)
        self.data.SetEndCondition.assert_not_called()
        self.data.SetEndConditionReference.assert_not_called()
        self.data.SetDepth.assert_called_once_with(True, .00125)
        check.assert_called_once_with(None, self.doc, self.data, self.face, through=False,
                                      offset=1.25, mode="offset-from-face")
        self.cut.ModifyDefinition.assert_called_once()

    def test_face_mode_does_not_set_depth_or_accept_zero_offset_definition(self):
        self.data.GetEndCondition.return_value = 5
        self.data.GetDepth.return_value = 0.0
        with patch.object(host, "_selection_scope", return_value=dict(
                affected_scope="all-rollback-solids", auto_select=False)):
            with self.assertRaisesRegex(RuntimeError, "native end condition"):
                host._commit(None, self.doc, self.cut, self.data, self.face, 0, self.result, Mock(), mode="up-to-face")
        self.data.SetEndCondition.assert_called_once_with(True, 4)
        self.data.SetEndConditionReference.assert_called_once_with(True, self.face)
        self.data.SetDepth.assert_not_called()
        self.cut.ModifyDefinition.assert_not_called()

    def test_foreign_selection_never_cleared(self):
        app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        selection = Mock()
        selection.GetSelectedObjectCount2.return_value = 1
        selection.GetSelectedObjectMark.return_value = 0
        selection.GetSelectedObjectType3.return_value = 22
        selection.GetSelectedObject6.return_value = object()
        with patch.object(host, "read", return_value=selection), self.assertRaisesRegex(RuntimeError, "selected cut"):
            host._clear_returned_cut(app, self.doc, self.cut)
        self.doc.ClearSelection2.assert_not_called()


class RepeatedGeometryTests(unittest.TestCase):
    def setUp(self):
        self.before = dict(width_mm=40.0, height_mm=30.0, thickness_mm=10.0, center_mm=[0.0, 0.0],
                           radius_mm=3.0, depth_mm=8.75, volume_mm3=11752.599578529802,
                           surface_area_mm2=3964.933614313464, face_count=8)

    def test_native_roundoff_does_not_change_result(self):
        after = dict(self.before, width_mm=40.000000000001, center_mm=[1e-15, -1e-15],
                     volume_mm3=11752.5995785298, surface_area_mm2=3964.933614313465)
        host._check_repeated_geometry(self.before, after)
        self.assertNotEqual(self.before, after)

    def test_report_changed_field_and_reject_incomplete_or_nonfinite_metrics(self):
        for key, value in (("center_mm", [1e-7, 0]), ("radius_mm", 3.0000001), ("depth_mm", 8.749999),
                           ("face_count", 7), ("face_count", 8.0), ("volume_mm3", 11752.599579),
                           ("surface_area_mm2", 3964.933615), ("width_mm", float("nan")),
                           ("volume_mm3", float("inf"))):
            with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, key):
                host._check_repeated_geometry(self.before, dict(self.before, **{key: value}))
        with self.assertRaisesRegex(RuntimeError, "fields"):
            host._check_repeated_geometry(self.before, dict(self.before, unexpected=1))


class CutEndRegistryTests(unittest.TestCase):
    def test_lease_loss_during_access_retires_handles_and_preserves_failure(self):
        registry, entry = Mock(), Mock(document_id="d-abcdef")
        registry.resolve.return_value = entry
        registry.require_lease.return_value = None
        context = SimpleNamespace(app=Mock(), operation=cut_end.EDIT, session_id="session",
                                  entry=entry, documents=registry, document_id=entry.document_id,
                                  lease_id="l-123456789abc", expected_update_stamp=19)
        entry.entities.retire_scope.side_effect = RuntimeError("retirement failed")

        def apply(*args, result, check_target, **kwargs):
            result["mutation"].update(selection_access_attempted=True, may_have_changed=True)
            check_target(20)

        with patch.object(daemon, "_state", return_value=(dict(configuration="A", update_stamp=19), None, None)), \
                patch.object(daemon, "apply", side_effect=apply):
            row = daemon.execute(context, dict(feature_id="f-abcdef", face_id="e-abcdef", offset_mm=2), Mock())
        entry.entities.retire_scope.assert_called_once()
        self.assertFalse(row["ok"])
        self.assertIn("lease changed", row["error"]["message"])
        self.assertEqual(row["cleanup_errors"][0]["stage"], "retire-entity-scope")
        self.assertNotIn("references", row)

    def test_stale_stamp_precedes_lookup(self):
        entry = Mock(document_id="d-abcdef")
        context = SimpleNamespace(app=Mock(), operation=cut_end.EDIT, session_id="session",
                                  entry=entry, documents=Mock(), document_id=entry.document_id,
                                  lease_id="l-123456789abc", expected_update_stamp=19)
        with patch.object(daemon, "_state", return_value=(dict(configuration="A", update_stamp=20), None, None)):
            row = daemon.execute(context, dict(feature_id="f-abcdef", face_id="e-abcdef", offset_mm=2), Mock())
        self.assertFalse(row["ok"])
        self.assertFalse(any(row["mutation"].values()))
        entry.entities.resolve.assert_not_called()
        entry.entities.retire_scope.assert_not_called()
