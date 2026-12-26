"""Exercise the daemon guard and real count submission together, without SOLIDWORKS."""

from contextlib import ExitStack
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, call, patch

from swcli.circle_count import MUTATION, OP
from swcli.daemon import circle_counts
from swcli.daemon.documents import DocumentEntry
from swcli.daemon.operations import OperationContext
from swcli.hosts import windows_circle_counts as host, windows_full_circle as disk
from test_full_circle_probe import PatternData

KEY = "f-ab12cd"
PARAMS = dict(feature_id=KEY, expected_instances=20, total_instances=24)


class CircleCountEditTests(unittest.TestCase):
    def setUp(self):
        self.axis, self.seed, self.null = object(), object(), object()
        self.data = PatternData(self.seed, self.axis)
        self.pattern = NS(GetDefinition=self.data, ModifyDefinition=Mock(return_value=True))
        self.doc = NS(Extension=object())
        self.entry = DocumentEntry("d-ab12cd", self.doc, entities=Mock())
        self.registry = Mock()
        self.registry.resolve.return_value = self.entry
        self.registry.require_lease.return_value = object()
        self.registry.resolve_feature.return_value = self.pattern
        self.registry.describe.return_value = dict(active=True, update_stamp=12)
        self.app = NS(IsSame=lambda a, b: int(a is b))
        self.ctx = OperationContext(self.app, OP, self.registry, "writer", self.entry.document_id,
                                    "l-ab12cd34ef56", entry=self.entry, expected_update_stamp=12)
        geometry = dict(axis_xy_mm=[0, 0], seed_xy_mm=[10, 0], outer_radius_mm=15,
                        hole_radius_mm=1, depth_mm=4)
        self.binding = NS(pattern=self.pattern, seed=self.seed, reference=b"axis", state=dict(update_stamp=12),
                          count=20, geometry=geometry, session="writer", lease=self.ctx.lease_id)
        self.bindings = self.entry.circle_count_bindings
        self.bindings[KEY] = self.binding
        self.finish = Mock(side_effect=lambda result, *args, **kw: result)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(host, "_null_dispatch", return_value=self.null))
        self.trace = Mock(wraps=host.native_call)
        stack.enter_context(patch.object(host, "native_call", self.trace))
        stack.enter_context(patch.object(disk, "native_call", self.trace))
        self.live = stack.enter_context(patch.object(host, "_guard", return_value=dict(update_stamp=12)))
        self.resolve = stack.enter_context(patch.object(disk, "resolve_verified_reference", return_value=self.axis))
        # Isolate submission from the outer rebuild and geometry observations.
        self.edit = stack.enter_context(patch.object(host, "edit", side_effect=host._submit))

    def submit(self, **changes):
        return circle_counts.set_count(self.ctx, dict(PARAMS, **changes), self.finish)

    def refused(self, **changes):
        result = self.submit(**changes)
        self.assertFalse(result["ok"], result)
        self.assertFalse(any(result["mutation"].values()))
        self.assertIs(self.bindings[KEY], self.binding)
        self.entry.entities.retire_scope.assert_not_called()
        self.edit.assert_not_called()
        self.data.AccessSelections.assert_not_called()

    def assert_spent(self, result, *, setter=False, attempted=False, committed=False, released=False):
        self.assertEqual(result["mutation"], dict(selection_access_attempted=True, setter_attempted=setter,
                         commit_attempted=attempted, committed=committed, may_have_changed=True))
        self.assertNotIn(KEY, self.bindings)
        self.entry.entities.retire_scope.assert_called_once_with()
        self.edit.assert_called_once()
        self.data.AccessSelections.assert_called_once_with(self.doc, self.null)
        self.assertEqual(self.data.put.call_args_list, [call(24)] if setter else [])
        self.assertEqual(self.pattern.ModifyDefinition.call_args_list,
                         [call(self.data, self.doc, self.null)] if attempted else [])
        self.assertEqual(self.data.ReleaseSelectionAccess.call_args_list, [call()] if released else [])
        stages = ["AccessSelections"]
        if setter:
            stages.append("TotalInstances.set")
        if attempted:
            stages.append("ModifyDefinition")
        if released:
            stages.append("ReleaseSelectionAccess")
        self.assertEqual([event.args[:2] for event in self.trace.call_args_list], [(OP, name) for name in stages])

    def test_principal_axis_is_bound_before_selection_access(self):
        self.refused(principal_axis="x")
        geometry = self.binding.geometry
        geometry.update(principal_axis="x", axis_uv_mm=geometry.pop("axis_xy_mm"),
                        seed_uv_mm=geometry.pop("seed_xy_mm"))
        self.refused()
        self.refused(principal_axis="y")

    def test_reject_wrong_creation_context_or_infeasible_count_without_spending(self):
        for change in (dict(feature_id="f-other1"), dict(expected_instances=19), dict(total_instances=20),
                       dict(total_instances=24.0), dict(total_instances=61), dict(total_instances=60)):
            # Sixty is in range but the holes would intersect on this orbit.
            with self.subTest(change=change):
                self.refused(**change)
        for key, value in (("session_id", "other"), ("lease_id", "l-000000000000"),
                           ("document_id", "d-000000"), ("expected_update_stamp", 11)):
            with self.subTest(key=key), patch.object(self.ctx, key, value):
                self.refused()

    def test_reject_expired_lease_foreign_entry_pattern_or_inactive_document(self):
        for method, value in (("require_lease", None), ("resolve", object()), ("resolve_feature", object()),
                              ("describe", dict(active=False, update_stamp=12))):
            with self.subTest(method=method), patch.object(self.registry, method, return_value=value):
                self.refused()

    def test_submission_consumes_only_this_binding_and_cannot_replay(self):
        other = self.bindings["f-other1"] = object()
        result = self.submit()
        self.assertTrue(result["ok"], result)
        self.assert_spent(result, setter=True, attempted=True, committed=True)
        self.assertIs(self.bindings["f-other1"], other)
        self.assertEqual(self.registry.require_lease.call_args_list,
                         [call(self.entry, session_id="writer", lease_id=self.ctx.lease_id)] * 3)
        self.assertEqual(self.resolve.call_args_list, [call(self.doc.Extension, b"axis")] * 2)
        replay = self.submit()
        self.assertFalse(replay["ok"])
        self.assertFalse(any(replay["mutation"].values()))
        self.edit.assert_called_once()
        self.entry.entities.retire_scope.assert_called_once_with()

    def test_definition_error_before_access_preserves_authority(self):
        def fail():
            raise RuntimeError("definition")

        self.pattern.GetDefinition = fail
        result = self.submit()
        self.assertEqual(result["error"]["message"], "definition")
        self.assertEqual(result["mutation"], dict.fromkeys(MUTATION, False))
        self.assertIs(self.bindings[KEY], self.binding)
        self.entry.entities.retire_scope.assert_not_called()
        self.data.AccessSelections.assert_not_called()

    def test_failed_access_is_uncertain_and_not_released(self):
        self.data.AccessSelections.return_value = False
        result = self.submit()
        self.assertFalse(result["ok"])
        self.assert_spent(result)

    def test_wrong_seed_releases_before_setter(self):
        self.data.PatternFeatureArray = [object()]
        result = self.submit()
        self.assertIn("seed", result["error"]["message"])
        self.assert_spent(result, released=True)

    def test_saved_part_authority_is_one_shot_across_feature_ids(self):
        self.bindings.clear()
        digest = "a"*64
        with patch.object(circle_counts, "saved_file", return_value=("part", digest)) as disk_file, \
                patch("swcli.hosts.windows_circle_reopen.recover", return_value=self.binding) as recover:
            result = self.submit(reopen_sha256=digest)
            self.assertTrue(result["ok"], result)
            self.assert_spent(result, setter=True, attempted=True, committed=True)
            self.assertEqual(result["reopen_sha256"], digest)
            self.assertGreaterEqual(disk_file.call_count, 4)
            rejected = self.submit(reopen_sha256=digest, feature_id="f-other1")
            self.assertIn("consumed", rejected["error"]["message"])
            self.assertFalse(any(rejected["mutation"].values()))
            recover.assert_called_once_with(self.app, self.doc, self.pattern, 20, 12)

    def test_saved_file_change_before_commit_releases_and_consumes(self):
        self.bindings.clear()
        saved = ("original", "a"*64)
        with patch.object(circle_counts, "saved_file", side_effect=[saved]*3+[("other", saved[1])]), \
                patch("swcli.hosts.windows_circle_reopen.recover", return_value=self.binding):
            result = self.submit(reopen_sha256=saved[1])
            self.assertIn("SHA-256", result["error"]["message"])
            self.assert_spent(result, setter=True, released=True)
            self.assertTrue(self.entry.circle_count_consumed)

    def test_digest_cannot_replace_creation_binding(self):
        self.refused(reopen_sha256="a"*64)
        self.assertFalse(self.entry.circle_count_consumed)

    def test_lease_lost_before_setter(self):
        self.registry.require_lease.side_effect = [object(), None]
        result = self.submit()
        self.assertIn("lease expired", result["error"]["message"])
        self.assert_spent(result, released=True)

    def test_lease_lost_between_setter_and_commit(self):
        self.registry.require_lease.side_effect = [object(), object(), None]
        result = self.submit()
        self.assertIn("lease expired", result["error"]["message"])
        self.assert_spent(result, setter=True, released=True)

    def test_staged_definition_rejects_float_count(self):
        self.data.put.side_effect = lambda count: float(count)
        result = self.submit()
        self.assertIn("TotalInstances", result["error"]["message"])
        self.assert_spent(result, setter=True, released=True)

    def test_axis_rebound_to_different_face_after_setter(self):
        self.resolve.side_effect = [self.axis, object()]
        result = self.submit()
        self.assertIn("axis", result["error"]["message"])
        self.assert_spent(result, setter=True, released=True)

    def test_stamp_drift_between_setter_and_commit(self):
        self.live.side_effect = [dict(update_stamp=12), dict(update_stamp=13)]
        result = self.submit()
        self.assertIn("part changed", result["error"]["message"])
        self.assert_spent(result, setter=True, released=True)

    def test_setter_first_error_survives_release_and_retirement_failures(self):
        self.data.put.side_effect = RuntimeError("setter failed")
        self.data.ReleaseSelectionAccess.side_effect = RuntimeError("release failed")
        self.entry.entities.retire_scope.side_effect = RuntimeError("retire failed")
        result = self.submit()
        self.assertEqual(result["error"]["message"], "setter failed")
        self.assertEqual([row["error"] for row in result["cleanup_errors"]], ["release failed", "retire failed"])
        self.assert_spent(result, setter=True, released=True)

    def test_commit_exception_never_releases_or_retries(self):
        self.pattern.ModifyDefinition.side_effect = RuntimeError("commit failed")
        result = self.submit()
        self.assertEqual(result["error"]["message"], "commit failed")
        self.assert_spent(result, setter=True, attempted=True)

    def test_false_commit_never_releases_or_retries(self):
        self.pattern.ModifyDefinition.return_value = False
        result = self.submit()
        self.assertFalse(result["ok"])
        self.assert_spent(result, setter=True, attempted=True)

    def test_failed_document_readback_cannot_restore_authority(self):
        self.finish.side_effect = RuntimeError("document unavailable")
        result = self.submit()
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["message"], "document unavailable")
        self.assert_spent(result, setter=True, attempted=True, committed=True)

    def test_truthy_non_boolean_commit_does_not_prove_success(self):
        self.pattern.ModifyDefinition.return_value = 1
        result = self.submit()
        self.assertFalse(result["ok"])
        self.assert_spent(result, setter=True, attempted=True)

    def test_retirement_failure_does_not_undo_or_reissue_commit(self):
        self.entry.entities.retire_scope.side_effect = RuntimeError("retire failed")
        result = self.submit()
        self.assertFalse(result["ok"])
        self.assertEqual(result["cleanup_errors"], [dict(stage="retire-entities", error="retire failed")])
        self.assert_spent(result, setter=True, attempted=True, committed=True)
