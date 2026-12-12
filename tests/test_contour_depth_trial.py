"""Portable tests for the private one-shot writer and two-host entry point."""

from copy import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import test_contour_depth


spec = importlib.util.spec_from_file_location(
    "depth_entry", Path(__file__).resolve().parents[1] / "scripts/ci/verify-contour-depth.py")
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)
from gate_support import contour_depth_trial as trial


class DepthTrialTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_contour_depth.CapsuleDepthTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.part = self.fixture.part
        f = self.part.fixture
        # The original read-only test asserts that none of these methods run.
        # Give the private writer new objects for its mutation lifecycle.
        self.part.feature = copy(f.feature)
        boss = self.part.feature
        self.part.document.FirstFeature = lambda: boss
        boss.GetFirstSubFeature = lambda: self.part.profile
        self.part.profile.GetOwnerFeature = lambda: boss
        self.install(patch.object(self.part.document, "EditRebuild3", lambda: True))
        boss.ModifyDefinition = Mock(side_effect=self.commit)
        boss.GetDefinition = self.definition
        self.access = Mock(return_value=True)
        self.release = Mock()
        self.configure = Mock(return_value=True)
        self.rollback = False
        self.contours = 0
        self.calls = []
        self.case = {}
        self.part.document.GetBodies2.side_effect = lambda *args: [] if self.rollback else self.part.bodies
        for name, value in (("_null_dispatch", lambda: None), ("_empty_variant", lambda: None),
                            ("_healthy", lambda doc: dict(healthy=True))):
            self.install(patch.object(trial, name, value))
        self.install(patch("swcli.hosts.windows_feature_selections._direction", return_value={"native_count": -1}))

    def install(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def definition(self):
        data = copy(self.part.fixture.definition)
        depth = data.GetDepth(True)
        data.GetDepth = lambda forward: depth
        data.SetChangeToConfigurations = self.configure

        def stage(forward, value):
            nonlocal depth
            self.assertIs(forward, True)
            self.assertEqual(value, .015)
            depth = value

        def access(doc, null):
            self.rollback = True
            return self.access()

        def release():
            self.rollback = False
            self.release()

        data.SetDepth = stage
        data.AccessSelections = access
        data.ReleaseSelectionAccess = release
        data.GetContoursCount = self.contours
        data.AutoSelect = True
        data.GetFeatureScopeBodiesCount = 0
        data.FeatureScopeBodies = None
        data.LinkToThickness = False
        return data

    def commit(self, data, doc, null):
        self.assertFalse(self.rollback)
        self.assertEqual(data.GetDepth(True), .015)
        self.fixture.depth(15)
        self.part.fixture.stamp += 1
        return True

    def call(self, name, fn):
        self.calls.append(name)
        json.dumps(self.case, allow_nan=False)
        return fn()

    def edit(self):
        trial._edit(self.part.app, self.part.document, self.part.feature, self.part.profile, self.case, self.call)

    def test_commit_once_and_release_both_scopes(self):
        self.edit()
        self.assertEqual(self.release.call_count, 2)
        self.configure.assert_called_once_with(1, None)
        self.assertEqual(self.calls.count("ModifyDefinition"), 1)
        self.assertEqual(self.calls.count("SetDepth"), 1)
        self.assertEqual(self.case["edited"]["frame"]["definition"]["depth_mm"], 15)

    def test_selected_contour_and_release_error_preserve_first_failure(self):
        self.contours = 1
        self.release.side_effect = ValueError("release fault")
        with self.assertRaisesRegex(RuntimeError, "selected sketch contours"):
            self.edit()
        self.release.assert_called_once()
        self.assertEqual(self.case["preflight"]["release_error"], "release fault")
        self.assertNotIn("SetDepth", self.calls)

    def test_scope_refusal_does_not_commit(self):
        self.configure.return_value = False
        with self.assertRaisesRegex(ValueError, "configuration scope"):
            self.edit()
        self.assertEqual(self.calls.count("SetDepth"), 1)
        self.part.feature.ModifyDefinition.assert_not_called()

    def test_refused_commit_never_retried_or_saved(self):
        self.part.feature.ModifyDefinition.side_effect = lambda *args: False
        with self.assertRaisesRegex(ValueError, "commit refused"):
            self.edit()
        self.assertEqual(self.calls.count("ModifyDefinition"), 1)
        self.assertNotIn("EditRebuild3", self.calls)
        self.assertNotIn("save", self.calls)

    def test_live_stamp_changed_during_staging(self):
        def drift(*args):
            self.part.fixture.stamp += 1
            return True

        self.configure.side_effect = drift
        with self.assertRaisesRegex(ValueError, "outside depth commit"):
            self.edit()
        self.part.feature.ModifyDefinition.assert_not_called()

    def test_supervised_two_host_fixture_and_reopen(self):
        app, doc = self.part.app, self.part.document
        hosts = []
        catalog = []
        app.GetDocuments = lambda: catalog
        app.GetDocumentCount = lambda: len(catalog)
        app.CloseDoc = lambda title: catalog.clear()
        doc.GetTitle = "Capsule"

        def create(*, live, **kwargs):
            catalog.append(doc)
            live["document"] = doc
            return self.part.profile, self.part.feature

        def save(path, document):
            Path(path).write_bytes(b"test" * 512)
            doc.GetPathName = path
            return dict(ok=True, api_saved=True, save_errors=0, save_warnings=0)

        def reopen(path, *, read_only, app):
            self.assertTrue(read_only)
            self.assertEqual(doc.GetPathName, path)
            catalog.append(doc)
            doc.IsOpenedReadOnly.return_value = True
            return dict(ok=True, api_errors=0), doc

        def invoke(output, constants, image, *, scenario, label):
            hosts.append(label)
            app.GetProcessID = len(hosts)
            self.case = {}
            scenario(app, output, {}, "front", False, self.call, self.case,
                     {"host": {"process_id": len(hosts)}}, {"document": None}, profile_kind="circle")
            self.assertTrue(self.case["success"])
            self.assertFalse(catalog)
            return 0

        with tempfile.TemporaryDirectory() as tmp, patch.object(entry, "require_idle"), \
                patch.object(entry.runner, "run", invoke), patch.object(trial, "probe_capsule", create), \
                patch.object(trial, "save_as_native_windows", save), \
                patch.object(trial, "open_windows_document_with_handle", reopen):
            self.assertEqual(entry.run(Path(tmp) / "trial"), 0)
            with self.assertRaises(FileExistsError):
                entry.run(Path(tmp) / "trial")
        self.assertEqual(hosts, ["contour-depth-writer", "contour-depth-reader"])
        self.assertEqual(self.calls.count("save"), 1)
        self.assertEqual(self.calls.count("reopen"), 1)
        self.assertEqual(self.case["reopened"]["phase"], "reopened")

    def test_reader_never_opens_changed_bytes(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(trial, "_check_catalog"), \
                patch.object(trial, "open_windows_document_with_handle") as open_doc:
            root = Path(tmp)
            (root / "writer").mkdir()
            (root / "writer" / "Capsule.SLDPRT").write_bytes(b"different")
            with self.assertRaisesRegex(ValueError, "wrong input"):
                trial.reader(None, root / "reader", {}, "front", False, self.call, {},
                             {"host": {"process_id": 2}}, {}, written={"sha256": "0" * 64})
            open_doc.assert_not_called()


class EntryTests(unittest.TestCase):
    def test_nonzero_writer_stops_before_reader(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(entry.runner, "run", return_value=1) as run, \
                patch.object(entry, "require_idle"):
            self.assertEqual(entry.run(Path(tmp) / "out"), 1)
            run.assert_called_once()
            self.assertFalse((Path(tmp) / "out/reader").exists())

    def test_busy_or_unreadable_inventory_refused(self):
        with patch.dict(entry.os.environ, {"SystemRoot": "C:/Windows"}):
            row = '"python.exe","%s","Console","1","100 K"\n' % entry.os.getpid()
            for output in ("", "unknown", row + '"SLDWORKS.exe","123","Console","1","100 K"'):
                with patch.object(entry.subprocess, "check_output", return_value=output), \
                        self.assertRaises(RuntimeError):
                    entry.require_idle()
            with patch.object(entry.subprocess, "check_output", return_value=row):
                entry.require_idle()
