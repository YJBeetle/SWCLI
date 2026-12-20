"""Real SDK contracts, registry and projected-view adapter, simulated CAD and part receipts."""
from copy import copy
from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest import TestCase, mock

from swcli.daemon import operations
from swcli.daemon.documents import DocumentRegistry
from swcli.hosts.windows import _describe_document
from swcli.sdk import Client
from swcli.sdk.runtime import RemoteError
from test_feature_depth_operations import state, wire_result
import test_projected_view

with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_projected_depth_sdk as gate


def metrics(depth):
    return dict(solid_body_count=1, volume_mm3=60 * depth, surface_area_mm2=120 + 32 * depth,
                centroid_mm=dict(x=0, y=0, z=depth / 2))


def faces(depth):
    result = []
    for axis, area in enumerate((6 * depth, 10 * depth, 60)):
        for sign, point in ((-1, [-5, -3, 0]), (1, [5, 3, depth])):
            normal = [sign if j == axis else 0 for j in range(3)]
            plane = dict(point_mm=point, surface_normal=normal, outward_normal=normal)
            geometry = dict(available=True, plane=plane, coordinate_system="part-model",
                            boundary="untrimmed-surface", face_normal_opposes_surface=False)
            result.append(dict(kind="face", surface_kind="plane", area_mm2=area, area_accuracy="approximate",
                               surface_geometry=geometry, entity_id="e-abcde" + str(len(result))))
    return dict(entities=result, body_count=1, face_count=6, scope="single-solid-part-faces")


class Depth(TestCase):
    def setUp(self):
        self.f = f = test_projected_view.ProjectedView()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.sheet.GetProperties2[4] = 1
        f.selected.append(f.front)
        self.top = f.create_native(.12, .06, 0., False)
        f.selected.clear()
        f.part.ConfigurationManager.ActiveConfiguration.Name = "Default"
        f.front.ReferencedConfiguration = self.top.ReferencedConfiguration = "Default"
        f.app.ActiveDoc, f.app.GetDocuments, f.app.GetDocumentCount = None, [], 0
        self.root = f.file.parent
        self.commands, self.events = [], []
        self.pid, self.autoclose = 101, True
        self.hook = lambda operation, result: None
        self.patch(gate, "INPUT", tuple(sha256(p.read_bytes()).hexdigest() for p in (f.source, f.file)))
        self.patch(operations, "open_windows_document_with_handle", self.open)
        self.patch(operations, "close_active_windows_document", self.close)
        self.patch(operations, "save_active_windows_document", self.save)
        self.patch(operations, "rebuild_active_windows_document", self.rebuild)
        patcher = mock.patch("swcli.sdk.client.call_daemon", side_effect=self.dispatch)
        patcher.start()
        self.addCleanup(patcher.stop)

    def patch(self, obj, key, value):
        p = mock.patch.object(obj, key, value)
        p.start()
        self.addCleanup(p.stop)

    def project(self, depth):
        front = self.f.front
        front.GetOutline = [.1058, .0998, .1342, .1202]
        front.ModelToViewTransform.ArrayData[11] = -.001 * depth
        self.top.ModelToViewTransform.ArrayData[10] = .06 + .001 * depth
        self.top.GetOutline = [.1058, .0558 - .001 * depth, .1342, .0642 + .001 * depth]

    def open(self, path, *, app, mode, read_only, **_):
        data = Path(path).read_bytes()
        self.assertNotEqual(Path(path).parent, self.root)
        part = path.endswith(".SLDPRT")
        obj = self.f.part if part else self.f.doc
        obj.GetPathName, obj.GetSaveFlag, obj.IsOpenedReadOnly = path, False, read_only
        obj.GetUpdateStamp = 7
        app.GetDocuments.append(obj)
        app.GetDocumentCount += 1
        app.ActiveDoc = obj
        actual = dict(requested=mode, actual="resolved", matches_request=True, actual_read_only=read_only,
                      view_only=False, options={})
        if part:
            self.depth = 5 if data == b"5mm" else 3
            self.f.front.GetReferencedModelName = self.top.GetReferencedModelName = path
        else:
            self.project(5 if data == b"5mm" else 3)
            actual.update(detailing_mode=False, resolved_count=2, unloaded_count=0, lightweight_count=0)
        return dict(ok=True, action="document.open", path=path, document=_describe_document(obj),
                    api_errors=0, api_warnings=0, configuration=None, read_only=read_only, open_mode=actual), obj

    def close(self, *, app, document, discard):
        self.assertFalse(discard or document.GetSaveFlag)
        self.assertIs(app.GetDocuments.pop(), document)
        if self.autoclose:
            app.GetDocuments.clear()
        app.GetDocumentCount = len(app.GetDocuments)
        app.ActiveDoc = app.GetDocuments[-1] if app.GetDocuments else None
        return dict(ok=True, action="document.close", closed=True, discard=False, document=_describe_document(document))

    def save(self, *, app, document):
        self.assertIs(document, app.ActiveDoc)
        self.assertFalse(document.IsOpenedReadOnly)
        before = _describe_document(document)
        Path(document.GetPathName).write_bytes(b"5mm")
        document.GetSaveFlag = False
        document.GetUpdateStamp += 1
        return dict(ok=True, action="document.save", document=before, document_after=_describe_document(document),
                    api_saved=True, save_errors=0, save_warnings=0, save_error_names=[], save_warning_names=[])

    def rebuild(self, *, document, force, top_only, **_):
        self.assertIs(document, self.f.doc)
        self.project(self.depth)
        document.GetSaveFlag = True
        diagnostics = dict(healthy=True, issues=[], issue_count=0, scanned_feature_count=4, truncated=False, limit=500)
        return dict(ok=True, action="document.rebuild", force=force, top_only=top_only, rebuilt=True,
                    needs_rebuild_before=1, needs_rebuild_after=0, diagnostics=diagnostics,
                    document=_describe_document(document))

    def model(self, op, params, document_id, session, stamp, lease_id):
        entry = self.registry.resolve(document_id, session_id=session)
        part = self.f.part
        self.assertIs(entry.document, part)
        self.assertEqual(stamp, part.GetUpdateStamp)
        edit = wire_result()
        feature = edit["feature"]
        if op == "feature.set-depth":
            self.assertIsNotNone(self.registry.require_lease(entry, session_id=session, lease_id=lease_id))
            self.assertFalse(part.IsOpenedReadOnly)
            self.assertEqual(params, dict(feature_id=feature["feature_id"], depth_mm=5))
            self.assertEqual(self.depth, 3)
            self.depth, part.GetSaveFlag, part.GetUpdateStamp = 5, True, 12
            edit.update(before_depth_mm=3, requested_depth_mm=5, measurement_before=metrics(3),
                        measurement_after=metrics(5))
            edit["definition_after"]["depth_mm"] = 5
            result = edit
        elif op == "document.measure":
            body = dict(metrics(self.depth), index=0)
            body.pop("solid_body_count")
            result = dict(scope="sum-of-solid-bodies", coordinate_system="part-model",
                          method="native-body-mass-properties", metrics=metrics(self.depth), bodies=[body])
        else:
            snapshot = state(stamp, False)
            result = dict(observation=dict(before=snapshot, after=snapshot, unchanged=True))
            if op == "feature.list":
                result.update(scope="part-extrusions", features=[feature], count=1)
            elif op == "feature.inspect":
                result.update(feature=feature, definition=dict(edit["definition_after"], depth_mm=self.depth))
            else:
                self.assertEqual(op, "entity.list")
                result.update(faces(self.depth))
        return dict(result, ok=True, action=op, session_id=session,
                    document=self.registry.describe(entry, session_id=session))

    def dispatch(self, op, params, *, session_id, request_id, document_id, expected_update_stamp, lease_id, **_):
        self.commands.append(op)
        if op == "daemon.runtime-status":
            result = dict(daemon_running=True, host_connected=True, sw_running=True,
                          daemon_sw_owned=True, daemon_sw_visible=False, daemon_reachable=True,
                          daemon_state="ready", daemon_sw_pid=self.pid, user_sw_running=False,
                          other_sw_running=False, visibility_source="top-level-windows",
                          visibility_current=True, sw_processes=[dict(process_id=self.pid, visible=False)],
                          pid_namespace="windows", process_scope="daemon-host", health={}, probe_errors=[])
        elif op.startswith("feature.") or op in ("document.measure", "entity.list"):
            result = self.model(op, params, document_id, session_id, expected_update_stamp, lease_id)
        else:
            result = operations.execute_operation(
                self.f.app, op, params, documents=self.registry, session_id=session_id,
                document_id=document_id, expected_update_stamp=expected_update_stamp, lease_id=lease_id)
        self.hook(op, result)
        envelope = dict(api_version="swcli/v1", request_id=request_id, success=result.get("ok", True),
                        duration_ms=1, result=result)
        if not envelope["success"]:
            error = result["error"]
            envelope["error"] = dict(code=error["type"], message=error["message"])
        return envelope

    def record(self, **event):
        self.events.append(json.loads(json.dumps(event, allow_nan=False)))

    def writer(self):
        self.registry = DocumentRegistry(self.f.app)
        return gate.run_stage(Client(), self.f.source, self.f.file, self.root, self.record)

    def reader(self, writer, pid=102):
        self.pid = pid
        self.registry = DocumentRegistry(self.f.app)
        root = self.root / "reader"
        root.mkdir()
        return gate.read_stage(Client(), writer["model_path"], writer["drawing_path"], root,
                               json.loads(json.dumps(writer)), self.record)

    def test_single_edit_two_saves_then_independent_sdk_reopen(self):
        writer = self.writer()
        self.assertEqual(self.commands.count("feature.set-depth"), 1)
        self.assertEqual(self.commands.count("document.rebuild"), 1)
        self.assertEqual(self.commands.count("document.save"), 2)
        self.commands.clear()
        reader = self.reader(writer)
        self.assertEqual(reader["reopened"], writer["saved"])
        for kind in ("model", "drawing"):
            self.assertNotEqual(writer[kind + "_path"], reader[kind + "_path"])
            self.assertEqual(writer[kind + "_sha256"], reader[kind + "_sha256"])
        self.assertEqual(self.commands.count("drawing.projected-view.inspect"), 1)
        self.assertFalse({"feature.set-depth", "document.rebuild", "document.save"}.intersection(self.commands))
        self.assertFalse(reader["native_verified"])

    def test_surviving_model_closed_without_discard(self):
        self.autoclose = False
        self.reader(self.writer())
        self.assertEqual(self.commands.count("document.close"), 7)
        self.assertEqual(self.f.app.GetDocumentCount, 0)

    def test_prior_directory_reference_blocks_edit_before_mutation(self):
        def prior(op, result):
            if op == "document.open" and result["document"]["type"] == 3:
                self.top.GetReferencedModelName = str(self.f.source)
        self.hook = prior
        with self.assertRaisesRegex(RemoteError, "source"):
            self.writer()
        self.assertNotIn("feature.set-depth", self.commands)
        self.assertNotIn("document.save", self.commands)

    def test_same_path_but_different_model_object(self):
        def misbind(op, result):
            if op == "document.open" and result["document"]["type"] == 3:
                self.top.ReferencedDocument = copy(self.f.part)
        self.hook = misbind
        with self.assertRaisesRegex(RemoteError, "identity"):
            self.writer()
        self.assertNotIn("feature.set-depth", self.commands)

    def test_reader_rejects_same_name_unrelated_parent(self):
        writer = self.writer()
        self.commands.clear()
        self.top.GetBaseView = copy(self.f.front)
        with self.assertRaisesRegex(RemoteError, "identity"):
            self.reader(writer)
        self.assertNotIn("document.save", self.commands)

    def test_stale_top_despite_rebuild_ok_and_both_saves(self):
        def freeze(op, _):
            if op == "document.rebuild":
                self.project(3)
        self.hook = freeze
        with self.assertRaisesRegex(ValueError, "top outline"):
            self.writer()
        self.assertEqual(self.commands.count("document.save"), 2)
        self.assertEqual(self.commands.count("feature.set-depth"), 1)
        self.assertEqual(len([e for e in self.events if "saved_path" in e]), 2)
        self.assertFalse(any("writer" in e for e in self.events))

    def test_front_outline_shift_while_top_correct(self):
        def drift(op, _):
            if op == "document.rebuild":
                self.f.front.GetOutline[1] -= .0005
        self.hook = drift
        with self.assertRaisesRegex(ValueError, "front outline"):
            self.writer()

    def test_right_size_wrong_transform(self):
        def skew(op, _):
            if op == "document.rebuild":
                self.top.ModelToViewTransform.ArrayData[10] -= .002
        self.hook = skew
        with self.assertRaisesRegex(ValueError, "top outline"):
            self.writer()

    def test_reader_detects_changed_transform_despite_matching_2d_outline(self):
        writer = self.writer()
        def skew(op, _):
            if op == "document.open":
                self.top.ModelToViewTransform.ArrayData[11] += .001
        self.hook = skew
        with self.assertRaisesRegex(ValueError, "reopened view differs"):
            self.reader(writer)

    def test_wrong_geometry_before_edit(self):
        def wrong(op, result):
            if op == "entity.list":
                result["entities"][-1]["surface_geometry"]["plane"]["point_mm"][2] = 4
        self.hook = wrong
        with self.assertRaisesRegex(ValueError, "face location"):
            self.writer()
        self.assertNotIn("feature.set-depth", self.commands)

    def test_rebuild_error_stops_before_drawing_save(self):
        def incomplete(op, result):
            if op == "document.rebuild":
                result["needs_rebuild_after"] = 1
        self.hook = incomplete
        with self.assertRaisesRegex(ValueError, "rebuild"):
            self.writer()
        self.assertEqual(self.commands.count("document.save"), 1)
        self.assertEqual(self.commands.count("document.rebuild"), 1)

    def test_clean_save_must_be_proven_on_document_after(self):
        def dirty(op, result):
            if op == "document.save":
                result["document_after"]["modified"] = True
        self.hook = dirty
        with self.assertRaisesRegex(ValueError, "save"):
            self.writer()
        self.assertEqual(self.commands.count("document.save"), 1)
        self.assertNotIn("document.rebuild", self.commands)
        self.assertIn("saved_path", self.events[-1])

    def test_wrong_saved_bytes_stop_reader_before_open(self):
        writer = self.writer()
        Path(writer["model_path"]).write_bytes(b"foreign")
        self.commands.clear()
        with self.assertRaisesRegex(ValueError, "source pair"):
            self.reader(writer)
        self.assertNotIn("document.open", self.commands)

    def test_reader_must_be_independent(self):
        writer = self.writer()
        self.commands.clear()
        with self.assertRaisesRegex(ValueError, "fresh"):
            self.reader(writer, self.pid)
        self.assertEqual(self.commands, ["daemon.runtime-status"])

    def test_existing_root_is_never_reused(self):
        prior = self.root / "v21-depth"
        prior.mkdir()
        with self.assertRaises(FileExistsError):
            self.writer()
        self.assertNotIn("document.open", self.commands)
        self.assertEqual(list(prior.iterdir()), [])

    def test_source_changed_during_writer_stops_before_part_save(self):
        def replace_source(op, _):
            if op == "feature.set-depth":
                self.f.source.write_bytes(b"unexpected input change")
        self.hook = replace_source
        with self.assertRaisesRegex(ValueError, "changed unexpectedly"):
            self.writer()
        self.assertEqual(self.commands.count("feature.set-depth"), 1)
        self.assertNotIn("document.save", self.commands)

    def test_rebuild_cannot_silently_change_source_state(self):
        def changed_source(op, _):
            if op == "document.rebuild":
                self.f.part.GetUpdateStamp += 1
        self.hook = changed_source
        with self.assertRaisesRegex(ValueError, "document state changed"):
            self.writer()
        self.assertEqual(self.commands.count("document.save"), 1)
        self.assertEqual(self.commands.count("feature.set-depth"), 1)

    def test_writer_requires_original_pair(self):
        self.f.file.write_bytes(b"unprojected")
        with self.assertRaisesRegex(ValueError, "source pair"):
            self.writer()
        self.assertNotIn("document.open", self.commands)
