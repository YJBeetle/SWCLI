"""Portable probes using opaque fake bytes; no .sldstd format or native parity claim."""

import copy
import importlib.util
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
            alias = workspace / "Alias.sldstd"
            alias.symlink_to(source)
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
        self.enterContext(patch.object(custom, "capture_foreground", return_value=(front, (), ())))
        self.enterContext(patch.object(custom, "verify_foreground"))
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
