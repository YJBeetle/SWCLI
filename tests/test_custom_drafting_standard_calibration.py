"""Portable probes using opaque fake bytes; no .sldstd format or native parity claim."""

import copy
import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from swcli import _drafting_standard_calibration as custom
from test_document_properties_calibration import Doc, StandardExtension, standard_dependencies, standard_fixture
from test_document_properties_calibration_watchdog import driver as watchdog


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("custom_driver", ROOT / "scripts/ci/verify-custom-drafting-standard.py")
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


class CustomFixtureControls(unittest.TestCase):
    def test_exact_fixture_bytes_and_local_nonsymlink_identity(self):
        with tempfile.TemporaryDirectory() as output:
            workspace = Path(output).resolve()
            source = workspace / "Custom.sldstd"
            source.write_bytes(b"portable-test-input")
            evidence, blob = custom.file_info(source)
            self.assertEqual(custom.fixture_input(source, evidence["sha256"], "SWCLI Test", workspace), (evidence, blob))
            with self.assertRaisesRegex(RuntimeError, "SHA256 differs"):
                custom.fixture_input(source, "0" * 64, "SWCLI Test", workspace)
            with self.assertRaisesRegex(RuntimeError, "non-built-in"):
                custom.fixture_input(source, evidence["sha256"], "iso", workspace)

    def test_rejects_symlink_aliases(self):
        with tempfile.TemporaryDirectory() as output:
            workspace = Path(output).resolve()
            source = workspace / "Custom.sldstd"
            source.write_bytes(b"portable-test-input")
            evidence, _ = custom.file_info(source)
            alias = workspace / "Alias.sldstd"
            try:
                alias.symlink_to(source)
            except OSError as error:
                if os.name == "nt" and getattr(error, "winerror", None) == 1314:
                    self.skipTest("Windows account lacks symlink privilege")
                raise
            with self.assertRaisesRegex(RuntimeError, "regular non-reparse"):
                custom.fixture_input(alias, evidence["sha256"], "SWCLI Test", workspace)
            sub = workspace / "Sub"
            sub.symlink_to(workspace, target_is_directory=True)
            with self.assertRaisesRegex(RuntimeError, "directory cannot"):
                custom.fixture_input(sub / source.name, evidence["sha256"], "SWCLI Test", workspace)

    def test_custom_name_read_keeps_native_list_as_observed(self):
        calibration, document, _ = standard_fixture(3)
        calibration.constants["swDetailingDimensionStandardName"] = 199
        document.extension.GetUserPreferenceString = Mock(return_value="中文标准")
        document.extension.GetDraftingStandardNames = lambda: ("GB", "ANSI")
        self.assertEqual(custom.read_identity(calibration, document, "read"),
                         {"name": "中文标准", "supplied_names": ["GB", "ANSI"]})
        document.extension.GetUserPreferenceString.assert_called_once_with(199, 0)
        document.extension.GetDraftingStandardNames = lambda: ("GB", "gb")
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            custom.read_identity(calibration, document, "read")


    def test_candidate_fixture_arguments_are_bound_to_worker_grant(self):
        args = SimpleNamespace(attach_pid=2940, stage="standards-custom", output="out",
                               isolated_host=True, owned_interface_data=b"packet", swconst=None,
                               drawing_template=None, font_typeface=None, custom_fixture="Fixture.sldstd",
                               custom_sha256="a" * 64, custom_name="Exact name")
        config = watchdog.worker_config(args, Path("worker.py"), Path("src"), Path("out-driver"))
        self.assertIn("--owned-interface-stdin", config["script_args"])
        for flag, value in (("--custom-fixture", args.custom_fixture), ("--custom-sha256", args.custom_sha256),
                            ("--custom-name", args.custom_name)):
            self.assertEqual(config["script_args"][config["script_args"].index(flag) + 1], value)
        changed = {**config, "script_args": config["script_args"][:-1] + ["another name"]}
        self.assertNotEqual(watchdog.expected_identity(config, 444, "python"),
                            watchdog.expected_identity(changed, 444, "python"))


class CustomImportPersistence(unittest.TestCase):
    def setup_case(self, folder, *, load_return=True, load_name="Custom name", reopen_name=None):
        cal, doc, front = standard_fixture(3)
        cal.output = Path(folder).resolve()
        cal.custom_input = cal.output / "Fixture.sldstd"
        cal.custom_input.write_bytes(b"portable input")
        cal.args.custom_sha256 = custom.file_info(cal.custom_input)[0]["sha256"]
        cal.args.custom_name = "Custom name"
        cal.constants["swDetailingDimensionStandardName"] = 199
        doc.standard_name = "GB"
        doc.extension.GetUserPreferenceString = lambda pref, option: doc.standard_name
        doc.extension.GetDraftingStandardNames = lambda: ("GB", "ANSI", "ISO")
        field = "grid.minor_lines_per_major"
        def load(path):
            self.assertEqual(Path(path), cal.custom_input)
            doc.standard_name = load_name
            doc.display[field] += 1
            return load_return  # overall enum intentionally stays GB7
        def export(path):
            Path(path).write_bytes(b"portable export")
            return True
        doc.extension.LoadDraftingStandard = Mock(side_effect=load)
        doc.extension.SaveDraftingStandard = Mock(side_effect=export)
        native = {}
        def save(path, document):
            path = Path(path)
            path.write_bytes(b"d" * 1024)
            document.path, document.title, document.dirty = str(path), path.name, False
            for key in ("font", "display", "annotations", "units", "base", "standard", "standard_name"):
                native[key] = copy.deepcopy(getattr(document, key))
            return {"ok": True, "api_saved": True, "save_errors": 0, "artifact": {"size_bytes": 1024}}
        def reopen(path, app, read_only):
            reopened = Doc(Path(path).name, path)
            reopened.kind, reopened.readonly = 3, read_only
            for key, value in native.items():
                setattr(reopened, key, value)
            if reopen_name is not None:
                reopened.standard_name = reopen_name
            _, display_fields, annotations, _ = standard_dependencies()
            reopened.extension = StandardExtension(reopened, display_fields, annotations)
            reopened.extension.GetUserPreferenceString = lambda pref, option: reopened.standard_name
            reopened.extension.GetDraftingStandardNames = lambda: ("GB", "ANSI", "ISO")
            reopened.GetUnits = lambda: reopened.units
            app.docs.append(reopened)
            return {"ok": True, "api_errors": 0, "api_warnings": 0}, reopened
        cal.save_native, cal.open_native = Mock(side_effect=save), Mock(side_effect=reopen)
        cal.activate = lambda document, label: self.assertIs(document, front)
        case = {"kind": "drawing", "success": False}
        cal.report["cases"].append(case)
        # The adapter's production identity guard is covered separately. Here
        # fake documents lack drawing-sheet COM handles for that guard.
        for mock_guard in (patch.object(custom, "capture_foreground", return_value=(front, (), ())),
                           patch.object(custom, "verify_foreground")):
            mock_guard.start()
            self.addCleanup(mock_guard.stop)
        return cal, doc, front, case

    def test_same_gb_integer_can_have_independent_custom_name_and_linked_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            cal, doc, front, case = self.setup_case(folder)
            reopened = custom.custom_roundtrip(cal, doc, front, case)
            row = case["custom"]
            self.assertEqual(row["before"]["standard"], row["after"]["standard"])
            self.assertEqual(row["custom-input.readonly-profile"]["name"], "Custom name")
            self.assertEqual(row["readonly_profile"], row["after"])
            self.assertTrue(reopened.readonly)
            doc.extension.LoadDraftingStandard.assert_called_once()
            doc.extension.SaveDraftingStandard.assert_called_once()
            self.assertEqual(cal.custom_input.read_bytes(), b"portable input")

    def test_false_nonboolean_wrong_name_or_readonly_drift_stops(self):
        scenarios = ((False, "Custom name", None, "strict True"), (1, "Custom name", None, "strict True"),
                     (True, "GB", None, "loaded native name"), (True, "Custom name", "GB", "loaded native name"))
        for returned, name, reopened_name, cause in scenarios:
            with self.subTest(returned=returned, name=name, reopened_name=reopened_name), tempfile.TemporaryDirectory() as folder:
                cal, doc, front, case = self.setup_case(folder, load_return=returned, load_name=name, reopen_name=reopened_name)
                with self.assertRaisesRegex(RuntimeError, cause):
                    custom.custom_roundtrip(cal, doc, front, case)
                doc.extension.LoadDraftingStandard.assert_called_once()
                self.assertTrue(case["custom"]["mutation"]["may_have_changed"])
                self.assertNotIn("success", case["custom"])
                if reopened_name is None:
                    doc.extension.SaveDraftingStandard.assert_not_called()
                    cal.save_native.assert_not_called()
                    self.assertNotIn("save-flag", doc.events)

    def test_report_rejects_export_hash_substitution_or_missing_reopened_name(self):
        with tempfile.TemporaryDirectory() as folder:
            cal, doc, front, case = self.setup_case(folder)
            custom.custom_roundtrip(cal, doc, front, case)
            case["success"] = True
            second, second_doc, second_front, replay = self.setup_case(folder)
            second.custom_input = cal.custom_export
            second.report["cases"].insert(0, case)
            custom.custom_roundtrip(second, second_doc, second_front, replay)
            replay["success"] = True
            second_doc.extension.LoadDraftingStandard.assert_called_once_with(str(cal.custom_export))
            second_doc.extension.SaveDraftingStandard.assert_not_called()
            row = replay["custom"]
            cal.report["cases"].append(replay)
            driver.verify_custom_report(cal.report, cal.args.custom_name, cal.args.custom_sha256)
            row["input"]["sha256"] = "0" * 64
            with self.assertRaisesRegex(RuntimeError, "lineage"):
                driver.verify_custom_report(cal.report, cal.args.custom_name, cal.args.custom_sha256)
            row["input"]["sha256"] = case["custom"]["export"]["sha256"]
            row["custom-export-replay.readonly-profile"]["name"] = "GB"
            with self.assertRaisesRegex(RuntimeError, "native name"):
                driver.verify_custom_report(cal.report, cal.args.custom_name, cal.args.custom_sha256)


    def test_first_load_exception_propagates_and_keeps_pre_native_intent(self):
        with tempfile.TemporaryDirectory() as folder:
            cal, doc, front, case = self.setup_case(folder)
            def fail(path):
                self.assertEqual(case["custom"]["mutation"], {"attempted": True, "may_have_changed": True})
                self.assertEqual(case["custom"]["load_calls"], 1)
                raise RuntimeError("first native failure")
            doc.extension.LoadDraftingStandard.side_effect = fail
            with self.assertRaisesRegex(RuntimeError, "first native failure"):
                custom.custom_roundtrip(cal, doc, front, case)
            doc.extension.LoadDraftingStandard.assert_called_once()
            doc.extension.SaveDraftingStandard.assert_not_called()
            cal.save_native.assert_not_called()
            self.assertNotIn("load_return", case["custom"])


class CustomFixtureGeneration(unittest.TestCase):
    def setup_generation(self, folder, *, seed_name="GB-MODIFIED", copy_selects=True, copied=True):
        cal, drawing, _ = standard_fixture(3)
        cal.output = Path(folder).resolve()
        name = "SWCLI_Custom_GB_0123456789ab"
        cal.args.custom_name = name
        cal.app.ActiveDoc = drawing
        cal.constants["swDetailingDimensionStandardName"] = 199
        cal.constants["swDetailingAnnotationUseBentLeaders"] = 375
        baseline = cal.output / "baseline.SLDDRW"
        baseline.write_bytes(b"opaque baseline drawing")
        drawing.path = str(baseline)
        drawing.standard_name = "GB"
        drawing.extension.GetUserPreferenceString = lambda pref, option: drawing.standard_name
        drawing.extension.GetDraftingStandardNames = lambda: ("GB", "ANSI", "ISO")
        def seed(pref, option, value):
            self.assertEqual((pref, option, value), (375, 0, False))
            drawing.annotations[custom.GENERATION_FIELD] = value
            drawing.standard_name = seed_name
            drawing.dirty = True
            return True
        def copy_to(requested):
            if copy_selects:
                drawing.standard_name = requested
            return copied
        def save(path):
            self.assertEqual(drawing.standard_name, name)
            Path(path).write_bytes(b"opaque fabricated unit-test export")
            return True
        drawing.extension.SetUserPreferenceToggle = Mock(side_effect=seed)
        drawing.extension.CopyDraftingStandard = Mock(side_effect=copy_to)
        drawing.extension.SaveDraftingStandard = Mock(side_effect=save)
        cal.report["revision"] = "33.5.0"
        case = {"kind": "drawing", "success": False, "baseline": {"path": str(baseline), **custom.file_info(baseline)[0]}}
        cal.report["cases"].append(case)
        for mock_guard in (patch.object(custom, "capture_foreground", return_value=(drawing, (), None)),
                           patch.object(custom, "verify_foreground")):
            mock_guard.start()
            self.addCleanup(mock_guard.stop)
        return cal, drawing, case

    def test_one_seed_one_copy_one_export_and_verifiable_handoff(self):
        with tempfile.TemporaryDirectory() as folder:
            cal, drawing, case = self.setup_generation(folder)
            custom.generate_fixture(cal, drawing, case)
            case["success"] = True
            ext = drawing.extension
            ext.SetUserPreferenceToggle.assert_called_once_with(375, 0, False)
            ext.CopyDraftingStandard.assert_called_once_with(cal.args.custom_name)
            ext.SaveDraftingStandard.assert_called_once()
            receipt = driver.generated_fixture_receipt(cal.report, cal.args.custom_name, cal.output)
            self.assertEqual(receipt["native_name"], cal.args.custom_name)
            self.assertEqual(receipt["profile"]["standard"], {"value": "gb", "native_value": 7})
            self.assertTrue(receipt["source_drawing"]["unchanged_after_close"])
            Path(receipt["fixture"]["path"]).write_bytes(b"substituted")
            with self.assertRaisesRegex(RuntimeError, "fixture bytes differ"):
                driver.generated_fixture_receipt(cal.report, cal.args.custom_name, cal.output)

    def test_ambiguous_seed_or_copy_never_reaches_export(self):
        versions = (("GB", True, True, "distinct current custom", 0),
                    ("GB-MODIFIED", False, True, "did not select", 1),
                    ("GB-MODIFIED", True, False, "strict True", 1),
                    ("GB-MODIFIED", True, 1, "strict True", 1))
        for seed, selects, returned, reason, copy_count in versions:
            with self.subTest(seed=seed, selects=selects, returned=returned), tempfile.TemporaryDirectory() as folder:
                cal, drawing, case = self.setup_generation(folder, seed_name=seed, copy_selects=selects, copied=returned)
                with self.assertRaisesRegex(RuntimeError, reason):
                    custom.generate_fixture(cal, drawing, case)
                drawing.extension.SetUserPreferenceToggle.assert_called_once()
                self.assertEqual(drawing.extension.CopyDraftingStandard.call_count, copy_count)
                drawing.extension.SaveDraftingStandard.assert_not_called()
                self.assertNotIn("fixture", case["fixture_generation"])

    def test_native_failure_retains_first_attempt_and_no_repeat(self):
        with tempfile.TemporaryDirectory() as folder:
            cal, drawing, case = self.setup_generation(folder)
            def fail(name):
                self.assertEqual(case["fixture_generation"]["steps"]["CopyDraftingStandard"],
                                 {"attempted": True, "may_have_changed": True})
                raise RuntimeError("first copy failure")
            drawing.extension.CopyDraftingStandard.side_effect = fail
            with self.assertRaisesRegex(RuntimeError, "first copy failure"):
                custom.generate_fixture(cal, drawing, case)
            drawing.extension.CopyDraftingStandard.assert_called_once()
            drawing.extension.SaveDraftingStandard.assert_not_called()

    def test_refuses_source_drawing_drift_before_first_native_mutation(self):
        with tempfile.TemporaryDirectory() as folder:
            cal, drawing, case = self.setup_generation(folder)
            Path(case["baseline"]["path"]).write_bytes(b"substituted source")
            with self.assertRaisesRegex(RuntimeError, "source drawing bytes differ"):
                custom.generate_fixture(cal, drawing, case)
            drawing.extension.SetUserPreferenceToggle.assert_not_called()
            drawing.extension.CopyDraftingStandard.assert_not_called()
            drawing.extension.SaveDraftingStandard.assert_not_called()
