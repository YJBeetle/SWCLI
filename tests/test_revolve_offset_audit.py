"""Portable validation for copied offset Windows originals."""

import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import test_revolve_offset as offset

SPEC = importlib.util.spec_from_file_location("audit_offset", offset.CI/"audit-revolve-offset-native.py")
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)
HEAD, WHEEL = "a"*40, "b"*64
FILENAME = "swcli-0.2.8-py3-none-any.whl"


class OffsetAuditTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.native = self.root/"evidence-offset-rectangle"
        self.execution = self.root/"execution"
        self.setup = self.root/"setup"
        for folder in (self.native,self.execution,self.setup):
            folder.mkdir()
        proof = dict(source_commit=HEAD,wheel_sha256=WHEEL,wheel_filename=FILENAME,entrypoint="local-windows",
                     profile=offset.gate.PROFILE,case=offset.gate.CASE,planned_controls=list(offset.gate.CONTROLS),
                     package_files_verified=155,installation=dict(executable="SLDWORKS.exe"))
        self.record(self.setup/"receipt.json",dict(source_commit=HEAD,wheel_sha256=WHEEL))
        self.record(self.execution/"driver-exit.json",dict(returncode=0))
        self.idle = dict(session=1,active_console=1,processes=[],workspace_ports=[],free_bytes=123)
        for edge in ("before","after"):
            self.record(self.execution/f"processes-{edge}.json",self.idle)
        self.record(self.native/"source-proof-parent.json",proof)
        self.record(self.native/"source-proof.json",proof)
        self.record(self.native/"owned-host.json",dict(identity=dict(pid=99),expected_image="SLDWORKS.exe"))
        cases = []
        axes = (None,[(1,-5,0),(1,15,0)],[(0,-5,0),(0,15,0)])
        for (name,code), axis in zip(offset.gate.CONTROLS.items(),axes):
            same = int(name != "coincident-plane")
            cases.append(dict(name=name,receipt=dict(error=dict(type=code)),fixture=dict(
                 fixture_plane_identity=dict(forward=dict(ok=True,value=same),reverse=dict(ok=True,value=same)),
                 sketch=dict(model_to_sketch_transform=list(offset.STANDARD_REVOLVE_FRAMES["front"]),
                             geometry_verification=dict(axis_points_mm=axis)))))
        self.report = dict(source_commit=HEAD,success=True,public_acceptance=False,full_acceptance_eligible=False,
                           owned_cleanup_completed=True,cleanup_errors=[],evidence_errors=[],controls=cases,
                           host=dict(process_id=99,owned=True,prior_pids=[],revision="33.5.0"),
                           saved=dict(file_sha256="c"*64),reopened=dict(reopen=dict(open_mode=dict(actual="resolved")),
                                                                       measurement=dict(metrics={"solid_body_count":1})))
        self.record(self.native/"report.json",self.report)
        self.seal()

    def record(self,path,value):
        path.write_text(json.dumps(value),encoding="utf-8")

    def seal(self):
        self.record(self.root/"original-file-sha256.json",{
            path.relative_to(self.root).as_posix():AUDIT.sha256(path)
            for parent in AUDIT.RAW_FOLDERS for path in (self.root/parent).rglob("*") if path.is_file()
        })

    def audit(self):
        return AUDIT.audit(self.root,HEAD,WHEEL,FILENAME)

    def test_valid_exact_provenance_delegates_to_native_geometry_and_trace_checks(self):
        with mock.patch.object(AUDIT,"verify_offset_artifacts") as check:
            report=self.audit()
        self.assertTrue(report["success"],report)
        self.assertFalse(report["public_acceptance"])
        self.assertEqual(report["host_pid"],99)
        check.assert_called_once()

    def test_modified_original_and_resealed_proof_fail(self):
        path=self.native/"source-proof.json"
        proof=json.loads(path.read_bytes())
        proof["wheel_sha256"]="d"*64
        self.record(path,proof)
        self.assertIn("manifest",self.audit()["audit_error"]["message"])
        self.seal()
        self.assertIn("provenance",self.audit()["audit_error"]["message"])

    def test_native_first_error_retained_even_if_cleanup_and_copy_checks_fail(self):
        failure=dict(type="RevolveDefinitionMismatch",message="first native error")
        self.record(self.native/"report.json",dict(self.report,success=False,failure=failure,
                                                   cleanup_errors=[dict(error="secondary cleanup")]))
        self.record(self.execution/"driver-exit.json",dict(returncode=1))
        summary=self.audit()
        self.assertFalse(summary["success"])
        self.assertIn("manifest",summary["audit_error"]["message"])
        self.assertEqual(summary["first_failure"]["receipt"],failure)

    def test_dirty_terminal_console_and_crossed_control_axis_are_rejected(self):
        receipt=self.execution/"processes-after.json"
        self.record(receipt,dict(self.idle,processes=[dict(name="SLDWORKS",pid=99)]))
        self.seal()
        self.assertIn("not idle",self.audit()["audit_error"]["message"])
        self.record(receipt,self.idle)
        self.report["controls"][1]["fixture"]["sketch"]["geometry_verification"]["axis_points_mm"]=[(0,-5,0),(0,15,0)]
        self.record(self.native/"report.json",self.report)
        self.seal()
        with mock.patch.object(AUDIT,"verify_offset_artifacts"):
            self.assertIn("axis and plane identity",self.audit()["audit_error"]["message"])
