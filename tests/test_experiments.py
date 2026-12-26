"""Exercise live snapshot and explicit replay with separate native-shaped documents."""
from dataclasses import replace
import io
import os
import json
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, call, patch

from swcli import experiments as contract
from swcli.cli import build_parser, _typed_operation
from swcli.daemon.operations import OperationContext
from swcli.hosts import windows_experiments as host
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.sdk import Client
from tests.save_as_fixture import com_arguments

IDS = dict(document_id="d-abcdef", expected_update_stamp=7, lease_id="l-123456789abc")
PLAN = dict(configuration="默认", configurations=["默认", "Control"], source_modified=True,
            scope="active-configuration", feature=dict(name="圆角1", kind="Fillet",
            expected_suppressed=False, suppress=True))
LENGTH = dict({k: v for k, v in PLAN.items() if k != "feature"},
              dimension=dict(name="圆角1", kind="Fillet", parameter="Radius", expected_mm=2, value_mm=3))
VARIABLES = dict(configuration="默认", configurations=["默认", "Control"], source_modified=True,
                 scope="all-configurations", changes=[dict(name="depth", expected='"depth"=10', value=12)])


def part(path="", dirty=True):
    configs = {name: Obj(Name=name, GetID=i, GetParent=None, IsDerived=False)
               for i, name in enumerate(PLAN["configurations"])}
    obj = Obj(Visible=False, GetType=1, GetPathName=path, GetTitle=Path(path).name or "零件1", GetUpdateStamp=7,
              GetSaveFlag=dirty, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
              SelectionManager=Obj(GetSelectedObjectCount2=lambda _: 0), SketchManager=Obj(ActiveSketch=None),
              GetConfigurationCount=2, GetConfigurationNames=list(configs), GetConfigurationByName=configs.get,
              ConfigurationManager=Obj(ActiveConfiguration=configs["默认"]), Extension=Obj(_FlagAsMethod=Mock(), NeedsRebuild2=0),
              ForceRebuild3=Mock(return_value=True))
    feature = obj.Extension.feature = Obj(Name="圆角1", GetID=13, GetTypeName2="Fillet", IsRolledBack=False,
                                        statuses=dict.fromkeys(configs, False), _FlagAsMethod=Mock())
    feature.IsSuppressed2 = lambda mode, name: [feature.statuses[name]]

    def set_status(action, mode, name):
        assert mode == 3 and name == "默认"
        obj.GetUpdateStamp += 1
        obj.GetSaveFlag = True
        feature.statuses[name] = action == 0
        return True

    feature.SetSuppression2 = Mock(side_effect=set_status)
    return obj


def diagnostic(*, app, document, parametric):
    row = dict(name="圆角1", kind="Fillet", suppressed=document.Extension.feature.statuses["默认"])
    return dict(ok=True, diagnostics=dict(healthy=True, truncated=False, issues=[], issue_count=0, scanned_feature_count=1), needs_rebuild=0,
                parametric=dict(scope="tree_end", equations=[], features=[row], configuration="默认"))


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.doc = part()
        self.policy = True

        def set_policy(value, kind):
            self.assertEqual(kind, 1)
            self.policy = value

        self.app = Obj(GetDocumentCount=1, ActiveDoc=self.doc, Visible=False, GetProcessID=1234, RevisionNumber="33.5.0",
                       UserControl=True, UserControlBackground=True, GetDocumentVisible=lambda kind: self.policy,
                       ActivateDoc3=Mock(), DocumentVisible=Mock(side_effect=set_policy), IsSame=lambda a,b: int(a is b))
        self.activation = Mock()
        self.app._oleobj_ = Obj(QueryInterface=Mock(return_value=Obj(InvokeTypes=self.activation)))
        self.app.GetDocuments = lambda: [self.doc] if self.app.GetDocumentCount == 1 else [self.doc, self.copy]
        self.entry = Obj(document_id=IDS["document_id"], document=self.doc)
        self.docs = Mock(experiment=None, experiment_owner=(self.app, 1234), experiment_restore_failed=False)
        self.docs._clock.return_value = 10
        self.docs.resolve.side_effect = lambda key, **kw: self.entry if key == IDS["document_id"] else self.trial
        self.docs.acquire_lease.return_value = {"lease_id":"copy"}
        self.ctx = OperationContext(self.app, contract.PREVIEW, self.docs, "test", entry=self.entry, **IDS)
        self.apply_ctx = replace(self.ctx, operation=contract.APPLY)

        def save(path, version, options, data, advanced, errors, warnings):
            self.assertEqual(options, 3)
            Path(path).write_bytes(b"in memory")
            errors.value = warnings.value = 0
            return True

        def opened(path, **kwargs):
            self.assertEqual(Path(path).read_bytes(), b"in memory")
            self.app.GetDocumentCount = 2
            self.copy = self.app.ActiveDoc = part(path, dirty=False)
            self.trial = Obj(document=self.copy, document_id="d-123456")
            return dict(ok=True, api_errors=0, api_warnings=0, document=dict(update_stamp=7, modified=False),
                        open_mode=dict(actual="resolved",
                        actual_read_only=False, view_only=False, matches_request=True)), self.copy

        def close(title):
            self.assertEqual(title, self.copy.GetTitle)
            self.app.GetDocumentCount = 1
            self.app.ActiveDoc = self.doc

        self.doc.Extension.SaveAs3 = Mock(side_effect=save)
        self.app.CloseDoc = Mock(side_effect=close)
        self.docs.register.side_effect = lambda doc: self.trial
        self.patch("tempfile", mkdtemp=lambda **kw: mkdtemp(dir=self.root, **kw))
        self.cwd = str(self.root)

        def dispatch(app, value=None):
            if value is None:
                return self.cwd
            self.cwd = value
            return True

        from swcli.hosts.windows_experiment_directory import _dispatch
        self.actual_dispatch = _dispatch
        cad_directory = patch("swcli.hosts.windows_experiment_directory._dispatch", side_effect=dispatch)
        self.addCleanup(cad_directory.stop)
        self.cwd_call = cad_directory.start()
        owned = patch("swcli.hosts.windows_experiment_ownership.owned_open_host", return_value=True)
        self.addCleanup(owned.stop)
        self.owned = owned.start()
        self.patch("_running_command", return_value={"ui_active":False})
        self.patch("_name_array", side_effect=lambda name:name)
        self.patch("_list_features", side_effect=lambda app, doc:[doc.Extension.feature])
        self.patch("capture_verified_reference", return_value=b"native")
        self.resolve = self.patch("resolve_verified_reference", side_effect=lambda ext, ref:ext.feature)
        self.patch("_standalone", return_value=[])
        self.patch("diagnose_active_windows_document", side_effect=diagnostic)
        self.open = self.patch("open_windows_document_with_handle", side_effect=opened)
        self.patch("_check_volume", side_effect=lambda doc, volume: volume)
        self.compare = self.patch("compare", side_effect=[
            dict(ok=True, added_mm3=0, removed_mm3=0, net_mm3=0, intersection_mm3=10),
            dict(ok=True, added_mm3=2, removed_mm3=0, net_mm3=2, intersection_mm3=10)])

    def patch(self, name, **kwargs):
        p = patch.object(host, name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def preview(self, plan=PLAN, prepare=True):
        with com_arguments():
            import pythoncom
            pythoncom.MakeIID = str
            pythoncom.IID_IDispatch = "IDispatch"
            pythoncom.VT_BSTR, pythoncom.VT_BOOL, pythoncom.DISPATCH_METHOD = 8, 11, 1
            return host.preview(self.ctx, dict(plan, prepare_apply=prepare))

    def prepare(self, plan=PLAN):
        result = self.preview(plan)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["discarded"] and result["source_unchanged"])
        self.assertEqual(result["net_mm3"], 2)
        self.doc.Extension.feature.SetSuppression2.assert_not_called()
        return dict(plan, preview_id=result["preview_id"])

    def test_cad_cwd_restored_only_after_verified_close(self):
        from swcli.hosts.native_trace import trace_native_request
        stream = io.StringIO()
        self.drift_on_open(lambda copy: setattr(self, "cwd", str(Path(copy.GetPathName).parent)))
        original = self.cwd_call.side_effect

        def verify(app, value=None):
            if value is not None:
                self.app.CloseDoc.assert_called_once()
                self.assertIs(self.app.ActiveDoc, self.doc)
                self.assertTrue(Path(self.copy.GetPathName).is_file())
            return original(app, value)

        self.cwd_call.side_effect = verify
        with patch.dict(os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), patch("sys.stderr", stream), \
                trace_native_request("trial", contract.PREVIEW):
            self.prepare()
        self.assertEqual(self.cwd, str(self.root))
        self.assertEqual([c.args[1] for c in self.cwd_call.call_args_list if len(c.args) > 1], [str(self.root)])
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertNotIn(str(self.root), stream.getvalue())
        values = {r["call"]: r["value"] for r in map(json.loads, stream.getvalue().splitlines())
                  if r["phase"] == "end" and r["stage"] == "experiment-ownership"}
        self.assertIs(values["cwd.afterOpen.cadSnapshot"], True)
        self.assertIs(values["cwd.afterClose.workerUnchanged"], True)
        self.assertIs(values["cwd.readback.cadOriginal"], True)

    def test_cad_cwd_stable_no_setter(self):
        self.prepare()
        self.assertTrue(all(len(c.args) == 1 for c in self.cwd_call.call_args_list))

    def test_foreign_cwd_no_restore_and_no_edit(self):
        self.drift_on_open(lambda copy: setattr(self, "cwd", str(self.root.parent)))
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertTrue(self.docs.experiment_restore_failed)
        self.assertTrue(all(len(c.args) == 1 for c in self.cwd_call.call_args_list))

    def test_failed_cwd_readback_refuses_ticket(self):
        self.drift_on_open(lambda copy: setattr(self, "cwd", str(Path(copy.GetPathName).parent)))
        self.cwd_call.side_effect = lambda app, value=None: self.cwd if value is None else True
        result = self.preview()
        self.assertFalse(result["ok"] or result["discarded"])
        self.assertTrue(self.docs.experiment_restore_failed)
        self.assertTrue(Path(self.copy.GetPathName).exists())
        self.assertNotIn("preview_id", result)

    def test_cwd_restore_false_even_if_readback_matches(self):
        self.drift_on_open(lambda copy: setattr(self, "cwd", str(Path(copy.GetPathName).parent)))
        original = self.cwd_call.side_effect

        def decline(app, value=None):
            raw = original(app, value)
            return raw if value is None else False

        self.cwd_call.side_effect = decline
        result = self.preview()
        self.assertFalse(result["ok"])
        self.assertEqual(self.cwd, str(self.root))
        self.assertTrue(self.docs.experiment_restore_failed)
        self.assertNotIn("preview_id", result)

    def test_no_restore_on_source_takeover(self):
        self.drift_on_open(lambda copy: setattr(self, "cwd", str(Path(copy.GetPathName).parent)))
        close = self.app.CloseDoc.side_effect

        def takeover(title):
            close(title)
            self.doc.Visible = True

        self.app.CloseDoc.side_effect = takeover
        result = self.preview()
        self.assertFalse(result["ok"] or result["discarded"])
        self.assertTrue(all(len(c.args) == 1 for c in self.cwd_call.call_args_list))

    def test_unknown_child_kept_without_token(self):
        def extra(copy):
            Path(copy.GetPathName).with_name("extra").write_bytes(b"foreign")

        self.drift_on_open(extra)
        result = self.preview()
        self.assertFalse(result["ok"])
        self.assertTrue(result["discarded"])
        self.assertEqual(Path(self.copy.GetPathName).with_name("extra").read_bytes(), b"foreign")
        self.assertNotIn("preview_id", result)

    def test_locked_directory_keeps_first_error_private(self):
        fault = PermissionError(13, "locked", str(self.root))
        fault.winerror = 32
        with patch.object(Path, "rmdir", side_effect=fault) as remove:
            result = self.preview()
        remove.assert_called_once()
        self.assertFalse(result["ok"])
        self.assertTrue(result["discarded"])
        self.assertIn("WinError 32", result["cleanup_errors"][0])
        self.assertNotIn(str(self.root), str(result))
        self.assertNotIn("preview_id", result)

    def test_directory_dispatch_uses_installed_tlb(self):
        with com_arguments():
            import pythoncom
            pythoncom.MakeIID = str
            pythoncom.IID_IDispatch = "IDispatch"
            pythoncom.DISPATCH_METHOD = 1
            self.actual_dispatch(self.app)
            self.actual_dispatch(self.app, self.cwd)
            self.assertEqual(self.activation.call_args_list, [
                call(86, 0, 1, (8, 0), ()), call(87, 0, 1, (11, 0), ((8, 1),), self.cwd)])

    def test_worker_cwd_change_never_calls_chdir(self):
        from swcli.hosts.windows_experiment_directory import TrialDirectory
        area = TrialDirectory(self.app)
        area.bind_root(Path(mkdtemp(dir=self.root)))
        with patch.object(Path, "cwd", return_value=area.root), patch("os.chdir") as change:
            with self.assertRaisesRegex(ValueError, "worker working directory changed"):
                area.observe("afterSaveCopy", transition=True)
            change.assert_not_called()
        self.assertTrue(area.uncertain)

    def test_directory_link_not_followed(self):
        from swcli.hosts.windows_experiment_directory import TrialDirectory
        area = TrialDirectory(self.app)
        root = self.root / "sandbox"
        root.mkdir()
        area.bind_root(root)
        original = self.root / "original"
        root.rename(original)
        try:
            root.symlink_to(original, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"directory symlinks unavailable ({exc.errno})")
        with self.assertRaisesRegex(ValueError, "directory identity unavailable"):
            area.remove_empty()
        self.assertTrue(root.is_symlink())
        self.assertTrue(original.is_dir())

    def test_directory_swap_blocks_cleanup(self):
        from swcli.hosts.windows_experiment_directory import TrialDirectory
        area = TrialDirectory(self.app)
        root = self.root / "sandbox"
        root.mkdir()
        area.bind_root(root)
        root.rename(self.root / "old")
        root.mkdir()
        with self.assertRaisesRegex(ValueError, "replaced"):
            area.remove_empty()
        self.assertTrue(root.exists())

    def test_unsaved_two_configurations_and_explicit_application(self):
        plan = self.prepare()
        self.assertEqual(list(self.root.iterdir()), [])
        self.copy.Extension.feature.SetSuppression2.assert_called_once_with(0,3,"默认")
        self.assertEqual(self.doc.GetPathName, "")
        result = host.apply(self.apply_ctx, plan)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.doc.Extension.feature.statuses, {"默认":True, "Control":False})
        self.assertFalse(host.apply(self.apply_ctx, plan)["attempted"])
        self.doc.Extension.feature.SetSuppression2.assert_called_once()
        self.doc.Extension.SaveAs3.assert_called_once()

    def drift_on_open(self, change):
        original = self.open.side_effect

        def opened(*args, **kwargs):
            result, copy = original(*args, **kwargs)
            change(copy)
            return result, copy
        self.open.side_effect = opened

    def assert_refused_pair(self, result):
        self.assertFalse(result["ok"] or result["copy_attempted"] or result["discarded"])
        self.assertTrue(result["cleanup_errors"])
        self.assertNotIn("preview_id", result)
        self.assertTrue(Path(self.copy.GetPathName).is_file())
        self.app.CloseDoc.assert_not_called()
        self.copy.Extension.feature.SetSuppression2.assert_not_called()
        self.doc.Extension.feature.SetSuppression2.assert_not_called()

    def test_visible_after_open_is_observed_without_hiding_or_closing(self):
        from swcli.hosts.native_trace import trace_native_request
        stream = io.StringIO()
        def expose(copy):
            self.app.Visible = self.doc.Visible = copy.Visible = True
        self.drift_on_open(expose)
        with patch.dict(os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), patch("sys.stderr", stream), \
                trace_native_request("trial", contract.PREVIEW):
            result = self.preview()
        self.assert_refused_pair(result)
        self.assertIn("Visible is true", result["error"]["message"])
        self.assertTrue(self.app.Visible)
        events = [json.loads(line) for line in stream.getvalue().splitlines()]
        rows = {r["call"]: r["value"] for r in events
                if r["stage"] == "experiment-ownership" and r["phase"] == "end"}
        self.assertIs(rows["beforeOpen.Visible"], False)
        self.assertIs(rows["afterOpen.Visible"], True)
        self.assertIs(rows["afterOpen.GetDocumentVisible"], False)
        self.assertIs(rows["restore.GetDocumentVisible"], True)
        self.assertIs(rows["afterOpen.UserControl"], True)
        self.assertIs(rows["afterOpen.UserControlBackground"], True)
        self.assertIs(rows["afterOpen.sourceVisible"], True)
        self.assertIs(rows["afterOpen.copyVisible"], True)
        self.assertEqual(rows["afterOpen.sourceCopy.reverse"], 0)
        self.assertEqual(rows["afterOpen.activeCopy.forward"], 1)
        self.assertNotIn(str(self.root), stream.getvalue())

    def test_registry_keeps_the_original_binding_through_preview(self):
        from swcli.daemon.documents import DocumentRegistry
        from swcli.daemon.operations import document_preview_experiment
        docs = DocumentRegistry(self.app)
        docs.experiment_owner = (self.app, 1234)
        self.app.GetDocuments = lambda: [self.doc] if self.app.GetDocumentCount == 1 else [self.copy, self.doc]
        self.app.UserControl = True  # Background instances can retain both flags.
        entry = docs.register(self.doc)
        lease = docs.acquire_lease(entry, session_id="test", ttl_seconds=60)
        ctx = replace(self.ctx, documents=docs, entry=entry, document_id=entry.document_id,
                      lease_id=lease["lease_id"])
        with com_arguments():
            result = document_preview_experiment(ctx, PLAN)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["document"]["document_id"], ctx.document_id)
        self.assertIs(docs.resolve(ctx.document_id, session_id="test").document, self.doc)
        self.assertIs(self.app.ActiveDoc, self.doc)

    def test_non_boolean_visible_after_open(self):
        self.drift_on_open(lambda copy: setattr(self.app, "Visible", 0))
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertIn("unreadable Visible", result["error"]["message"])

    def test_document_visibility_policy_changed_after_open(self):
        self.drift_on_open(lambda copy: setattr(self.app, "GetDocumentVisible", lambda kind: True))
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertIn("GetDocumentVisible", result["error"]["message"])

    def test_policy_is_scoped_to_single_open_then_restored_before_trial(self):
        states = []

        def during_open(copy):
            states.append(self.policy)
            setter = copy.Extension.feature.SetSuppression2.side_effect

            def observe(*args):
                states.append(self.policy)
                return setter(*args)
            copy.Extension.feature.SetSuppression2.side_effect = observe

        self.drift_on_open(during_open)
        plan = self.prepare()
        self.assertEqual(states, [False, True])
        self.activation.assert_not_called()
        self.assertTrue(host.apply(self.apply_ctx, plan)["ok"])
        self.assertEqual(self.app.DocumentVisible.call_args_list, [call(False, 1), call(True, 1)])
        self.open.assert_called_once()

    def test_already_hidden_policy_has_no_setter(self):
        self.policy = False
        self.prepare()
        self.assertFalse(self.policy)
        self.app.DocumentVisible.assert_not_called()

    def test_refuse_visible_document_or_unbound_worker(self):
        for obj, field, value in ((self.doc, "Visible", True), (self.app, "GetProcessID", 4000),
                                  (self.docs, "experiment_owner", None), (self.docs, "experiment_restore_failed", True)):
            with self.subTest(field=field), patch.object(obj, field, value):
                result = self.preview()
                self.assertFalse(result["save_attempted"] or result["ok"])
        self.app.DocumentVisible.assert_not_called()
        self.open.assert_not_called()

    def test_unknown_document_before_mask(self):
        self.app.GetDocuments = [part()]
        result = self.preview()
        self.assertIn("unexpected document", result["error"]["message"])
        self.app.DocumentVisible.assert_not_called()
        self.open.assert_not_called()

    def test_refuse_if_the_policy_setter_does_not_take_effect(self):
        self.app.DocumentVisible.side_effect = None
        self.app.DocumentVisible.return_value = None
        result = self.preview()
        self.assertFalse(result["ok"] or result["copy_attempted"])
        self.assertIn("GetDocumentVisible", result["error"]["message"])
        self.assertTrue(self.policy)
        self.open.assert_not_called()

    def test_setter_throws_after_changing_policy(self):
        def change(value, kind):
            self.policy = value
            if not value:
                raise RuntimeError("unknown mask outcome")
        self.app.DocumentVisible.side_effect = change
        result = self.preview()
        self.assertEqual(result["error"]["message"], "unknown mask outcome")
        self.assertTrue(self.policy)
        self.assertFalse(self.docs.experiment_restore_failed)
        self.assertEqual(self.app.DocumentVisible.call_args_list, [call(False, 1), call(True, 1)])
        self.open.assert_not_called()

    def inactive(self, effect=None, *, status=0):
        self.drift_on_open(lambda copy: setattr(self.app, "ActiveDoc", self.doc))

        def activate(dispid, locale, method, returns, signature, name, preferences, option, initial):
            self.assertEqual((dispid, locale, method, returns), (306, 0, 1, (9, 0)))
            self.assertEqual(signature, ((8, 1), (11, 1), (3, 1), (0x4003, 3)))
            self.assertEqual(name, Path(self.copy.GetPathName).name)
            self.assertIs(preferences, False)
            self.assertEqual(option, 1)
            self.assertIs(type(initial), int)
            self.assertEqual(initial, -2147483648)
            self.assertFalse(self.policy)
            self.assertIs(self.app.ActiveDoc, self.doc)
            self.app.ActiveDoc = self.copy
            return (effect() if effect else self.copy), status

        self.activation.side_effect = activate

    def test_activate_once_without_rebuild_while_new_parts_hidden(self):
        self.inactive()
        self.prepare()
        self.activation.assert_called_once()
        self.app._oleobj_.QueryInterface.assert_called_once_with(
            "{83A33D22-27C5-11CE-BFD4-00400513BB57}", "IDispatch")
        self.app.ActivateDoc3.assert_not_called()
        self.app.CloseDoc.assert_called_once_with(self.copy.GetTitle)
        self.copy.Extension.feature.SetSuppression2.assert_called_once()
        self.copy.ForceRebuild3.assert_called_once_with(False)
        self.doc.ForceRebuild3.assert_not_called()
        self.assertIs(self.app.ActiveDoc, self.doc)
        self.assertTrue(self.policy)

    def test_activation_evidence_checks_both_stamps_and_identities(self):
        from swcli.hosts.native_trace import trace_native_request
        self.inactive()
        stream = io.StringIO()
        with patch.dict(os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), patch("sys.stderr", stream), \
                trace_native_request("trial", contract.PREVIEW):
            self.prepare()
        events = [json.loads(line) for line in stream.getvalue().splitlines()]
        rows = {r["call"]: r["value"] for r in events
                if r["stage"] == "experiment-ownership" and r["phase"] == "end"}
        self.assertEqual(rows["activate.status"], 0)
        for phase in ("beforeActivate", "afterActivate"):
            for doc in ("source", "copy"):
                self.assertEqual(rows[phase + "." + doc + ".updateStamp"], 7)
                self.assertEqual(rows[phase + "." + doc + ".needsRebuild"], 0)
        for direction in ("forward", "reverse"):
            self.assertEqual(rows["beforeActivate.activeSource." + direction], 1)
            self.assertEqual(rows["afterActivate.activeCopy." + direction], 1)
            self.assertEqual(rows["activate.copy." + direction], 1)
            self.assertEqual(rows["activate.source." + direction], 0)
        self.assertIs(rows["restore.GetDocumentVisible"], True)
        self.assertNotIn(str(self.root), stream.getvalue())

    def test_activation_rejects_unknown_copy_before_attempt(self):
        self.inactive()
        self.drift_on_open(lambda copy: setattr(copy, "GetUpdateStamp", 9))
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertIn("copy stamp changed", result["error"]["message"])
        self.activation.assert_not_called()

    def test_activation_rejects_file_replacement(self):
        self.inactive()
        self.drift_on_open(lambda copy: Path(copy.GetPathName).write_bytes(b"replaced"))
        result = self.preview()
        self.assert_refused_pair(result)
        self.activation.assert_not_called()

    def test_hidden_open_activation_must_make_the_exact_copy_active(self):
        def unchanged():
            self.app.ActiveDoc = self.doc
            return self.copy
        self.inactive(unchanged)
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertIn("snapshot not active", result["error"]["message"])
        self.assertTrue(self.policy)
        self.assertIs(self.app.ActiveDoc, self.doc)
        self.open.assert_called_once()
        self.activation.assert_called_once()

    def test_bad_status_and_rebuild_warning_fail(self):
        for status in (None, False, 0.0, "0", -2147483647, 1, 2, 2147483647):
            with self.subTest(status=status):
                case = ExperimentTests()
                case.setUp()
                self.addCleanup(case.doCleanups)
                case.inactive(status=status)
                result = case.preview()
                case.assert_refused_pair(result)
                self.assertIn("status", result["error"]["message"])
                self.assertTrue(case.policy)
                case.activation.assert_called_once()
                case.copy.ForceRebuild3.assert_not_called()

    def test_typed_activation_rejects_missing_or_malformed_tuple(self):
        for reply in (None, True, (), (None,), (None, 0), [self.doc, 0], (self.doc, 0, 0), ("doc", 0)):
            with self.subTest(reply=reply):
                case = ExperimentTests()
                case.setUp()
                self.addCleanup(case.doCleanups)
                case.inactive()
                case.activation.side_effect = None
                case.activation.return_value = reply
                case.assert_refused_pair(case.preview())
                case.activation.assert_called_once()
                case.app.ActivateDoc3.assert_not_called()
                self.assertTrue(case.policy)

    def test_unwritten_status_captures_hidden_active_copy_without_edit(self):
        from swcli.hosts.native_trace import trace_native_request
        self.app.RevisionNumber = "33.5.1"
        self.inactive(status=-2147483648)
        stream = io.StringIO()
        with patch.dict(os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), patch("sys.stderr", stream), \
                trace_native_request("trial", contract.PREVIEW):
            result = self.preview()
        self.assert_refused_pair(result)
        events = [json.loads(line) for line in stream.getvalue().splitlines()]
        rows = {r["call"]: r["value"] for r in events
                if r["stage"] == "experiment-ownership" and r["phase"] == "end"}
        self.assertEqual(rows["activate.arity"], 2)
        self.assertEqual(rows["activate.status"], -2147483648)
        self.assertEqual(rows["activationFailure.activeCopy.forward"], 1)
        self.assertEqual(rows["activationFailure.activeSource.reverse"], 0)
        for name in ("Visible", "sourceVisible", "copyVisible"):
            self.assertIs(rows["activationFailure." + name], False)
        self.assertIs(rows["restore.GetDocumentVisible"], True)
        self.app.ActivateDoc3.assert_not_called()

    def test_unwritten_status_transports(self):
        self.inactive(status=-2147483648)
        self.transports(PLAN)

    def test_unwritten_status_requires_both_diagnostics(self):
        for original in (True, False):
            with self.subTest(original=original):
                case = ExperimentTests()
                case.setUp()
                self.addCleanup(case.doCleanups)
                case.inactive(status=-2147483648)

                def incomplete(**kwargs):
                    info = diagnostic(**kwargs)
                    if case.policy and case.app.GetDocumentCount == 2 and (kwargs["document"] is case.doc) is original:
                        info["diagnostics"]["scanned_feature_count"] = 0
                    return info

                case.patch("diagnose_active_windows_document", side_effect=incomplete)
                result = case.preview()
                self.assertFalse(result["ok"])
                self.assertIn("complete healthy", result["error"]["message"])
                case.copy.Extension.feature.SetSuppression2.assert_not_called()
                self.assertEqual(result["activation"]["verified_by"], "unverified")

    def test_explicit_zero_is_independent_of_sentinel_policy(self):
        self.app.RevisionNumber = "33.5.1"
        self.inactive(status=0)
        trial = self.preview()
        self.assertTrue(trial["ok"], trial)
        self.assertEqual(trial["activation"], dict(attempted=True, status=0, status_returned=True,
                                                    verified_by="native-status"))

    def test_unwritten_status_evidence(self):
        from scripts.ci.verify_experiment_130 import verify_activation
        self.inactive(status=-2147483648)
        result = self.preview()
        self.assertTrue(result["ok"], result)
        activation = result["activation"]
        self.assertEqual(activation["status"], -2147483648)
        self.assertFalse(activation["status_returned"])
        self.assertEqual(activation["verified_by"], "hidden-pair-postconditions")
        self.assertTrue(activation["postconditions"]["policy_restored"])
        verify_activation(result, dict(update_stamp=7, modified=True), PLAN)
        with self.assertRaises(RuntimeError):
            verify_activation(result, dict(update_stamp=8, modified=True), PLAN)
        self.copy.Extension.feature.SetSuppression2.assert_called_once()
        self.doc.Extension.feature.SetSuppression2.assert_not_called()

    def test_sentinel_requires_observed_policy_transition(self):
        self.policy = False
        self.inactive(status=-2147483648)
        result = self.preview()
        self.assertFalse(result["ok"])
        self.assertIn("policy", result["error"]["message"])
        self.copy.Extension.feature.SetSuppression2.assert_not_called()

    def test_activation_wrong_return_object(self):
        self.inactive(lambda: self.doc)
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertIn("wrong document", result["error"]["message"])
        self.activation.assert_called_once()

    def test_activation_must_not_change_original_stamp(self):
        def change():
            self.doc.GetUpdateStamp += 1
            return self.copy
        self.inactive(change)
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertIn("source stamp changed", result["error"]["message"])
        self.assertTrue(self.policy)

    def test_activation_must_not_change_copy_stamp(self):
        def change():
            self.copy.GetUpdateStamp += 1
            return self.copy
        self.inactive(change)
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertIn("copy stamp changed", result["error"]["message"])

    def test_activation_exception_after_ui_changed_never_hides_windows(self):
        def change():
            self.app.Visible = True
            raise RuntimeError("activation failed")
        self.inactive(change)
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertEqual(result["error"]["message"], "activation failed")
        self.assertTrue(self.app.Visible and self.policy)
        self.assertIn("Visible is true", result["cleanup_errors"][0])
        self.activation.assert_called_once()

    def test_ambiguous_foreground_never_activates(self):
        self.drift_on_open(lambda copy: setattr(self.app, "ActiveDoc", part()))
        self.assert_refused_pair(self.preview())
        self.activation.assert_not_called()

    def test_copy_requires_rebuild_before_activation(self):
        self.inactive()
        self.drift_on_open(lambda copy: setattr(copy.Extension, "NeedsRebuild2", 1))
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertIn("copy requires rebuild", result["error"]["message"])
        self.activation.assert_not_called()

    def test_open_exception_keeps_first_error_even_if_restore_also_fails(self):
        self.open.side_effect = RuntimeError("native open failed")

        def change(value, kind):
            self.policy = value
            if value:
                raise RuntimeError("unknown restore outcome")
        self.app.DocumentVisible.side_effect = change
        result = self.preview()
        self.assertFalse(result["ok"] or result["copy_attempted"])
        self.assertEqual(result["error"]["message"], "native open failed")
        self.assertIn("DocumentVisible restore: unknown restore outcome", result["cleanup_errors"])
        self.assertTrue(self.docs.experiment_restore_failed)
        self.app.CloseDoc.assert_not_called()

    def test_restore_readback_mismatch_stops_before_write(self):
        self.app.DocumentVisible.side_effect = lambda value, kind: setattr(self, "policy", False)
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertTrue(self.docs.experiment_restore_failed)
        self.assertIn("restoration unverified", result["error"]["message"])
        self.assertEqual(self.app.DocumentVisible.call_args_list, [call(False, 1), call(True, 1)])

    def test_restore_cannot_cross_process_identity(self):
        self.drift_on_open(lambda copy: setattr(self.app, "GetProcessID", 4321))
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertTrue(self.docs.experiment_restore_failed)
        self.assertIn("process changed", result["error"]["message"])
        self.app.DocumentVisible.assert_called_once_with(False, 1)

    def test_restore_exposes_document_no_attempt_to_hide(self):
        def change(value, kind):
            self.policy = value
            if value:
                self.copy.Visible = True
        self.app.DocumentVisible.side_effect = change
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertTrue(self.copy.Visible)
        self.assertIn("document became visible", result["error"]["message"])

    def test_control_changed_after_open(self):
        self.drift_on_open(lambda copy: setattr(self.app, "UserControl", False))
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertIn("UserControl", result["error"]["message"])
        self.assertFalse(self.app.UserControl)

    def test_native_visibility_getter_failure_retains_error(self):
        def fail(kind):
            raise RuntimeError("getter unavailable")
        self.drift_on_open(lambda copy: setattr(self.app, "GetDocumentVisible", fail))
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertEqual(result["error"]["message"], "getter unavailable")

    def test_snapshot_alias_and_replacement_are_not_owned(self):
        self.drift_on_open(lambda copy: setattr(self.app, "GetDocuments", [self.doc, part(copy.GetPathName)]))
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertIn("pair changed", result["error"]["message"])

    def test_asymmetric_identity_rejects_open_pair(self):
        def change(copy):
            self.app.IsSame = lambda a, b: int(a is b or (a is copy and b is self.doc))
        self.drift_on_open(change)
        result = self.preview()
        self.assert_refused_pair(result)
        self.assertIn("asymmetric", result["error"]["message"])

    def test_replaced_active_proxy_at_close_prevents_cleanup(self):
        def rebuild(_):
            self.app.ActiveDoc = part(self.copy.GetPathName)
            return True
        self.drift_on_open(lambda copy: setattr(copy.ForceRebuild3, "side_effect", rebuild))
        result = self.preview()
        self.assertTrue(result["copy_attempted"])
        self.assertFalse(result["ok"] or result["discarded"])
        self.app.CloseDoc.assert_not_called()
        self.doc.Extension.feature.SetSuppression2.assert_not_called()

    def test_application_rejects_control_drift(self):
        plan = self.prepare()
        self.app.UserControl = False
        result = host.apply(self.apply_ctx, plan)
        self.assertFalse(result["attempted"])
        self.assertTrue(result["ticket_consumed"])
        self.doc.Extension.feature.SetSuppression2.assert_not_called()

    def test_no_ticket_by_default(self):
        with com_arguments():
            result = host.preview(self.ctx, PLAN)
        self.assertTrue(result["ok"], result)
        self.assertNotIn("preview_id", result)
        self.assertIsNone(self.docs.experiment)

    def test_expiry_rebinding_wrong_session_document_lease_stamp_or_plan(self):
        plan = self.prepare()
        ticket = self.docs.experiment
        wrong = host.apply(replace(self.apply_ctx, session_id="other"), plan)
        self.assertFalse(wrong["ticket_consumed"])
        for ctx, data in [(replace(self.apply_ctx, document_id="d-111111"),plan),
                          (replace(self.apply_ctx, lease_id="l-aaaaaaaaaaaa"), plan),
                          (replace(self.apply_ctx, expected_update_stamp=8),plan),
                          (self.apply_ctx, dict(plan, source_modified=False))]:
            self.docs.experiment = ticket
            result = host.apply(ctx, data)
            self.assertFalse(result["attempted"])
            self.assertTrue(result["ticket_consumed"])
            self.assertIsNone(self.docs.experiment)
        self.docs.experiment = ticket
        self.docs._clock.return_value = ticket.expires
        self.assertFalse(host.apply(self.apply_ctx, plan)["attempted"])
        self.doc.Extension.feature.SetSuppression2.assert_not_called()

    def test_latest_preparation_revokes_old_ticket_without_consuming_new_one(self):
        first = self.prepare()
        self.compare.side_effect = [
            dict(ok=True, added_mm3=0, removed_mm3=0, net_mm3=0, intersection_mm3=10),
            dict(ok=True, added_mm3=2, removed_mm3=0, net_mm3=2, intersection_mm3=10)]
        second = self.prepare()
        self.assertNotEqual(first["preview_id"], second["preview_id"])
        stale = host.apply(self.apply_ctx, first)
        self.assertFalse(stale["attempted"] or stale["ticket_consumed"])
        self.assertTrue(host.apply(self.apply_ctx, second)["ok"])
        replay = host.apply(self.apply_ctx, second)
        self.assertFalse(replay["attempted"] or replay["ticket_consumed"])
        self.doc.Extension.feature.SetSuppression2.assert_called_once()

    def test_real_registry_lease_release_revokes_prepared_ticket(self):
        from swcli.daemon.documents import DocumentRegistry
        docs = DocumentRegistry(self.app)
        docs.experiment_owner = (self.app, 1234)
        entry = docs.register(self.doc)
        lease = docs.acquire_lease(entry, session_id="test", ttl_seconds=60)
        ctx = replace(self.ctx, documents=docs, entry=entry, document_id=entry.document_id,
                      lease_id=lease["lease_id"])
        with com_arguments():
            trial = host.preview(ctx, dict(PLAN, prepare_apply=True))
        self.assertTrue(trial["ok"], trial)
        self.assertIsNotNone(docs.experiment)
        docs.release_lease(ctx.lease_id, session_id="test")
        self.assertIsNone(docs.experiment)
        new = docs.acquire_lease(entry, session_id="test", ttl_seconds=60)
        replay = host.apply(replace(ctx, operation=contract.APPLY, lease_id=new["lease_id"]),
                            dict(PLAN, preview_id=trial["preview_id"]))
        self.assertFalse(replay["ticket_consumed"] or replay["attempted"])
        self.doc.Extension.feature.SetSuppression2.assert_not_called()

    def test_same_name_configuration_id_replaced_consumes_ticket(self):
        plan = self.prepare()
        cfg = self.doc.GetConfigurationByName("Control")
        with patch.object(cfg, "GetID", 91):
            refused = host.apply(self.apply_ctx, plan)
        self.assertTrue(refused["ticket_consumed"])
        self.assertFalse(refused["attempted"])
        replay = host.apply(self.apply_ctx, plan)
        self.assertFalse(replay["attempted"] or replay["ticket_consumed"])
        self.doc.Extension.feature.SetSuppression2.assert_not_called()

    def test_switch_between_checks_with_same_title_configuration_and_stamp(self):
        plan = self.prepare()
        other = part()

        def switch(_):
            self.app.ActiveDoc = other

        with patch.object(host, "_name_array", side_effect=switch):
            refused = host.apply(self.apply_ctx, plan)
        self.assertTrue(refused["ticket_consumed"])
        self.assertFalse(refused["attempted"])
        self.assertIs(self.app.ActiveDoc, other)
        self.app.ActiveDoc = self.doc
        self.assertFalse(host.apply(self.apply_ctx, plan)["attempted"])
        for obj in (other, self.doc):
            obj.Extension.feature.SetSuppression2.assert_not_called()
            obj.ForceRebuild3.assert_not_called()

    def test_switch_during_setter_stops_before_rebuild_and_blocks_replay(self):
        plan = self.prepare()
        other = part()
        setter = self.doc.Extension.feature.SetSuppression2
        native = setter.side_effect

        def switch(*args):
            success = native(*args)
            self.app.ActiveDoc = other
            return success

        setter.side_effect = switch
        result = host.apply(self.apply_ctx, plan)
        self.assertFalse(result["ok"])
        self.assertTrue(result["ticket_consumed"] and result["attempted"] and result["may_have_changed"])
        self.assertEqual(result["completed"], ["SetSuppression2"])
        self.assertIs(self.app.ActiveDoc, other)
        self.assertFalse(host.apply(self.apply_ctx, plan)["attempted"])
        setter.assert_called_once()
        other.Extension.feature.SetSuppression2.assert_not_called()
        for obj in (other, self.doc):
            obj.ForceRebuild3.assert_not_called()

    def test_cwd_exception_after_restoring_preserves_first_error_and_denies_ticket(self):
        self.drift_on_open(lambda copy: setattr(self, "cwd", str(Path(copy.GetPathName).parent)))
        self.compare.side_effect = RuntimeError("original comparison failed")
        setters = []

        def restore(app, value=None):
            if value is None:
                return self.cwd
            setters.append(value)
            self.cwd = value
            raise RuntimeError("restore raised at " + self.cwd)

        self.cwd_call.side_effect = restore
        result = self.preview()
        self.assertEqual(result["error"]["message"], "original comparison failed")
        self.assertEqual(setters, [str(self.root)])
        self.assertEqual(result["cleanup_errors"], ["CAD working directory restore failed"])
        self.assertTrue(self.docs.experiment_restore_failed)
        self.assertNotIn(str(self.root), str(result))
        self.assertNotIn("preview_id", result)

    def test_registry_entry_replacement_rejected_even_when_strings_match(self):
        plan = self.prepare()
        self.entry = Obj(document=part(), document_id=IDS["document_id"])
        self.app.ActiveDoc = self.entry.document
        result = host.apply(replace(self.apply_ctx, entry=self.entry), plan)
        self.assertFalse(result["attempted"])
        self.assertTrue(result["ticket_consumed"])

    def test_same_entry_rebound_to_lookalike_is_rejected(self):
        plan = self.prepare()
        self.entry.document = self.app.ActiveDoc = part()
        result = host.apply(self.apply_ctx, plan)
        self.assertFalse(result["attempted"])
        self.entry.document.Extension.feature.SetSuppression2.assert_not_called()

    def test_suppressed_feature_can_be_restored_only_if_resolvable(self):
        self.doc.Extension.feature.statuses["默认"] = True
        original = self.open.side_effect

        def opened(*args, **kw):
            receipt, model = original(*args, **kw)
            model.Extension.feature.statuses["默认"] = True
            return receipt, model
        self.open.side_effect = opened
        plan = dict(PLAN, feature=dict(PLAN["feature"], suppress=False, expected_suppressed=True))
        result = host.apply(self.apply_ctx, self.prepare(plan))
        self.assertTrue(result["ok"], result)
        self.doc.Extension.feature.SetSuppression2.assert_called_once_with(1, 3, "默认")

    def test_native_copy_warning_and_unknown_write_result(self):
        def save(*args):
            args[-2].value, args[-1].value = 0, 1
            return True
        self.doc.Extension.SaveAs3.side_effect = save
        result = self.preview()
        self.assertFalse(result["ok"] or result["copy_attempted"])
        self.assertTrue(result["api_saved"] and result["source_unchanged"])
        self.assertEqual(result["save_warnings"], 1)
        self.open.assert_not_called()

    def test_native_write_exception_without_retry(self):
        plan = self.prepare()
        self.doc.Extension.feature.SetSuppression2.side_effect = RuntimeError("native failure")
        result = host.apply(self.apply_ctx, plan)
        self.assertFalse(result["ok"])
        self.assertTrue(result["may_have_changed"] and result["attempted"])
        self.assertEqual(result["error"]["message"], "native failure")
        self.doc.Extension.feature.SetSuppression2.assert_called_once()
        self.doc.ForceRebuild3.assert_not_called()

    def test_saved_dirty_never_uses_disk_and_same_bytes_replacement_refused(self):
        path = self.root / "part.SLDPRT"
        path.write_bytes(b"old disk")
        self.doc.GetPathName = str(path)
        plan = self.prepare()
        replacement = path.with_suffix(".new")
        replacement.write_bytes(path.read_bytes())
        replacement.replace(path)
        self.assertFalse(host.apply(self.apply_ctx, plan)["attempted"])
        self.assertEqual(path.read_bytes(), b"old disk")

    def test_live_selection_active_document_modification_and_stale_reference(self):
        plan = self.prepare()
        ticket = self.docs.experiment
        for obj, attr, value in [(self.app,"ActiveDoc",part()), (self.doc,"GetSaveFlag",False),
                                 (self.doc,"GetUpdateStamp",8), (self.doc,"GetConfigurationNames",["默认"]),
                                 (self.doc.SelectionManager,"GetSelectedObjectCount2",lambda _:1),
                                 (self.resolve,"side_effect",lambda *args:object())]:
            with self.subTest(attr=attr), patch.object(obj,attr,value):
                self.docs.experiment = ticket
                self.assertFalse(host.apply(self.apply_ctx, plan)["attempted"])
        self.doc.Extension.feature.SetSuppression2.assert_not_called()

    def test_application_refuses_non_target_configuration_change(self):
        plan = self.prepare()
        self.doc.ForceRebuild3.side_effect = lambda _: self.doc.Extension.feature.statuses.update(Control=True) or True
        result = host.apply(self.apply_ctx, plan)
        self.assertFalse(result["ok"])
        self.assertTrue(result["attempted"] and result["may_have_changed"])
        self.assertIsNone(self.docs.experiment)

    def test_attached_host_refused_even_if_hidden(self):
        self.owned.return_value = False
        self.assertFalse(self.preview()["save_attempted"])
        self.doc.Extension.SaveAs3.assert_not_called()

    def test_derived_context_refused_before_copy(self):
        self.doc.ConfigurationManager.ActiveConfiguration.IsDerived = True
        self.assertFalse(self.preview()["save_attempted"])
        self.doc.Extension.SaveAs3.assert_not_called()

    def test_snapshot_drift_before_write(self):
        self.compare.side_effect = [dict(ok=True, added_mm3=1, removed_mm3=0, net_mm3=1, intersection_mm3=10)]
        result = self.preview()
        self.assertFalse(result["copy_attempted"])
        self.assertTrue(result["discarded"])
        self.copy.Extension.feature.SetSuppression2.assert_not_called()

    def assert_unconfirmed_snapshot(self, result, first):
        self.assertFalse(result["ok"] or result["discarded"])
        self.assertEqual(result["error"]["message"], first)
        self.assertIn("worker retirement required", result["cleanup_errors"][-1])
        self.assertTrue(self.docs.experiment_restore_failed)
        self.assertNotIn("preview_id", result)
        self.assertTrue(Path(self.copy.GetPathName).is_file())
        self.assertTrue(all(len(c.args) == 1 for c in self.cwd_call.call_args_list))
        self.doc.Extension.feature.SetSuppression2.assert_not_called()
        self.doc.ForceRebuild3.assert_not_called()

    def test_save_copy_raises_after_changing_cwd_never_blindly_restores(self):
        save = self.doc.Extension.SaveAs3.side_effect

        def fail(path, *args):
            save(path, *args)
            self.cwd = str(Path(path).parent)
            raise RuntimeError("failed after save")
        self.doc.Extension.SaveAs3.side_effect = fail
        result = self.preview()
        self.assertEqual(result["error"]["message"], "failed after save")
        self.assertFalse(result["ok"] or result["discarded"])
        self.assertNotIn("preview_id", result)
        self.assertTrue(self.docs.experiment_restore_failed)
        self.assertTrue(any("unattributed CAD" in e for e in result["cleanup_errors"]))
        self.assertTrue(all(len(c.args) == 1 for c in self.cwd_call.call_args_list))
        self.assertTrue(Path(self.doc.Extension.SaveAs3.call_args.args[0]).is_file())
        self.open.assert_not_called()
        self.app.CloseDoc.assert_not_called()

    def test_change_between_close_checks_not_attributed_to_close(self):
        capture = host.capture

        def change(path, **kwargs):
            snapshot = capture(path, **kwargs)
            if kwargs.get("stage") == "before snapshot close":
                self.cwd = str(path.parent)
            return snapshot
        self.patch("capture", side_effect=change)
        result = self.preview()
        self.assert_unconfirmed_snapshot(result, "unattributed CAD working directory change")
        self.app.CloseDoc.assert_not_called()

    def test_open_raises_after_changing_cwd_retire_without_closing(self):
        def fail(copy):
            self.cwd = str(Path(copy.GetPathName).parent)
            raise RuntimeError("failed after open")
        self.drift_on_open(fail)
        result = self.preview()
        self.assert_refused_pair(result)
        self.assert_unconfirmed_snapshot(result, "failed after open")
        self.assertTrue(any("unattributed CAD" in e for e in result["cleanup_errors"]))
        self.assertTrue(self.policy)

    def test_activate_raises_after_changing_cwd_retire_without_closing(self):
        def fail():
            self.cwd = str(Path(self.copy.GetPathName).parent)
            raise RuntimeError("failed after activation")
        self.inactive(fail)
        result = self.preview()
        self.assert_refused_pair(result)
        self.assert_unconfirmed_snapshot(result, "failed after activation")
        self.assertTrue(any("unattributed CAD" in e for e in result["cleanup_errors"]))
        self.activation.assert_called_once()

    def test_close_raises_after_side_effect_retire_even_when_only_original_remains(self):
        close = self.app.CloseDoc.side_effect

        def fail(title):
            close(title)
            self.cwd = str(Path(self.copy.GetPathName).parent)
            raise RuntimeError("failed after close")
        self.app.CloseDoc.side_effect = fail
        result = self.preview()
        self.assert_unconfirmed_snapshot(result, "failed after close")
        self.assertTrue(any("unattributed CAD" in e for e in result["cleanup_errors"]))
        self.app.CloseDoc.assert_called_once()
        self.assertIs(self.app.ActiveDoc, self.doc)

    def test_close_and_directory_readback_fail_preserving_initial_error(self):
        def fail(title):
            self.cwd_call.side_effect = RuntimeError("cannot observe cwd")
            raise RuntimeError("close unknown")
        self.app.CloseDoc.side_effect = fail
        self.compare.side_effect = RuntimeError("comparison failed")
        result = self.preview()
        self.assert_unconfirmed_snapshot(result, "comparison failed")
        self.assertIn("close unknown", result["cleanup_errors"])
        self.assertTrue(any("CAD working directory unavailable" in e for e in result["cleanup_errors"]))
        self.app.CloseDoc.assert_called_once()

    def test_snapshot_close_failure_preserves_proof_and_no_token(self):
        self.app.CloseDoc.side_effect = RuntimeError("close failed")
        result = self.preview()
        self.assertFalse(result["ok"] or result["discarded"])
        self.assertIn("close failed", result["cleanup_errors"])
        self.assert_unconfirmed_snapshot(result, "close failed")

    def test_rejected_snapshot_reports_only_fixed_labels_before_edit(self):
        def rows(doc):
            expression = '"private-variable" = 9' if doc is self.doc else '"private-variable"= 9'
            return [dict(expression=expression, value=9)]

        def inspect(**kwargs):
            reply = diagnostic(**kwargs)
            doc = kwargs["document"]
            reply["parametric"]["equations"] = rows(doc)
            curve = dict(xyz=["private-formula"], length_m=1.0 if doc is self.doc else 1.0000000000000002)
            reply["parametric"]["features"][0].update(name=doc.GetPathName, equation_curves=[curve])
            return reply

        self.patch("_standalone", side_effect=lambda app, doc, path: rows(doc))
        self.patch("diagnose_active_windows_document", side_effect=inspect)
        self.drift_on_open(lambda copy: setattr(copy.GetConfigurationByName("Control"), "GetID", 7))
        edit = self.patch("edit")
        result = self.preview(VARIABLES)
        self.assertEqual(result["error"], dict(type="ValueError", message=(
            "snapshot differs from live configuration, equations or tree "
            "(configurations.ids, equations[0].expression.spaces, features[0].name, "
            "features[0].equation_curves[0].length_m)")))
        self.assertTrue(result["save_attempted"] and result["discarded"] and result["source_unchanged"])
        self.assertFalse(result["ok"] or result["copy_attempted"] or result["cleanup_errors"])
        self.assertNotIn("preview_id", result)
        edit.assert_not_called()
        self.compare.assert_not_called()
        validate_operation_result(contract.PREVIEW, result)

    def test_snapshot_differences_are_bounded_and_exclude_unknown_keys(self):
        frame = dict(configurations={}, equations=[], features=[])
        self.assertEqual(host._frame_difference(frame, dict(frame, private="secret")), "other")
        rows = [dict(expression="secret-A")] * 10
        changed = [dict(expression="secret-B")] * 10
        result = host._frame_difference(dict(frame, equations=rows), dict(frame, equations=changed))
        self.assertEqual(result.split(", "), [f"equations[{i}].expression" for i in range(8)])

    def test_dirty_literal_spacing_binds_only_trial_and_preserves_application_cas(self):
        original, stored = '"depth" = 9', '"depth"= 9'
        plan = dict(VARIABLES, changes=[dict(name="depth", expected=original, value=8)])
        seen = []

        def rows(doc):
            text = original if doc is self.doc else stored
            return [dict(index=0, global_variable=True, configuration_option=2,
                         expression=getattr(doc, "formula", text), value=getattr(doc, "depth", 9))]

        def inspect(**kwargs):
            result = diagnostic(**kwargs)
            result["parametric"]["equations"] = rows(kwargs["document"])
            return result

        def edit(ctx, data, *, before_first_write, before_variable_mutation):
            target = ctx.entry.document
            before_first_write()
            before_variable_mutation()
            expected = data["changes"][0]["expected"]
            self.assertEqual(expected, rows(target)[0]["expression"])
            seen.append((target is self.doc, expected))
            target.formula, target.depth = '"depth" = 8', 8
            target.GetSaveFlag = True
            target.GetUpdateStamp += 1
            return dict(ok=True, attempted=True, may_have_changed=True,
                        completed=["depth", "ForceRebuild3"], cleanup_errors=[])

        self.patch("_standalone", side_effect=lambda app, doc, path: rows(doc))
        self.patch("diagnose_active_windows_document", side_effect=inspect)
        self.patch("edit", side_effect=edit)
        apply = self.prepare(plan)
        self.assertEqual(seen, [(False, stored)])
        self.assertEqual(plan["changes"][0]["expected"], original)
        self.assertEqual(rows(self.doc)[0]["expression"], original)
        result = host.apply(self.apply_ctx, apply)
        self.assertTrue(result["ok"], result)
        self.assertEqual(seen, [(False, stored), (True, original)])

    def test_snapshot_literal_rebinding_rejects_other_differences(self):
        old, new = '"depth" = 9', '"depth"= 9'
        row = dict(expression=old, value=9, global_variable=True, configuration_option=2, index=0)
        before = dict(equations=[row], features=[], configurations={"A": 1})
        plan = dict(VARIABLES, changes=[dict(name="depth", expected=old, value=8)])
        saved = dict(row, expression=new)
        after = dict(before, equations=[saved])
        self.assertEqual(host._snapshot_changes(plan, before, after)[0]["expected"], new)
        for changes in ({"value": 8}, {"index": 1}, {"configuration_option": 1},
                        {"global_variable": False}, {"expression": '"dep th"= 9'},
                        {"expression": '"depth"= 9.0'}, {"expression": '"depth"=\t9'},
                        {"expression": '"depth"= 9+0'}, {"expression": '"depth"= 9mm'}):
            with self.subTest(changes=changes):
                self.assertIsNone(host._snapshot_changes(plan, before,
                    dict(after, equations=[dict(saved, **changes)])))
        for invalid in (PLAN, dict(plan, source_modified=False), VARIABLES,
                        dict(plan, changes=[dict(plan["changes"][0], expected=new)])):
            self.assertIsNone(host._snapshot_changes(invalid, before, after))
        for change in (dict(features=[{}]), dict(configurations={"A": 2}), dict(equations=[])):
            self.assertIsNone(host._snapshot_changes(plan, before, dict(after, **change)))

    def test_variable_plan_uses_existing_edit_for_both_phases(self):
        def edit(ctx, data, *, before_first_write, before_variable_mutation):
            before_first_write()
            before_variable_mutation()
            ctx.entry.document.GetSaveFlag = True
            ctx.entry.document.GetUpdateStamp += 1
            return dict(ok=True, attempted=True, may_have_changed=True, completed=["depth","ForceRebuild3"],
                        cleanup_errors=[])
        invoke = self.patch("edit", side_effect=edit)
        plan = self.prepare(VARIABLES)
        self.assertTrue(host.apply(self.apply_ctx, plan)["ok"])
        self.assertEqual(invoke.call_count, 2)

    def test_takeover_blocks_next_variable(self):
        self.check_takeover(1)

    def test_takeover_blocks_rebuild(self):
        self.check_takeover(2)

    def check_takeover(self, stop_after):
        from copy import deepcopy
        from swcli.hosts import windows_parametric_edits as edits

        plan = dict(VARIABLES, changes=[*VARIABLES["changes"],
                                      dict(name="width", expected='"width"=20', value=22)])
        validate_operation_request(contract.PREVIEW, dict(plan, prepare_apply=True), **IDS)
        writes = []

        def install(doc):
            rows = [dict(index=i, expression=c["expected"], value=(10, 20)[i], global_variable=True,
                         configuration_option=2) for i, c in enumerate(plan["changes"])]

            def invoke(member, locale, kind, vt, args, i, line):
                self.assertEqual((member, kind), (8, 4))
                if doc is self.doc:
                    writes.append([line, self.app.Visible])
                    if len(writes) == stop_after:
                        self.app.Visible = True
                rows[i].update(expression=line, value=float(line.partition("=")[2]))
                doc.GetUpdateStamp += 1
                doc.GetSaveFlag = True
            doc.GetEquationMgr = Obj(GetDisabledEquationCount=0, LinkToFile=False,
                                    rows=rows, _oleobj_=Obj(InvokeTypes=invoke))

        install(self.doc)
        self.drift_on_open(install)

        def diag(**kwargs):
            result = diagnostic(**kwargs)
            doc = kwargs["document"]
            result["parametric"].update(update_stamp=doc.GetUpdateStamp, equations=deepcopy(doc.GetEquationMgr.rows))
            return result

        self.patch("diagnose_active_windows_document", side_effect=diag)
        self.patch("_standalone", side_effect=lambda app, doc, path: deepcopy(doc.GetEquationMgr.rows))
        with patch.object(edits, "diagnose_active_windows_document", side_effect=diag), \
                patch.object(edits, "equations", side_effect=lambda m: deepcopy(m.rows)):
            data = self.prepare(plan)
            self.assertFalse(writes or self.app.Visible)
            validate_operation_request(contract.APPLY, data, **IDS)
            result = host.apply(self.apply_ctx, data)
        self.assertEqual(writes, [['"depth" = 12', False], ['"width" = 22', False]][:stop_after])
        self.assertFalse(result["ok"])
        self.assertTrue(result["ticket_consumed"] and result["attempted"] and result["may_have_changed"])
        self.assertEqual(result["completed"], ["depth", "width"][:stop_after])
        self.assertIn("isolated", result["error"]["message"])
        self.doc.ForceRebuild3.assert_not_called()
        validate_operation_result(contract.APPLY, result)

    def dimensions(self):
        def install(doc):
            doc.GetEquationMgr = Obj(GetCount=0)
            dim = doc.dim = Obj(GetType=0, Name="Radius", FullName="Radius@圆角1@part",
                                GetFeatureOwner=doc.Extension.feature, DrivenState=2, ReadOnly=0,
                                IsDesignTableDimension=False, _FlagAsMethod=Mock(),
                                values={"默认": .002, "Control": .004})
            doc.Extension.feature.GetFirstDisplayDimension = Obj(GetDimension2=lambda index: doc.dim)
            doc.Extension.feature.GetNextDisplayDimension = lambda display: None
            dim.GetSystemValue3 = lambda scope, name: [dim.values[name]]

            def setter(value, mode, empty):
                self.assertEqual(mode, 1)
                dim.values["默认"] = value
                doc.GetUpdateStamp += 1
                doc.GetSaveFlag = True
                return 0

            dim.SetSystemValue3 = Mock(side_effect=setter)
            doc.Parameter = lambda key: doc.dim if key == "Radius@圆角1" else None

        install(self.doc)
        original = self.open.side_effect

        def opened(*args, **kw):
            receipt, doc = original(*args, **kw)
            install(doc)
            return receipt, doc

        self.open.side_effect = opened
        self.app.GetModeler = Obj(_FlagAsMethod=Mock())

        def solid(app, doc, stamp):
            mass = dict(volume_mm3=10 if stamp == 7 else 12, centroid_mm=[0, 0, 0])
            return Obj(mass=mass), mass

        for key, fn in (("_variant", lambda *args: None), ("solid", solid),
                        ("_mass", lambda body, temporary: body.mass),
                        ("_intersections", lambda modeler, a, b: [a.mass])):
            p = patch.object(host.lengths, key, side_effect=fn)
            self.addCleanup(p.stop)
            p.start()

    def test_dimension_solid_requires_a_detached_verified_copy(self):
        mass = dict(volume_mm3=10, centroid_mm=[0, 0, 0])
        body = Obj(IsTemporaryBody=True, GetMassProperties=lambda density: [0, 0, 0, 1e-8] + [0]*8)
        census = [Obj(body=Obj(Copy=body))]
        check = Mock()
        with patch.object(host.lengths, "_source", return_value=("A", census, [mass], check)):
            self.assertEqual(host.lengths.solid(self.app, self.doc, 7), (body, mass))
            check.assert_called_once()
            body.IsTemporaryBody = False
            with self.assertRaises(ValueError):
                host.lengths.solid(self.app, self.doc, 7)

    def test_dimension_no_material_change_no_credential(self):
        self.dimensions()
        unchanged = dict(ok=True, added_mm3=0, removed_mm3=0, net_mm3=0, intersection_mm3=10)
        self.compare.side_effect = [unchanged, unchanged]
        result = self.preview(LENGTH)
        self.assertFalse(result["ok"])
        self.assertTrue(result["copy_attempted"])
        self.assertIsNone(self.docs.experiment)
        self.doc.dim.SetSystemValue3.assert_not_called()

    def test_dimension_replay(self):
        self.dimensions()
        plan = self.prepare(LENGTH)
        self.doc.dim.SetSystemValue3.assert_not_called()
        self.copy.dim.SetSystemValue3.assert_called_once_with(.003, 1, None)
        result = host.apply(self.apply_ctx, plan)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["before_mm"], [2, 4])
        self.assertEqual(result["after_mm"], [3, 4])
        self.assertEqual(result["trial_difference_mm3"], 0)
        self.assertFalse(host.apply(self.apply_ctx, plan)["attempted"])
        self.doc.dim.SetSystemValue3.assert_called_once_with(.003, 1, None)

    def test_dimension_rejects_wrong_owner_and_unwritable_controls(self):
        self.dimensions()
        for attr, value in (("GetFeatureOwner", object()), ("GetType", 1), ("DrivenState", 1),
                            ("ReadOnly", 1), ("IsDesignTableDimension", True), ("Name", "Other"),
                            ("FullName", "Radius@Other"), ("values", {"默认": .003})):
            with self.subTest(attr=attr), patch.object(self.doc.dim, attr, value):
                self.assertFalse(self.preview(LENGTH)["save_attempted"])
        self.doc.GetEquationMgr = Obj(GetCount=1, Equation=lambda i: '"Radius@圆角1"=2')
        self.assertFalse(self.preview(LENGTH)["save_attempted"])
        self.doc.dim.SetSystemValue3.assert_not_called()

    def test_dimension_ambiguous_or_absent_display(self):
        self.dimensions()
        feature = self.doc.Extension.feature
        first = feature.GetFirstDisplayDimension
        second = Obj(GetDimension2=lambda index: self.doc.dim)
        feature.GetNextDisplayDimension = lambda display: second if display is first else None
        self.assertFalse(self.preview(LENGTH)["save_attempted"])
        feature.GetFirstDisplayDimension = None
        self.assertFalse(self.preview(LENGTH)["save_attempted"])
        self.doc.dim.SetSystemValue3.assert_not_called()

    def test_dimension_rebind_and_inactive_drift(self):
        self.dimensions()
        plan = self.prepare(LENGTH)
        ticket = self.docs.experiment
        with patch.object(self.doc, "dim", Obj(**vars(self.doc.dim))):
            self.assertFalse(host.apply(self.apply_ctx, plan)["attempted"])
        self.docs.experiment = ticket
        self.doc.dim.values["Control"] = .005
        self.assertFalse(host.apply(self.apply_ctx, plan)["attempted"])
        self.doc.dim.SetSystemValue3.assert_not_called()

    def test_dimension_post_write_scope_drift(self):
        self.dimensions()
        plan = self.prepare(LENGTH)
        self.doc.ForceRebuild3.side_effect = lambda _: self.doc.dim.values.update(Control=.005) or True
        result = host.apply(self.apply_ctx, plan)
        self.assertFalse(result["ok"])
        self.assertTrue(result["attempted"] and result["may_have_changed"])

    def test_dimension_unknown_status_stops_before_rebuild(self):
        self.dimensions()
        plan = self.prepare(LENGTH)
        self.doc.dim.SetSystemValue3.side_effect = lambda *args: False
        result = host.apply(self.apply_ctx, plan)
        self.assertFalse(result["ok"])
        self.assertTrue(result["attempted"])
        self.doc.ForceRebuild3.assert_not_called()

    def test_dimension_nonzero_status_preserved(self):
        self.dimensions()
        plan = self.prepare(LENGTH)
        self.doc.dim.SetSystemValue3.side_effect = lambda *args: 5
        result = host.apply(self.apply_ctx, plan)
        self.assertFalse(result["ok"])
        self.assertEqual(result["native_status"], 5)
        self.assertTrue(result["attempted"])
        self.doc.ForceRebuild3.assert_not_called()

    def test_dimension_equal_volume_shape_drift(self):
        self.dimensions()
        plan = self.prepare(LENGTH)
        host.lengths._intersections.side_effect = lambda modeler, a, b: [
            dict(volume_mm3=min(a.mass["volume_mm3"], 10))]
        result = host.apply(self.apply_ctx, plan)
        self.assertFalse(result["ok"])
        self.assertIn("geometry differs", result["error"]["message"])
        self.assertTrue(result["may_have_changed"])

    def test_dimension_transports(self):
        self.dimensions()
        self.transports(LENGTH)

    def test_contracts_and_transports(self):
        self.transports(PLAN)

    def transports(self, source):
        trial = self.preview(source)
        params = dict(source, prepare_apply=True)
        replay = dict(source, preview_id=trial["preview_id"])
        for name, plan, result in [(contract.PREVIEW, params, trial),
                                   (contract.APPLY, replay, host.apply(self.apply_ctx, replay))]:
            validate_operation_request(name, plan, **IDS)
            result.update(session_id="test",document=dict(title="零件1",path="",type=1,modified=True,
                          update_stamp=7 if name==contract.PREVIEW else 8,document_id=IDS["document_id"],active=True))
            validate_operation_result(name, result)
            action = name.split(".")[1]
            args = ["document", action, "--document", IDS["document_id"], "--if-update-stamp", "7",
                    "--lease", IDS["lease_id"], "--plan", json.dumps(plan), "--json"]
            self.assertEqual(_typed_operation(build_parser().parse_args(args)),(name,plan,True,*IDS.values()))
            reply = dict(api_version="swcli/v1", request_id="trial", duration_ms=1, success=True, result=result)
            with patch("swcli.sdk.client.call_daemon",return_value=reply) as sdk, patch(
                    "swcli.mcp.call_daemon",return_value=reply) as mcp:
                getattr(Client(session_id="test").document,action.replace("-","_"))(**IDS,**plan,request_id="trial")
                DaemonBridge(session_id="test").call("execute",dict(operation=name,parameters=plan,
                                                                   request_id="trial",**IDS))
            if name == contract.PREVIEW and "postconditions" in result["activation"]:
                actual = result["activation"]
                proof = actual["postconditions"]
                request = dict(request_id="trial", session_id="test", parameters=plan, **IDS)
                for changes in (dict(status=0), dict(status_returned=True), dict(status=1), dict(status=None),
                                dict(verified_by="native-status"), dict(postconditions=None),
                                *(dict(postconditions=dict(proof, **delta)) for delta in
                                  (dict(policy_restored=False), dict(revision="33.5.1"), dict(source_stamp=8),
                                   dict(configuration="other"), dict(both_healthy=False), dict(copy_modified=True)))):
                    with self.subTest(changes=changes), self.assertRaises((ValueError, OperationResultInvalid)):
                        contract.validate_reply(name, dict(reply, result=dict(result, activation=dict(actual, **changes))),
                                                request)
            if "dimension" in plan:
                request = dict(request_id="trial", session_id="test", parameters=plan, **IDS)
                for evidence in (dict(before_mm=[2, 5]), dict(after_mm=[2, 4]), dict(native_status=1),
                                 dict(trial_difference_mm3=1)):
                    with self.assertRaises((ValueError, OperationResultInvalid)):
                        contract.validate_reply(name, dict(reply, result=dict(result, **evidence)), request)
            for transport in (sdk,mcp):
                self.assertEqual(transport.call_args.args,(name,plan))
            with self.assertRaises(ValueError):
                contract.validate_reply(name,reply,dict(request_id="trial",session_id="test",**IDS,
                                                        parameters=dict(plan,source_modified=False)))
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(name,dict(result,cleanup_errors=["bad"]))

    def test_scope_and_selector_conflicts(self):
        for plan in (dict(LENGTH, scope="all-configurations"), dict(LENGTH, feature=PLAN["feature"]),
                     dict(LENGTH, dimension=dict(LENGTH["dimension"], parameter="D@owner")),
                     dict(LENGTH, dimension=dict(LENGTH["dimension"], value_mm=2)),
                     dict(PLAN,scope="all-configurations"),dict(PLAN,changes=VARIABLES["changes"]),
                     dict(VARIABLES,scope="active-configuration"),dict(PLAN,configurations=["默认","默认"]),
                     dict(PLAN,feature=dict(PLAN["feature"],suppress=False)),dict(PLAN,preview_id="x")):
            with self.assertRaises(ValueError):
                validate_operation_request(contract.PREVIEW,plan,**IDS)


class ExperimentWorkerTests(unittest.TestCase):
    def test_visibility_restore_failure_preserves_response_and_retires_worker(self):
        from swcli.daemon import server
        app = Obj(RevisionNumber="33.5.0", GetProcessID=1234, CommandInProgress=False,
                  ActiveDoc=part(), ExitApp=Mock())
        request = dict(request_id="trial", operation=contract.PREVIEW, parameters=PLAN)
        responses, lifecycle, pythoncom, client = Mock(), Mock(), Mock(), Mock()
        owners = []

        def execute(*args, documents, **kw):
            owners.append(documents.experiment_owner)
            documents.experiment_restore_failed = True
            return dict(ok=False, error=dict(type="ValueError", message="first"),
                        cleanup_errors=["restore failed"])

        with patch.dict("sys.modules", {"pythoncom": pythoncom, "win32com": Mock(client=client),
                                        "win32com.client": client}), \
                patch.object(server, "acquire_resident_app", return_value=(app, True)), \
                patch.object(server, "wait_windows_host_ready", return_value=0), \
                patch.object(server, "_describe_app", return_value={"process_id": 1234}), \
                patch.object(server, "_wait_for_worker_request", side_effect=[request, None]) as wait, \
                patch.object(server, "execute_operation", side_effect=execute), \
                patch.object(server, "validate_operation_result"):
            server._worker_main(Mock(), responses, lifecycle, False, 120, False)

        self.assertEqual(owners, [(app, 1234)])
        wait.assert_called_once()
        response = responses.put.call_args.args[0]
        self.assertEqual(response["error"]["message"], "first")
        self.assertEqual(response["result"]["cleanup_errors"], ["restore failed"])
        self.assertEqual(lifecycle.put.call_args.args[0]["event"], "host-disconnected")
        app.ExitApp.assert_not_called()


class ExperimentDriverTests(unittest.TestCase):
    """Run SDK input validation with simulated replies; no connection or native calls."""
    def test_roundoff_only_preserves_complete_single_body_measurement(self):
        from scripts.ci.verify_experiment_130 import same_measurement
        a = dict(solid_body_count=1, volume_mm3=11991.415926535898, surface_area_mm2=3789.699111843077,
                 centroid_mm=dict(x=-0.01399723408106914, y=-0.010417976420132558, z=5.0))
        b = dict(a, volume_mm3=11991.4159265359,
                 centroid_mm=dict(x=-0.013997234081069093, y=-0.010417976420132483, z=5.0))
        self.assertNotEqual(a, b)
        self.assertTrue(same_measurement(a, b))
        for values in (dict(volume_mm3=a["volume_mm3"]+2e-6), dict(solid_body_count=2),
                       dict(solid_body_count=True), dict(volume_mm3=float("nan")),
                       dict(surface_area_mm2=a["surface_area_mm2"]+2e-6),
                       dict(centroid_mm=dict(x=0, y=0, z=5)), dict(centroid_mm=dict(x=0, y=0)),
                       dict(centroid_mm=dict(a["centroid_mm"], z=5.000002))):
            with self.subTest(values=values):
                self.assertFalse(same_measurement(a, dict(b, **values)))

    def test_sdk_stages_and_two_configuration_seed(self):
        from scripts.ci import direct_experiment_130 as direct, verify_experiment_130 as driver

        def stage(mode, root):
            reader = mode.startswith("read") or mode == "dimension-read"
            length = mode.startswith("dimension")
            suppressed = reader
            calls = []
            names = ["A", "B"] if mode in ("multi", "readmulti") else ["A"]
            state = dict(document_id="d-abcdef", update_stamp=8, modified=False, active=True, type=1, path="")
            delta = 40*(1-driver.math.pi/4)

            def send(request):
                nonlocal suppressed
                op = request["operation"]
                calls.append(op)
                params = request["parameters"]
                response = {}
                sketch = dict(sketch_id="s-123456", name="圆", type="ProfileFeature", absorbed=True)
                diameter = dict(dimension_id="m-123456", configuration="A", sketch_id="s-123456",
                                native_name="D1@圆@part", unit="millimeter", kind="diameter", read_only=False,
                                driven_state=2, value=20 if suppressed else 16)
                if op == "daemon.runtime-status":
                    response.update(daemon_sw_pid=500, daemon_sw_owned=True, other_sw_running=False)
                elif op == "document.list":
                    response.update(count=0)
                    if mode == "timeout" and contract.PREVIEW in calls and "document.close" not in calls:
                        if calls.count("document.list") == 2:
                            return Obj(raw=dict(error=dict(code="ExperimentRecoveryRequired")), replayed=False)
                        response.update(session_id=request["session_id"], count=1, documents=[dict(state)])
                elif op == "document.open":
                    state["path"] = params["path"]
                    response.update(api_errors=0,api_warnings=0,open_mode=dict(actual="resolved",
                                    actual_read_only=params["read_only"],view_only=False,matches_request=True))
                elif op == "document.lease.acquire":
                    response["lease"] = dict(lease_id=IDS["lease_id"],document_id=IDS["document_id"],
                                             session_id=request["session_id"])
                elif op == "sketch.circle":
                    response["sketch"] = sketch
                    state["modified"] = True
                elif op == "sketch.list":
                    response["sketches"] = [sketch]
                elif op in ("sketch.dimension-diameter", "dimension.discover-diameter", "dimension.inspect"):
                    response.update(dimension=diameter, equation_control={"controlled": False},
                                    design_table_controlled=False, editing=False, geometry_verification=dict(
                                        passed=True, actual_center_mm={"x": 3, "y": 4, "z": 0}))
                elif op == "sketch.rectangle":
                    response["sketch"] = dict(sketch_id="s-123456")
                elif op == "entity.list":
                    response["entities"] = [dict(curve_kind="line", entity_id="e-123456",
                            parameter_data=dict(start_point_mm=[20,15,0], end_point_mm=[20,15,10]))] + [
                            dict(curve_kind="circle")]*11
                elif op == "feature.fillet":
                    state["modified"] = True
                    response.update(verification={"passed":True}, rebuilt=True, cleanup_errors=[])
                elif op == "document.inspect":
                    response.update(structure=dict(configurations=dict(active="A", names=names, count=len(names))))
                elif op == "document.diagnose":
                    response.update(parametric=dict(configuration="A", features=[dict(name="F",kind="Fillet",
                                    suppressed=suppressed)]), diagnostics=dict(healthy=True,truncated=False), needs_rebuild=0)
                elif op == "document.measure":
                    response.update(metrics=dict(volume_mm3=12000 if suppressed else 12000-delta,
                                                 solid_body_count=1, surface_area_mm2=3800,
                                                 centroid_mm=dict(x=0, y=0, z=5)))
                    if length:
                        r = diameter["value"]/2
                        response["metrics"] = dict(solid_body_count=1, volume_mm3=driver.math.pi*r*r*10,
                                                   surface_area_mm2=2*driver.math.pi*r*(10+r),
                                                   centroid_mm=dict(x=3, y=4, z=5))
                elif op == contract.PREVIEW:
                    if mode == "timeout":
                        self.assertNotIn("prepare_apply", params)
                        return Obj(raw=dict(error=dict(code="WorkerTimeout")), replayed=False)
                    response.update(source_unchanged=True, discarded=True, added_mm3=delta, removed_mm3=0,
                                    activation=dict(attempted=False, status=None, status_returned=False,
                                                    verified_by="already-active"),
                                    preview_id="xp-"+"0"*32)
                    if length:
                        self.assertEqual(params["dimension"], dict(parameter="D1", name="圆", kind="ProfileFeature",
                                                                   expected_mm=16, value_mm=20))
                        response.update(added_mm3=360*driver.math.pi, before_mm=[16], after_mm=[20])
                elif op == contract.APPLY:
                    state.update(modified=True,update_stamp=9)
                    suppressed = True
                    response.update(ticket_consumed=True,attempted=True,volume_mm3=12000)
                    if length:
                        response.update(volume_mm3=1000*driver.math.pi, before_mm=[16], after_mm=[20],
                                        trial_difference_mm3=0)
                elif op == "document.save-as":
                    state.update(path=params["output"],modified=False)
                    Path(state["path"]).write_bytes(b"saved")
                    response.update(api_saved=True,save_errors=0,save_warnings=0)
                elif op == "document.close":
                    response["closed"] = True
                else:
                    self.assertIn(op, ("document.create","feature.extrude"))
                response["document"] = dict(state)
                return Obj(raw=response,replayed=False,require_result=lambda:response)

            with patch.object(Client, "_dispatch", side_effect=send):
                driver.run(mode, "127.0.0.1:1234", root, Mock())
            self.assertEqual(calls.count(contract.APPLY), int(mode in ("write", "multi", "dimension")))
            self.assertEqual(calls.count("document.save-as"), int(not reader and mode != "timeout"))
            if mode == "timeout":
                self.assertEqual(calls.count(contract.PREVIEW), 1)
                self.assertEqual(calls.count("document.list"), 4)
                self.assertFalse(list(root.iterdir()))

        with TemporaryDirectory() as td, TemporaryDirectory() as other:
            stage("timeout", Path(td))
            stage("write", Path(td))
            stage("read", Path(td))
            stage("dimension", Path(td))
            stage("dimension-read", Path(td))
            base = Path(other)
            stage("seed", base)
            doc = part(str(base / "dual.SLDPRT"), dirty=False)
            doc.GetConfigurationNames = ["A"]
            app = Obj(GetDocumentCount=0,Visible=False,IsSame=lambda a,b:int(a is b))
            app.CloseDoc = lambda title:setattr(app, "GetDocumentCount", 0)

            def opened(*args, **kwargs):
                app.ActiveDoc = doc
                app.GetDocumentCount = 1
                return dict(ok=True, api_errors=0,api_warnings=0,
                            open_mode=dict(actual="resolved",matches_request=True)),doc

            def add(name,*args):
                doc.GetConfigurationNames.append(name)
                return Obj(Name=name,GetParent=None)

            def save(doc, path, *, receipt, stage):
                Path(path).write_bytes(b"dual")
                receipt.update(save_errors=0,save_warnings=0)
                return True

            doc.ConfigurationManager.AddConfiguration2 = add
            measure = dict(ok=True, metrics=dict(volume_mm3=12000-40*(1-direct.math.pi/4)))
            with patch.object(direct,"open_windows_document_with_handle",side_effect=opened), patch.object(
                    direct,"measure_part_windows",return_value=measure), patch.object(direct,"save_as3",side_effect=save):
                direct.run("dual", app, base, Mock())
            stage("multi", base)
            stage("readmulti", base)
