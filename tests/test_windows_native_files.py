import copy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.save_as_fixture import save_as_fixture
from swcli.hosts import windows_native_files as native
from swcli.result_schemas import OperationResultInvalid, validate_operation_result


class NativeSaveTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(native, "save_as3", side_effect=save_as_fixture)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.output = (Path(self.scratch.name) / "part.SLDPRT").resolve()
        self.document = self.Document()

    class Document:
        def __init__(self):
            self.path, self.title, self.modified = "", "Part1", True
            self.kind = 1
            self.SketchManager = SimpleNamespace(ActiveSketch=None)
            self.ClearSelection2 = mock.Mock()
            self.content = bytes.fromhex("a4af291e00000004") + bytes(1024)
            self.save_error = 0
            self.save_warning = 0
            self.Extension = self
            self.saved_calls = []

        def GetTitle(self):
            return self.title

        def GetPathName(self):
            return self.path

        def GetSaveFlag(self):
            return self.modified

        def GetType(self):
            return self.kind

        def GetUpdateStamp(self):
            return 0

        def SaveAs3(self, path, version, options, export_data, advanced_options, errors, warnings):
            self.saved_calls.append((path, version, options))
            Path(path).write_bytes(self.content)
            self.path, self.title, self.modified = path, Path(path).name, False
            errors.value = self.save_error
            warnings.value = self.save_warning
            return errors.value == 0

    def save(self):
        return native.save_as_native_windows(str(self.output), document=self.document)

    def test_unsaved_part_adopts_new_filename_and_reports_native_file_evidence(self):
        result = self.save()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.document.saved_calls, [(str(self.output), 0, 1)])
        self.assertEqual(result["document_before"]["path"], "")
        self.assertEqual(result["document"]["path"], str(self.output))
        self.assertFalse(result["document"]["modified"])
        self.assertEqual(result["save_errors"], 0)
        self.assertEqual(result["save_warnings"], 0)
        self.assertEqual(result["artifact"]["size_bytes"], 1032)
        validate_operation_result("document.save-as", result)

    def test_real_warning_code_is_retained_on_success(self):
        self.document.save_warning = 4
        result = self.save()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["save_warnings"], 4)
        validate_operation_result("document.save-as", result)

    def test_registry_refresh_failure_preserves_first_save_error_and_attempt(self):
        from swcli.daemon import operations
        context = SimpleNamespace(operation="document.save-as", session_id="save-test",
            entry=SimpleNamespace(document=self.document), documents=SimpleNamespace(
                require_new_path=mock.Mock(), refresh_key=mock.Mock(side_effect=RuntimeError("late registry failure"))))
        receipt = dict(ok=False, action="document.save-as", save_attempted=True,
            api_saved=False, save_errors=32, save_warnings=4,
            error=dict(type="SaveFailed", message="first native failure"))
        with mock.patch.object(operations, "save_as_native_windows", return_value=receipt) as save:
            result = operations.document_save_as(context, dict(output=str(self.output)))
        self.assertEqual(result["error"], receipt["error"])
        self.assertEqual(result["finalization_error"]["message"], "late registry failure")
        self.assertEqual(result["save_errors"], 32)
        self.assertTrue(result["save_attempted"])
        save.assert_called_once()
        validate_operation_result("document.save-as", result)

    def test_existing_file_and_current_filename_are_never_overwritten(self):
        self.output.write_bytes(b"precious native source")
        self.assertEqual(self.save()["error"]["type"], "OutputExists")
        self.document.path = str(self.output)
        self.assertEqual(self.save()["error"]["type"], "OutputExists")
        self.assertEqual(self.output.read_bytes(), b"precious native source")
        self.assertEqual(self.document.saved_calls, [])

    def test_bad_extension_missing_parent_type_and_existing_edit_do_not_save(self):
        self.output = self.output.with_suffix(".STEP")
        self.assertEqual(self.save()["error"]["type"], "InvalidArgument")
        self.output = self.output.parent / "missing" / "part.SLDPRT"
        self.assertEqual(self.save()["error"]["type"], "ParentDirectoryNotFound")
        self.output = self.output.parent.parent / "part.SLDPRT"
        self.document.kind = 4
        self.assertEqual(self.save()["error"]["type"], "UnsupportedDocumentType")
        self.document.kind = 1
        existing = object()
        self.document.SketchManager.ActiveSketch = existing
        self.assertEqual(self.save()["error"]["type"], "SketchEditInProgress")
        self.assertIs(self.document.SketchManager.ActiveSketch, existing)
        self.assertEqual(self.document.saved_calls, [])
        self.assertFalse(self.output.exists())

    def test_assembly_save_checks_size_and_native_type(self):
        self.document.kind = 2
        self.output = self.output.with_suffix(".SLDASM")
        result = self.save()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["artifact"]["format"], "SLDASM")
        self.assertEqual(result["artifact"]["size_bytes"], 1032)
        validate_operation_result("document.save-as", result)
        invalid = copy.deepcopy(result)
        invalid["artifact"]["format"] = "SLDPRT"
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("document.save-as", invalid)

    def test_mismatched_native_extensions_do_not_save(self):
        for kind, suffix in ((1, ".SLDASM"), (2, ".SLDPRT"), (3, ".SLDASM"),
                             (1, ".SLDDRW"), (2, ".SLDDRW")):
            with self.subTest(kind=kind):
                self.document.kind = kind
                self.output = self.output.with_suffix(suffix)
                self.assertEqual(self.save()["error"]["type"], "InvalidArgument")
                self.assertFalse(self.output.exists())
        self.assertEqual(self.document.saved_calls, [])

    def test_drawing_save_as_checks_native_state_size_and_result_type(self):
        self.document.kind = 3
        self.output = self.output.with_suffix(".SLDDRW")
        result = self.save()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["document"]["type"], 3)
        self.assertEqual(result["artifact"]["format"], "SLDDRW")
        self.assertEqual(result["artifact"]["size_bytes"], 1032)
        self.assertFalse(result["document"]["modified"])
        validate_operation_result("document.save-as", result)
        invalid = copy.deepcopy(result)
        invalid["artifact"]["format"] = "SLDASM"
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("document.save-as", invalid)

    def test_drawing_truncation_and_native_failure_retain_output(self):
        self.document.kind = 3
        self.output = self.output.with_suffix(".SLDDRW")
        for size, code, expected in ((0, 0, "NativeSaveVerificationFailed"),
                                     (511, 0, "NativeSaveVerificationFailed"),
                                     (1024, 1, "SaveFailed")):
            with self.subTest(size=size, code=code):
                self.document.content, self.document.save_error = bytes(size), code
                result = self.save()
                self.assertEqual(result["error"]["type"], expected)
                self.assert_retained_output()
                validate_operation_result("document.save-as", result)

    def test_drawing_sheet_sketch_does_not_trigger_model_sketch_edit_guard(self):
        self.document.kind = 3
        self.output = self.output.with_suffix(".SLDDRW")
        sheet_sketch = object()
        self.document.SketchManager.ActiveSketch = sheet_sketch
        result = self.save()
        self.assertTrue(result["ok"], result)
        self.assertIs(self.document.SketchManager.ActiveSketch, sheet_sketch)
        self.assertEqual(self.document.saved_calls, [(str(self.output), 0, 1)])
        self.assertFalse(result["document"]["modified"])
        self.assertEqual(result["artifact"]["format"], "SLDDRW")
        validate_operation_result("document.save-as", result)

    def test_model_sketch_edit_guard_still_rejects_part_and_assembly(self):
        for kind, suffix in ((1, ".SLDPRT"), (2, ".SLDASM")):
            with self.subTest(kind=kind):
                self.document.kind = kind
                self.output = self.output.with_suffix(suffix)
                sketch = object()
                self.document.SketchManager.ActiveSketch = sketch
                result = self.save()
                self.assertEqual(result["error"]["type"], "SketchEditInProgress")
                self.assertIs(self.document.SketchManager.ActiveSketch, sketch)
                self.assertFalse(self.output.exists())
        self.assertEqual(self.document.saved_calls, [])
        self.document.ClearSelection2.assert_not_called()

    def test_empty_or_truncated_assembly_is_rejected_and_retained(self):
        self.document.kind = 2
        self.output = self.output.with_suffix(".SLDASM")
        for size in (0, 8, 511):
            with self.subTest(size=size):
                self.document.content = bytes(size)
                self.assertEqual(self.save()["error"]["type"], "NativeSaveVerificationFailed")
                self.assert_retained_output()

    def test_exclusive_reservation_preserves_a_competing_new_target(self):
        original_open = Path.open

        def raced_open(path, mode="r", *args, **kwargs):
            if mode == "x+b":
                path.write_bytes(b"another writer")
            return original_open(path, mode, *args, **kwargs)

        with mock.patch.object(Path, "open", new=raced_open):
            result = self.save()
        self.assertEqual(result["error"]["type"], "OutputExists")
        self.assertEqual(self.output.read_bytes(), b"another writer")
        self.assertEqual(self.document.saved_calls, [])

    def test_native_error_empty_or_truncated_file_preserves_written_output(self):
        for content, code, expected in (
            (b"broken", 1, "SaveFailed"),
            (b"", 0, "NativeSaveVerificationFailed"),
            (bytes(8), 0, "NativeSaveVerificationFailed"),
        ):
            with self.subTest(expected=expected):
                self.document.content, self.document.save_error = content, code
                result = self.save()
                self.assertEqual(result["error"]["type"], expected)
                self.assert_retained_output()
                validate_operation_result("document.save-as", result)

    def assert_retained_output(self):
        # Even a short payload may be another writer's. A zero-byte rewrite
        # can change timestamps and render ownership uncertain.
        if self.document.content or self.output.exists():
            self.assertEqual(self.output.read_bytes(), self.document.content)
            self.output.unlink()

    def test_readback_failure_preserves_completed_save(self):
        describe = native._describe_document
        with mock.patch.object(native, "_describe_document",
                               side_effect=[describe(self.document), RuntimeError("lost COM")]):
            result = self.save()
        self.assertEqual(result["error"]["message"], "lost COM")
        self.assertTrue(result["api_saved"])
        self.assertEqual(result["save_errors"], 0)
        self.assertEqual(result["warnings"][0]["code"], "native-output-unverified")
        self.assertEqual(self.output.read_bytes(), self.document.content)
        validate_operation_result("document.save-as", result)

    def test_stat_failure_preserves_native_bytes(self):
        original = self.document.SaveAs3
        def save(*args):
            returned = original(*args)
            patch = mock.patch.object(Path, "stat", side_effect=OSError("stat unavailable"))
            patch.start()
            self.addCleanup(patch.stop)
            return returned
        self.document.SaveAs3 = save
        result = self.save()
        self.assertFalse(result["ok"])
        self.assertTrue(result["api_saved"])
        self.assertEqual(result["error"]["message"], "stat unavailable")
        self.assertEqual(self.output.read_bytes(), self.document.content)

    def test_replaced_empty_output_is_not_the_reservation(self):
        def replace(*args):
            other = self.output.with_suffix(".pending")
            other.touch()
            other.replace(self.output)
            raise RuntimeError("interrupted")
        self.document.SaveAs3 = replace
        result = self.save()
        self.assertEqual(result["error"]["message"], "interrupted")
        self.assertEqual(self.output.read_bytes(), b"")
        self.assertEqual(result["warnings"][0]["code"], "native-output-cleanup-failed")

    def test_native_exception_removes_reserved_placeholder(self):
        self.document.SaveAs3 = mock.Mock(
            side_effect=RuntimeError("native save failed")
        )
        self.assertEqual(self.save()["error"]["message"], "native save failed")
        self.assertFalse(self.output.exists())

    def test_post_save_modified_or_wrong_path_preserves_valid_file_but_fails(self):
        original = self.document.SaveAs3

        def modified_save(*args):
            code = original(*args)
            self.document.modified = True
            return code

        self.document.SaveAs3 = modified_save
        result = self.save()
        self.assertEqual(result["error"]["type"], "DocumentStillModified")
        self.assertTrue(self.output.exists())
        self.output.unlink()

        def wrong_path(*args):
            code = original(*args)
            self.document.path = "another.SLDPRT"
            return code

        self.document.SaveAs3 = wrong_path
        self.assertEqual(self.save()["error"]["type"], "NativeSavePathMismatch")
        self.assertTrue(self.output.exists())

    def test_cleanup_failure_is_reported_without_hiding_native_failure(self):
        self.document.SaveAs3 = mock.Mock(side_effect=RuntimeError("native error"))
        with mock.patch("swcli.hosts.windows_variable_preview_files.discard_copy", side_effect=OSError("cannot delete")):
            result = self.save()
        self.assertEqual(result["error"]["message"], "native error")
        self.assertEqual(result["warnings"][0]["code"], "native-output-cleanup-failed")

    def test_success_schema_does_not_accept_false_save_or_invalid_artifact(self):
        result = self.save()
        for key in (
            "api_saved",
            "save_errors",
            "document",
            "file_verification",
            "artifact",
        ):
            invalid = copy.deepcopy(result)
            if key == "api_saved":
                invalid[key] = False
            elif key == "save_errors":
                invalid[key] = 1
            elif key == "document":
                invalid[key]["modified"] = True
            elif key == "file_verification":
                invalid[key]["minimum_size_valid"] = False
            else:
                invalid[key]["size_bytes"] = 8
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("document.save-as", invalid)
