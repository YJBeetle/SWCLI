import io
import json
import os
import subprocess
import tempfile
from contextlib import contextmanager
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from swcli import PROTOCOL_VERSION
from swcli.daemon import client, operations, server
import swcli.daemon.main as daemon_main
from swcli.hosts.native_trace import native_call
from swcli.daemon.documents import (
    DocumentLeaseConflict,
    DocumentNotFound,
    DocumentPathConflict,
    DocumentRegistry,
    NoCurrentDocument,
    SketchNotFound,
)
from swcli.daemon.main import (
    _read_startup_failure,
    _read_startup_host,
    _terminate_spawned_daemon,
    is_local_daemon_unreachable_error,
    require_remote_bind_opt_in,
    restart_daemon,
    start_daemon,
)


class DaemonProtocolTests(unittest.TestCase):
    class FakeDocument:
        def __init__(self, title, path, document_type=1):
            self.title = title
            self.path = path
            self.document_type = document_type

        def GetTitle(self):
            return self.title

        def GetPathName(self):
            return self.path

        def GetType(self):
            return self.document_type

        def GetSaveFlag(self):
            return False

    class FakeApp:
        def __init__(self, documents=(), active=None):
            self.documents = list(documents)
            self.ActiveDoc = active

        def GetDocumentCount(self):
            return len(self.documents)

        def GetDocuments(self):
            return tuple(self.documents)

        def GetOpenDocumentByName(self, path):
            return next(
                (document for document in self.documents if document.path == path),
                None,
            )

    def test_resolve_only_reads_saved_paths_and_expires_replaced_handles(self):
        docs = [self.FakeDocument(str(i), f"{i}.sldprt") for i in range(5)]
        app = self.FakeApp(docs, docs[0])
        registry = DocumentRegistry(app)
        entry = registry.register(docs[0])
        for doc in docs:
            doc.GetPathName = mock.Mock(wraps=doc.GetPathName)
            for member in ("GetTitle", "GetType", "GetSaveFlag", "GetUpdateStamp"):
                setattr(doc, member, mock.Mock(side_effect=AssertionError(member)))
        self.assertIs(registry.resolve(entry.document_id), entry)
        for doc in docs:
            doc.GetPathName.assert_called_once_with()
            doc.GetUpdateStamp.assert_not_called()
        app.documents[0] = self.FakeDocument("replacement", docs[0].path)
        with self.assertRaises(DocumentNotFound):
            registry.resolve(entry.document_id)

    def test_stamp_conflicts_read_only_the_live_stamp_after_resolve(self):
        from swcli.daemon import operations
        doc = self.FakeDocument("target", "target.sldprt")
        app = self.FakeApp([doc], doc)
        registry = DocumentRegistry(app)
        entry = registry.register(doc)
        stamps = iter([12, 14, None])
        doc.GetUpdateStamp = mock.Mock(spec=lambda: None, side_effect=lambda: next(stamps))
        for member in ("GetTitle", "GetType", "GetSaveFlag"):
            setattr(doc, member, mock.Mock(side_effect=AssertionError(member)))
        for expected, error in ((11, operations.DocumentUpdateConflict),
                                (12, operations.DocumentUpdateConflict),
                                (14, operations.DocumentUpdateStampUnavailable)):
            with self.assertRaises(error):
                operations.execute_operation(
                    app, "sketch.rectangle", {"plane": "front", "width_mm": 20, "height_mm": 10},
                    documents=registry, document_id=entry.document_id, expected_update_stamp=expected,
                )
        self.assertEqual(doc.GetUpdateStamp.call_count, 3)

    def test_unsaved_document_key_still_uses_type_and_casefolded_title(self):
        from swcli.daemon.documents import _document_key
        doc = self.FakeDocument("PartA", "", 1)
        self.assertEqual(_document_key(doc), ("unsaved", 1, "parta"))
        doc.document_type = 2
        self.assertEqual(_document_key(doc), ("unsaved", 2, "parta"))

    def test_list_scans_once_and_refreshes_reopened_document(self):
        docs = [self.FakeDocument(str(i), f"{i}.sldprt") for i in range(5)]
        app = self.FakeApp(docs, docs[0])
        registry = DocumentRegistry(app)
        from swcli.daemon import documents
        with mock.patch.object(documents, "_describe_document", wraps=documents._describe_document) as read:
            first = registry.list(session_id="a")["documents"]
            self.assertEqual(read.call_count, len(docs))
        registry.use(first[0]["document_id"], session_id="a")
        app.documents[0] = self.FakeDocument("replacement", docs[0].path)
        app.ActiveDoc = docs[1]
        second = registry.list(session_id="a")
        self.assertIsNone(second["current_document_id"])
        self.assertNotEqual(first[0]["document_id"], second["documents"][0]["document_id"])
        self.assertTrue(second["documents"][1]["active"])
        self.assertFalse(second["documents"][0]["active"])
        self.assertTrue(first[0]["active"])

    def test_host_description_reports_solidworks_language(self):
        class App:
            RevisionNumber = "33.5.0"
            Visible = False

            @staticmethod
            def GetCurrentLanguage():
                return "chinese-simplified"

            @staticmethod
            def GetProcessID():
                return 1234

        app = App()

        description = server._describe_app(
            app, 0.5, owned_by_daemon=True
        )

        self.assertEqual("33.5.0", description["solidworks_revision"])
        self.assertEqual("chinese-simplified", description["language"])

    def test_document_registry_uses_short_ids_and_session_current(self):
        first = self.FakeDocument("first.SLDPRT", "C:\\first.SLDPRT")
        second = self.FakeDocument("second.SLDPRT", "C:\\second.SLDPRT")
        app = self.FakeApp([first, second], active=second)
        registry = DocumentRegistry(app)

        first_entry = registry.register(first)
        second_entry = registry.register(second)
        registry.set_current(first_entry, session_id="agent-a")
        registry.set_current(second_entry, session_id="agent-b")

        self.assertRegex(first_entry.document_id, r"^d-[0-9a-hjkmnp-tv-z]{6}$")
        self.assertNotEqual(first_entry.document_id, second_entry.document_id)
        self.assertIs(
            registry.resolve(None, session_id="agent-a").document, first
        )
        self.assertIs(
            registry.resolve(None, session_id="agent-b").document, second
        )

    def test_active_selector_is_one_shot_and_does_not_change_current(self):
        first = self.FakeDocument("first.SLDPRT", "C:\\first.SLDPRT")
        second = self.FakeDocument("second.SLDPRT", "C:\\second.SLDPRT")
        app = self.FakeApp([first, second], active=second)
        registry = DocumentRegistry(app)
        first_entry = registry.register(first)
        registry.set_current(first_entry, session_id="default")

        active_entry = registry.resolve("active", session_id="default")

        self.assertIs(active_entry.document, second)
        self.assertIs(
            registry.resolve(None, session_id="default").document, first
        )

    @mock.patch("swcli.daemon.operations.open_windows_document_with_handle")
    def test_open_registers_exact_document_returned_by_opendoc6(self, open_document):
        previous = self.FakeDocument("previous.SLDPRT", "C:\\previous.SLDPRT")
        opened = self.FakeDocument("opened.SLDPRT", "C:\\opened.SLDPRT")
        app = self.FakeApp([previous, opened], active=previous)
        app.GetOpenDocumentByName = mock.Mock(
            side_effect=AssertionError("document must not be looked up again")
        )
        registry = DocumentRegistry(app)
        open_document.return_value = (
            {
                "ok": True,
                "action": "document.open",
                "document": {
                    "title": opened.title,
                    "path": opened.path,
                    "type": opened.document_type,
                    "modified": False,
                },
            },
            opened,
        )

        result = operations.execute_operation(
            app,
            "document.open",
            {"path": opened.path},
            documents=registry,
        )

        entry = registry.resolve(result["document"]["document_id"])
        self.assertIs(entry.document, opened)
        self.assertIsNot(entry.document, previous)

    @mock.patch("swcli.daemon.operations.create_part_windows_with_handle")
    def test_create_registers_unsaved_handle_and_changes_only_callers_current(
        self, create
    ):
        previous = self.FakeDocument("previous.SLDPRT", "C:\\previous.SLDPRT")
        created = self.FakeDocument("Part1", "")
        app = self.FakeApp([previous, created], active=previous)
        registry = DocumentRegistry(app)
        previous_entry = registry.register(previous)
        registry.set_current(previous_entry, session_id="other-agent")
        create.return_value = (
            {"ok": True, "action": "document.create", "created": True},
            created,
        )

        result = operations.execute_operation(
            app, "document.create", {}, documents=registry, session_id="modeler"
        )
        self.assertIs(registry.resolve(None, session_id="modeler").document, created)
        self.assertIs(
            registry.resolve(None, session_id="other-agent").document, previous
        )
        self.assertFalse(result["document"]["active"])
        self.assertTrue(result["document"]["current"])

    @mock.patch("swcli.daemon.operations.create_part_windows_with_handle")
    def test_failed_creation_without_handle_preserves_current_document(self, create):
        previous = self.FakeDocument("previous.SLDPRT", "C:\\previous.SLDPRT")
        app = self.FakeApp([previous], active=previous)
        registry = DocumentRegistry(app)
        registry.set_current(registry.register(previous), session_id="default")
        create.return_value = (
            {
                "ok": False,
                "action": "document.create",
                "error": {"type": "NewDocumentFailed", "message": "failed"},
            },
            None,
        )
        result = operations.execute_operation(
            app, "document.create", {}, documents=registry
        )
        self.assertFalse(result["ok"])
        self.assertIs(registry.resolve(None).document, previous)

    @mock.patch("swcli.daemon.operations.create_rectangle_sketch_windows_with_handle")
    def test_rectangle_guards_and_registers_exact_feature_without_changing_current(
        self, create
    ):
        target = self.FakeDocument("Part1", "")
        target.GetUpdateStamp = lambda: 0
        foreground = self.FakeDocument("Part2", "")
        app = self.FakeApp([target, foreground], active=foreground)
        registry = DocumentRegistry(app)
        entry = registry.register(target)
        other_entry = registry.register(foreground)
        registry.set_current(other_entry, session_id="modeler")
        lease = registry.acquire_lease(entry, session_id="modeler", ttl_seconds=60)
        values = {"plane": "front", "width_mm": 100, "height_mm": 50}
        with self.assertRaises(DocumentLeaseConflict):
            operations.execute_operation(
                app,
                "sketch.rectangle",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="contender",
            )
        with self.assertRaises(operations.DocumentUpdateConflict):
            operations.execute_operation(
                app,
                "sketch.rectangle",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="modeler",
                lease_id=lease["lease_id"],
                expected_update_stamp=1,
            )
        create.assert_not_called()
        feature = SimpleNamespace(GetID=lambda: 1)
        create.return_value = (
            {"ok": True, "action": "sketch.rectangle", "sketch": {"name": "rectangle"}},
            feature,
        )

        @contextmanager
        def activate(selected):
            self.assertIs(selected, entry)
            app.ActiveDoc = target
            try:
                yield
            finally:
                app.ActiveDoc = foreground

        with mock.patch.object(registry, "temporarily_activate", side_effect=activate):
            result = operations.execute_operation(
                app,
                "sketch.rectangle",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="modeler",
                lease_id=lease["lease_id"],
                expected_update_stamp=0,
            )
        create.assert_called_once_with(
            app=app,
            document=target,
            plane="front",
            width_mm=100.0,
            height_mm=50.0,
            center_x_mm=0.0,
            center_y_mm=0.0,
        )
        self.assertFalse(result["document"]["current"])
        self.assertFalse(result["document"]["active"])
        self.assertIs(registry.resolve(None, session_id="modeler"), other_entry)
        sketch_id = result["sketch"]["sketch_id"]
        self.assertRegex(sketch_id, "^s-[a-z0-9]{6}$")
        self.assertIs(registry.resolve_sketch(entry, sketch_id), feature)
        with self.assertRaises(SketchNotFound):
            registry.resolve_sketch(other_entry, sketch_id)
        registry.forget(entry.document_id)
        self.assertFalse(entry.sketches)
        with self.assertRaises(SketchNotFound):
            registry.resolve_sketch(entry, sketch_id)

    @mock.patch("swcli.daemon.operations.create_circle_sketch_windows_with_handle")
    def test_circle_guards_and_registers_partial_sketch_in_exact_document(self, create):
        target = self.FakeDocument("Part1", "")
        target.GetUpdateStamp = lambda: 0
        foreground = self.FakeDocument("Part2", "")
        app = self.FakeApp([target, foreground], active=foreground)
        registry = DocumentRegistry(app)
        entry = registry.register(target)
        other = registry.register(foreground)
        registry.set_current(other, session_id="modeler")
        lease = registry.acquire_lease(entry, session_id="modeler", ttl_seconds=60)
        values = {"plane": "top", "radius_mm": 8}
        with self.assertRaises(DocumentLeaseConflict):
            operations.execute_operation(
                app,
                "sketch.circle",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="contender",
            )
        with self.assertRaises(operations.DocumentUpdateConflict):
            operations.execute_operation(
                app,
                "sketch.circle",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="modeler",
                lease_id=lease["lease_id"],
                expected_update_stamp=1,
            )
        create.assert_not_called()
        feature = SimpleNamespace(GetID=lambda: 1)
        create.return_value = (
            {
                "ok": False,
                "action": "sketch.circle",
                "sketch": {"name": "circle"},
                "error": {"type": "SketchVerificationFailed", "message": "failed"},
            },
            feature,
        )

        @contextmanager
        def activate(selected):
            self.assertIs(selected, entry)
            app.ActiveDoc = target
            try:
                yield
            finally:
                app.ActiveDoc = foreground

        with mock.patch.object(registry, "temporarily_activate", side_effect=activate):
            result = operations.execute_operation(
                app,
                "sketch.circle",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="modeler",
                lease_id=lease["lease_id"],
                expected_update_stamp=0,
            )
        create.assert_called_once_with(
            app=app,
            document=target,
            plane="top",
            radius_mm=8.0,
            center_x_mm=0.0,
            center_y_mm=0.0,
        )
        self.assertFalse(result["document"]["active"])
        self.assertFalse(result["document"]["current"])
        self.assertIs(registry.resolve(None, session_id="modeler"), other)
        self.assertIs(
            registry.resolve_sketch(entry, result["sketch"]["sketch_id"]), feature
        )

    @mock.patch("swcli.daemon.operations.create_polygon_sketch_windows_with_handle")
    def test_polygon_guards_and_registers_metadata_free_partial_sketch_in_exact_document(self, create):
        target = self.FakeDocument("Part1", "")
        target.GetUpdateStamp = lambda: 0
        foreground = self.FakeDocument("Part2", "")
        app = self.FakeApp([target, foreground], active=foreground)
        registry = DocumentRegistry(app)
        entry = registry.register(target)
        other = registry.register(foreground)
        registry.set_current(other, session_id="modeler")
        lease = registry.acquire_lease(entry, session_id="modeler", ttl_seconds=60)
        values = {"plane": "top", "vertices_mm": [{"x":0,"y":0},{"x":20,"y":0},{"x":0,"y":15}]}
        with self.assertRaises(DocumentLeaseConflict):
            operations.execute_operation(
                app,
                "sketch.polygon",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="contender",
            )
        with self.assertRaises(operations.DocumentUpdateConflict):
            operations.execute_operation(
                app,
                "sketch.polygon",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="modeler",
                lease_id=lease["lease_id"],
                expected_update_stamp=1,
            )
        create.assert_not_called()
        feature = SimpleNamespace(GetID=lambda: 1)
        create.return_value = (
            {
                "ok": False,
                "action": "sketch.polygon",
                "error": {"type": "SketchVerificationFailed", "message": "failed"},
            },
            feature,
        )

        @contextmanager
        def activate(selected):
            self.assertIs(selected, entry)
            app.ActiveDoc = target
            try:
                yield
            finally:
                app.ActiveDoc = foreground

        with mock.patch.object(registry, "temporarily_activate", side_effect=activate):
            result = operations.execute_operation(
                app,
                "sketch.polygon",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="modeler",
                lease_id=lease["lease_id"],
                expected_update_stamp=0,
            )
        create.assert_called_once_with(
            app=app,
            document=target,
            plane="top",
            vertices_mm=values["vertices_mm"],
        )
        self.assertFalse(result["document"]["active"])
        self.assertFalse(result["document"]["current"])
        self.assertIs(registry.resolve(None, session_id="modeler"), other)
        self.assertIs(
            registry.resolve_sketch(entry, result["sketch"]["sketch_id"]), feature
        )

    @mock.patch("swcli.daemon.operations.measure_part_windows")
    def test_measure_can_observe_another_session_leased_background_part(self, measure):
        target = self.FakeDocument("Part1", "")
        target.GetUpdateStamp = lambda: 0
        foreground = self.FakeDocument("Part2", "")
        app = self.FakeApp([target, foreground], active=foreground)
        registry = DocumentRegistry(app)
        entry = registry.register(target)
        other = registry.register(foreground)
        registry.set_current(other, session_id="observer")
        registry.acquire_lease(entry, session_id="writer", ttl_seconds=60)
        with self.assertRaises(operations.DocumentUpdateConflict):
            operations.execute_operation(
                app,
                "document.measure",
                {},
                documents=registry,
                document_id=entry.document_id,
                session_id="observer",
                expected_update_stamp=1,
            )
        measure.assert_not_called()
        measure.return_value = {"ok": True, "action": "document.measure"}
        with mock.patch.object(registry, "temporarily_activate") as activate:
            result = operations.execute_operation(
                app,
                "document.measure",
                {"max_bodies": 12},
                documents=registry,
                document_id=entry.document_id,
                session_id="observer",
                expected_update_stamp=0,
            )
        activate.assert_not_called()
        measure.assert_called_once_with(document=target, max_bodies=12)
        self.assertFalse(result["document"]["active"])
        self.assertFalse(result["document"]["current"])
        self.assertIs(app.ActiveDoc, foreground)
        self.assertIs(registry.resolve(None, session_id="observer"), other)

    @mock.patch("swcli.daemon.operations.inspect_sketch_windows")
    def test_sketch_inspect_resolves_exact_background_handle_without_write_lease_or_activation(
        self, inspect
    ):
        target = self.FakeDocument("Part1", "")
        target.GetUpdateStamp = lambda: 0
        foreground = self.FakeDocument("Part2", "")
        app = self.FakeApp([target, foreground], active=foreground)
        registry = DocumentRegistry(app)
        entry = registry.register(target)
        other = registry.register(foreground)
        registry.set_current(other, session_id="observer")
        feature = SimpleNamespace(GetID=lambda: 1)
        sketch_id = registry.register_sketch(entry, feature)
        registry.acquire_lease(entry, session_id="writer", ttl_seconds=60)
        values = {"sketch_id": sketch_id, "max_segments": 12}
        with self.assertRaises(SketchNotFound):
            operations.execute_operation(
                app,
                "sketch.inspect",
                values,
                documents=registry,
                document_id=other.document_id,
                session_id="observer",
            )
        with self.assertRaises(operations.DocumentUpdateConflict):
            operations.execute_operation(
                app,
                "sketch.inspect",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="observer",
                expected_update_stamp=1,
            )
        inspect.assert_not_called()
        inspect.return_value = {
            "ok": True,
            "action": "sketch.inspect",
            "sketch": {"name": "sketch"},
        }
        with mock.patch.object(registry, "temporarily_activate") as activate:
            result = operations.execute_operation(
                app,
                "sketch.inspect",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="observer",
                expected_update_stamp=0,
            )
        activate.assert_not_called()
        inspect.assert_called_once_with(
            app=app, document=target, sketch_feature=feature, max_segments=12
        )
        self.assertEqual(result["sketch"]["sketch_id"], sketch_id)
        self.assertFalse(result["document"]["active"] or result["document"]["current"])
        self.assertIs(app.ActiveDoc, foreground)
        self.assertIs(registry.resolve(None, session_id="observer"), other)

    @mock.patch("swcli.daemon.operations.cut_extrude_sketch_windows_with_handle")
    def test_cut_extrude_requires_lease_and_stamp_and_resolves_exact_background_sketch(
        self, cut
    ):
        target = self.FakeDocument("Part1", "")
        target.GetUpdateStamp = lambda: 0
        foreground = self.FakeDocument("Part2", "")
        app = self.FakeApp([target, foreground], active=foreground)
        registry = DocumentRegistry(app)
        entry = registry.register(target)
        other = registry.register(foreground)
        registry.set_current(other, session_id="modeler")
        feature = SimpleNamespace(GetID=lambda: 1)
        sketch_id = registry.register_sketch(entry, feature)
        lease = registry.acquire_lease(entry, session_id="modeler", ttl_seconds=60)
        values = {"sketch_id": sketch_id, "depth_mm": 20, "reverse": True}
        with self.assertRaises(DocumentLeaseConflict):
            operations.execute_operation(
                app,
                "feature.cut-extrude",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="contender",
            )
        with self.assertRaises(operations.DocumentUpdateConflict):
            operations.execute_operation(
                app,
                "feature.cut-extrude",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="modeler",
                lease_id=lease["lease_id"],
                expected_update_stamp=1,
            )
        cut.assert_not_called()
        created = SimpleNamespace(GetID=lambda: 2)
        cut.return_value = (
            {
                "ok": True,
                "action": "feature.cut-extrude",
                "feature": {"name": "native-cut", "type": "Cut"},
            },
            created,
        )

        @contextmanager
        def activate(selected):
            app.ActiveDoc = target
            try:
                yield
            finally:
                app.ActiveDoc = foreground

        with mock.patch.object(registry, "temporarily_activate", side_effect=activate):
            result = operations.execute_operation(
                app,
                "feature.cut-extrude",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="modeler",
                lease_id=lease["lease_id"],
                expected_update_stamp=0,
            )
        cut.assert_called_once_with(
            app=app, document=target, sketch_feature=feature, depth_mm=20, reverse=True
        )
        self.assertFalse(result["document"]["active"])
        self.assertFalse(result["document"]["current"])
        self.assertEqual(result["sketch_id"], sketch_id)
        self.assertIs(
            registry.resolve_feature(entry, result["feature"]["feature_id"]), created
        )
        self.assertIs(registry.resolve(None, session_id="modeler"), other)

    @mock.patch("swcli.daemon.operations.cut_extrude_sketch_windows_with_handle")
    def test_through_all_requires_lease_and_stamp_and_resolves_exact_background_sketch(
        self, cut
    ):
        target = self.FakeDocument("Part1", "")
        target.GetUpdateStamp = lambda: 0
        foreground = self.FakeDocument("Part2", "")
        app = self.FakeApp([target, foreground], active=foreground)
        registry = DocumentRegistry(app)
        entry = registry.register(target)
        other = registry.register(foreground)
        registry.set_current(other, session_id="modeler")
        feature = SimpleNamespace(GetID=lambda: 1)
        sketch_id = registry.register_sketch(entry, feature)
        lease = registry.acquire_lease(entry, session_id="modeler", ttl_seconds=60)
        values = {"sketch_id": sketch_id, "end_condition": "through-all", "reverse": True}
        with self.assertRaises(DocumentLeaseConflict):
            operations.execute_operation(
                app,
                "feature.cut-extrude",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="contender",
            )
        with self.assertRaises(operations.DocumentUpdateConflict):
            operations.execute_operation(
                app,
                "feature.cut-extrude",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="modeler",
                lease_id=lease["lease_id"],
                expected_update_stamp=1,
            )
        cut.assert_not_called()
        created = SimpleNamespace(GetID=lambda: 2)
        cut.return_value = (
            {
                "ok": True,
                "action": "feature.cut-extrude",
                "feature": {"name": "native-cut", "type": "Cut"},
            },
            created,
        )

        @contextmanager
        def activate(selected):
            app.ActiveDoc = target
            try:
                yield
            finally:
                app.ActiveDoc = foreground

        with mock.patch.object(registry, "temporarily_activate", side_effect=activate):
            result = operations.execute_operation(
                app,
                "feature.cut-extrude",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="modeler",
                lease_id=lease["lease_id"],
                expected_update_stamp=0,
            )
        cut.assert_called_once_with(
            app=app, document=target, sketch_feature=feature, end_condition="through-all", reverse=True
        )
        self.assertFalse(result["document"]["active"])
        self.assertFalse(result["document"]["current"])
        self.assertEqual(result["sketch_id"], sketch_id)
        self.assertIs(
            registry.resolve_feature(entry, result["feature"]["feature_id"]), created
        )
        self.assertIs(registry.resolve(None, session_id="modeler"), other)

    @mock.patch("swcli.daemon.operations.extrude_sketch_windows_with_handle")
    def test_extrude_resolves_sketch_within_guarded_document_and_restores_foreground(
        self, extrude
    ):
        target = self.FakeDocument("Part1", "")
        target.GetUpdateStamp = lambda: 0
        foreground = self.FakeDocument("Part2", "")
        app = self.FakeApp([target, foreground], active=foreground)
        registry = DocumentRegistry(app)
        entry = registry.register(target)
        other = registry.register(foreground)
        registry.set_current(other, session_id="modeler")
        native_sketch = SimpleNamespace(GetID=lambda: 1)
        sketch_id = registry.register_sketch(entry, native_sketch)
        lease = registry.acquire_lease(entry, session_id="modeler", ttl_seconds=60)
        values = {
            "sketch_id": sketch_id,
            "depth_mm": 20,
            "reverse": True,
            "merge": False,
        }
        with self.assertRaises(DocumentLeaseConflict):
            operations.execute_operation(
                app,
                "feature.extrude",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="contender",
            )
        with self.assertRaises(operations.DocumentUpdateConflict):
            operations.execute_operation(
                app,
                "feature.extrude",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="modeler",
                lease_id=lease["lease_id"],
                expected_update_stamp=1,
            )
        extrude.assert_not_called()

        @contextmanager
        def activate(selected):
            app.ActiveDoc = selected.document
            try:
                yield
            finally:
                app.ActiveDoc = foreground

        created = SimpleNamespace(GetID=lambda: 2)
        extrude.return_value = (
            {
                "ok": True,
                "action": "feature.extrude",
                "feature": {"name": "native-boss", "type": "Extrusion"},
            },
            created,
        )
        with mock.patch.object(registry, "temporarily_activate", side_effect=activate):
            with self.assertRaises(SketchNotFound):
                operations.execute_operation(
                    app,
                    "feature.extrude",
                    values,
                    documents=registry,
                    document_id=other.document_id,
                    session_id="modeler",
                )
            extrude.assert_not_called()
            result = operations.execute_operation(
                app,
                "feature.extrude",
                values,
                documents=registry,
                document_id=entry.document_id,
                session_id="modeler",
                lease_id=lease["lease_id"],
                expected_update_stamp=0,
            )
        extrude.assert_called_once_with(
            app=app,
            document=target,
            sketch_feature=native_sketch,
            depth_mm=20.0,
            reverse=True,
            merge=False,
        )
        self.assertEqual(result["sketch_id"], sketch_id)
        self.assertIs(
            registry.resolve_feature(entry, result["feature"]["feature_id"]), created
        )
        self.assertFalse(result["document"]["current"])
        self.assertFalse(result["document"]["active"])
        self.assertIs(registry.resolve(None, session_id="modeler"), other)
        self.assertIs(app.ActiveDoc, foreground)

    @mock.patch("swcli.daemon.operations.save_as_native_windows")
    def test_save_as_keeps_id_current_lease_and_sketches_even_after_post_save_failure(
        self, save
    ):
        target = self.FakeDocument("Part1", "")
        target.GetUpdateStamp = lambda: 0
        app = self.FakeApp([target], active=target)
        registry = DocumentRegistry(app)
        entry = registry.register(target)
        registry.set_current(entry, session_id="owner")
        sketch = SimpleNamespace(GetID=lambda: 1)
        sketch_id = registry.register_sketch(entry, sketch)
        lease = registry.acquire_lease(entry, session_id="owner", ttl_seconds=60)
        output = str(Path("native-new-name.SLDPRT").resolve())
        with self.assertRaises(DocumentLeaseConflict):
            operations.execute_operation(
                app,
                "document.save-as",
                {"output": output},
                documents=registry,
                document_id=entry.document_id,
                session_id="contender",
            )
        with self.assertRaises(operations.DocumentUpdateConflict):
            operations.execute_operation(
                app,
                "document.save-as",
                {"output": output},
                documents=registry,
                document_id=entry.document_id,
                session_id="owner",
                lease_id=lease["lease_id"],
                expected_update_stamp=1,
            )
        save.assert_not_called()

        def rename(path, *, document):
            self.assertIs(document, target)
            target.path, target.title = path, "native-new-name.SLDPRT"
            return {
                "ok": False,
                "action": "document.save-as",
                "error": {"type": "DocumentStillModified", "message": "still modified"},
            }

        save.side_effect = rename
        result = operations.execute_operation(
            app,
            "document.save-as",
            {"output": output},
            documents=registry,
            document_id=entry.document_id,
            session_id="owner",
            lease_id=lease["lease_id"],
            expected_update_stamp=0,
        )
        self.assertEqual(result["document"]["document_id"], entry.document_id)
        self.assertEqual(result["document"]["path"], output)
        registry.sync()
        self.assertEqual(len(registry._entries), 1)
        self.assertIs(registry.resolve(None, session_id="owner"), entry)
        self.assertIs(registry.resolve_sketch(entry, sketch_id), sketch)
        registry.require_lease(entry, session_id="owner", lease_id=lease["lease_id"])
        self.assertFalse(any(key[0] == "unsaved" for key in registry._ids_by_key))

    def test_native_destination_cannot_shadow_another_open_document(self):
        target = self.FakeDocument("Part1", "")
        output = str(Path("already-open.SLDPRT").resolve())
        other = self.FakeDocument("other", output)
        app = self.FakeApp([target, other], active=target)
        registry = DocumentRegistry(app)
        entry = registry.register(target)
        registry.register(other)
        with mock.patch("swcli.daemon.operations.save_as_native_windows") as save:
            with self.assertRaises(DocumentPathConflict):
                operations.execute_operation(
                    app,
                    "document.save-as",
                    {"output": output},
                    documents=registry,
                    document_id=entry.document_id,
                )
            save.assert_not_called()
        target.path = output
        with self.assertRaises(DocumentPathConflict):
            registry.refresh_key(entry)
        self.assertEqual(len(registry._ids_by_key), 2)

    @mock.patch("swcli.daemon.operations.create_box_part_windows_with_handle")
    def test_create_box_registers_exact_document_returned_by_newdocument(
        self, create_box
    ):
        previous = self.FakeDocument("previous.SLDPRT", "C:\\previous.SLDPRT")
        created = self.FakeDocument("box.SLDPRT", "C:\\box.SLDPRT")
        app = self.FakeApp([previous, created], active=previous)
        registry = DocumentRegistry(app)
        create_box.return_value = (
            {
                "ok": True,
                "action": "part.create-box",
                "document": {
                    "title": created.title,
                    "path": created.path,
                    "type": created.document_type,
                    "modified": False,
                },
            },
            created,
        )

        result = operations.execute_operation(
            app,
            "part.create-box",
            {
                "output": created.path,
                "width_mm": 10,
                "height_mm": 20,
                "depth_mm": 30,
            },
            documents=registry,
        )

        entry = registry.resolve(result["document"]["document_id"])
        self.assertIs(entry.document, created)
        self.assertIsNot(entry.document, previous)

    def test_closing_current_document_clears_only_matching_sessions(self):
        first = self.FakeDocument("first.SLDPRT", "C:\\first.SLDPRT")
        app = self.FakeApp([first], active=first)
        registry = DocumentRegistry(app)
        entry = registry.register(first)
        registry.set_current(entry, session_id="agent-a")
        registry.forget(entry.document_id)

        with self.assertRaises(NoCurrentDocument):
            registry.resolve(None, session_id="agent-a")

    def test_resolve_discards_handles_for_documents_closed_outside_swcli(self):
        document = self.FakeDocument("part.SLDPRT", "C:\\part.SLDPRT")
        app = self.FakeApp([document], active=document)
        registry = DocumentRegistry(app)
        entry = registry.register(document)
        registry.set_current(entry, session_id="default")

        app.documents.clear()
        app.ActiveDoc = None

        with self.assertRaises(NoCurrentDocument):
            registry.resolve(None, session_id="default")
        with self.assertRaises(DocumentNotFound):
            registry.resolve(entry.document_id, session_id="default")

    @mock.patch("swcli.daemon.operations.close_active_windows_document")
    def test_close_uses_pre_close_descriptor_and_forgets_handle(self, close_document):
        document = self.FakeDocument("part.SLDPRT", "C:\\part.SLDPRT")
        app = self.FakeApp([document], active=document)
        registry = DocumentRegistry(app)
        entry = registry.register(document)
        registry.set_current(entry, session_id="default")

        def close(**kwargs):
            app.documents.clear()
            app.ActiveDoc = None
            return {
                "ok": True,
                "action": "document.close",
                "document": {
                    "title": document.title,
                    "path": document.path,
                    "type": document.document_type,
                    "modified": False,
                },
                "closed": True,
            }

        close_document.side_effect = close
        result = operations.execute_operation(
            app,
            "document.close",
            {"discard": False},
            documents=registry,
            document_id=entry.document_id,
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["document"]["document_id"], entry.document_id)
        with self.assertRaises(NoCurrentDocument):
            registry.resolve(None, session_id="default")

    @mock.patch("swcli.daemon.main.call_daemon")
    def test_background_start_is_idempotent(self, call_daemon):
        call_daemon.return_value = {
            "success": True,
            "result": {"worker_alive": True, "host_connected": True},
        }

        with mock.patch("swcli.daemon.main.sys.platform", "win32"):
            result = start_daemon(endpoint="127.0.0.1:18495")

        self.assertTrue(result["success"])
        self.assertTrue(result["result"]["already_running"])
        self.assertFalse(result["result"]["started"])

    @mock.patch("swcli.daemon.main.subprocess.Popen")
    @mock.patch("swcli.daemon.main.call_daemon")
    def test_background_start_launches_serve_and_waits_for_health(
        self, call_daemon, popen
    ):
        call_daemon.side_effect = [
            ConnectionRefusedError("offline"),
            {"success": True, "result": {"worker_alive": True, "host_connected": True}},
        ]
        process = popen.return_value
        process.pid = 4321
        process.poll.return_value = None
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(
            os.environ, {"LOCALAPPDATA": directory}
        ), mock.patch("swcli.daemon.main.sys.platform", "win32"):
            result = start_daemon(
                endpoint="127.0.0.1:19000", startup_timeout_seconds=5.0
            )

        self.assertTrue(result["success"])
        self.assertTrue(result["result"]["started"])
        command = popen.call_args.args[0]
        self.assertEqual(command[:4], [mock.ANY, "-m", "swcli", "daemon"])
        self.assertIn("serve", command)
        self.assertIn("19000", command)
        self.assertNotIn("--attach-existing", command)

    @mock.patch("swcli.daemon.main.subprocess.Popen")
    @mock.patch("swcli.daemon.main.call_daemon")
    def test_background_start_forwards_explicit_attach(self, call_daemon, popen):
        call_daemon.side_effect = [
            ConnectionRefusedError("offline"),
            {"success": True, "result": {"worker_alive": True, "host_connected": True,
                                         "host": {"process_id": 42, "owned_by_daemon": False, "shared_interactive": True}}},
        ]
        process = popen.return_value
        process.poll.return_value = None
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(
            os.environ, {"LOCALAPPDATA": directory}
        ), mock.patch("swcli.daemon.main.sys.platform", "win32"):
            result = start_daemon(
                endpoint="127.0.0.1:19000",
                startup_timeout_seconds=5.0,
                attach_existing=True,
            )

        self.assertTrue(result["success"])
        self.assertIn("--attach-existing", popen.call_args.args[0])

    @mock.patch("swcli.daemon.main.subprocess.Popen")
    @mock.patch("swcli.daemon.main.call_daemon")
    def test_background_start_treats_local_connect_timeout_as_offline(
        self, call_daemon, popen
    ):
        call_daemon.side_effect = [
            TimeoutError("timed out"),
            {"success": True, "result": {"worker_alive": True, "host_connected": True}},
        ]
        process = popen.return_value
        process.poll.return_value = None
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(
            os.environ, {"LOCALAPPDATA": directory}
        ), mock.patch("swcli.daemon.main.sys.platform", "win32"):
            result = start_daemon(
                endpoint="127.0.0.1:19000", startup_timeout_seconds=5.0
            )

        self.assertTrue(result["success"])
        self.assertTrue(result["result"]["started"])
        popen.assert_called_once()

    def test_local_connection_reset_is_a_startup_probe_error(self):
        error = ConnectionResetError("endpoint closed during shutdown")
        error.winerror = 10054

        self.assertTrue(is_local_daemon_unreachable_error(error))

    @staticmethod
    def _listener_refused():
        error = ConnectionRefusedError("offline")
        error._swcli_transport_phase = "connect"
        return error

    @mock.patch("swcli.windows_client_startup.in_client_job", lambda: False)
    @mock.patch("swcli.daemon.main.sys.platform", "win32")
    @mock.patch("swcli.daemon.main.start_daemon")
    @mock.patch("swcli.daemon.main.call_daemon")
    def test_restart_waits_for_shutdown_then_starts_explicit_host(
        self, call_daemon, start
    ):
        call_daemon.side_effect = [
            {"success": True, "result": {"stopping": True}},
            self._listener_refused(),
        ]
        start.return_value = {"success": True, "result": {"started": True}}

        result = restart_daemon(
            endpoint="127.0.0.1:18495",
            visible=True,
            startup_timeout_seconds=30.0,
            attach_existing=True,
        )

        self.assertTrue(result["success"])
        self.assertEqual(call_daemon.call_args_list[0].args[0], "daemon.shutdown")
        start.assert_called_once_with(
            endpoint="127.0.0.1:18495",
            visible=True,
            startup_timeout_seconds=30.0,
            attach_existing=True,
        )

    @mock.patch("swcli.windows_client_startup.in_client_job", lambda: False)
    @mock.patch("swcli.daemon.main.sys.platform", "win32")
    @mock.patch("swcli.daemon.main.start_daemon")
    @mock.patch("swcli.daemon.main.call_daemon")
    def test_restart_starts_when_local_daemon_is_already_stopped(
        self, call_daemon, start
    ):
        start.return_value = {"success": True, "result": {"started": True}}

        call_daemon.side_effect = self._listener_refused()
        result = restart_daemon(endpoint="127.0.0.1:18495")

        self.assertTrue(result["success"])
        start.assert_called_once()

    def test_restart_rejects_unstartable_host_before_sending_shutdown(self):
        for platform, endpoint, timeout, code in (
            ("linux", "127.0.0.1:18495", 120, "UnsupportedPlatform"),
            ("win32", "cad.example:18495", 120, "NonLocalEndpoint"),
            ("win32", "127.0.0.1:wrong", 120, "InvalidEndpoint"),
            ("win32", "127.0.0.1:18495", float("nan"), "InvalidTimeout"),
            ("win32", "127.0.0.1:18495", float("inf"), "InvalidTimeout"),
            ("win32", "127.0.0.1:18495", 0, "InvalidTimeout"),
        ):
            with (
                self.subTest(code=code),
                mock.patch("swcli.daemon.main.sys.platform", platform),
                mock.patch("swcli.daemon.main.call_daemon") as call,
                mock.patch("swcli.daemon.main.subprocess.Popen") as spawn,
            ):
                result = restart_daemon(
                    endpoint=endpoint, startup_timeout_seconds=timeout
                )
                self.assertFalse(result["success"])
                self.assertEqual(result["error"]["code"], code)
                call.assert_not_called()
                spawn.assert_not_called()

    def test_invalid_startup_wait_does_not_bind_server_or_spawn_worker(self):
        from swcli.cli import build_parser
        from swcli.daemon import main as lifecycle

        args = build_parser().parse_args(
            ["daemon", "serve", "--startup-timeout", "nan"]
        )
        with (
            mock.patch.object(lifecycle, "SwclidServer") as bind,
            mock.patch.object(lifecycle, "WorkerManager") as worker,
            mock.patch("sys.stdout", new_callable=io.StringIO) as output,
        ):
            self.assertEqual(lifecycle.run(args), 1)
            self.assertEqual(
                json.loads(output.getvalue())["error"]["code"], "InvalidTimeout"
            )
            bind.assert_not_called()
            worker.assert_not_called()
        with (
            mock.patch.object(server.WorkerManager, "_start_worker") as start,
            self.assertRaises(ValueError),
        ):
            server.WorkerManager(startup_timeout_seconds=float("inf"))
        start.assert_not_called()

    @mock.patch("swcli.daemon.main._terminate_spawned_daemon")
    @mock.patch("swcli.daemon.main.subprocess.Popen")
    @mock.patch("swcli.daemon.main.call_daemon")
    def test_background_start_terminates_late_process_after_timeout(
        self, call_daemon, popen, terminate
    ):
        call_daemon.side_effect = ConnectionRefusedError("offline")
        process = popen.return_value
        process.poll.return_value = None

        def launch(*args, **kwargs):
            kwargs["stdout"].write(
                (
                    json.dumps(
                        {
                            "ok": True,
                            "action": "daemon.startup",
                            "phase": "host-acquired",
                            "host": {
                                "process_id": 9876,
                                "owned_by_daemon": True,
                            },
                        }
                    )
                    + "\n"
                ).encode("utf-8")
            )
            kwargs["stdout"].flush()
            return process

        popen.side_effect = launch
        terminate.return_value = None
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.dict(os.environ, {"LOCALAPPDATA": directory}),
            mock.patch("swcli.daemon.main.sys.platform", "win32"),
            mock.patch(
                "swcli.daemon.main.time.monotonic", side_effect=[0.0, 16.0]
            ),
        ):
            result = start_daemon(
                endpoint="127.0.0.1:19000", startup_timeout_seconds=1.0
            )

        self.assertFalse(result["success"])
        self.assertEqual(result["error"]["code"], "StartupTimeout")
        terminate.assert_called_once_with(process)
        self.assertIn("exit unconfirmed", result["error"]["cleanup_error"])
        self.assertIn("9876", result["error"]["cleanup_error"])

    @mock.patch("swcli.daemon.main.subprocess.run")
    def test_spawned_daemon_cleanup_waits_for_inner_exit(self, run):
        process = mock.Mock(pid=4321)
        process.wait.return_value = 1
        self.assertIsNone(_terminate_spawned_daemon(process))
        process.wait.assert_called_once_with(timeout=daemon_main._STARTUP_EXIT_GRACE)
        process.terminate.assert_not_called()
        run.assert_not_called()

    @mock.patch("swcli.daemon.main.subprocess.run")
    def test_spawned_daemon_cleanup_uses_only_original_process_handle(self, run):
        process = mock.Mock(pid=4321)
        process.wait.side_effect = [subprocess.TimeoutExpired("daemon", 8), 1]
        error = _terminate_spawned_daemon(process)
        self.assertIn("Worker exit unconfirmed", error)
        process.terminate.assert_called_once_with()
        self.assertEqual(process.wait.call_count, 2)
        run.assert_not_called()

    @mock.patch("swcli.daemon.main.subprocess.run")
    def test_spawned_daemon_exit_cannot_be_confirmed(self, run):
        process = mock.Mock(pid=4321)
        process.wait.side_effect = subprocess.TimeoutExpired("daemon", 8)
        self.assertIn("Daemon exit unconfirmed", _terminate_spawned_daemon(process))
        process.terminate.assert_called_once_with()
        self.assertEqual(process.wait.call_count, 2)
        run.assert_not_called()

    @mock.patch("swcli.daemon.main.subprocess.run")
    def test_timed_out_attachment_ignores_owned_pid_from_another_start(self, run):
        process = mock.Mock(pid=1234)
        process.wait.side_effect = [subprocess.TimeoutExpired("daemon", 8), 1]

        def launch(command, **kwargs):
            self.assertIn("--attach-existing", command)
            for pid, owned in ((1111, False), (2222, True)):
                event = dict(action="daemon.startup", phase="host-acquired",
                             host=dict(process_id=pid, owned_by_daemon=owned))
                kwargs["stdout"].write((json.dumps(event) + "\n").encode())
            return process

        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.dict(os.environ, {"LOCALAPPDATA": directory}),
            mock.patch.object(daemon_main.sys, "platform", "win32"),
            mock.patch.object(daemon_main, "call_daemon", side_effect=ConnectionRefusedError("offline")),
            mock.patch.object(daemon_main.subprocess, "Popen", side_effect=launch),
            mock.patch.object(daemon_main.time, "monotonic", side_effect=[0.0, 16.0]),
        ):
            result = start_daemon(endpoint="127.0.0.1:19000", startup_timeout_seconds=1, attach_existing=True)
        self.assertEqual(result["error"]["code"], "StartupTimeout")
        self.assertIn("Worker exit unconfirmed", result["error"]["cleanup_error"])
        self.assertNotIn("2222", result["error"]["cleanup_error"])
        process.terminate.assert_called_once_with()
        run.assert_not_called()

    def test_concurrent_starts_isolate_logs_and_never_trust_a_pid(self):
        # Nest the second launch between the first Popen and its first poll.
        results = []
        processes = [mock.Mock(pid=4321), mock.Mock(pid=7654)]
        for process in processes:
            process.poll.return_value = 1

        def launch(command, **kwargs):
            attached = "--attach-existing" in command
            stream = kwargs["stdout"]
            if not attached:
                results.append(start_daemon(endpoint="127.0.0.1:19001", attach_existing=True))
            for entry in (
                dict(action="daemon.startup", phase="host-acquired",
                     host=dict(process_id=9876, owned_by_daemon=True)),
                dict(action="daemon.serve", ok=False,
                     error=dict(code="startup-attach" if attached else "startup-owned", message="first failure")),
                None, dict(action="daemon.serve", ok=False, error=1),
                dict(action="daemon.startup", phase="host-acquired", host="malformed"),
            ):
                stream.write((json.dumps(entry) + "\n").encode("utf-8"))
            return processes[int(attached)]

        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.dict(os.environ, {"LOCALAPPDATA": directory}),
            mock.patch.object(daemon_main.sys, "platform", "win32"),
            mock.patch.object(daemon_main, "call_daemon", side_effect=ConnectionRefusedError("offline")),
            mock.patch.object(daemon_main.subprocess, "Popen", side_effect=launch),
            mock.patch.object(daemon_main.subprocess, "run") as run,
        ):
            owned = start_daemon(endpoint="127.0.0.1:19000")["error"]
            attached = results[0]["error"]
            self.assertNotEqual(attached["log"], owned["log"])
            self.assertEqual(attached["code"], "startup-attach")
            self.assertEqual(owned["code"], "startup-owned")
            self.assertNotIn("cleanup_error", attached)
            self.assertIn("exit unconfirmed", owned["cleanup_error"])
            self.assertEqual(owned["message"], "first failure")
            run.assert_not_called()
            for process in processes:
                process.terminate.assert_not_called()

    def test_worker_startup_reports_owned_host_before_readiness(self):
        manager = object.__new__(server.WorkerManager)
        manager.visible = False
        manager.startup_timeout_seconds = 120.0
        manager.host_platform = "windows"
        manager.attach_existing = False
        manager.startup_reporter = mock.Mock()
        manager.host = {}
        manager._context = mock.Mock()
        request_queue = mock.Mock()
        response_queue = mock.Mock()
        ready_queue = mock.Mock()
        manager._context.Queue.side_effect = [
            request_queue,
            response_queue,
            ready_queue,
        ]
        process = manager._context.Process.return_value
        ready_queue.get.side_effect = [
            {
                "ok": True,
                "phase": "host-acquired",
                "host": {"process_id": 9876, "owned_by_daemon": True},
            },
            {
                "ok": True,
                "phase": "ready",
                "host": {
                    "process_id": 9876,
                    "owned_by_daemon": True,
                    "solidworks_revision": "33.5.0",
                },
            },
        ]

        with mock.patch("swcli.daemon.server.time.monotonic", return_value=0.0):
            manager._start_worker()

        process.start.assert_called_once()
        manager.startup_reporter.assert_called_once_with(
            {
                "process_id": 9876,
                "owned_by_daemon": True,
                "platform": "windows",
            }
        )
        self.assertEqual(manager.host["solidworks_revision"], "33.5.0")
        self.assertEqual(manager.host["platform"], "windows")

    def test_resident_lifetime_selects_official_background_control(self):
        hidden = mock.Mock()
        server.configure_resident_app(hidden, visible=False)
        self.assertTrue(hidden.UserControlBackground)
        self.assertFalse(hidden.Visible)

        visible = mock.Mock()
        server.configure_resident_app(visible, visible=True)
        self.assertTrue(visible.UserControl)
        self.assertTrue(visible.Visible)

    @mock.patch("swcli.daemon.server.configure_resident_app")
    def test_resident_app_requires_explicit_attach_for_user_instance(self, configure):
        app = object()
        com_client = mock.Mock()
        com_client.GetActiveObject.return_value = app

        with self.assertRaises(server.ExistingHostRequiresAttach):
            server.acquire_resident_app(com_client, visible=False)

        com_client.DispatchEx.assert_not_called()
        configure.assert_not_called()

    @mock.patch("swcli.daemon.server.configure_resident_app")
    def test_resident_app_preserves_explicitly_attached_user_instance(self, configure):
        app = object()
        com_client = mock.Mock()
        com_client.GetActiveObject.return_value = app

        actual, owned_by_daemon = server.acquire_resident_app(
            com_client, visible=False, attach_existing=True
        )

        self.assertIs(actual, app)
        self.assertFalse(owned_by_daemon)
        com_client.DispatchEx.assert_not_called()
        configure.assert_not_called()

    def test_structured_startup_failure_can_be_recovered_from_log(self):
        with tempfile.TemporaryDirectory() as directory:
            log_path = os.path.join(directory, "daemon.log")
            with open(log_path, "w", encoding="utf-8") as log:
                log.write("older diagnostic\n")
                current_launch_offset = log.tell()
                log.write(
                    json.dumps(
                        {
                            "ok": False,
                            "action": "daemon.serve",
                            "error": {
                                "code": "ExistingHostRequiresAttach",
                                "message": "explicit attach required",
                            },
                        }
                    )
                    + "\n"
                )

            self.assertEqual(
                _read_startup_failure(
                    Path(log_path), start_offset=current_launch_offset
                ),
                {
                    "code": "ExistingHostRequiresAttach",
                    "message": "explicit attach required",
                },
            )

            self.assertIsNone(
                _read_startup_failure(
                    Path(log_path), start_offset=os.path.getsize(log_path)
                )
            )

    def test_owned_startup_host_can_be_recovered_from_log(self):
        with tempfile.TemporaryDirectory() as directory:
            log_path = Path(directory) / "daemon.log"
            with log_path.open("w", encoding="utf-8") as log:
                log.write(
                    json.dumps(
                        {
                            "ok": True,
                            "action": "daemon.startup",
                            "phase": "host-acquired",
                            "host": {
                                "process_id": 1111,
                                "owned_by_daemon": True,
                            },
                        }
                    )
                    + "\n"
                )
                current_launch_offset = log.tell()
                log.write(
                    json.dumps(
                        {
                            "ok": True,
                            "action": "daemon.startup",
                            "phase": "host-acquired",
                            "host": {
                                "process_id": 9876,
                                "owned_by_daemon": True,
                            },
                        }
                    )
                    + "\n"
                )

            self.assertEqual(
                _read_startup_host(
                    log_path, start_offset=current_launch_offset
                ),
                {"process_id": 9876, "owned_by_daemon": True},
            )

    @mock.patch("swcli.daemon.server.configure_resident_app")
    def test_resident_app_configures_new_daemon_instance(self, configure):
        app = object()
        com_client = mock.Mock()
        com_client.GetActiveObject.side_effect = RuntimeError("not running")
        com_client.DispatchEx.return_value = app

        actual, owned_by_daemon = server.acquire_resident_app(
            com_client, visible=False
        )

        self.assertIs(actual, app)
        self.assertTrue(owned_by_daemon)
        com_client.DispatchEx.assert_called_once_with(server.PROG_ID)
        configure.assert_called_once_with(app, visible=False)

    @mock.patch("swcli.daemon.server.configure_resident_app")
    @mock.patch("swcli.daemon.server.time.sleep")
    def test_resident_app_activation_failure_is_immediate_without_rot_recovery(
        self, sleep, configure
    ):
        activation_error = RuntimeError(-2147221164, "REGDB_E_CLASSNOTREG")
        com_client = mock.Mock()
        com_client.GetActiveObject.side_effect = RuntimeError("not running")
        com_client.DispatchEx.side_effect = activation_error

        with self.assertRaises(RuntimeError) as caught:
            server.acquire_resident_app(com_client, visible=False)

        self.assertIs(caught.exception, activation_error)
        com_client.DispatchEx.assert_called_once_with(server.PROG_ID)
        com_client.GetActiveObject.assert_called_once_with(server.PROG_ID)
        sleep.assert_not_called()
        configure.assert_not_called()

    @mock.patch("swcli.daemon.server.time.sleep")
    def test_resident_app_does_not_retry_other_activation_errors(self, sleep):
        com_client = mock.Mock()
        com_client.GetActiveObject.side_effect = RuntimeError("not running")
        com_client.DispatchEx.side_effect = RuntimeError("access denied")

        with self.assertRaisesRegex(RuntimeError, "access denied"):
            server.acquire_resident_app(
                com_client,
                visible=False,
            )

        com_client.DispatchEx.assert_called_once_with(server.PROG_ID)
        sleep.assert_not_called()

    def test_explicit_attach_requires_an_existing_instance(self):
        com_client = mock.Mock()
        com_client.GetActiveObject.side_effect = RuntimeError("not running")

        with self.assertRaises(server.ExistingHostNotFound):
            server.acquire_resident_app(
                com_client, visible=True, attach_existing=True
            )

        com_client.DispatchEx.assert_not_called()

    @mock.patch("swcli.daemon.server._com_value")
    def test_idle_worker_probe_requires_consecutive_unknown_failures(
        self, com_value
    ):
        request_queue = mock.Mock()
        request_queue.get.side_effect = [server.queue.Empty] * 3
        lifecycle_queue = mock.Mock()
        com_value.side_effect = RuntimeError("RPC server unavailable")

        request = server._wait_for_worker_request(
            request_queue,
            lifecycle_queue,
            object(),
            probe_interval_seconds=1.0,
        )

        self.assertIsNone(request)
        self.assertEqual(request_queue.get.call_count, 3)
        event = lifecycle_queue.put.call_args.args[0]
        self.assertEqual(event["event"], "host-disconnected")
        self.assertEqual(event["error"]["code"], "HostDisconnected")

    @mock.patch("swcli.daemon.server._com_value")
    def test_idle_worker_probe_ignores_transient_call_rejection(self, com_value):
        class ComBusyError(RuntimeError):
            hresult = -2147418111  # RPC_E_CALL_REJECTED

        request_queue = mock.Mock()
        request_queue.get.side_effect = [server.queue.Empty, {"request_id": "next"}]
        lifecycle_queue = mock.Mock()
        com_value.side_effect = ComBusyError("application busy")

        request = server._wait_for_worker_request(
            request_queue, lifecycle_queue, object()
        )

        self.assertEqual(request, {"request_id": "next"})
        lifecycle_queue.put.assert_not_called()

    @mock.patch("swcli.daemon.server._com_value")
    def test_successful_idle_probe_resets_failure_count(self, com_value):
        request_queue = mock.Mock()
        request_queue.get.side_effect = [
            server.queue.Empty,
            server.queue.Empty,
            server.queue.Empty,
            {"request_id": "next"},
        ]
        lifecycle_queue = mock.Mock()
        com_value.side_effect = [
            RuntimeError("temporary failure"),
            "33.5.0",
            RuntimeError("temporary failure"),
        ]

        request = server._wait_for_worker_request(
            request_queue, lifecycle_queue, object()
        )

        self.assertEqual(request, {"request_id": "next"})
        lifecycle_queue.put.assert_not_called()

    @mock.patch("swcli.daemon.server._com_value")
    def test_explicit_disconnect_hresult_is_reported_immediately(self, com_value):
        class ServerUnavailableError(RuntimeError):
            hresult = -2147023174  # 0x800706BA

        request_queue = mock.Mock()
        request_queue.get.side_effect = server.queue.Empty
        lifecycle_queue = mock.Mock()
        com_value.side_effect = ServerUnavailableError("server unavailable")

        request = server._wait_for_worker_request(
            request_queue, lifecycle_queue, object()
        )

        self.assertIsNone(request)
        request_queue.get.assert_called_once_with(timeout=1.0)
        self.assertEqual(
            lifecycle_queue.put.call_args.args[0]["error"]["code"],
            "HostDisconnected",
        )

    def test_busy_request_probe_does_not_disconnect_or_dispatch_then_next_request_works(
        self,
    ):
        for hresult in server.TRANSIENT_COM_HRESULTS:
            with self.subTest(hresult=hresult):
                error = RuntimeError("host temporarily busy")
                error.hresult = hresult
                pythoncom = mock.Mock()
                com_client = mock.Mock()
                responses = mock.Mock()
                lifecycle = mock.Mock()
                first = {
                    "request_id": "busy",
                    "operation": "document.list",
                    "parameters": {},
                }
                second = {**first, "request_id": "after-busy"}
                with (
                    mock.patch.dict(
                        "sys.modules",
                        {
                            "pythoncom": pythoncom,
                            "win32com": mock.Mock(client=com_client),
                            "win32com.client": com_client,
                        },
                    ),
                    mock.patch.object(
                        server, "acquire_resident_app", return_value=(object(), False)
                    ),
                    mock.patch.object(
                        server, "wait_windows_host_ready", return_value=0
                    ),
                    mock.patch.object(server, "DocumentRegistry"),
                    mock.patch.object(
                        server, "_describe_app", return_value={"process_id": 1234}
                    ),
                    mock.patch.object(
                        server,
                        "_wait_for_worker_request",
                        side_effect=[first, second, None],
                    ) as wait,
                    mock.patch.object(
                        server, "_com_value", side_effect=[1234, error, "33.5.0"]
                    ),
                    mock.patch.object(
                        server, "execute_operation", return_value={"ok": True}
                    ) as execute,
                    mock.patch.object(server, "validate_operation_result"),
                ):
                    server._worker_main(
                        mock.Mock(), responses, lifecycle, True, 120, True
                    )
                returned = [call.args[0] for call in responses.put.call_args_list]
                self.assertEqual(returned[0]["error"]["code"], "HostBusy")
                self.assertTrue(returned[1]["success"])
                self.assertEqual(returned[1]["request_id"], "after-busy")
                self.assertEqual(wait.call_count, 3)
                execute.assert_called_once()
                self.assertFalse(
                    any(
                        call.args[0].get("event") == "host-disconnected"
                        for call in lifecycle.put.call_args_list
                    )
                )
                pythoncom.CoUninitialize.assert_called_once()

    def test_com_hresult_normalizes_signed_pywin32_values(self):
        error = RuntimeError(-2147418111, "call rejected")

        self.assertEqual(server._com_hresult(error), 0x80010001)

    def test_worker_shutdown_detaches_shared_host_but_protects_owned_documents(self):
        for owned in (False, True):
            for active in (None, object()):
                with self.subTest(owned=owned, active=active is not None):
                    pythoncom, com_client = mock.Mock(), mock.Mock()
                    responses, lifecycle = mock.Mock(), mock.Mock()
                    exit_app = mock.Mock()
                    app = SimpleNamespace(
                        RevisionNumber="33.5.0",
                        GetProcessID=lambda: 1234,
                        ActiveDoc=active,
                        GetDocumentCount=lambda: int(active is not None),
                        GetDocuments=lambda: (active,) if active is not None else None,
                        ExitApp=lambda: exit_app(),
                        CloseDoc=mock.Mock(),
                    )
                    request = {
                        "request_id": "req-stop",
                        "operation": "__daemon.shutdown__",
                        "parameters": {},
                    }
                    with (
                        mock.patch.dict("sys.modules", {
                            "pythoncom": pythoncom,
                            "win32com": mock.Mock(client=com_client),
                            "win32com.client": com_client,
                        }),
                        mock.patch.object(
                            server, "acquire_resident_app", return_value=(app, owned)
                        ),
                        mock.patch.object(server, "wait_windows_host_ready", return_value=0),
                        mock.patch.object(server, "DocumentRegistry"),
                        mock.patch.object(server, "_describe_app", return_value={}),
                        mock.patch.object(
                            server, "_wait_for_worker_request", side_effect=[request, None]
                        ) as wait,
                        mock.patch.object(server, "_com_value", wraps=server._com_value) as value,
                        mock.patch.object(server, "execute_operation") as execute,
                    ):
                        server._worker_main(
                            mock.Mock(), responses, lifecycle, True, 120, not owned
                        )
                    response = responses.put.call_args.args[0]
                    refused = owned and active is not None
                    self.assertEqual(response["success"], not refused)
                    if refused:
                        self.assertEqual(response["error"]["code"], "ActiveDocument")
                    self.assertEqual(wait.call_count, 2 if refused else 1)
                    self.assertEqual(exit_app.call_count, int(owned and active is None))
                    app.CloseDoc.assert_not_called()
                    execute.assert_not_called()
                    if not owned:
                        self.assertFalse(any(
                            call.args[1] in ("ActiveDoc", "ExitApp")
                            for call in value.call_args_list
                        ))
                    pythoncom.CoUninitialize.assert_called_once()

    def test_worker_correlates_native_trace_only_with_dispatched_business_request(self):
        pythoncom, com_client = mock.Mock(), mock.Mock()
        responses, lifecycle = mock.Mock(), mock.Mock()
        request = {"request_id": "req-native", "operation": "document.list", "parameters": {}}
        stream = io.StringIO()

        def execute(*args, **kwargs):
            native_call("read", "GetDocuments", lambda: ())
            return {"ok": True}

        with mock.patch.dict("sys.modules", {
            "pythoncom": pythoncom, "win32com": mock.Mock(client=com_client),
            "win32com.client": com_client,
        }), mock.patch.dict(os.environ, {"SWCLI_TRACE_NATIVE_CALLS": "1"}), \
                mock.patch("swcli.hosts.native_trace.sys.stderr", stream), \
                mock.patch.object(server, "acquire_resident_app", return_value=(object(), False)), \
                mock.patch.object(server, "wait_windows_host_ready", return_value=0), \
                mock.patch.object(server, "DocumentRegistry"), \
                mock.patch.object(server, "_describe_app", return_value={"process_id": 1234}), \
                mock.patch.object(server, "_wait_for_worker_request", side_effect=[request, None]), \
                mock.patch.object(server, "_com_value", side_effect=[1234, "33.5.0"]), \
                mock.patch.object(server, "execute_operation", side_effect=execute), \
                mock.patch.object(server, "validate_operation_result"):
            server._worker_main(mock.Mock(), responses, lifecycle, True, 120, True)
        events = [json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertEqual([(e["call"], e["phase"]) for e in events], [
            ("document.list", "begin"), ("GetDocuments", "begin"),
            ("GetDocuments", "end"), ("document.list", "end"),
        ])
        self.assertTrue(all(e["request_id"] == "req-native" for e in events))
        self.assertTrue(responses.put.call_args.args[0]["success"])
        pythoncom.CoUninitialize.assert_called_once()

    def test_health_discards_stale_host_after_idle_disconnect(self):
        for owned_by_daemon in (True, False):
            with self.subTest(owned_by_daemon=owned_by_daemon):
                manager = object.__new__(server.WorkerManager)
                manager._lock = server.threading.Lock()
                manager._process = mock.Mock()
                manager._process.is_alive.return_value = False
                manager._lifecycle_queue = mock.Mock()
                manager._lifecycle_queue.get_nowait.side_effect = [
                    {
                        "event": "host-disconnected",
                        "error": {
                            "code": "HostDisconnected",
                            "message": "SOLIDWORKS exited",
                        },
                    },
                    server.queue.Empty,
                ]
                manager._recovery_required = None
                manager.host = {
                    "process_id": 1234,
                    "owned_by_daemon": owned_by_daemon,
                    "shared_interactive": not owned_by_daemon,
                }

                health = manager.health()

                self.assertFalse(health["worker_alive"])
                self.assertFalse(health["host_connected"])
                self.assertIsNone(health["host"])
                self.assertTrue(health["recovery_required"])
                self.assertEqual(
                    health["recovery_error"]["code"], "HostDisconnected"
                )

    def test_health_reports_com_disconnect_while_worker_is_still_exiting(self):
        manager = object.__new__(server.WorkerManager)
        manager._lock = server.threading.Lock()
        manager._process = mock.Mock()
        manager._process.is_alive.return_value = True
        manager._lifecycle_queue = mock.Mock()
        manager._lifecycle_queue.get_nowait.side_effect = [
            {
                "event": "host-disconnected",
                "error": {"code": "HostDisconnected", "message": "host exited"},
            },
            server.queue.Empty,
        ]
        manager._recovery_required = None
        manager.host = {"process_id": 1234, "owned_by_daemon": True}

        health = manager.health()

        self.assertTrue(health["worker_alive"])
        self.assertFalse(health["host_connected"])
        self.assertIsNone(health["host"])
        self.assertTrue(health["recovery_required"])
        self.assertEqual(health["recovery_error"]["code"], "HostDisconnected")
        manager._process.join.assert_not_called()

    def test_host_disconnect_blocks_restart_on_next_business_request(self):
        manager = object.__new__(server.WorkerManager)
        manager._lock = server.threading.Lock()
        manager._process = None
        manager._lifecycle_queue = None
        manager._recovery_required = {
            "code": "HostDisconnected",
            "message": "SOLIDWORKS exited",
        }
        manager._request_cache = server.OrderedDict()
        manager._request_cache_bytes = 0
        manager.host = {}
        manager._start_worker = mock.Mock()

        response = manager.call(
            {
                "request_id": "req-after-disconnect",
                "operation": "document.list",
                "parameters": {},
                "timeout_ms": 1000,
            }
        )

        self.assertEqual(response["error"]["code"], "HostDisconnected")
        manager._start_worker.assert_not_called()

    def test_shutdown_succeeds_when_host_is_already_disconnected(self):
        manager = object.__new__(server.WorkerManager)
        manager._lock = server.threading.Lock()
        manager._process = None
        manager._lifecycle_queue = None
        manager._recovery_required = {
            "code": "HostDisconnected",
            "message": "SOLIDWORKS exited",
        }
        manager.host = {}

        response = manager.shutdown({"request_id": "req-stop"})

        self.assertTrue(response["success"])
        self.assertTrue(response["result"]["stopping"])
        self.assertTrue(response["result"]["host_already_disconnected"])

    def test_shutdown_treats_racing_host_disconnect_as_stopped(self):
        manager = object.__new__(server.WorkerManager)
        manager._lock = server.threading.Lock()
        manager._process = mock.Mock()
        manager._process.is_alive.side_effect = [True, False]
        manager._request_queue = mock.Mock()
        manager._response_queue = mock.Mock()
        manager._response_queue.get.return_value = server._error_response(
            "req-stop",
            "HostDisconnected",
            "SOLIDWORKS exited",
        )
        manager._lifecycle_queue = None
        manager._recovery_required = None
        manager.host = {"process_id": 1234, "owned_by_daemon": True}

        response = manager.shutdown({"request_id": "req-stop"})

        self.assertTrue(response["success"])
        self.assertTrue(response["result"]["host_already_disconnected"])
        self.assertIsNone(manager._process)
        self.assertEqual(manager.host, {})

    @mock.patch("swcli.daemon.server._end_owned_process")
    def test_worker_termination_does_not_kill_attached_user_instance(self, run):
        manager = object.__new__(server.WorkerManager)
        process = mock.Mock()
        process.is_alive.side_effect = [True, False]
        manager._process = process
        manager.host = {"process_id": 1234, "owned_by_daemon": False}

        manager._terminate_worker()

        process.terminate.assert_called_once()
        run.assert_not_called()

    def test_shared_host_timeout_requires_explicit_daemon_recovery(self):
        manager = object.__new__(server.WorkerManager)
        manager._lock = server.threading.Lock()
        manager._process = mock.Mock()
        manager._process.is_alive.return_value = True
        manager._request_queue = mock.Mock()
        manager._response_queue = mock.Mock()
        manager._lifecycle_queue = None
        manager._response_queue.get.side_effect = server.queue.Empty
        manager._recovery_required = None
        manager.host = {
            "process_id": 1234,
            "owned_by_daemon": False,
            "shared_interactive": True,
        }
        def terminate_worker(*, preserve_owned_host):
            self.assertTrue(preserve_owned_host)
            manager.host = {}

        manager._terminate_worker = mock.Mock(side_effect=terminate_worker)
        request = {
            "request_id": "req-timeout",
            "timeout_ms": 100,
        }

        timed_out = manager.call(request)
        blocked = manager.call({**request, "request_id": "req-after-timeout"})

        self.assertEqual(timed_out["error"]["code"], "WorkerTimeout")
        self.assertIn("state is unknown", timed_out["error"]["message"])
        self.assertEqual(
            blocked["error"]["code"], "SharedHostRecoveryRequired"
        )
        self.assertIn("restart swclid", blocked["error"]["message"])
        manager._terminate_worker.assert_called_once()
        manager._request_queue.put.assert_called_once_with(request)

        health = manager.health()
        self.assertTrue(health["recovery_required"])
        self.assertIsNone(health["host"])
        self.assertEqual(
            health["recovery_error"]["code"], "SharedHostRecoveryRequired"
        )

    def test_completed_request_is_replayed_without_reentering_worker(self):
        manager = object.__new__(server.WorkerManager)
        manager._lock = server.threading.Lock()
        manager._process = mock.Mock()
        manager._process.is_alive.return_value = True
        manager._request_queue = mock.Mock()
        manager._response_queue = mock.Mock()
        manager._lifecycle_queue = None
        manager._response_queue.get.return_value = {
            "api_version": PROTOCOL_VERSION,
            "request_id": "req-replay",
            "success": True,
            "duration_ms": 12.5,
            "result": {"ok": True, "action": "document.save"},
        }
        manager._request_cache = server.OrderedDict()
        manager._recovery_required = None
        manager.host = {}
        request = {
            "api_version": PROTOCOL_VERSION,
            "request_id": "req-replay",
            "operation": "document.save",
            "parameters": {},
            "timeout_ms": 1000,
        }

        original = manager.call(request)
        replayed = manager.call({**request, "timeout_ms": 5000})

        self.assertNotIn("replayed", original)
        self.assertTrue(replayed["replayed"])
        self.assertEqual(replayed["result"], original["result"])
        manager._request_queue.put.assert_called_once_with(request)
        manager._response_queue.get.assert_called_once_with(timeout=1.0)

    def test_reused_request_id_with_different_payload_is_rejected(self):
        manager = object.__new__(server.WorkerManager)
        manager._lock = server.threading.Lock()
        manager._process = mock.Mock()
        manager._process.is_alive.return_value = True
        manager._request_queue = mock.Mock()
        manager._response_queue = mock.Mock()
        manager._lifecycle_queue = None
        manager._response_queue.get.return_value = {
            "api_version": PROTOCOL_VERSION,
            "request_id": "req-conflict",
            "success": True,
            "duration_ms": 1.0,
            "result": {"ok": True},
        }
        manager._request_cache = server.OrderedDict()
        manager._recovery_required = None
        manager.host = {}
        request = {
            "api_version": PROTOCOL_VERSION,
            "request_id": "req-conflict",
            "operation": "document.export",
            "parameters": {"output": "first.STEP"},
            "timeout_ms": 1000,
        }

        manager.call(request)
        conflict = manager.call(
            {**request, "parameters": {"output": "second.STEP"}}
        )

        self.assertEqual(conflict["error"]["code"], "RequestIdConflict")
        manager._request_queue.put.assert_called_once_with(request)

    def test_request_replay_cache_is_bounded(self):
        manager = object.__new__(server.WorkerManager)
        manager._request_cache = server.OrderedDict()
        with mock.patch.object(server, "REQUEST_REPLAY_MAX_ENTRIES", 2):
            for index in range(3):
                request = {
                    "request_id": f"req-{index}",
                    "operation": "document.save",
                    "parameters": {},
                }
                manager._remember_response(
                    request,
                    server._success_response(request["request_id"], {"ok": True}),
                )
        self.assertEqual(list(manager._request_cache), ["req-1", "req-2"])

    def test_endpoint_parser_validates_host_and_port(self):
        self.assertEqual(client.parse_endpoint("127.0.0.1:18495"), ("127.0.0.1", 18495))
        with self.assertRaisesRegex(ValueError, "HOST:PORT"):
            client.parse_endpoint("18495")
        with self.assertRaisesRegex(ValueError, "between 1 and 65535"):
            client.parse_endpoint("127.0.0.1:70000")

    def test_client_rejects_invalid_waits_before_opening_any_connection(self):
        for value in (0, -1, True, float("nan"), float("inf"), 1e308, 10**1000):
            for field in ("timeout_seconds", "connect_timeout_seconds"):
                with (
                    self.subTest(field=field, value=value),
                    mock.patch.object(client.socket, "create_connection") as connect,
                ):
                    with self.assertRaisesRegex(ValueError, "positive, finite"):
                        client.call_daemon("daemon.health", **{field: value})
                    connect.assert_not_called()

    def test_non_loopback_daemon_bind_requires_explicit_opt_in(self):
        for host in ("0.0.0.0", "192.168.1.10", "cad-host.local"):
            with (
                self.subTest(host=host),
                self.assertRaisesRegex(SystemExit, "--allow-remote"),
            ):
                require_remote_bind_opt_in(host, allow_remote=False)

        for host in ("127.0.0.1", "127.0.0.2", "::1", "localhost"):
            with self.subTest(host=host):
                require_remote_bind_opt_in(host, allow_remote=False)
        require_remote_bind_opt_in("0.0.0.0", allow_remote=True)

    def test_status_connect_timeout_keeps_error_type_and_marks_transport_phase(self):
        error = TimeoutError("timed out")
        with mock.patch.object(client.socket, "create_connection", side_effect=error), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as output:
            result = daemon_main.main(["status", "--json"])
        self.assertEqual(result, 1)
        self.assertEqual(json.loads(output.getvalue()), {"success": False,
            "error": {"code": "TimeoutError", "message": "timed out", "transport_phase": "connect"}})

    def test_status_response_timeout_is_not_marked_as_a_failed_connect(self):
        connection = mock.MagicMock()
        connection.__enter__.return_value = connection
        error = TimeoutError("timed out")
        connection.makefile.return_value.readline.side_effect = error
        with mock.patch.object(client.socket, "create_connection", return_value=connection), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as output:
            result = daemon_main.main(["status", "--json"])
        self.assertEqual(result, 1)
        self.assertEqual(json.loads(output.getvalue()), {"success": False,
            "error": {"code": "TimeoutError", "message": "timed out"}})
        self.assertFalse(hasattr(error, "_swcli_transport_phase"))

    def test_client_sends_versioned_request_and_checks_request_id(self):
        response = {
            "api_version": PROTOCOL_VERSION,
            "request_id": "request-1",
            "success": True,
            "duration_ms": 1.0,
            "result": {"ok": True},
        }

        class Connection:
            def __init__(self):
                self.sent = b""

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return None

            def settimeout(self, timeout):
                self.timeout = timeout

            def sendall(self, value):
                self.sent += value

            def makefile(self, mode):
                return io.BytesIO(json.dumps(response).encode("utf-8") + b"\n")

        connection = Connection()
        with mock.patch.object(
            client.socket, "create_connection", return_value=connection
        ) as create_connection:
            actual = client.call_daemon(
                "daemon.health",
                endpoint="127.0.0.1:18495",
                timeout_seconds=2.0,
                connect_timeout_seconds=0.5,
                request_id="request-1",
            )

        request = json.loads(connection.sent.decode("utf-8"))
        self.assertEqual(request["api_version"], PROTOCOL_VERSION)
        self.assertEqual(request["operation"], "daemon.health")
        self.assertEqual(request["timeout_ms"], 2000)
        create_connection.assert_called_once_with(
            ("127.0.0.1", 18495), timeout=0.5
        )
        self.assertEqual(actual, response)

    def test_validation_error_preserves_valid_caller_request_id(self):
        request = {
            "api_version": PROTOCOL_VERSION,
            "request_id": "request-invalid-parameters",
            "operation": "part.create-box",
            "parameters": {
                "output": "box.SLDPRT",
                "width_mm": 100,
                "height_mm": 50,
                "depth_mm": 20,
                "template": None,
            },
        }
        handler = object.__new__(server.SwclidRequestHandler)
        handler.rfile = io.BytesIO(json.dumps(request).encode("utf-8") + b"\n")
        handler.wfile = io.BytesIO()
        handler.server = mock.Mock(manager=None)
        handler.connection = mock.Mock()
        handler.server.security = server.ServerSecurity()
        handler.server.workspace = None

        handler.handle()

        response = json.loads(handler.wfile.getvalue())
        self.assertEqual(response["request_id"], request["request_id"])
        self.assertEqual(response["error"]["code"], "ValueError")
        self.assertIn("template must be a string", response["error"]["message"])

    def test_invalid_envelope_never_reaches_worker_or_lifecycle_handlers(self):
        valid = {
            "api_version": PROTOCOL_VERSION,
            "request_id": "invalid-envelope",
            "operation": "document.rebuild",
            "parameters": {},
        }
        for changed in (
            {"timeout_ms": True},
            {"timeout_ms": 10**1000},
            {"session_id": "invalid\ud800"},
            {"request_id": "invalid\ud800"},
            {"parameters": {"unexpected": float("nan")}},
        ):
            with self.subTest(fields=list(changed)):
                handler = object.__new__(server.SwclidRequestHandler)
                handler.rfile = io.BytesIO(
                    json.dumps({**valid, **changed}).encode("utf-8") + b"\n"
                )
                handler.wfile = io.BytesIO()
                handler.server = mock.Mock(manager=mock.Mock())
                handler.connection = mock.Mock()
                handler.server.security = server.ServerSecurity()
                handler.server.workspace = None
                handler.handle()
                response = json.loads(handler.wfile.getvalue())
                self.assertFalse(response["success"])
                self.assertEqual(response["error"]["code"], "ValueError")
                response["request_id"].encode("utf-8")
                handler.server.manager.call.assert_not_called()
                handler.server.manager.shutdown.assert_not_called()

    def test_client_rejects_nonfinite_parameters_before_network_io(self):
        with mock.patch.object(client.socket, "create_connection") as connect:
            with self.assertRaises(ValueError):
                client.call_daemon("feature.extrude", {"depth_mm": float("nan")})
            connect.assert_not_called()

    def test_native_error_text_remains_utf8_encodable_and_diagnosable(self):
        response = server._error_response("req-1", "COMError", "native text: \ud800")
        json.dumps(response, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.assertEqual(response["error"]["message"], r"native text: \ud800")

    def test_invalid_health_metadata_returns_a_structured_response_error(self):
        request = {
            "api_version": PROTOCOL_VERSION,
            "request_id": "health-invalid-native-text",
            "operation": "daemon.health",
            "parameters": {},
        }
        handler = object.__new__(server.SwclidRequestHandler)
        handler.rfile = io.BytesIO(json.dumps(request).encode("utf-8") + b"\n")
        handler.wfile = io.BytesIO()
        handler.server = mock.Mock(manager=mock.Mock())
        handler.connection = mock.Mock()
        handler.server.security = server.ServerSecurity()
        handler.server.workspace = None
        handler.server.manager.health.return_value = {
            "host": {"language": "invalid\ud800"}
        }
        handler.handle()
        response = json.loads(handler.wfile.getvalue())
        self.assertFalse(response["success"])
        self.assertEqual(response["request_id"], request["request_id"])
        self.assertEqual(response["error"]["code"], "InvalidResponse")

    def test_client_sends_document_and_session_context(self):
        response = {
            "api_version": PROTOCOL_VERSION,
            "request_id": "request-2",
            "success": True,
            "duration_ms": 1.0,
            "result": {"ok": True},
        }

        class Connection:
            def __init__(self):
                self.sent = b""

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return None

            def settimeout(self, timeout):
                pass

            def sendall(self, value):
                self.sent += value

            def makefile(self, mode):
                return io.BytesIO(json.dumps(response).encode("utf-8") + b"\n")

        connection = Connection()
        with mock.patch.object(
            client.socket, "create_connection", return_value=connection
        ):
            client.call_daemon(
                "document.inspect",
                request_id="request-2",
                session_id="agent-a",
                document_id="d-k7m2q9",
                expected_update_stamp=106,
                lease_id="l-23456789abcd",
            )

        request = json.loads(connection.sent.decode("utf-8"))
        self.assertEqual(request["session_id"], "agent-a")
        self.assertEqual(request["document_id"], "d-k7m2q9")
        self.assertEqual(request["expected_update_stamp"], 106)
        self.assertEqual(request["lease_id"], "l-23456789abcd")

    def test_request_validation_rejects_unknown_protocol(self):
        with self.assertRaisesRegex(ValueError, "unsupported api_version"):
            server.validate_request(
                {
                    "api_version": "swcli/v2",
                    "request_id": "request-1",
                    "operation": "daemon.health",
                    "parameters": {},
                }
            )

    def test_request_validation_rejects_unsafe_request_ids_and_fields(self):
        request = {
            "api_version": PROTOCOL_VERSION,
            "request_id": "request-1",
            "operation": "daemon.health",
            "parameters": {},
        }
        with self.assertRaisesRegex(ValueError, "128 characters"):
            server.validate_request({**request, "request_id": "x" * 129})
        with self.assertRaisesRegex(ValueError, "unsupported request fields"):
            server.validate_request({**request, "unexpected": True})

    def test_request_validation_enforces_public_document_selectors(self):
        request = {
            "api_version": PROTOCOL_VERSION,
            "request_id": "request-1",
            "operation": "document.inspect",
            "parameters": {},
        }
        for document_id in ("current", "d-invalid", "", 42):
            with self.subTest(document_id=document_id), self.assertRaisesRegex(
                ValueError, "document_id must be"
            ):
                server.validate_request({**request, "document_id": document_id})

        for document_id in ("active", "d-k7m2q9"):
            with self.subTest(document_id=document_id):
                validated = server.validate_request(
                    {**request, "document_id": document_id}
                )
                self.assertEqual(validated["document_id"], document_id)

    def test_request_validation_enforces_update_stamp_type(self):
        request = {
            "api_version": PROTOCOL_VERSION,
            "request_id": "request-1",
            "operation": "document.inspect",
            "parameters": {},
        }
        for update_stamp in (True, "106", 1.5):
            with self.subTest(update_stamp=update_stamp), self.assertRaisesRegex(
                ValueError, "expected_update_stamp must be an integer"
            ):
                server.validate_request(
                    {**request, "expected_update_stamp": update_stamp}
                )

        validated = server.validate_request(
            {**request, "expected_update_stamp": 106}
        )
        self.assertEqual(validated["expected_update_stamp"], 106)

        with self.assertRaisesRegex(ValueError, "not supported for document.open"):
            server.validate_request(
                {
                    **request,
                    "operation": "document.open",
                    "expected_update_stamp": 106,
                }
            )

    def test_request_validation_enforces_lease_token(self):
        request = {
            "api_version": PROTOCOL_VERSION,
            "request_id": "request-1",
            "operation": "document.save",
            "parameters": {},
        }
        for lease_id in ("invalid", "l-short", 42):
            with self.subTest(lease_id=lease_id), self.assertRaisesRegex(
                ValueError, "lease_id must be"
            ):
                server.validate_request({**request, "lease_id": lease_id})

        validated = server.validate_request(
            {**request, "lease_id": "l-23456789abcd"}
        )
        self.assertEqual(validated["lease_id"], "l-23456789abcd")

        with self.assertRaisesRegex(ValueError, "not supported for document.inspect"):
            server.validate_request(
                {
                    **request,
                    "operation": "document.inspect",
                    "lease_id": "l-23456789abcd",
                }
            )

    def test_request_validation_uses_published_operation_schemas(self):
        request = {
            "api_version": PROTOCOL_VERSION,
            "request_id": "request-schema",
            "operation": "document.render",
            "parameters": {"output": "view.bmp", "width": 800},
        }
        validated = server.validate_request(request)
        self.assertEqual(validated["parameters"]["width"], 800)

        with self.assertRaisesRegex(ValueError, "width must be an integer"):
            server.validate_request(
                {**request, "parameters": {"output": "view.bmp", "width": "800"}}
            )
        with self.assertRaisesRegex(ValueError, "unsupported document.render"):
            server.validate_request(
                {**request, "parameters": {"output": "view.bmp", "surprise": True}}
            )
        with self.assertRaisesRegex(ValueError, "unsupported operation"):
            server.validate_request({**request, "operation": "document.unknown"})

    @mock.patch("swcli.daemon.operations.save_active_windows_document")
    def test_update_stamp_precondition_blocks_stale_document_operation(
        self, save_document
    ):
        class VersionedDocument(self.FakeDocument):
            def GetUpdateStamp(self):
                return 107

        document = VersionedDocument("part.SLDPRT", "C:\\part.SLDPRT")
        app = self.FakeApp([document], active=document)
        registry = DocumentRegistry(app)
        entry = registry.register(document)
        registry.set_current(entry, session_id="agent-a")

        with self.assertRaisesRegex(
            operations.DocumentUpdateConflict,
            "expected update stamp 106, found 107",
        ):
            operations.execute_operation(
                app,
                "document.save",
                {},
                documents=registry,
                session_id="agent-a",
                expected_update_stamp=106,
            )

        save_document.assert_not_called()

    @mock.patch("swcli.daemon.operations.save_active_windows_document")
    def test_document_lease_lifecycle_guards_mutating_operations(
        self, save_document
    ):
        document = self.FakeDocument("part.SLDPRT", "C:\\part.SLDPRT")
        app = self.FakeApp([document], active=document)
        registry = DocumentRegistry(app)
        entry = registry.register(document)
        registry.set_current(entry, session_id="agent-a")
        registry.set_current(entry, session_id="agent-b")

        acquired = operations.execute_operation(
            app,
            "document.lease.acquire",
            {"ttl_seconds": 60},
            documents=registry,
            session_id="agent-a",
        )
        lease_id = acquired["lease"]["lease_id"]

        status = operations.execute_operation(
            app,
            "document.lease.status",
            {},
            documents=registry,
            session_id="agent-b",
        )
        self.assertTrue(status["leased"])
        self.assertFalse(status["owned_by_session"])
        self.assertNotIn("lease_id", status["lease"])

        with self.assertRaises(DocumentLeaseConflict):
            operations.execute_operation(
                app,
                "document.save",
                {},
                documents=registry,
                session_id="agent-b",
            )
        save_document.assert_not_called()

        save_document.return_value = {"ok": True}
        operations.execute_operation(
            app,
            "document.save",
            {},
            documents=registry,
            session_id="agent-a",
            lease_id=lease_id,
        )
        save_document.assert_called_once_with(app=app, document=document)

        operations.execute_operation(
            app,
            "document.lease.release",
            {},
            documents=registry,
            session_id="agent-a",
            lease_id=lease_id,
        )
        operations.execute_operation(
            app,
            "document.save",
            {},
            documents=registry,
            session_id="agent-b",
        )
        self.assertEqual(save_document.call_count, 2)

    @mock.patch("swcli.daemon.operations.open_windows_document_with_handle")
    def test_document_operation_reuses_worker_owned_app(self, open_document):
        app = object()
        open_document.return_value = ({"ok": True}, object())

        result = operations.execute_operation(
            app,
            "document.open",
            {
                "path": "C:\\part.SLDPRT",
                "read_only": True,
                "configuration": "Default",
            },
        )

        self.assertEqual(result, {"ok": True})
        open_document.assert_called_once_with(
            "C:\\part.SLDPRT",
            read_only=True,
            configuration="Default",
            app=app,
        )

    @mock.patch("swcli.daemon.operations.export_active_windows_document")
    def test_export_can_require_strict_source_state(self, export_document):
        app = object()
        export_document.return_value = {"ok": True}

        result = operations.execute_operation(
            app,
            "document.export",
            {
                "output": "C:\\drawing.DWG",
                "overwrite": True,
                "strict": True,
            },
        )

        self.assertEqual(result, {"ok": True})
        export_document.assert_called_once_with(
            "C:\\drawing.DWG",
            overwrite=True,
            strict=True,
            app=app,
            document=None,
        )

    @mock.patch("swcli.daemon.operations.save_active_windows_document")
    def test_document_save_reuses_worker_owned_app(self, save_document):
        app = object()
        save_document.return_value = {"ok": True}

        result = operations.execute_operation(app, "document.save", {})

        self.assertEqual(result, {"ok": True})
        save_document.assert_called_once_with(app=app, document=None)


if __name__ == "__main__":
    unittest.main()
