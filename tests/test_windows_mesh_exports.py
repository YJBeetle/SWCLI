from contextlib import ExitStack
from pathlib import Path
import json
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest import mock

from tests.save_as_fixture import save_as_fixture
from swcli.hosts import windows_documents as documents
from swcli.result_schemas import ARTIFACT
from test_gltf_repack import triangle
from test_export_validation import amf, archive, binary_stl, glb, three_mf_members


class WindowsMeshExportTests(unittest.TestCase):
    def export(self, format, payload, *, document_type=1, strict=False, save_error=0,
               preference=False, restore_failure=False, native_failure=False,
               save_warning=0, false_with_zero_errors=False,
               unavailable=False, enable_rejected=False, plain_staging=False, preserve_rejected=False, diagnostic_existing=False,
               glb_mode=None, bin_payload=None, source_path="fixture.SLDPRT", source_change=False,
               overwrite=True, existing=True, concurrent=False, nested=False):
        self.preference = preference
        self.saved = []
        self.preference_writes = []

        def get_preference(flag):
            self.assertEqual(flag, documents._STL_COMPONENTS_INTO_ONE_FILE)
            return None if unavailable else self.preference

        def set_preference(flag, value):
            self.preference_writes.append(value)
            if restore_failure and value is False:
                raise RuntimeError("restore failed")
            if not (enable_rejected and value is True):
                self.preference = value
            return True

        def save(path, version, options, export_data, advanced_options, errors, warnings):
            self.saved.append(Path(path))
            if format == "STL" and document_type == 2:
                self.assertTrue(self.preference)
            if native_failure:
                raise RuntimeError("native save failed")
            staged = Path(path)
            if nested:
                staged = staged.with_suffix("") / staged.name
                staged.parent.mkdir()
            staged.write_bytes(payload)
            if bin_payload is not None:
                sidecar = staged.with_name("source.bin") if nested else staged.with_suffix(".bin")
                sidecar.write_bytes(bin_payload)
            if source_change:
                description["modified"] = True
            if concurrent:
                output.write_bytes(b"concurrent artifact")
            errors.value = save_error
            warnings.value = save_warning
            return save_error == 0 and not false_with_zero_errors

        document = SimpleNamespace(Extension=SimpleNamespace(NeedsRebuild2=0),
                                   ClearSelection2=mock.Mock(), SaveAs3=save)
        app = SimpleNamespace(ActiveDoc=document, GetUserPreferenceToggle=get_preference,
                              SetUserPreferenceToggle=set_preference)
        description = {"title": "fixture", "path": source_path,
                       "type": document_type, "modified": False}
        win32com = ModuleType("win32com")
        win32com.client = ModuleType("win32com.client")
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            stack.enter_context(mock.patch.object(documents, "save_as3", side_effect=save_as_fixture))
            output = Path(folder) / ("fixture." + format)
            if existing:
                output.write_bytes(b"previous valid artifact")
            diagnostic = output.with_name(output.stem + ".invalid-native.glb")
            if diagnostic_existing:
                diagnostic.write_bytes(b"previous diagnostic evidence")
            stack.enter_context(mock.patch.dict(documents.os.environ, SWCLI_GLB_PLAIN_STAGING_CALIBRATION="1" if plain_staging else "",
                SWCLI_PRESERVE_REJECTED_GLB="1" if preserve_rejected else ""))
            stack.enter_context(mock.patch.object(documents.sys, "platform", "win32"))
            stack.enter_context(mock.patch.dict("sys.modules", {
                "pythoncom": ModuleType("pythoncom"), "win32com": win32com,
                "win32com.client": win32com.client,
            }))
            stack.enter_context(mock.patch.object(documents, "_describe_document", side_effect=lambda doc: dict(description)))
            if concurrent:
                stack.enter_context(mock.patch.object(Path, "rename", side_effect=FileExistsError))
            result = documents.export_active_windows_document(
                str(output), overwrite=overwrite, strict=strict, app=app, glb_mode=glb_mode,
            )
            self.output = output.read_bytes() if output.exists() else None
            self.residue = sorted(path.name for path in Path(folder).iterdir())
            expected = [output.name] if self.output is not None else []
            if (plain_staging or preserve_rejected) and format=="GLB" and result.get("error",{}).get("type")=="ExportVerificationFailed":
                diagnostic=output.with_name(output.stem+".invalid-native.glb")
                self.assertEqual(diagnostic.read_bytes(), b"previous diagnostic evidence" if diagnostic_existing else payload)
                expected.append(diagnostic.name)
            self.assertEqual(self.residue, sorted(expected))
            for temporary in self.saved:
                self.assertNotEqual(temporary, output)
                self.assertFalse(temporary.exists())
        return result

    def test_repack_runs_one_native_gltf_save_and_cleans_staging(self):
        model, binary = triangle()
        result = self.export("GLB", json.dumps(model).encode(), glb_mode="gltf-repack",
                             bin_payload=binary, overwrite=False, existing=False)
        self.assertTrue(result["ok"], result)
        self.assertEqual([path.name for path in self.saved], ["mesh.gltf"])
        self.assertTrue(result["api_saved"])
        self.assertEqual(result["artifact"]["size_bytes"], len(self.output))
        self.assertTrue(self.output.startswith(b"glTF"))

    def test_repack_publishes_native_mesh_directory_pair(self):
        model, binary = triangle()
        model["buffers"][0]["uri"] = "source.bin"
        result = self.export("GLB", json.dumps(model).encode(), glb_mode="gltf-repack",
                             bin_payload=binary, nested=True, overwrite=False, existing=False)
        self.assertTrue(result["ok"], result)
        self.assertTrue(self.output.startswith(b"glTF"))
        self.assertEqual([path.name for path in self.saved], ["mesh.gltf"])

    def test_repack_missing_or_bad_sidecar_and_source_change_preserve_target(self):
        model, binary = triangle()
        for bin_payload, change, failure in (
            (None, False, "ExportVerificationFailed"),
            (binary[:-1], False, "ExportVerificationFailed"),
            (binary, True, "SourceStateChanged"),
        ):
            with self.subTest(failure=failure, bin_payload=bin_payload):
                result = self.export("GLB", json.dumps(model).encode(), glb_mode="gltf-repack",
                                     bin_payload=bin_payload, source_change=change)
                self.assertEqual(result["error"]["type"], failure)
                self.assertTrue(result["api_saved"])
                self.assertEqual(self.output, b"previous valid artifact")
                self.assertEqual(len(self.saved), 1)

    def test_repack_never_replaces_a_concurrently_created_target_without_overwrite(self):
        model, binary = triangle()
        result = self.export("GLB", json.dumps(model).encode(), glb_mode="gltf-repack",
                             bin_payload=binary, overwrite=False, existing=False, concurrent=True)
        self.assertEqual(result["error"]["type"], "OutputExists")
        self.assertEqual(self.output, b"concurrent artifact")

    def test_repack_requires_glb_and_saved_part_before_native_export(self):
        for format, options, failure in (
            ("STL", {}, "UnsupportedGlbMode"),
            ("GLB", {"document_type": 2}, "UnsupportedGlbMode"),
            ("GLB", {"source_path": ""}, "SourceNotClean"),
        ):
            result = self.export(format, b"", glb_mode="gltf-repack", **options)
            self.assertEqual(result["error"]["type"], failure)
            self.assertEqual(self.saved, [])

    def test_plain_staging_is_internal_glb_only_single_save_and_keeps_rejected_bytes(self):
        for format,payload in (("GLB",glb()),("GLB",b"invalid native bytes"),("STL",binary_stl())):
            with self.subTest(format=format,payload=payload[:10]):
                result=self.export(format,payload,plain_staging=True)
                self.assertEqual(len(self.saved),1)
                if format=="GLB":
                    self.assertTrue(self.saved[0].name.startswith("swcli-"))
                    self.assertEqual(self.saved[0].name.count("."),1)
                else: self.assertTrue(self.saved[0].name.startswith("."))
                if payload==b"invalid native bytes":
                    self.assertFalse(result["ok"])
                    self.assertEqual(result["error"]["type"],"ExportVerificationFailed")
                    self.assertEqual(self.output,b"previous valid artifact")

    def test_rejected_raw_glb_retention_does_not_change_staging_or_add_save(self):
        result = self.export("GLB", b"invalid native bytes", preserve_rejected=True)
        self.assertFalse(result["ok"])
        self.assertEqual(len(self.saved), 1)
        self.assertTrue(self.saved[0].name.startswith(".fixture."))
        self.assertIn(".swcli.GLB", self.saved[0].name)
        self.assertTrue(result["error"]["diagnostic_file"].endswith(".invalid-native.glb"))
        self.assertEqual(self.output, b"previous valid artifact")
        for format, payload in (("GLB", glb()), ("STL", b"invalid")):
            with self.subTest(format=format):
                result = self.export(format, payload, preserve_rejected=True)
                self.assertNotIn("diagnostic_file", result.get("error", {}))

    def test_rejected_glb_diagnostic_collision_preserves_existing_evidence_and_first_error(self):
        result = self.export("GLB", b"invalid native bytes", preserve_rejected=True, diagnostic_existing=True)
        self.assertEqual(result["error"]["type"], "ExportVerificationFailed")
        self.assertIn("diagnostic_recording_error", result["error"])
        self.assertNotIn("diagnostic_file", result["error"])
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(self.output, b"previous valid artifact")

    def test_all_mesh_formats_for_parts_and_assemblies(self):
        for kind in (1, 2):
            for format, payload in (("STL", binary_stl()), ("3MF", archive(three_mf_members())),
                                    ("AMF", amf()), ("GLB", glb())):
                for strict in (False, True):
                    with self.subTest(kind=kind, format=format, strict=strict):
                        result = self.export(format, payload, document_type=kind, strict=strict)
                        self.assertTrue(result["ok"], result)
                        self.assertEqual(result["artifact"]["format"], format)
                        self.assertEqual(result["artifact"]["size_bytes"], len(payload))
                        self.assertEqual(self.output, payload)
                        self.assertNotIn("warnings", result)
                        self.assertFalse(self.preference)

    def test_false_with_zero_error_is_failure_and_warning_integer_is_retained(self):
        result = self.export("GLB", glb(), false_with_zero_errors=True)
        self.assertFalse(result["ok"], result)
        self.assertIs(result["api_saved"], False)
        self.assertEqual(result["save_errors"], 0)
        self.assertEqual(self.output, b"previous valid artifact")
        self.assertEqual(len(self.saved), 1)
        result = self.export("GLB", glb(), save_warning=4)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["save_warnings"], 4)

    def test_corrupted_outputs_do_not_replace_target_in_either_mode(self):
        for format in ("STL", "3MF", "AMF", "GLB"):
            for strict in (False, True):
                result = self.export(format, b"damaged output", strict=strict)
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"]["type"], "ExportVerificationFailed")
                self.assertEqual(self.output, b"previous valid artifact")

    def test_assembly_stl_preference_is_scoped_and_already_enabled_is_untouched(self):
        result = self.export("STL", binary_stl(), document_type=2)
        self.assertTrue(result["ok"])
        self.assertEqual(self.preference_writes, [True, False])
        result = self.export("STL", binary_stl(), document_type=2, preference=True)
        self.assertTrue(result["ok"])
        self.assertEqual(self.preference_writes, [])
        self.assertTrue(self.preference)

    def test_stl_restores_preference_after_native_error_and_exception(self):
        for kwargs, error in (({"save_error": 1}, "ExportFailed"),
                              ({"native_failure": True}, "RuntimeError")):
            result = self.export("STL", binary_stl(), document_type=2, **kwargs)
            self.assertFalse(result["ok"])
            self.assertEqual(result["error"]["type"], error)
            self.assertFalse(self.preference)
            self.assertEqual(self.output, b"previous valid artifact")

    def test_stl_restore_failure_retains_first_save_false_or_exception(self):
        for kwargs, message in ((dict(save_error=32), "failed to export"),
                                (dict(native_failure=True), "native save failed")):
            with self.subTest(kwargs=kwargs):
                result = self.export("STL", binary_stl(), document_type=2,
                    restore_failure=True, **kwargs)
                self.assertFalse(result["ok"], result)
                self.assertIn(message, result["error"]["message"])
                self.assertEqual(result["finalization_error"]["type"], "ExportPreferenceRestoreFailed")
                self.assertTrue(result["save_attempted"])
                self.assertEqual(len(self.saved), 1)
                self.assertEqual(self.output, b"previous valid artifact")

    def test_stl_restore_failure_prevents_publishing_verified_output(self):
        result = self.export("STL", binary_stl(), document_type=2, restore_failure=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["type"], "ExportPreferenceRestoreFailed")
        self.assertEqual(self.output, b"previous valid artifact")

    def test_unobservable_or_rejected_single_file_preference_prevents_save(self):
        for kwargs in ({"unavailable": True}, {"enable_rejected": True}):
            result = self.export("STL", binary_stl(), document_type=2, **kwargs)
            self.assertFalse(result["ok"])
            self.assertEqual(result["error"]["type"], "ExportPreferenceUnavailable")
            self.assertEqual(self.saved, [])
            self.assertFalse(self.preference)

    def test_drawings_and_obj_remain_constrained(self):
        for extension in ("STL", "3MF", "AMF", "GLB"):
            self.assertIsNone(documents._export_format(3, Path("drawing." + extension)))
        for kind in (1, 2, 3):
            self.assertIsNone(documents._export_format(kind, Path("fixture.OBJ")))

    def test_artifact_schema_includes_existing_stp_and_new_formats(self):
        self.assertEqual(set(ARTIFACT["properties"]["format"]["enum"]),
                         {"STEP", "STP", "STL", "3MF", "AMF", "GLB", "PDF", "DWG"})
