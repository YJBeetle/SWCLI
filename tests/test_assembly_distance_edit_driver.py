"""Portable J23 driver/audit controls; never starts a daemon or CAD."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def module(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


driver = module("j23_driver", "scripts/ci/verify-assembly-distance-edit.py")
auditor = module("j23_audit", "scripts/ci/gate_support/assembly_distance_edit_audit.py")


def packet(phase="writer"):
    labels = (["before", "wrong-stamp", "wrong-mate", "stale-snapshot", "edit", "repeat-old-dirty",
               "explicit-save", "repeat-old-saved", "after-saved", "repeat-fresh"] if phase == "writer"
              else ["readonly-list", "readonly-census"])
    report = dict(schema="j23-candidate-driver-v1", phase=phase, observation_pass=True,
                  first_error=None, cleanup_errors=[], native_acceptance_proven=False,
                  requests={key: "synthetic-" + key for key in labels})
    events = []
    def event(stage, call, request, boundary):
        return dict(event="swcli.native-call", stage=stage, call=call, request_id=request, phase=boundary)
    for label in labels:
        for boundary in ("begin", "end"):
            events.append(event("assembly-mates", "GetUpdateStamp", report["requests"][label], boundary))
    if phase == "writer":
        for (stage, call), label in auditor.WRITES.items():
            for boundary in ("begin", "end"):
                events.append(event(stage, call, report["requests"][label], boundary))
    return report, events


def text(events):
    return "\n".join(json.dumps(event) for event in events)


class DistanceDriverTests(unittest.TestCase):
    def test_non_windows_preflight_fails_without_any_connection(self):
        with mock.patch.object(driver.sys, "platform", "darwin"), mock.patch.object(driver.subprocess, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "Windows installed-wheel"):
                driver.preflight({})
            run.assert_not_called()

    def test_driver_builds_actual_distance_cli_not_face_edit(self):
        values = dict(mate_id="am-" + "a"*64, snapshot_id="mc-" + "b"*64, distance_mm=10)
        command = driver.cli_arguments("assembly.mates.edit", values)
        self.assertEqual(command[-2:], ["--distance-mm", "10"])
        self.assertNotIn("--fixed-face-index", command)
        with self.assertRaises(ValueError):
            driver.cli_arguments("document.close", {})

    def test_strict_json_and_no_evidence_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            driver.durable(path, {"synthetic": True})
            self.assertEqual(driver.load(path), {"synthetic": True})
            with self.assertRaises(FileExistsError):
                driver.durable(path, {})
            path.write_text('{"x":1,"x":2}', encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "duplicate"):
                driver.load(path)
            path.write_text('{"x":NaN}', encoding="utf-8")
            with self.assertRaises(ValueError):
                driver.load(path)

    def test_trace_positive_is_explicitly_not_native_acceptance(self):
        for phase in ("writer", "reader"):
            report, events = packet(phase)
            result = auditor.audit(report, text(events))
            self.assertIs(result["native_acceptance_proven"], False)
            self.assertTrue(result["trace_contract_pass"])
            self.assertEqual(result["write_counts"]["IFeature.ModifyDefinition"], int(phase == "writer"))

    def test_trace_missing_duplicate_reordered_and_failed_write_refuse(self):
        report, events = packet()
        for changed in (events[:-1], events + [events[-1]], events[:-4] + events[-2:] + events[-4:-2],
                        events[:-1] + [dict(events[-1], phase="error")]):
            with self.subTest(changed=changed[-1]), self.assertRaises(ValueError):
                auditor.audit(report, text(changed))

    def test_trace_negative_controls_cannot_write_save_or_repair(self):
        report, events = packet()
        for call in ("DistanceMateFeatureData.Distance.set", "CreateMate", "SetTransformAndSolve2", "Save3",
                     "EntitiesToMate.set", "IFeature.ModifyDefinition", "ForceRebuild3", "ActivateDoc3"):
            wrong = dict(events[-1], stage="unexpected", call=call,
                         request_id=report["requests"]["repeat-fresh"], phase="begin")
            with self.subTest(call=call), self.assertRaises(ValueError):
                auditor.audit(report, text(events + [wrong]))

    def test_trace_reader_write_and_incomplete_report_refuse(self):
        report, events = packet("reader")
        wrong = dict(events[-1], call="ModelDoc2.Save3", stage="document-save", phase="begin")
        with self.assertRaises(ValueError):
            auditor.audit(report, text(events + [wrong]))
        for change in ({"native_acceptance_proven": True}, {"first_error": {"message": "failure"}},
                       {"cleanup_errors": [{"message": "cleanup"}]}, {"requests": {}}):
            with self.assertRaises(ValueError):
                auditor.audit(dict(report, **change), text(events))

    def test_driver_stops_after_failed_edit_without_automatic_save(self):
        # Exercise control flow only; the product tests exercise the native doubles.
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture"
            path.write_bytes(b"synthetic")
            grant = dict(phase="writer", route="sdk", product_sha="a"*40, wheel_sha256="b"*64,
                         session_id="synthetic", document_id="d-aaaaaa", expected_update_stamp=1,
                         lease_id="l-aaaaaaaaaaaa", assembly=str(path), source=str(path),
                         assembly_sha256=driver.digest(path), source_sha256=driver.digest(path))
            run = driver.Driver(grant, Path(directory))
            baseline = dict(mates=[dict(kind="distance", distance_mm=7.5, mate_id="am-"+"c"*64, endpoints=[])],
                            snapshot_id="mc-"+"d"*64, census=dict(components=[dict(source_state=dict(path=str(path)))]))
            with mock.patch.object(run, "call", side_effect=[baseline, RuntimeError("first edit failure")]) as call, \
                 mock.patch.object(run, "refuse"), \
                 mock.patch("swcli.hosts.windows_assembly_distance_edit.signed_gap", return_value=7.5):
                with self.assertRaisesRegex(RuntimeError, "first edit failure"):
                    run.writer()
                self.assertEqual([entry.args[0] for entry in call.call_args_list], ["before", "edit"])
