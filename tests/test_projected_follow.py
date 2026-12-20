"""Portable parent-move controls, including real SDK and operation routing on fake CAD."""
from copy import copy, deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest import TestCase, mock

from swcli.daemon.documents import DocumentRegistry
from swcli.daemon import operations
from swcli.hosts.windows import _describe_document
from swcli.sdk import Client
from swcli.sdk.runtime import RemoteError
import test_projected_view

with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_projected_follow as gate


class Follow(TestCase):
    def setUp(self):
        self.f = f = test_projected_view.ProjectedView()
        f.setUp()
        self.addCleanup(f.doCleanups)
        result = f.call(gate.contract.CREATE, **f.ticket())
        self.assertTrue(result["ok"], result)
        self.top = f.doc.GetViews[0][2]
        # The transformation origin on this view is NOT its sheet position.
        self.top.ModelToViewTransform.ArrayData[10] += .003
        f.doc.GetSaveFlag = False
        f.app.GetProcessID = 81
        f.app.ActiveDoc, f.app.GetDocuments, f.app.GetDocumentCount = None, [], 0
        self.root = f.file.parent
        self.events = []
        self.autoclose = False
        self.bad_path = False
        self.hook = lambda: None
        self.patch(gate, "MODEL", sha256(f.source.read_bytes()).hexdigest())
        self.patch(gate, "DRAWING", sha256(f.file.read_bytes()).hexdigest())
        self.put = self.patch(gate, "_put", mock.Mock(side_effect=self.move))
        self.save = self.patch(gate.files, "save_active_windows_document", mock.Mock(side_effect=self.persist))
        self.close = mock.Mock(side_effect=self.close_native)
        for target in (gate.files, operations):
            self.patch(target, "open_windows_document_with_handle", self.open_native)
            self.patch(target, "close_active_windows_document", self.close)

    def patch(self, target, key, value):
        p = mock.patch.object(target, key, value)
        self.addCleanup(p.stop)
        return p.start()

    def record(self, **event):
        self.events.append(json.loads(json.dumps(event, allow_nan=False)))

    def open_native(self, path, *, app, mode, read_only, **_):
        self.assertEqual(mode, "resolved")
        part = path.endswith(".SLDPRT")
        self.assertEqual(read_only, part or app.GetProcessID != 81)
        obj = self.f.part if part else self.f.doc
        obj.GetPathName = path
        obj.IsOpenedReadOnly = read_only
        app.GetDocuments.append(obj)
        app.GetDocumentCount += 1
        app.ActiveDoc = obj
        state = dict(requested=mode, actual=mode, view_only=False, matches_request=True,
                     actual_read_only=read_only, options={})
        if part:
            for view in (self.f.front, self.top):
                view.GetReferencedModelName = str(self.f.source) if self.bad_path else path
        else:
            state.update(detailing_mode=False, resolved_count=2, unloaded_count=0, lightweight_count=0)
        return dict(ok=True, action="document.open", document=_describe_document(obj), path=path,
                    api_errors=0, api_warnings=0, configuration=None, read_only=read_only, open_mode=state), obj

    def move(self, view, xy):
        self.assertIs(view, self.f.front)
        self.assertEqual(xy, [.121, .11])
        for handle in (view, self.top):
            handle.Position[0] += gate.DX
            handle.GetOutline[0] += gate.DX
            handle.GetOutline[2] += gate.DX
            handle.ModelToViewTransform.ArrayData[9] += gate.DX
        self.f.doc.GetSaveFlag = True
        # Native drawing stamps can remain unchanged across a dirty transition.
        self.hook()

    def persist(self, *, app, document):
        self.assertIs(document, self.f.doc)
        before = _describe_document(document)
        Path(document.GetPathName).write_bytes(b"moved")
        document.GetSaveFlag = False
        document.GetUpdateStamp += 1
        return dict(ok=True, api_saved=True, document=before, document_after=_describe_document(document),
                    save_errors=0, save_warnings=0)

    def close_native(self, *, app, document, discard):
        self.assertIs(discard, False)
        self.assertFalse(document.GetSaveFlag)
        self.assertIs(document, app.ActiveDoc)
        app.GetDocuments.pop()
        if self.autoclose:
            app.GetDocuments.clear()
        app.ActiveDoc = app.GetDocuments[-1] if app.GetDocuments else None
        app.GetDocumentCount = len(app.GetDocuments)
        return dict(ok=True, action="document.close", closed=True, discard=False,
                    document=_describe_document(document))

    def writer(self):
        return gate.run_stage(self.f.app, self.f.source, self.f.file, self.root, self.record)

    def reader(self, report, pid=82, *, wrong_source=False):
        root = self.root / "reader"
        root.mkdir()
        app = self.f.app
        app.GetProcessID = pid
        registry = DocumentRegistry(app)

        def dispatch(operation, parameters, *, request_id, session_id, document_id,
                     expected_update_stamp, lease_id, **_):
            if operation == "daemon.runtime-status":
                result = dict(daemon_running=True, host_connected=True, sw_running=True,
                              daemon_sw_owned=True, daemon_sw_visible=False, daemon_reachable=True,
                              daemon_state="ready", daemon_sw_pid=pid, user_sw_running=False,
                              other_sw_running=False, visibility_source="top-level-windows",
                              visibility_current=True, sw_processes=[dict(process_id=pid, visible=False)],
                              pid_namespace="windows", process_scope="daemon-host", health={}, probe_errors=[])
            else:
                self.assertNotIn(operation, ("document.save", gate.contract.CREATE))
                result = operations.execute_operation(
                    app, operation, parameters, documents=registry, session_id=session_id,
                    document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id)
            if wrong_source and operation == gate.contract.INSPECT:
                result["source_document_id"] = "d-000000"
            response = dict(api_version="swcli/v1", request_id=request_id, success=result.get("ok", True),
                            duration_ms=1, result=result)
            if not response["success"]:
                error = result["error"]
                response["error"] = dict(code=error["type"], message=error["message"])
            return response

        with mock.patch("swcli.sdk.client.call_daemon", side_effect=dispatch):
            return gate.read_stage(Client(), report["model_path"], report["drawing_path"], root,
                                   json.loads(json.dumps(report)), self.record)

    def test_move_only_front_then_real_sdk_inspection(self):
        writer = self.writer()
        self.assertEqual(self.close.call_count, 2)
        reader = self.reader(writer)
        self.assertEqual(writer["saved"], reader["reopened"])
        self.assertEqual(writer["drawing_sha256"], sha256(b"moved").hexdigest())
        self.assertEqual(reader["drawing_sha256"], writer["drawing_sha256"])
        self.assertFalse(reader["native_verified"])
        self.assertEqual(self.f.file.read_bytes(), b"synthetic-drawing")
        self.put.assert_called_once()
        self.save.assert_called_once()
        self.assertEqual(self.close.call_count, 4)
        self.assertEqual(len([e for e in self.events if "sdk" in e and
                              e["sdk"]["result"].get("action") == gate.contract.INSPECT]), 1)

    def test_drawing_close_can_release_part(self):
        self.autoclose = True
        self.reader(self.writer())
        self.assertEqual(self.close.call_count, 2)

    def test_same_name_new_child_fails_before_save(self):
        def replace():
            self.f.doc.GetViews[0][2] = copy(self.top)
        self.hook = replace
        with self.assertRaisesRegex(ValueError, "native object identity"):
            self.writer()
        self.put.assert_called_once()
        self.save.assert_not_called()

    def test_stale_child_transform_despite_correct_position(self):
        def freeze():
            self.top.ModelToViewTransform.ArrayData[9] -= gate.DX
        self.hook = freeze
        with self.assertRaisesRegex(ValueError, "top wrong transform"):
            self.writer()
        self.save.assert_not_called()

    def test_foreign_path_matching_shape_is_rejected(self):
        self.bad_path = True
        with self.assertRaisesRegex(ValueError, "source"):
            self.writer()
        self.put.assert_not_called()

    def test_stamp_drift_after_confirmation_blocks_move(self):
        def record(**event):
            if event.get("intent") == "front.Position.put":
                self.f.doc.GetUpdateStamp += 1
        with self.assertRaisesRegex(ValueError, "stamp changed"):
            gate.run_stage(self.f.app, self.f.source, self.f.file, self.root, record)
        self.put.assert_not_called()

    def test_changed_original_prevents_save(self):
        self.hook = lambda: self.f.source.write_bytes(b"other model")
        with self.assertRaisesRegex(ValueError, "stage file changed"):
            self.writer()
        self.save.assert_not_called()

    def test_refuse_existing_stage_directory(self):
        (self.root / "v21-follow").mkdir()
        with self.assertRaises(FileExistsError):
            self.writer()
        self.put.assert_not_called()

    def test_malformed_writer_pair_rejected(self):
        result = self.writer()
        for i in (0, 1):
            for field, index in (("position_m", 0), ("outline_m", 2), ("transform", 10), ("source_same", 0)):
                with self.subTest(i=i, field=field):
                    bad = deepcopy(result["moved"])
                    bad["views"][i][field][index] = True if field == "source_same" else .001
                    with self.assertRaises(ValueError):
                        gate.check_translation(result["before"], bad, gate.DX)

    def test_uncertain_write_never_retried_or_saved(self):
        self.put.side_effect = RuntimeError("unknown")
        with self.assertRaisesRegex(RuntimeError, "unknown"):
            self.writer()
        self.put.assert_called_once()
        self.save.assert_not_called()
        self.close.assert_not_called()
        self.assertEqual([e["intent"] for e in self.events if "intent" in e], ["front.Position.put"])
        self.assertFalse(any("returned" in e for e in self.events))

    def test_swapped_child_between_rebuild_and_save(self):
        def record(**event):
            if event.get("intent") == "drawing.Save3":
                self.f.doc.GetViews[0][2] = copy(self.top)
        with self.assertRaisesRegex(ValueError, "native object identity"):
            gate.run_stage(self.f.app, self.f.source, self.f.file, self.root, record)
        self.put.assert_called_once()
        self.save.assert_not_called()

    def test_reader_detects_different_transform_even_when_position_matches(self):
        result = self.writer()
        self.top.ModelToViewTransform.ArrayData[9] -= gate.DX
        with self.assertRaisesRegex(ValueError, "top wrong transform"):
            self.reader(result)
        self.save.assert_called_once()

    def test_reader_rejects_original_source_resolution(self):
        result = self.writer()
        self.bad_path = True
        with self.assertRaises(RemoteError):
            self.reader(result)
        self.assertFalse(self.events[-1]["sdk"]["result"]["ok"])

    def test_corrupt_reader_binding_retains_protocol_evidence(self):
        with self.assertRaises(gate.ProtocolError):
            self.reader(self.writer(), wrong_source=True)
        self.assertEqual(self.events[-1]["invalid_sdk"]["result"]["source_document_id"], "d-000000")

    def test_save_warning_retains_exact_receipt_and_digest(self):
        self.save.side_effect = lambda **kw: dict(self.persist(**kw), save_warnings=1)
        with self.assertRaisesRegex(ValueError, "drawing save failed"):
            self.writer()
        self.save.assert_called_once()
        self.assertEqual(self.events[-2]["native_save"]["save_warnings"], 1)
        self.assertEqual(self.events[-1]["saved_sha256"], sha256(b"moved").hexdigest())
        self.close.assert_not_called()

    def test_same_cad_host_cannot_prove_independent_read(self):
        with self.assertRaisesRegex(ValueError, "independent hidden host"):
            self.reader(self.writer(), pid=81)

    def test_reader_rejects_changed_saved_file_before_open(self):
        result = self.writer()
        Path(result["drawing_path"]).write_bytes(b"replaced")
        with self.assertRaisesRegex(ValueError, "unexpected input"):
            self.reader(result)
        self.assertEqual(self.f.app.GetDocumentCount, 0)
