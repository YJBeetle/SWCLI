"""Portable receipt and lifecycle regressions; all fixtures here are synthetic."""

import hashlib
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/ci/verify-properties-calibration.py"
SPEC = importlib.util.spec_from_file_location("property_fixture_calibration", SCRIPT)
calibration = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(calibration)
evidence = calibration.evidence


class FixtureEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.report = dict(success=True, diagnostic_case="document-properties-calibration",
                           full_acceptance_eligible=False, cleanup_errors=[], cases=[],
                           host=dict(process_id=17, revision="33.5.0", visible=False))
        for kind, native_type, suffix in evidence.CASES:
            name = "properties." + suffix
            raw = kind.encode() * 150  # No assumption about a legacy CFB header.
            (self.root / name).write_bytes(raw)
            digest = hashlib.sha256(raw).hexdigest()
            path = "C:\\generated\\" + name
            rows = [dict(name=key, type_code=code, raw_value=value)
                    for key, (code, value) in evidence.FIXTURE.items()]
            self.report["cases"].append(dict(
                kind=kind, success=True, file_sha256=digest, reopened_file_sha256=digest,
                template_document_properties=[], template_configuration_properties=[],
                save=dict(ok=True, api_saved=True, save_errors=0, save_warnings=0,
                          document=dict(path=path), artifact=dict(size_bytes=len(raw))),
                closed_document_count=0, final_document_count=0,
                reopen=dict(ok=True, read_only=True, api_errors=0, api_warnings=0, document=dict(path=path)),
                reopened_native_state=dict(path=path, type=native_type, read_only=True, modified=False),
                listing=dict(ok=True, document=dict(document_id="d-14nc9q", active=False, current=False), properties=rows),
                reopened_properties=dict(ok=True, document=dict(document_id="d-jq2ckw"), properties=rows),
                state_before=[native_type, 5, False, "Default"], state_after=[native_type, 5, False, "Default"],
            ))
        self.records = [dict(call=call, phase=phase, time=index * 2 + int(phase == "end"))
                        for index, call in enumerate(evidence.PLAN) for phase in ("begin", "end")]

    def check(self, *, terminate=True):
        (self.root / "report.json").write_text(json.dumps(self.report), encoding="utf-8")
        lines = "\n".join(json.dumps(row) for row in self.records)
        (self.root / "trace.jsonl").write_text(lines + ("\n" if terminate else ""), encoding="utf-8")
        return evidence.audit(self.root)

    def test_complete_synthetic_receipts_only_prove_structure(self):
        result = self.check()
        self.assertTrue(result["structure_complete"], result)
        self.assertFalse(result["native_acceptance_verified"])
        self.assertFalse(result["source_provenance_verified"])
        self.assertFalse(result["full_acceptance_eligible"])

    def test_truncated_unpaired_and_missing_exit_boundaries(self):
        self.assertIn("truncated", self.check(terminate=False)["errors"][0])
        terminal = self.records.pop()
        self.assertIn("unfinished", self.check()["errors"][0])
        self.records.pop()
        self.assertIn("owned-exit", self.check()["errors"][0])
        self.records.append(terminal)
        self.assertIn("unpaired", self.check()["errors"][0])

    def test_saved_digest_is_recomputed_from_bytes(self):
        (self.root / "properties.SLDPRT").write_bytes(b"x" * 600)
        self.assertIn("SHA-256", self.check()["errors"][0])

    def test_request_flag_and_fresh_wrapper_id_cannot_prove_independent_reopen(self):
        case = self.report["cases"][0]
        case["reopened_native_state"]["read_only"] = False
        self.assertIn("native read-only", self.check()["errors"][0])
        case["reopened_native_state"]["read_only"] = True
        case["closed_document_count"] = 1
        self.assertIn("still open", self.check()["errors"][0])
        case["closed_document_count"] = 0
        case["final_document_count"] = 1
        self.assertIn("owned document catalog", self.check()["errors"][0])

    def test_report_business_failure_survives_cleanup_error_and_truncation(self):
        first = {"type": "RuntimeError", "message": "first property error"}
        self.report.update(success=False, failure=first,
                           cleanup_errors=[{"stage": "ExitApp", "error": "second error"}])
        self.records[-5].update(phase="error", error="second error")
        result = self.check(terminate=False)
        self.assertFalse(result["structure_complete"])
        self.assertEqual(result["first_failure"], first)

    def test_current_entrypoint_rejects_incomplete_receipts_after_harness_success(self):
        swconst = self.root / "synthetic-swconst.tlb"
        swconst.touch()
        output = self.root / "output"
        argv = ["--output-dir", str(output), "--swconst", str(swconst)]
        with patch.object(calibration.harness, "run", return_value=0):
            self.assertEqual(calibration.main(argv), 1)
        audit = json.loads((output / "structure-audit.json").read_text(encoding="utf-8"))
        self.assertFalse(audit["structure_complete"])
        self.assertFalse(audit["native_acceptance_verified"])

    def test_missing_reports_never_pass(self):
        result = evidence.audit(self.root)
        self.assertFalse(result["structure_complete"])
        self.assertFalse(result["native_acceptance_verified"])


class PreparationEntryPointTests(unittest.TestCase):
    def run_preparation(self, *, mutate_on_close=False, inherited=False):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            output = root / "fixture-receipts"
            swconst = root / "mock.tlb"
            swconst.touch()
            part_template = root / "empty.prtdot"
            assembly_template = root / "empty.asmdot"
            part_template.write_bytes(b"synthetic part template")
            assembly_template.write_bytes(b"synthetic assembly template")
            open_docs = {}
            ids = iter(("d-14nc9q", "d-jq2ckw", "d-d47q9s", "d-e9zcsf", "d-0amq7s", "d-f9q3sx"))
            rows = [dict(name=name, type_code=code, raw_value=value, evaluated_value=value)
                    for name, (code, value) in evidence.FIXTURE.items()]
            events = []
            manager = SimpleNamespace(Count=0, GetNames=None, Add3=Mock(return_value=0))

            def read_baseline(_, name):
                return [{"name": "Description"}, {"name": "Weight"}, {"name": "Material"}] if inherited else []

            def make_document(title, kind, *, path=None, saved_file=None):
                document = SimpleNamespace(
                    Extension=SimpleNamespace(CustomPropertyManager=lambda _: manager),
                    GetTitle=title, GetType=kind, GetPathName=path, GetSaveFlag=False,
                    GetUpdateStamp=7, IsOpenedReadOnly=saved_file is not None, saved_file=saved_file,
                )
                open_docs[title] = document
                return document

            def create_part(*, app, template=None):
                if not open_docs:
                    self.assertEqual(template, str(part_template.resolve()))
                title = "Foreground" if open_docs else "New part"
                return {"ok": True, "template": {"path": template}}, make_document(title, 1)

            def create_assembly(*, app, template):
                self.assertEqual(template, str(assembly_template.resolve()))
                return {"ok": True, "template": {"path": template}}, make_document("New assembly", 2)

            def save(target, *, document):
                saved = Path(target)
                raw = b"synthetic fixture data" * 32
                saved.write_bytes(raw)
                native_path = "C:\\generated\\" + saved.name
                return dict(ok=True, api_saved=True, save_errors=0, save_warnings=0,
                            document=dict(path=native_path), artifact=dict(size_bytes=len(raw)))

            def close(title):
                document = open_docs.pop(title)
                events.append(("close", title))
                if mutate_on_close and document.saved_file is not None:
                    document.saved_file.write_bytes(b"changed only on close" * 32)

            def reopen(target, *, app, read_only):
                self.assertFalse(open_docs)
                self.assertTrue(read_only)
                saved = Path(target)
                path = "C:\\generated\\" + saved.name
                kind = 1 if saved.suffix == ".SLDPRT" else 2
                return (dict(ok=True, read_only=True, document=dict(path=path), api_errors=0, api_warnings=0),
                        make_document(saved.name, kind, path=path, saved_file=saved))

            def read(app, operation, parameters, *, document_id, **kwargs):
                name = parameters.get("name")
                return dict(ok=True, scope="document", requested_name=name,
                            document=dict(document_id=document_id, active=False, current=False),
                            properties=rows if name is None else [row for row in rows if row["name"] == name])

            def new_registry(_):
                registry = Mock()
                registry.register.side_effect = lambda _: SimpleNamespace(document_id=next(ids))
                return registry

            app = SimpleNamespace(GetProcessID=17, RevisionNumber="33.5.0", GetDocumentCount=lambda: len(open_docs),
                                  CloseDoc=close, ExitApp=lambda: events.append(("exit", 17)))
            pythoncom, client, win32com = Mock(), Mock(), Mock()
            win32com.client = client
            with patch.dict("sys.modules", {"pythoncom": pythoncom, "win32com": win32com, "win32com.client": client}), \
                    patch.multiple(calibration.harness, read_constants=Mock(return_value={}),
                                   acquire_resident_app=Mock(return_value=(app, True)), wait_windows_host_ready=Mock(),
                                   capture_process=Mock(return_value=Mock()), wait_process=Mock()), \
                    patch.multiple(calibration, create_part_windows_with_handle=create_part,
                                   create_assembly_windows_with_handle=create_assembly, _read_properties=read_baseline,
                                   active_configuration_name=lambda _: "Default", DocumentRegistry=new_registry,
                                   _state=lambda doc: (doc.GetType, 7, False, "Default"), execute_operation=read,
                                   validate_operation_result=Mock(), save_as_native_windows=save,
                                   open_windows_document_with_handle=reopen):
                status = calibration.main(["--output-dir", str(output), "--swconst", str(swconst),
                                           "--part-template", str(part_template),
                                           "--assembly-template", str(assembly_template)])
            report = json.loads((output / "report.json").read_text(encoding="utf-8"))
            self.assertFalse(open_docs)
            self.assertEqual(events[-1], ("exit", 17))
            if inherited:
                self.assertEqual(status, 1)
                self.assertIn("empty document-property template", report["failure"]["message"])
                self.assertEqual(len(report["cases"]), 1)
                self.assertEqual([row["name"] for row in report["cases"][0]["template_document_properties"]],
                                 ["Description", "Weight", "Material"])
                manager.Add3.assert_not_called()
            elif mutate_on_close:
                self.assertEqual(status, 1)
                self.assertIn("reopen/read/close changed saved file bytes", report["failure"]["message"])
                self.assertEqual(len(report["cases"]), 1)
            else:
                self.assertEqual(status, 0)
                audit = json.loads((output / "structure-audit.json").read_text(encoding="utf-8"))
                self.assertTrue(audit["structure_complete"])
                self.assertTrue(audit["owned_process_wait_recorded"])
                self.assertFalse(audit["process_exit_code_measured"])
                self.assertFalse(audit["native_acceptance_verified"])
                self.assertEqual([case["kind"] for case in report["cases"]], ["part", "assembly"])
                for template, case in zip((part_template, assembly_template), report["cases"]):
                    self.assertEqual(case["template_input"]["sha256"], hashlib.sha256(template.read_bytes()).hexdigest())

    def test_entrypoint_emits_full_trace_and_receipts(self):
        self.run_preparation()

    def test_entrypoint_detects_bytes_changed_only_on_close(self):
        self.run_preparation(mutate_on_close=True)

    def test_inherited_template_properties_stop_before_first_seed(self):
        self.run_preparation(inherited=True)


class PreparationFailureTests(unittest.TestCase):
    def test_failed_live_read_keeps_first_exception_over_foreground_close_error(self):
        property_manager = SimpleNamespace(Count=0, GetNames=None, Add3=lambda *_: 0)
        document = SimpleNamespace(
            Extension=SimpleNamespace(CustomPropertyManager=lambda _: property_manager),
            GetUpdateStamp=3,
        )
        foreground = SimpleNamespace(GetTitle="Other")
        app = SimpleNamespace(CloseDoc=Mock(side_effect=RuntimeError("close error")))
        registry = Mock()
        registry.register.side_effect = [SimpleNamespace(document_id="d-1"), object()]
        failure = RuntimeError("first property read error")
        report = {"cleanup_errors": []}
        with patch.object(calibration, "create_part_windows_with_handle",
                          side_effect=[({"ok": True}, document), ({"ok": True}, foreground)]), \
                patch.object(calibration, "active_configuration_name", return_value="Default"), \
                patch.object(calibration, "DocumentRegistry", return_value=registry), \
                patch.object(calibration, "_state", return_value=(1, 3, False, "Default")), \
                patch.object(calibration, "execute_operation", side_effect=failure) as read:
            with self.assertRaises(RuntimeError) as caught:
                calibration.calibrate_case(app, None, {}, None, None, lambda _, run: run(), {}, report, {},
                                           profile_kind="part")
        self.assertIs(caught.exception, failure)
        read.assert_called_once()
        app.CloseDoc.assert_called_once_with("Other")
        self.assertEqual(report["cleanup_errors"], [{"stage": "close-foreground", "error": "close error"}])


if __name__ == "__main__":
    unittest.main()
