"""F17 process-local provenance, dispatch guards and failure finalization."""
from contextlib import ExitStack
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli.daemon.documents import DocumentEntry
from swcli.daemon.operations import OperationContext, execute_operation, DocumentUpdateConflict
from swcli.daemon import fillet_radius_edits as wiring
from swcli.fillet_radius_contract import MUTATION_KEYS, OPERATION
from swcli.hosts.windows_fillet_radius_edit import FilletEditBinding
from test_fillet_radius_edit import CONTEXT, PARAMS


class FilletRadiusDaemonTests(unittest.TestCase):
    def setUp(self):
        self.app = NS(IsSame=lambda a, b: int(a is b))
        self.doc, self.feature = object(), object()
        self.entry = DocumentEntry(CONTEXT["document_id"], self.doc)
        self.entry.entities = Mock()
        self.registry = Mock()
        self.registry.resolve.return_value = self.entry
        self.registry.resolve_feature.return_value = self.feature
        self.registry.describe.return_value = dict(active=True, update_stamp=12)
        self.registry.require_lease.return_value = {"lease_id": CONTEXT["lease_id"]}
        self.binding = FilletEditBinding(self.feature, self.doc, "Default", "writer", CONTEXT["lease_id"],
                                         b"edge", (b"x", b"y"), (self.feature,))
        self.entry.fillet_radius_bindings[PARAMS["feature_id"]] = self.binding
        self.context = OperationContext(self.app, OPERATION, self.registry, "writer", CONTEXT["document_id"],
                                        CONTEXT["lease_id"], expected_update_stamp=12)
        self.context.entry = self.entry
        self.finish = Mock(side_effect=lambda result, *a, **k: result)

    def test_external_same_shape_other_session_new_lease_and_consumed_source_rejected(self):
        for mode in ("absent", "session", "lease", "consumed"):
            with self.subTest(mode=mode), patch.object(wiring, "edit_fillet_radius") as native:
                self.entry.fillet_radius_bindings = {PARAMS["feature_id"]: self.binding}
                self.binding.consumed = mode == "consumed"
                self.binding.session_id = "other" if mode == "session" else "writer"
                self.binding.lease_id = "l-000000000000" if mode == "lease" else CONTEXT["lease_id"]
                if mode == "absent":
                    self.entry.fillet_radius_bindings.clear()
                result = wiring.set_fillet_radius(self.context, PARAMS, self.finish)
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"]["type"], "FilletEditSourceMismatch")
                native.assert_not_called()
                self.entry.entities.retire_scope.assert_not_called()

    def test_followup_refuses_missing_stale_and_unchanged_radius_before_access(self):
        self.binding.source_radius_mm = 1.5
        with patch.object(wiring, "edit_fillet_radius") as native:
            for args in (PARAMS, dict(PARAMS, expected_radius_mm=2.5),
                         dict(PARAMS, expected_radius_mm=1.5, radius_mm=1.5)):
                result = wiring.set_fillet_radius(self.context, args, self.finish)
                self.assertFalse(result["ok"])
                self.assertFalse(any(result["mutation"].values()))
                self.assertFalse(self.binding.consumed)
            native.assert_not_called()

    def test_only_verified_success_replaces_spent_binding(self):
        from test_fillet_radius_edit import geometry

        def native(*a, **k):
            k["consume"]()
            k["result"].update(ticket_consumed=True, mutation=dict.fromkeys(MUTATION_KEYS, True),
                               document={"update_stamp": 12},
                               before=dict(definition=dict(edge_count=1, radius_mm=2), geometry=geometry(2)),
                               after=dict(definition=dict(edge_count=1, radius_mm=3), geometry=geometry(3)))

        with patch.object(wiring, "edit_fillet_radius", side_effect=native):
            result = wiring.set_fillet_radius(self.context, PARAMS, self.finish)
        self.assertTrue(result["ok"], result)
        self.assertTrue(self.binding.consumed)
        successor = self.entry.fillet_radius_bindings[PARAMS["feature_id"]]
        self.assertIsNot(successor, self.binding)
        self.assertFalse(successor.consumed)
        self.assertEqual(successor.source_radius_mm, 3)
        self.assertIs(successor.feature, self.feature)
        self.assertEqual(successor.support_references, self.binding.support_references)
        self.assertEqual(successor.edge_reference, self.binding.edge_reference)

    def test_successive_edits_require_the_last_verified_radius_and_original_lease(self):
        from test_fillet_radius_edit import geometry

        def native(*args, binding, radius_mm, expected_update_stamp, check_target, consume, result):
            check_target(expected_update_stamp)
            consume()
            stamp = expected_update_stamp + 4
            self.registry.describe.return_value = dict(active=True, update_stamp=stamp)
            source = binding.source_radius_mm
            result.update(ticket_consumed=True, mutation=dict.fromkeys(MUTATION_KEYS, True),
                          document={"update_stamp": stamp},
                          before=dict(definition=dict(edge_count=1, radius_mm=source), geometry=geometry(source)),
                          after=dict(definition=dict(edge_count=1, radius_mm=radius_mm), geometry=geometry(radius_mm)))

        bindings = self.entry.fillet_radius_bindings
        key = PARAMS["feature_id"]
        with patch.object(wiring, "edit_fillet_radius", side_effect=native) as method:
            for index, (source, target) in enumerate(((2, 0.1), (0.1, 0.17321), (0.17321, 0.3), (0.3, 1.5))):
                previous = bindings[key]
                self.assertEqual(previous.source_radius_mm, source)
                params = dict(PARAMS, radius_mm=target)
                if index:
                    near = source + (1e-5 if source < 0.3 else -1e-5)
                    for bad in (params, dict(params, expected_radius_mm=2),
                                dict(params, expected_radius_mm=source, radius_mm=near)):
                        rejected = wiring.set_fillet_radius(self.context, bad, self.finish)
                        self.assertEqual(rejected["error"]["type"], "FilletEditSourceMismatch")
                        self.assertFalse(any(rejected["mutation"].values()))
                        self.assertFalse(previous.consumed)
                        self.assertIs(bindings[key], previous)
                    self.assertEqual(method.call_count, index)
                    params["expected_radius_mm"] = source
                result = wiring.set_fillet_radius(self.context, params, self.finish)
                self.assertTrue(result["ok"], result)
                self.assertTrue(previous.consumed)
                self.assertFalse(bindings[key].consumed)
                self.assertEqual(bindings[key].lease_id, CONTEXT["lease_id"])
                self.assertEqual(bindings[key].source_radius_mm, target)
                self.context.expected_update_stamp = result["document"]["update_stamp"]
            self.context.lease_id = "l-000000000000"
            rejected = wiring.set_fillet_radius(self.context, dict(PARAMS, expected_radius_mm=1.5,
                                                                   radius_mm=0.2), self.finish)
            self.assertEqual(rejected["error"]["type"], "FilletEditSourceMismatch")
            self.assertFalse(any(rejected["mutation"].values()))
            self.assertFalse(bindings[key].consumed)
            self.assertEqual(method.call_count, 4)
            self.assertEqual(self.entry.entities.retire_scope.call_count, 4)

    def test_reopened_binding_cannot_be_reissued_or_renewed(self):
        from test_fillet_radius_edit import geometry
        self.entry.fillet_radius_bindings.clear()
        self.binding.reopened = True
        saved = ("part.SLDPRT", "a" * 64)
        params = dict(PARAMS, expected_radius_mm=2, reopen_sha256=saved[1], references={})

        def native(*a, **k):
            k["check_target"](12)
            k["consume"]()
            k["result"].update(ticket_consumed=True, mutation=dict.fromkeys(MUTATION_KEYS, True),
                               document={"update_stamp": 12},
                               before=dict(definition=dict(edge_count=1, radius_mm=2), geometry=geometry(2)),
                               after=dict(definition=dict(edge_count=1, radius_mm=3), geometry=geometry(3)))

        with patch.object(wiring, "_reopen", return_value=(self.binding, saved)), patch.object(
                wiring, "saved_file", return_value=saved), patch.object(wiring, "edit_fillet_radius", side_effect=native):
            result = wiring.set_fillet_radius(self.context, params, self.finish)
        self.assertTrue(result["ok"], result)
        for args in (PARAMS, params):
            with patch.object(wiring, "edit_fillet_radius") as method:
                self.assertFalse(wiring.set_fillet_radius(self.context, args, self.finish)["ok"])
                method.assert_not_called()
            self.assertTrue(self.entry.fillet_radius_bindings[PARAMS["feature_id"]].consumed)

    def test_reopen_refuses_changed_file_before_selection_access(self):
        self.entry.fillet_radius_bindings.clear()
        self.binding.reopened = True
        saved = ("part.SLDPRT", "a" * 64)
        with patch.object(wiring, "_reopen", return_value=(self.binding, saved)), patch.object(
                wiring, "saved_file", return_value=("different.SLDPRT", saved[1])), patch.object(
                wiring, "edit_fillet_radius", side_effect=lambda *a, **k: k["check_target"](12)):
            result = wiring.set_fillet_radius(self.context, dict(PARAMS, references={}), self.finish)
        self.assertFalse(result["ok"])
        self.assertFalse(any(result["mutation"].values()))
        self.assertFalse(self.entry.fillet_radius_bindings)

    def test_capture_refuses_before_creation_when_source_unavailable(self):
        def create_feature(context, values, action, fields, create):
            return create(binding=object())[0]

        native = Mock()
        with patch.object(wiring, "supported_host", return_value=False):
            result = wiring.create_bound_fillet(self.context, dict(radius_mm=2, include_references=True),
                                                create_feature, native)
        self.assertFalse(result["ok"])
        self.assertFalse(any(result["mutation"].values()))
        native.assert_not_called()

    def test_retirement_failure_does_not_issue_successor(self):
        def native(*a, **k):
            k["consume"]()
            k["result"].update(ticket_consumed=True, mutation=dict.fromkeys(MUTATION_KEYS, True))

        self.entry.entities.retire_scope.side_effect = RuntimeError("retire failed")
        with patch.object(wiring, "edit_fillet_radius", side_effect=native):
            result = wiring.set_fillet_radius(self.context, PARAMS, self.finish)
        self.assertFalse(result["ok"])
        self.assertTrue(self.binding.consumed)
        self.assertIs(self.entry.fillet_radius_bindings[PARAMS["feature_id"]], self.binding)

    def test_real_dispatch_has_stamp_lease_guards_and_no_activation(self):
        with patch.object(wiring, "edit_fillet_radius", side_effect=RuntimeError("native first")) as native:
            self.registry.describe.return_value = dict(active=True, update_stamp=11)
            with self.assertRaises(DocumentUpdateConflict):
                execute_operation(self.app, OPERATION, PARAMS, documents=self.registry, session_id="writer", **CONTEXT)
            native.assert_not_called()
            self.registry.describe.return_value = dict(active=True, update_stamp=12)
            result = execute_operation(self.app, OPERATION, PARAMS, documents=self.registry, session_id="writer", **CONTEXT)
            self.assertFalse(result["ok"])
            self.assertEqual(result["error"]["message"], "native first")
            self.registry.require_lease.assert_called()
            self.registry.temporarily_activate.assert_not_called()

    def test_may_have_changed_retires_entities_and_preserves_first_error(self):
        def native(*a, **k):
            k["result"]["mutation"].update(selection_access_attempted=True, setter_attempted=True, may_have_changed=True)
            k["consume"]()
            k["result"]["ticket_consumed"] = True
            raise RuntimeError("first error")
        self.entry.entities.retire_scope.side_effect = RuntimeError("retire error")
        self.finish.side_effect = RuntimeError("describe error")
        with patch.object(wiring, "edit_fillet_radius", side_effect=native):
            result = wiring.set_fillet_radius(self.context, PARAMS, self.finish)
        self.assertEqual(result["error"]["message"], "first error")
        self.assertEqual([e["stage"] for e in result["cleanup_errors"]], ["describe-document", "retire-entity-scope"])
        self.assertTrue(self.binding.consumed)
        self.entry.entities.retire_scope.assert_called_once()

    def test_immediate_prewrite_callback_requires_active_stamp_identity_and_lease(self):
        def native(*a, **k):
            k["check_target"](12)
            self.registry.describe.return_value = dict(active=True, update_stamp=13)
            k["check_target"](12)
            self.fail("late stale guard should prevent consume")
        with patch.object(wiring, "edit_fillet_radius", side_effect=native):
            result = wiring.set_fillet_radius(self.context, PARAMS, self.finish)
        self.assertEqual(result["error"]["type"], "DocumentUpdateConflict")
        self.assertFalse(self.binding.consumed)

    def test_current_request_alone_can_recheck_consumed_authority(self):
        def native(*a, **k):
            k["consume"]()
            with self.assertRaisesRegex(Exception, "binding changed"):
                k["check_target"](12)
            k["result"]["ticket_consumed"] = True
            k["check_target"](12)
            self.registry.require_lease.return_value = None
            k["check_target"](12)
        with patch.object(wiring, "edit_fillet_radius", side_effect=native):
            result = wiring.set_fillet_radius(self.context, PARAMS, self.finish)
        self.assertEqual(result["error"]["type"], "DocumentLeaseConflict")
        self.assertEqual(self.registry.require_lease.call_count, 2)

    def test_successful_creation_issues_authority_only_from_exact_private_capture(self):
        self.entry.fillet_radius_bindings.clear()
        values = dict(entity_id="e-abc123", radius_mm=2)
        native = Mock(return_value=({"ok": True}, self.feature))
        edge_binding = object()
        def create_entity(ctx, values, action, fields, create):
            result, feature = create(app=ctx.app, document=ctx.entry.document, binding=edge_binding, radius_mm=2)
            self.assertIs(feature, self.feature)
            result["feature"] = {"feature_id": PARAMS["feature_id"]}
            return result
        with ExitStack() as stack:
            stack.enter_context(patch.object(wiring, "supported_host", return_value=True))
            capture = stack.enter_context(patch.object(wiring, "capture_source", return_value=(b"edge", (b"x", b"y"))))
            stack.enter_context(patch.object(wiring, "_state", return_value=({"configuration": "Default"}, None, self.doc)))
            stack.enter_context(patch.object(wiring, "_list_features", return_value=[self.feature]))
            result = wiring.create_bound_fillet(self.context, values, create_entity, native)
            self.assertTrue(result["ok"])
            capture.assert_called_once_with(self.app, self.doc, edge_binding)
            binding = self.entry.fillet_radius_bindings[PARAMS["feature_id"]]
            self.assertIs(binding.feature, self.feature)
            self.assertEqual(binding.support_references, (b"x", b"y"))
            self.assertFalse(binding.consumed)
            self.entry.fillet_radius_bindings.clear()
            capture.side_effect = RuntimeError("source reference unknown")
            result = wiring.create_bound_fillet(self.context, values, create_entity, native)
            self.assertTrue(result["ok"])  # existing creation contract, no authority
            self.assertEqual(self.entry.fillet_radius_bindings, {})
            self.assertEqual(result["warnings"][0]["code"], "fillet-edit-authority-unavailable")


if __name__ == "__main__":
    unittest.main()
