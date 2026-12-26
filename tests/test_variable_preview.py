from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory, mkdtemp
from types import SimpleNamespace as Obj
import unittest
from unittest import mock

from swcli.cli import build_parser, _typed_operation
from swcli.daemon.operations import OperationContext
from swcli.hosts import windows_variable_preview as host
from swcli.hosts import windows_variable_preview_files as files
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.parametric_edits import PREVIEW
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client


def replace_identical(path):
    """A different object at the same path, with both bytes and mtime preserved."""
    replacement = path.with_suffix(".replacement")
    shutil.copy2(path, replacement)
    if replacement.samefile(path):
        raise AssertionError("expected distinct files")
    replacement.replace(path)


def windows_version(*, high=1, volume=9, created=1, changed=2, attributes=0x20):
    def query(stream, kind, info):
        if kind == 18:
            info.volume = volume
            info.number[15] = high
        elif kind == 0:
            info.created, info.changed, info.attributes = created, changed, attributes
            info.written = 3
        else:
            raise AssertionError("unexpected file information class")

    with mock.patch.object(files, "_file_info", side_effect=query):
        return files._windows_version(None, 6, 1)


class PreviewFileTests(unittest.TestCase):
    def test_windows_version_preserves_high_bits_and_file_generation(self):
        before = windows_version()
        for change in (dict(high=2), dict(volume=8), dict(created=2), dict(changed=3), dict(attributes=0x22)):
            with self.subTest(change=change):
                self.assertNotEqual(windows_version(**change), before)

    def test_unknown_or_reparse_windows_identity_is_rejected(self):
        for change in (dict(high=0), dict(volume=0), dict(created=0), dict(changed=0),
                       dict(attributes=0), dict(attributes=0x0400)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "identity unavailable"):
                windows_version(**change)

    def test_mid_read_change_is_rejected(self):
        with TemporaryDirectory() as td:
            path = Path(td) / "part.SLDPRT"
            path.write_bytes(b"source")
            original = files.capture(path).version
            with mock.patch.object(files, "version", side_effect=[original, replace(original, size=3)]):
                with self.assertRaisesRegex(ValueError, "changed while reading"):
                    files.capture(path)

    def test_copy_transition_never_accepts_other_changes_or_a_clock_reversal(self):
        with TemporaryDirectory() as td:
            path = Path(td) / "part.SLDPRT"
            path.write_bytes(b"source")
            before = replace(files.capture(path), version=windows_version())
            advanced = windows_version(changed=4)
            for other in (windows_version(changed=1), windows_version(changed=4, high=2),
                          windows_version(changed=4, volume=8), windows_version(changed=4, created=5),
                          replace(advanced, size=8), replace(advanced, attributes=0x22),
                          replace(advanced, links=2), replace(advanced, written=9)):
                with self.subTest(version=other), mock.patch.object(files, "version", return_value=other):
                    with self.assertRaises(ValueError):
                        files.capture_after_copy_transition(path, expected=before, stage="copy after open")

    def test_copy_transition_rejects_an_unstable_read(self):
        with TemporaryDirectory() as td:
            path = Path(td) / "part.SLDPRT"
            path.write_bytes(b"source")
            before = replace(files.capture(path), version=windows_version())
            with mock.patch.object(files, "version", side_effect=[windows_version(changed=3),
                                                                   windows_version(changed=4)]):
                with self.assertRaisesRegex(ValueError, "changed while reading"):
                    files.capture_after_copy_transition(path, expected=before, stage="copy after close")

    def test_even_metadata_only_change_blocks_final_deletion(self):
        with TemporaryDirectory() as td:
            path = Path(td) / "part.SLDPRT"
            path.write_bytes(b"source")
            before = replace(files.capture(path), version=windows_version())
            with mock.patch.object(files, "version", return_value=windows_version(changed=3)):
                with self.assertRaisesRegex(ValueError, "ChangeTime"):
                    files.discard_copy(path, before)
            self.assertEqual(path.read_bytes(), b"source")


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.plan = dict(configuration="Default", scope="all-configurations",
                         changes=[dict(name="depth", expected='"depth"=10', value=12)])
        self.ids = dict(document_id="d-abcdef", expected_update_stamp=7, lease_id="l-123456789abc")
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        path = self.root / "part.SLDPRT"
        path.write_bytes(b"source")

        def part(file, readonly):
            return Obj(GetPathName=str(file), GetTitle=file.name, GetUpdateStamp=7, GetSaveFlag=False,
                       IsOpenedReadOnly=readonly, IsOpenedViewOnly=False, SketchManager=Obj(ActiveSketch=None),
                       ConfigurationManager=Obj(ActiveConfiguration=Obj(Name="Default", IsDerived=False)),
                       SelectionManager=Obj(GetSelectedObjectCount2=lambda mark: 0),
                       GetEquationMgr=Obj(LinkToFile=False), ListAuxiliaryExternalFileReferencesCount=0,
                       Extension=Obj(HasDesignTable=False, ListExternalFileReferencesCount=0, NeedsRebuild2=0))

        self.part = part(path, True)
        app = self.app = Obj(ActiveDoc=self.part, GetDocumentCount=1, Visible=False,
                             GetDocumentDependencies2=lambda *a: None, IsSame=lambda a, b: int(a is b))
        entry = Obj(document=self.part, document_id=self.ids["document_id"])
        app.GetProcessID = 1234
        app.GetDocuments = lambda: [self.part] if app.GetDocumentCount == 1 else [app.ActiveDoc, self.part]
        docs = mock.Mock(experiment_owner=(app, 1234), experiment_restore_failed=False, variable_preview=None)
        from swcli.hosts.windows_open_modes import open_modes_host_scope
        owned = open_modes_host_scope(True)
        owned.__enter__()
        self.addCleanup(owned.__exit__, None, None, None)
        self.cwd = str(self.root)

        def dispatch(app, value=None):
            if value is None:
                return self.cwd
            self.cwd = value
            return True

        cwd_patch = mock.patch("swcli.hosts.windows_experiment_directory._dispatch", side_effect=dispatch)
        self.addCleanup(cwd_patch.stop)
        self.dispatch = cwd_patch.start()
        docs._clock.return_value = 10
        docs.resolve.return_value = entry
        docs.acquire_lease.return_value = {"lease_id": "copy"}
        docs.register.side_effect = lambda doc: Obj(document=doc, document_id="d-111111")
        self.ctx = OperationContext(app, PREVIEW, docs, "test", entry=entry, **self.ids)

        def opened(file, **kwargs):
            app.GetDocumentCount = 2
            app.ActiveDoc = part(Path(file), False)
            return dict(ok=True, open_mode=dict(actual="resolved", actual_read_only=False,
                                                view_only=False)), app.ActiveDoc

        def close(title):
            self.assertNotEqual(self.part.GetTitle, title)
            self.assertEqual(app.ActiveDoc.GetTitle, title)
            app.ActiveDoc = self.part
            app.GetDocumentCount = 1

        app.CloseDoc = mock.Mock(side_effect=close)
        self.opened = self.patch("open_windows_document_with_handle", side_effect=opened)
        self.patch("scoped_path")
        self.patch("equations", return_value=[])
        self.patch("tempfile", mkdtemp=lambda **kw: mkdtemp(dir=self.root, **kw))
        self.diff = self.patch("compare", side_effect=[
            dict(ok=True, added_mm3=0, removed_mm3=0, net_mm3=0, intersection_mm3=10),
            dict(ok=True, added_mm3=2, removed_mm3=0, net_mm3=2, intersection_mm3=10)])
        self.edit = self.patch("edit", return_value=dict(ok=True, attempted=True, cleanup_errors=[],
                                                        completed=["depth", "ForceRebuild3"]))

    def patch(self, name, **kwargs):
        patch = mock.patch.object(host, name, **kwargs)
        self.addCleanup(patch.stop)
        return patch.start()

    def test_preview(self):
        result = host.preview(self.ctx, self.plan)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["net_mm3"], 2)
        trial = self.edit.call_args.args[0]
        self.assertIsNot(trial.entry.document, self.part)
        self.assertEqual(trial.lease_id, "copy")
        self.ctx.documents.forget.assert_called_once_with("d-111111")
        self.assertEqual(list(self.root.iterdir()), [Path(self.part.GetPathName)])

    def test_close_failure_retires_worker_and_blocks_ticket(self):
        self.app.CloseDoc.side_effect = RuntimeError("close failed")
        result = host.preview(self.ctx, dict(self.plan, prepare_apply=True))
        self.assertEqual(result["cleanup_errors"][0], "close failed")
        self.assertTrue(self.ctx.documents.experiment_restore_failed)
        self.assertIsNone(self.ctx.documents.variable_preview)
        self.assertNotIn("preview_id", result)
        self.assertFalse(result["discarded"] or result["ok"])
        self.assertTrue(Path(self.app.ActiveDoc.GetPathName).is_file())

    def redirect_on_open(self, *, fail=False):
        open_copy = self.opened.side_effect

        def redirected(file, **kwargs):
            self.cwd = str(Path(file).parent)
            response = open_copy(file, **kwargs)
            if fail:
                raise RuntimeError("open uncertain")
            return response

        self.opened.side_effect = redirected

    def test_failed_open_after_directory_change_never_restores_or_deletes(self):
        self.redirect_on_open(fail=True)
        result = host.preview(self.ctx, self.plan)
        self.assertEqual(result["error"]["message"], "open uncertain")
        self.assertTrue(self.ctx.documents.experiment_restore_failed)
        self.assertTrue(Path(self.app.ActiveDoc.GetPathName).is_file())
        self.assertTrue(all(len(call.args) == 1 for call in self.dispatch.call_args_list))
        self.app.CloseDoc.assert_not_called()

    def test_confirmed_close_restores_cad_directory_before_removal(self):
        self.redirect_on_open()
        result = host.preview(self.ctx, self.plan)
        self.assertTrue(result["ok"] and result["discarded"], result)
        self.assertEqual(self.cwd, str(self.root))
        self.assertFalse(self.ctx.documents.experiment_restore_failed)
        self.assertEqual([call.args[1] for call in self.dispatch.call_args_list if len(call.args) == 2],
                         [str(self.root)])

    def test_occupied_root_retires_worker_and_leaves_foreign_file(self):
        def occupy(ctx, data, *, before_variable_mutation):
            before_variable_mutation()
            self.foreign = Path(ctx.entry.document.GetPathName).parent / "keep"
            self.foreign.write_bytes(b"existing")
            return self.edit.return_value

        self.edit.side_effect = occupy
        result = host.preview(self.ctx, dict(self.plan, prepare_apply=True))
        self.assertTrue(self.ctx.documents.experiment_restore_failed)
        self.assertFalse(result["ok"] or result["discarded"])
        self.assertTrue(result["cleanup_errors"])
        self.assertNotIn("preview_id", result)
        self.assertEqual(self.foreign.read_bytes(), b"existing")

    def test_unconfirmed_cwd_restore_retains_file(self):
        self.redirect_on_open()
        self.dispatch.side_effect = lambda app, value=None: self.cwd if value is None else True
        result = host.preview(self.ctx, dict(self.plan, prepare_apply=True))
        self.assertIn("restoration unverified", result["cleanup_errors"][0])
        self.assertTrue(self.ctx.documents.experiment_restore_failed)
        self.assertFalse(result["discarded"] or result["ok"])
        self.assertNotIn("preview_id", result)
        self.assertTrue(next(Path(self.cwd).glob("*.SLDPRT")).is_file())

    def test_hidden_attached_host_preserves_legacy_preview(self):
        self.ctx.documents.experiment_owner = None
        result = host.preview(self.ctx, self.plan)
        self.assertTrue(result["ok"] and result["discarded"], result)
        self.assertFalse(self.ctx.documents.experiment_restore_failed)

    def test_attached_host_never_redirects_cwd(self):
        self.ctx.documents.experiment_owner = None
        self.redirect_on_open()
        result = host.preview(self.ctx, self.plan)
        self.assertFalse(result["ok"] or result["discarded"])
        self.assertTrue(self.ctx.documents.experiment_restore_failed)
        self.assertTrue(all(len(call.args) == 1 for call in self.dispatch.call_args_list))
        self.assertTrue(next(Path(self.cwd).glob("*.SLDPRT")).is_file())

    def test_pid_changed_before_apply_blocks_ticket(self):
        self.prepare()
        self.app.GetProcessID += 1
        result = host.apply_preview(self.apply_ctx, self.params)
        self.assertFalse(result["ok"] or result["attempted"])
        self.assertIsNone(self.ctx.documents.variable_preview)
        self.edit.assert_not_called()

    def test_foreign_document_in_inventory_prevents_close(self):
        def switched(*args, **kwargs):
            self.app.GetDocuments = lambda: [Obj(), self.app.ActiveDoc]
            return self.edit.return_value

        self.edit.side_effect = switched
        result = host.preview(self.ctx, self.plan)
        self.assertFalse(result["ok"] or result["discarded"])
        self.app.CloseDoc.assert_not_called()
        self.assertTrue(self.ctx.documents.experiment_restore_failed)

    def test_refuse_before_copy(self):
        for obj, key, value in [(self.app, "Visible", True), (self.app, "GetDocumentCount", 2),
                                (self.part, "GetSaveFlag", True), (self.part, "GetUpdateStamp", 8),
                                (self.part, "IsOpenedReadOnly", False), (self.part.Extension, "HasDesignTable", True),
                                (self.part.GetEquationMgr, "LinkToFile", True),
                                (self.part.Extension, "ListExternalFileReferencesCount", -1),
                                (self.part, "ListAuxiliaryExternalFileReferencesCount", 1),
                                (self.app, "GetDocumentDependencies2", lambda *a: ["external"])]:
            with self.subTest(key=key), mock.patch.object(obj, key, value):
                self.assertFalse(host.preview(self.ctx, self.plan)["ok"])
        self.opened.assert_not_called()
        self.edit.assert_not_called()

    def test_invalid_baseline_never_reaches_setter(self):
        self.diff.side_effect = [dict(ok=True, added_mm3=1., removed_mm3=1., net_mm3=0., intersection_mm3=9.)]
        result = host.preview(self.ctx, self.plan)
        self.assertFalse(result["ok"])
        self.assertTrue(result["discarded"] and result["source_unchanged"])
        self.edit.assert_not_called()

    def test_changed_file_is_preserved(self):
        def change(ctx, data, *, before_variable_mutation):
            Path(ctx.entry.document.GetPathName).write_bytes(b"changed")
            return self.edit.return_value
        self.edit.side_effect = change
        result = host.preview(self.ctx, self.plan)
        self.assertFalse(result["ok"])
        self.assertFalse(result["discarded"])
        self.assertNotIn("net_mm3", result)
        self.assertTrue(result["source_unchanged"])
        self.assertEqual(next(self.root.glob("swcli-preview-*/*.SLDPRT")).read_bytes(), b"changed")

    def test_temporary_replacement_is_never_unlinked(self):
        def replace_copy(ctx, data, *, before_variable_mutation):
            replace_identical(Path(ctx.entry.document.GetPathName))
            return self.edit.return_value

        self.edit.side_effect = replace_copy
        result = host.preview(self.ctx, dict(self.plan, prepare_apply=True))
        self.assertFalse(result["ok"] or result["discarded"], result)
        self.assertNotIn("preview_id", result)
        self.assertTrue(result["source_unchanged"] and result["cleanup_errors"])
        self.assertEqual(next(self.root.glob("swcli-preview-*/*.SLDPRT")).read_bytes(), b"source")

    def with_copy_versions(self, initial, opened, closed, *, during_analysis=None):
        source = Path(self.part.GetPathName).stat()
        real_version = files.version

        def observing(stream):
            if os.path.samestat(os.fstat(stream.fileno()), source):
                return real_version(stream)
            if self.app.CloseDoc.called:
                return closed
            if during_analysis is not None and self.diff.called:
                return during_analysis
            return opened if self.opened.called else initial

        with mock.patch.object(host, "version", return_value=initial), \
             mock.patch.object(files, "version", side_effect=observing):
            return host.preview(self.ctx, self.plan)

    def test_copy_metadata_only_advance_at_open_and_close(self):
        result = self.with_copy_versions(windows_version(changed=134422632152291960),
                                         windows_version(changed=134422632153385692),
                                         windows_version(changed=134422632153385693))
        self.assertTrue(result["ok"] and result["discarded"] and result["source_unchanged"], result)
        self.edit.assert_called_once()
        self.assertEqual(list(self.root.iterdir()), [Path(self.part.GetPathName)])

    def test_copy_change_after_open_is_strict_even_when_close_restores_it(self):
        result = self.with_copy_versions(windows_version(), windows_version(changed=4), windows_version(changed=4),
                                         during_analysis=windows_version(changed=5))
        self.assertFalse(result["ok"] or result["discarded"] or result["copy_attempted"], result)
        self.assertTrue(result["source_unchanged"])
        self.assertIn("copy before edit", result["error"]["message"])
        self.assertIn("ChangeTime=4->5", result["error"]["message"])
        self.assertIn("copy before close", result["cleanup_errors"][0])
        self.edit.assert_not_called()

    def test_changed_copy_attributes_on_open_are_not_discarded(self):
        changed = windows_version(changed=4, attributes=0x22)
        result = self.with_copy_versions(windows_version(), changed, changed)
        self.assertFalse(result["ok"] or result["discarded"] or result["copy_attempted"], result)
        self.assertIn("FileAttributes", result["error"]["message"])
        self.edit.assert_not_called()

    def test_changed_copy_attributes_on_close_are_not_discarded(self):
        result = self.with_copy_versions(windows_version(), windows_version(),
                                         windows_version(changed=4, attributes=0x22))
        self.assertFalse(result["ok"] or result["discarded"], result)
        self.assertTrue(result["copy_attempted"])
        self.assertIn("FileAttributes", result["cleanup_errors"][0])

    def test_copy_rewritten_with_same_bytes_while_open_is_preserved(self):
        rewritten = replace(windows_version(), changed=9, written=9)
        result = self.with_copy_versions(windows_version(), rewritten, rewritten)
        self.assertFalse(result["ok"] or result["discarded"] or result["copy_attempted"])
        self.assertIn("LastWriteTime=3->9", result["error"]["message"])
        self.assertEqual(next(self.root.glob("swcli-preview-*/*.SLDPRT")).read_bytes(), b"source")
        self.edit.assert_not_called()

    def test_copy_changed_during_close_with_unchanged_metadata_is_preserved(self):
        close_doc = self.app.CloseDoc.side_effect

        def change(title):
            Path(self.app.ActiveDoc.GetPathName).write_bytes(b"alter!")
            close_doc(title)

        self.app.CloseDoc.side_effect = change
        result = self.with_copy_versions(windows_version(), windows_version(), windows_version(changed=6))
        self.assertFalse(result["ok"] or result["discarded"], result)
        self.assertIn("file contents changed", result["cleanup_errors"][0])
        self.assertEqual(next(self.root.glob("swcli-preview-*/*.SLDPRT")).read_bytes(), b"alter!")

    def test_unknown_temporary_file_identity_is_never_unlinked(self):
        original = files.version

        def unavailable(stream):
            if self.app.CloseDoc.called and self.part.GetPathName != getattr(stream, "name", None):
                raise OSError("cannot read file identity")
            return original(stream)

        with mock.patch.object(files, "version", side_effect=unavailable):
            result = host.preview(self.ctx, self.plan)
        self.assertFalse(result["ok"] or result["discarded"], result)
        self.assertEqual(result["cleanup_errors"], ["cannot read file identity"])
        self.assertEqual(next(self.root.glob("swcli-preview-*/*.SLDPRT")).read_bytes(), b"source")

    def test_same_bytes_do_not_authorize_replaced_source(self):
        def replace_source(ctx, data, *, before_variable_mutation):
            replace_identical(Path(self.part.GetPathName))
            return self.edit.return_value

        self.edit.side_effect = replace_source
        result = host.preview(self.ctx, dict(self.plan, prepare_apply=True))
        self.assertFalse(result["ok"] or result["source_unchanged"], result)
        self.assertTrue(result["discarded"])
        self.assertNotIn("preview_id", result)

    def test_first_error_survives_cleanup_failure(self):
        self.edit.side_effect = RuntimeError("trial failed")
        self.app.CloseDoc.side_effect = RuntimeError("close failed")
        result = host.preview(self.ctx, self.plan)
        self.assertEqual(result["error"]["message"], "trial failed")
        self.assertTrue(result["copy_attempted"])
        self.assertFalse(result["discarded"])
        self.assertIn("close failed", result["cleanup_errors"])
        self.assertTrue(Path(self.app.ActiveDoc.GetPathName).exists())
        self.ctx.documents.forget.assert_not_called()

    def test_foreground_change_does_not_close_user_document(self):
        def switch(*args, **kwargs):
            self.app.ActiveDoc = self.part
            return self.edit.return_value
        self.edit.side_effect = switch
        result = host.preview(self.ctx, self.plan)
        self.assertFalse(result["ok"])
        self.assertNotIn("net_mm3", result)
        self.app.CloseDoc.assert_not_called()

    def test_source_changed(self):
        def change(*args, **kwargs):
            self.part.GetUpdateStamp += 1
            return self.edit.return_value
        self.edit.side_effect = change
        result = host.preview(self.ctx, self.plan)
        self.assertFalse(result["source_unchanged"])
        self.assertFalse(result["ok"])
        self.assertNotIn("net_mm3", result)

    def test_contract(self):
        validate_operation_request(PREVIEW, self.plan, **self.ids)
        for key in self.ids:
            with self.assertRaises(ValueError):
                validate_operation_request(PREVIEW, self.plan, **dict(self.ids, **{key: None}))
        for plan in (dict(self.plan, restore_before_feature="x"), dict(self.plan, changes=self.plan["changes"]*2)):
            with self.assertRaises(ValueError):
                validate_operation_request(PREVIEW, plan, **self.ids)

    def test_clients_and_receipts(self):
        args = ["document", "preview-variables", "--document", self.ids["document_id"],
                "--if-update-stamp", "7", "--lease", self.ids["lease_id"], "--plan", json.dumps(self.plan), "--json"]
        self.assertEqual(_typed_operation(build_parser().parse_args(args)), (PREVIEW, self.plan, True, *self.ids.values()))
        result = host.preview(self.ctx, self.plan)
        result.update(session_id="test", document=dict(title="part", path="part.SLDPRT", type=1, modified=False,
                      update_stamp=7, document_id=self.ids["document_id"], current=False, active=True))
        validate_operation_result(PREVIEW, result)
        for change in (dict(discarded=False), dict(source_unchanged=False), dict(cleanup_errors=["failed"]),
                       dict(net_mm3=3), dict(completed=["depth"]), dict(ok=False, error=dict(type="X", message="Y"))):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(PREVIEW, dict(result, **change))
        reply = dict(api_version="swcli/v1", request_id="trial", duration_ms=5, success=True, result=result)
        with mock.patch("swcli.sdk.client.call_daemon", return_value=reply) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=reply) as mcp:
            Client(session_id="test").document.preview_variables(**self.plan, **self.ids, request_id="trial")
            DaemonBridge(session_id="test").call("execute", dict(operation=PREVIEW, parameters=self.plan,
                                                                 request_id="trial", **self.ids))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (PREVIEW, self.plan))

    def prepare(self):
        from swcli.parametric_edits import APPLY

        docs = self.ctx.documents
        preview = host.preview(self.ctx, dict(self.plan, prepare_apply=True))
        self.assertTrue(preview["ok"], preview)
        self.part.IsOpenedReadOnly = False
        entry = Obj(document=self.part, document_id="d-zzzzzz")
        docs.resolve.return_value = entry
        self.apply_ctx = replace(self.ctx, operation=APPLY, entry=entry, document_id=entry.document_id)
        self.edit.reset_mock()
        self.measure = self.patch("measure_part_windows", return_value=dict(ok=True, metrics=dict(volume_mm3=10)))
        self.params = dict(self.plan, preview_id=preview["preview_id"])

    def test_apply_rejects_invalid_claims_and_consumes_matching_token(self):
        self.prepare()
        for ctx, params in [(replace(self.apply_ctx, session_id="other"), self.params),
                            (self.apply_ctx, dict(self.params, preview_id="pv-" + "0"*32))]:
            self.assertFalse(host.apply_preview(ctx, params)["attempted"])
            self.assertIsNotNone(ctx.documents.variable_preview)
        changed = dict(self.params, changes=[dict(self.plan["changes"][0], value=13)])
        self.assertFalse(host.apply_preview(self.apply_ctx, changed)["ok"])
        self.assertIsNone(self.ctx.documents.variable_preview)
        self.assertFalse(host.apply_preview(self.apply_ctx, self.params)["ok"])
        self.edit.assert_not_called()

    def test_apply_rechecks_target(self):
        self.prepare()
        docs = self.ctx.documents
        ticket = docs.variable_preview
        for obj, key, value in [(self.app, "Visible", True), (self.app, "GetDocumentCount", 2),
                                (self.part, "GetSaveFlag", True), (self.part, "GetUpdateStamp", 9),
                                (self.part, "IsOpenedReadOnly", True), (self.part, "IsOpenedViewOnly", True),
                                (self.part.ConfigurationManager.ActiveConfiguration, "Name", "other"),
                                (self.part.Extension, "HasDesignTable", True),
                                (self.app, "ActiveDoc", Obj()), (self.part, "GetPathName", "different"),
                                (docs._clock, "return_value", 310), (docs.require_lease, "return_value", None),
                                (self.measure, "return_value", dict(ok=True, metrics=dict(volume_mm3=12.)))]:
            docs.variable_preview = ticket
            with self.subTest(key=key), mock.patch.object(obj, key, value):
                self.assertFalse(host.apply_preview(self.apply_ctx, self.params)["attempted"])
        docs.variable_preview = replace(ticket, original=[{"value": 4}])
        self.assertFalse(host.apply_preview(self.apply_ctx, self.params)["attempted"])
        docs.variable_preview = ticket
        Path(self.part.GetPathName).write_bytes(b"changed")
        self.assertFalse(host.apply_preview(self.apply_ctx, self.params)["attempted"])
        self.edit.assert_not_called()

    def test_apply_checks_again_at_setter(self):
        self.prepare()

        def switched(ctx, plan, *, before_first_write, before_variable_mutation):
            self.part.GetSaveFlag = True
            before_first_write()
            self.fail("changed document accepted")

        self.edit.side_effect = switched
        result = host.apply_preview(self.apply_ctx, self.params)
        self.assertFalse(result["ok"] or result["attempted"])
        self.assertIn("unexpected active part state", result["error"]["message"])

    def test_apply_rejects_replaced_file_despite_matching_bytes_and_mtime(self):
        self.prepare()
        replace_identical(Path(self.part.GetPathName))
        result = host.apply_preview(self.apply_ctx, self.params)
        self.assertFalse(result["ok"] or result["attempted"] or result["may_have_changed"], result)
        self.assertIn("file identity", result["error"]["message"])
        self.assertIsNone(self.ctx.documents.variable_preview)
        self.measure.assert_not_called()
        self.edit.assert_not_called()

    def test_replacement_after_volume_check_is_rejected_before_first_write(self):
        self.prepare()
        write = mock.Mock()

        def replaced(ctx, plan, *, before_first_write, before_variable_mutation):
            replace_identical(Path(self.part.GetPathName))
            before_first_write()
            write()
            return self.edit.return_value

        self.edit.side_effect = replaced
        result = host.apply_preview(self.apply_ctx, self.params)
        self.assertFalse(result["ok"] or result["attempted"] or result["may_have_changed"], result)
        self.assertIn("file identity", result["error"]["message"])
        self.assertIsNone(self.ctx.documents.variable_preview)
        write.assert_not_called()

    def test_reused_file_number_does_not_override_a_new_change_time(self):
        self.prepare()
        prior = self.ctx.documents.variable_preview.source.version
        with mock.patch.object(files, "version", return_value=replace(prior, changed=prior.changed+1)):
            result = host.apply_preview(self.apply_ctx, self.params)
        self.assertFalse(result["ok"] or result["attempted"] or result["may_have_changed"])
        self.assertIn("file identity", result["error"]["message"])
        self.edit.assert_not_called()

    def test_reused_file_number_does_not_override_a_new_creation_time(self):
        self.prepare()
        ticket = self.ctx.documents.variable_preview
        self.ctx.documents.variable_preview = replace(ticket, source=replace(ticket.source, version=windows_version()))
        with mock.patch.object(files, "version", return_value=windows_version(created=5)):
            result = host.apply_preview(self.apply_ctx, self.params)
        self.assertFalse(result["ok"] or result["attempted"] or result["may_have_changed"])
        self.assertIn("file identity", result["error"]["message"])
        self.edit.assert_not_called()

    def test_reopened_metadata_alone_is_still_rejected(self):
        self.prepare()
        ticket = self.ctx.documents.variable_preview
        self.ctx.documents.variable_preview = replace(ticket, source=replace(ticket.source, version=windows_version()))
        reopened = windows_version(changed=4)
        with mock.patch.object(files, "version", return_value=reopened):
            result = host.apply_preview(self.apply_ctx, self.params)
        self.edit.assert_not_called()
        self.assertFalse(result["ok"] or result["attempted"] or result["may_have_changed"])
        self.assertIn("apply reopen", result["error"]["message"])
        self.assertIn("ChangeTime=2->4", result["error"]["message"])

    def test_digest_is_required_even_with_the_same_file_metadata(self):
        self.prepare()
        prior = self.ctx.documents.variable_preview.source.version
        Path(self.part.GetPathName).write_bytes(b"alter!")
        with mock.patch.object(files, "version", return_value=prior):
            result = host.apply_preview(self.apply_ctx, self.params)
        self.assertFalse(result["ok"] or result["attempted"] or result["may_have_changed"])
        self.assertIn("contents changed", result["error"]["message"])
        self.edit.assert_not_called()

    def test_dirty_flag_changed_during_final_disk_read_aborts_before_write(self):
        self.prepare()
        write = mock.Mock()
        capture = host.capture

        def dirty(*args, **kwargs):
            snapshot = capture(*args, **kwargs)
            self.part.GetSaveFlag = True
            return snapshot

        def checking(ctx, plan, *, before_first_write, before_variable_mutation):
            with mock.patch.object(host, "capture", side_effect=dirty):
                before_first_write()
            write()
            return self.edit.return_value

        self.edit.side_effect = checking
        result = host.apply_preview(self.apply_ctx, self.params)
        self.assertFalse(result["ok"] or result["attempted"] or result["may_have_changed"], result)
        self.assertIn("unexpected active part state", result["error"]["message"])
        write.assert_not_called()

    def test_post_write_replacement_preserves_mutation(self):
        self.prepare()

        def changed(ctx, plan, *, before_first_write, before_variable_mutation):
            before_first_write()
            self.part.GetSaveFlag = True
            replace_identical(Path(self.part.GetPathName))
            return dict(ok=True, attempted=True, may_have_changed=True, completed=["depth", "ForceRebuild3"],
                        cleanup_errors=[], parametric=dict(update_stamp=7))

        self.edit.side_effect = changed
        self.measure.side_effect = [dict(ok=True, metrics=dict(volume_mm3=v)) for v in (10, 12)]
        result = host.apply_preview(self.apply_ctx, self.params)
        self.assertFalse(result["ok"], result)
        self.assertTrue(result["attempted"] and result["may_have_changed"])
        self.assertIn("file identity", result["error"]["message"])
        self.assertIsNone(self.ctx.documents.variable_preview)

    def test_post_write_failure_preserves_mutation(self):
        self.prepare()

        def changed(ctx, plan, *, before_first_write, before_variable_mutation):
            before_first_write()
            self.part.GetSaveFlag = True
            return dict(ok=True, attempted=True, may_have_changed=True, completed=["depth", "ForceRebuild3"],
                        cleanup_errors=[], parametric=dict(update_stamp=7))

        self.edit.side_effect = changed
        result = host.apply_preview(self.apply_ctx, self.params)
        self.assertFalse(result["ok"])
        self.assertTrue(result["attempted"] and result["may_have_changed"])
        self.assertIn("volume differs", result["error"]["message"])
        self.assertFalse(host.apply_preview(self.apply_ctx, self.params)["attempted"])
        self.edit.assert_called_once()

    def test_apply_clients(self):
        from swcli.parametric_edits import APPLY
        params = dict(self.plan, preview_id="pv-" + "a"*32)
        validate_operation_request(APPLY, params, **self.ids)
        for bad in (self.plan, dict(params, preview_id="bad"), dict(params, prepare_apply=True),
                    dict(params, restore_before_feature="feature")):
            with self.assertRaises(ValueError):
                validate_operation_request(APPLY, bad, **self.ids)
        args = ["document", "apply-variables", "--document", self.ids["document_id"],
                "--if-update-stamp", "7", "--lease", self.ids["lease_id"], "--plan", json.dumps(params), "--json"]
        self.assertEqual(_typed_operation(build_parser().parse_args(args)), (APPLY, params, True, *self.ids.values()))
        for transport, invoke in [
            ("swcli.sdk.client.call_daemon", lambda: Client(session_id="test").document.apply_variables(
                **params, **self.ids, request_id="apply")),
            ("swcli.mcp.call_daemon", lambda: DaemonBridge(session_id="test").call("execute", dict(
                operation=APPLY, parameters=params, request_id="apply", **self.ids))),
        ]:
            reply = dict(api_version="swcli/v1", request_id="apply", duration_ms=1, success=False,
                         error=dict(code="ValueError", message="unknown preview"))
            with mock.patch(transport, return_value=reply) as send:
                invoke()
                self.assertEqual(send.call_args.args, (APPLY, params))
