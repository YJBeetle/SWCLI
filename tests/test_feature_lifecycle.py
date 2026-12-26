"""Exercise the real lifecycle handler with simulated SOLIDWORKS dispatch objects."""

from contextlib import redirect_stdout
import io
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli import cli
from swcli.daemon.documents import DocumentEntry, DocumentRegistry
from swcli.daemon.feature_lifecycle import _retire, preserve_worker_error
from swcli.daemon.operations import feature_lifecycle
from swcli.feature_lifecycle import OP, validate_reply
from swcli.hosts import windows_feature_lifecycle as native
from swcli.mcp import DaemonBridge
from swcli.result_schemas import validate_operation_result
from swcli.sdk import Client, ProtocolError
from test_full_circle_routes import CONTEXT, stale_reply


PARAMS = dict(feature_id="f-ab12cd", expected_name="圆角1", expected_type="Fillet", change="delete",
              confirm_delete=True)


def feature(key, kind, name):
    return NS(GetID=key, Name=name, GetTypeName2=kind, IsSuppressed=False, IsRolledBack=False,
              GetFirstSubFeature=None, GetNextFeature=None, GetOwnerFeature=None, GetParents=None,
              GetChildren=None, _oleobj_=object())


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.boss = feature(1, "Boss", "凸台1")
        self.target = feature(2, "Fillet", "圆角1")
        self.boss.GetNextFeature = self.target
        self.target.GetParents = [self.boss]
        self.boss.GetChildren = [self.target]
        self.selected = []
        self.doc = NS(GetType=1, FirstFeature=self.boss, GetUpdateStamp=12, GetSaveFlag=False,
                      ConfigurationManager=NS(ActiveConfiguration=NS(Name="默认")), GetConfigurationCount=1,
                      SketchManager=NS(ActiveSketch=None), IsOpenedReadOnly=False, IsOpenedViewOnly=False,
                      GetEquationMgr=NS(GetCount=0), Extension=NS(HasDesignTable=False),
                      EditRebuild3=Mock(spec=[], return_value=True),
                      SelectionManager=NS(GetSelectedObjectCount2=lambda mark: len(self.selected),
                                          GetSelectedObjectMark=lambda index: 0,
                                          GetSelectedObject6=lambda i, mark: self.selected[i-1]),
                      ClearSelection2=Mock(side_effect=lambda all_: self.selected.clear()))
        self.app = NS(ActiveDoc=self.doc, IsSame=lambda a, b: int(a is b))
        self.target.Select2 = Mock(side_effect=lambda append, mark: self.selected.append(self.target) is None)
        self.doc.Extension.DeleteSelection2 = Mock(side_effect=self.delete)
        self.target.SetSuppression2 = Mock(side_effect=self.suppress)
        self.entry = DocumentEntry(CONTEXT["document_id"], self.doc, entities=Mock())
        self.entry.features[PARAMS["feature_id"]] = self.target
        registry = Mock()
        registry.resolve.return_value = self.entry
        registry.resolve_feature.side_effect = lambda entry, key: entry.features[key]
        registry.describe.side_effect = lambda entry, **kw: dict(
            document_id=entry.document_id, update_stamp=self.doc.GetUpdateStamp, title="零件1",
            type=1, modified=self.doc.GetSaveFlag, path="", active=True, current=True)
        self.ctx = NS(**CONTEXT, app=self.app, entry=self.entry, documents=registry, session_id="writer")
        for mock in (patch.object(native, "_supported_chamfer_host", return_value=True),
                     patch.object(native, "_diagnose_features", return_value=dict(healthy=True, truncated=False)),
                     patch.object(native, "_names", side_effect=lambda name: (name,)),
                     patch("swcli.hosts.windows_full_circle._running_command", return_value=dict(ui_active=False))):
            mock.start()
            self.addCleanup(mock.stop)

    def delete(self, flags):
        self.assertEqual(flags, 0)
        self.boss.GetNextFeature = None
        self.selected.clear()
        self.doc.GetSaveFlag = True
        self.doc.GetUpdateStamp += 1
        return True

    def suppress(self, value, scope, names):
        self.assertEqual((scope, names), (3, ("默认",)))
        self.target.IsSuppressed = value == 0
        self.doc.GetSaveFlag = True
        self.doc.GetUpdateStamp += 1
        return True

    def run_change(self, **kw):
        values = dict(PARAMS, **kw)
        if values["change"] != "delete":
            values.pop("confirm_delete")
        result = feature_lifecycle(self.ctx, values)
        validate_operation_result(OP, result)
        return result

    def test_real_registry_refreshes_wrappers_without_changing_native_document(self):
        class Wrapper:
            def __getattr__(_, member):
                return getattr(self.doc, member)

        self.doc.GetTitle = "零件1"
        self.doc.GetPathName = ""
        wrappers = []

        def enumerate_docs():
            wrappers.append(Wrapper())
            return [wrappers[-1]]

        def unwrap(value):
            return self.doc if isinstance(value, Wrapper) else value

        self.app.IsSame = lambda a, b: int(unwrap(a) is unwrap(b))
        self.app.GetDocuments = enumerate_docs
        registry = self.ctx.documents = DocumentRegistry(self.app)
        entry = self.ctx.entry = registry.register(self.doc)
        self.ctx.document_id = entry.document_id
        self.ctx.lease_id = registry.acquire_lease(entry, session_id=self.ctx.session_id, ttl_seconds=60)["lease_id"]
        key = registry.register_feature(entry, self.target)
        result = self.run_change(change="suppress", feature_id=key)
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(wrappers), 2)
        self.assertIsNot(wrappers[0], wrappers[1])
        self.assertIs(entry.document, wrappers[-1])
        self.target.SetSuppression2.assert_called_once()

    def test_refresh_only_accepts_strict_bidirectional_native_identity(self):
        new = object()

        def refresh(*args, **kwargs):
            self.entry.document = new
            return self.entry

        self.ctx.documents.resolve.side_effect = refresh
        for forward, reverse in ((0, 1), (1, 0), (1, 2), (True, 1), (1, True)):
            with self.subTest(forward=forward, reverse=reverse):
                self.entry.document = self.doc
                self.app.IsSame = lambda a, b: forward if a is self.doc else reverse
                result = self.run_change(change="suppress")
                self.assertFalse(result["mutation"]["attempted"])
                self.assertIn("document identity", result["error"]["message"])
        self.target.SetSuppression2.assert_not_called()

    def test_entry_and_feature_swaps_are_distinguished_even_with_same_name_and_id(self):
        registry = self.ctx.documents
        registry.resolve.return_value = DocumentEntry(self.entry.document_id, self.doc)
        self.assertIn("registry entry", self.run_change()["error"]["message"])
        registry.resolve.return_value = self.entry
        registry.resolve_feature.side_effect = [self.target, self.target, feature(2, "Fillet", "圆角1")]
        result = self.run_change(change="suppress")
        self.assertIn("registered feature binding", result["error"]["message"])
        self.assertFalse(result["mutation"]["attempted"])
        self.target.SetSuppression2.assert_not_called()

    def test_delete_retires_and_correlates(self):
        result = self.run_change()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["after_state"], "deleted")
        self.assertEqual(result["parent_names"], ["凸台1"])
        self.assertFalse(self.entry.features)
        self.entry.entities.retire_scope.assert_called_once()
        self.doc.Extension.DeleteSelection2.assert_called_once_with(0)
        request = dict(**CONTEXT, request_id="req", session_id="writer", parameters=PARAMS)
        reply = dict(api_version="swcli/v1", request_id="req", success=True, result=result, duration_ms=1)
        validate_reply(OP, reply, request)
        for key, value in (("expected_name", "other"), ("feature_id", "f-abc123"), ("expected_type", "Cut")):
            with self.assertRaises(ValueError):
                validate_reply(OP, reply, dict(request, parameters=dict(PARAMS, **{key:value})))
        self.assertFalse(self.run_change()["ok"])
        self.doc.Extension.DeleteSelection2.assert_called_once()

    def test_sdk_rejects_nonpart_stale_or_unknown_success_and_keeps_raw_mutation(self):
        result = self.run_change()
        client = Client(session_id=self.ctx.session_id)
        for field, value in (("type", 2), ("type", True), ("update_stamp", 11), ("update_stamp", 12),
                             ("update_stamp", None), ("update_stamp", 13.0), ("update_stamp", True)):
            with self.subTest(field=field, value=value):
                forged = dict(result, document=dict(result["document"], **{field: value}))
                reply = dict(api_version="swcli/v1", request_id="req", success=True, result=forged, duration_ms=1)
                with patch("swcli.sdk.client.call_daemon", return_value=reply) as wire:
                    with self.assertRaises(ProtocolError) as caught:
                        client.execute(OP, PARAMS, **CONTEXT, request_id="req").require_result()
                    wire.assert_called_once()
                self.assertTrue(caught.exception.outcome_unknown)
                self.assertTrue(caught.exception.raw["result"]["mutation"]["may_have_changed"])

    def test_backward_stamp_after_rebuild_preserves_write_boundary(self):
        self.doc.EditRebuild3.side_effect = lambda: setattr(self.doc, "GetUpdateStamp", 11) is None
        result = self.run_change()
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.assertEqual(result["document"]["update_stamp"], 11)
        self.assertIn("did not advance", result["error"]["message"])

    def test_unknown_stamp_after_rebuild_preserves_write_boundary(self):
        self.doc.EditRebuild3.side_effect = lambda: setattr(self.doc, "GetUpdateStamp", None) is None
        result = self.run_change()
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.assertIsNone(result["document"]["update_stamp"])

    def test_post_rebuild_type_change_preserves_write_boundary(self):
        self.doc.EditRebuild3.side_effect = lambda: setattr(self.doc, "GetType", 2) is None
        result = self.run_change()
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.assertIn("part required", result["error"]["message"])

    def test_bad_final_descriptor_preserves_write_boundary(self):
        describe = self.ctx.documents.describe.side_effect

        def read(*args, **kwargs):
            return dict(describe(*args, **kwargs), type=2 if self.doc.GetSaveFlag else 1)

        self.ctx.documents.describe.side_effect = read
        result = self.run_change()
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.assertEqual(result["document"]["type"], 2)

    def test_suppress(self):
        result = self.run_change(change="suppress")
        self.assertTrue(result["ok"], result)
        self.target.SetSuppression2.assert_called_once_with(0, 3, ("默认",))
        self.target.Select2.assert_not_called()

    def test_unsuppress(self):
        self.target.IsSuppressed = True
        result = self.run_change(change="unsuppress")
        self.assertTrue(result["ok"], result)
        self.target.SetSuppression2.assert_called_once_with(1, 3, ("默认",))

    def test_dependency_absorbed_and_unknown_identity_rejected_before_select(self):
        self.target.GetChildren = [self.boss]
        self.assertEqual(self.run_change()["dependent_names"], ["凸台1"])
        self.target.GetChildren = None
        self.target.GetFirstSubFeature = feature(3, "ProfileFeature", "草图1")
        self.target.GetFirstSubFeature.GetNextSubFeature = None
        self.assertFalse(self.run_change()["ok"])
        self.target.GetFirstSubFeature = None
        self.entry.features[PARAMS["feature_id"]] = feature(2, "Fillet", "圆角1")
        self.assertFalse(self.run_change()["ok"])
        self.target.Select2.assert_not_called()

    def test_wrong_name_configuration_stamp_edit_or_user_selection(self):
        self.assertFalse(self.run_change(expected_name="其他")["ok"])
        self.assertFalse(self.run_change(expected_type="Boss")["ok"])
        self.assertFalse(self.run_change(change="unsuppress")["ok"])
        for obj, key, value in ((self.doc, "GetConfigurationCount", 2), (self.doc, "IsOpenedReadOnly", True),
                                (self.doc, "GetUpdateStamp", 13), (self.doc.SketchManager, "ActiveSketch", object()),
                                (self.target, "IsRolledBack", True), (self.doc.GetEquationMgr, "GetCount", 1)):
            with patch.object(obj, key, value):
                self.assertFalse(self.run_change()["ok"])
        self.selected.append(self.boss)
        self.assertFalse(self.run_change()["ok"])
        self.target.Select2.assert_not_called()
        self.doc.ClearSelection2.assert_not_called()

    def test_foreign_selection_preserved(self):
        self.target.Select2.side_effect = lambda *args: self.selected.append(self.boss) is None
        result = self.run_change()
        self.assertFalse(result["mutation"]["attempted"])
        self.assertTrue(result["cleanup_errors"])
        self.doc.ClearSelection2.assert_not_called()
        self.doc.Extension.DeleteSelection2.assert_not_called()

    def test_expired_lease_after_selection(self):
        self.ctx.documents.require_lease.side_effect = [object(), object(), None]
        result = self.run_change()
        self.assertFalse(result["mutation"]["attempted"])
        self.doc.ClearSelection2.assert_called_once()
        self.doc.Extension.DeleteSelection2.assert_not_called()

    def test_uncertain_result_retires_ids_and_preserves_first_error(self):
        self.doc.Extension.DeleteSelection2.side_effect = RuntimeError("unknown deletion")
        self.doc.ClearSelection2.side_effect = RuntimeError("selection release")
        result = self.run_change()
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["message"], "unknown deletion")
        self.assertTrue(result["cleanup_errors"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertTrue(result["mutation"]["ids_retired"])
        self.entry.entities.retire_scope.assert_called_once()

    def test_unexpected_collateral_change(self):
        self.doc.EditRebuild3.side_effect = lambda: setattr(self.boss, "IsSuppressed", True) is None
        result = self.run_change()
        self.assertTrue(result["mutation"]["native_succeeded"])
        self.assertFalse(result["ok"])

    def test_retired_sketch_and_dimension_tokens_cannot_reappear(self):
        registry = DocumentRegistry(self.app)
        registry._entries[self.entry.document_id] = self.entry
        with patch("swcli.daemon.documents.secrets.choice", side_effect=list("aaaaaabbbbbb")):
            old = registry.register_sketch(self.entry, feature(9, "ProfileFeature", "草图1"))
            dimension = registry.register_dimension(self.entry, old, object())
        _retire(self.entry)
        with patch("swcli.daemon.documents.secrets.choice", side_effect=list("aaaaaaccccccbbbbbbdddddd")):
            new = registry.register_sketch(self.entry, feature(9, "ProfileFeature", "草图1"))
            current = registry.register_dimension(self.entry, new, object())
        self.assertNotEqual(old, new)
        self.assertNotEqual(dimension, current)

    def test_finalization_failure_keeps_boundary_with_bad_descriptor(self):
        result = self.run_change()
        result["document"]["update_stamp"] = "invalid"
        response = {}
        preserve_worker_error(response, dict(parameters=PARAMS), result, RuntimeError("postflight"))
        partial = response["result"]
        validate_operation_result(OP, partial)
        self.assertFalse(partial["ok"])
        self.assertTrue(partial["mutation"]["ids_retired"])
        self.assertEqual(partial["cleanup_errors"][0]["stage"], "worker")

    def test_routes(self):
        args = ["--request-id", "req", "feature", "lifecycle", "f-ab12cd", "--change", "delete",
                "--expected-name", "圆角1", "--expected-type", "Fillet", "--confirm-delete",
                "--document", CONTEXT["document_id"], "--if-update-stamp", "12",
                "--lease", CONTEXT["lease_id"], "--json"]
        with patch("swcli.cli.call_daemon", side_effect=stale_reply) as wire, redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(args), 1)
            self.assertEqual(wire.call_args.args, (OP, PARAMS))
        with patch("swcli.sdk.client.call_daemon", side_effect=stale_reply) as wire:
            self.assertFalse(Client().feature.lifecycle(**PARAMS, **CONTEXT, request_id="req").ok)
            self.assertEqual(wire.call_args.args, (OP, PARAMS))
        with patch("swcli.mcp.call_daemon", side_effect=stale_reply) as wire:
            DaemonBridge().call("execute", dict(operation=OP, parameters=PARAMS, request_id="req", **CONTEXT))
            self.assertEqual(wire.call_args.args, (OP, PARAMS))
        for mismatch in (dict(change="suppress"), dict(confirm_delete=False), dict(document_id="active")):
            with self.assertRaises(ValueError):
                Client().feature.lifecycle(**{**PARAMS, **CONTEXT, **mismatch})
