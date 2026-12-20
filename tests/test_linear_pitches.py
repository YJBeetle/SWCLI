from contextlib import redirect_stdout
from io import StringIO
from itertools import product
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli.cli import _typed_operation, build_parser, main
from swcli.daemon import operations
from swcli.hosts import windows_linear_patterns as native
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.sdk._generated import FeatureOperations

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1]/"scripts"/"ci"), *sys.path]):
    from gate_support import public_linear_pitches as gate

CONTEXT = dict(document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-ab12cd34ef56")
PARAMS = dict(feature_id="f-ab12cd", entity_id="e-ab12cd", pitch_mm=8, total_instances=3)


class PitchTests(unittest.TestCase):
    def test_public_transports(self):
        for p, capture in product((6, 8, 10, 12), (False, True)):
            params = dict(PARAMS, pitch_mm=p)
            if capture:
                params["include_references"] = True
            validate_operation_request(gate.OP, params, **CONTEXT)
            args = build_parser().parse_args([
                "feature", "linear-pattern", "f-ab12cd", "e-ab12cd", "--pitch-mm", str(p),
                "--total-instances", "3", "--document", "d-ab12cd", "--if-update-stamp", "12",
                "--lease", "l-ab12cd34ef56", "--json", *(["--include-references"] if capture else [])])
            self.assertEqual(_typed_operation(args), (gate.OP, params, True, *CONTEXT.values()))
            client = Mock()
            FeatureOperations(client).linear_pattern(**params, **CONTEXT)
            client._execute.assert_called_once_with(gate.OP, params, request_id=None, **CONTEXT)
            with patch("swcli.mcp.call_daemon", return_value={"success": True}) as call:
                DaemonBridge(session_id="pitch-test").call("execute", dict(
                    operation=gate.OP, parameters=params, **CONTEXT))
            self.assertEqual(call.call_args.args, (gate.OP, params))
            for key, value in CONTEXT.items():
                self.assertEqual(call.call_args.kwargs[key], value)

    def test_creation_text_references_round_trip_and_json(self):
        context = ["--document", "d-ab12cd", "--if-update-stamp", "12", "--lease", "l-ab12cd34ef56"]
        command = ["feature", "linear-pattern", "f-ab12cd", "e-ab12cd", "--pitch-mm", "12",
                   "--total-instances", "3", *context]
        refs = dict(pattern="YWJj", seed="ZGVm", direction="Z2hp")
        result = dict(action=gate.OP, ok=True, feature=dict(feature_id="f-123456"), feature_id="f-ab12cd")

        def run(payload, *flags):
            output = StringIO()
            response = dict(success=payload["ok"], result=payload)
            with patch("swcli.cli.call_daemon", return_value=response), redirect_stdout(output):
                self.assertEqual(main([*command, *flags]), 0 if payload["ok"] else 1)
            return output.getvalue()

        status = "SWCLI feature.linear-pattern: ok"
        self.assertEqual(run(result), status + "\n")
        captured = dict(result, references=refs)
        lines = run(captured, "--include-references").splitlines()
        self.assertEqual(lines[:2], [status, "Pattern ID: f-123456"])
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[2].startswith("References: "))
        args = build_parser().parse_args(["feature", "linear-pattern-verify-axis", "--references",
                                          lines[2].split(" ", 1)[1], *context])
        self.assertEqual(_typed_operation(args)[1], dict(references=refs))
        self.assertEqual(json.loads(run(captured, "--include-references", "--json")), captured)
        failed = dict(captured, ok=False, error=dict(type="PatternBindingFailed", message="changed"))
        self.assertEqual(run(failed, "--include-references"),
                         "SWCLI feature.linear-pattern: failed\nPatternBindingFailed: changed\n")

    def test_bad_parameters_no_host(self):
        for bad in (dict(pitch_mm=5.99999), dict(pitch_mm=12.00001), dict(pitch_mm=8.00001),
                    dict(pitch_mm=-8), dict(pitch_mm=7), dict(pitch_mm=9), dict(pitch_mm=11),
                    dict(pitch_mm=True), dict(total_instances=4), dict(total_instances=2)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_operation_request(gate.OP, dict(PARAMS, **bad), **CONTEXT)
            with patch.object(native, "_supported_chamfer_host") as support:
                row, created = native.create_linear_pattern(
                    app=None, document=None, seed=None, binding=None, **bad)
                self.assertFalse(row["ok"] or any(row["mutation"].values()))
                self.assertIsNone(created)
                support.assert_not_called()

    def test_adapter_receives_requested_pitch(self):
        def execute(context, values, operation, fields, create):
            result, _ = create(app=1, document=2, binding=NS(edge=3), **{key: values[key] for key in fields})
            return result

        context = Mock()
        context.documents.resolve_feature.return_value = "cut"
        for pitch in (6, 8, 10, 12):
            with patch.object(operations, "_create_entity_feature", execute), \
                    patch.object(native, "create_linear_pattern", return_value=({"ok": False}, None)) as create:
                operations.feature_linear_pattern(context, dict(PARAMS, pitch_mm=pitch))
                create.assert_called_once_with(app=1, document=2, binding=NS(edge=3), seed="cut",
                                               pitch_mm=pitch, total_instances=3)
            settings = native._settings(pitch, False)
            self.assertEqual(settings["D1Spacing"], pitch/1000)
            native._check_settings(NS(**settings), settings)
            for drift in (dict(D1Spacing=(18-pitch)/1000), dict(D1ReverseDirection=True),
                          dict(D1TotalInstances=4)):
                with self.assertRaises(RuntimeError):
                    native._check_settings(NS(**dict(settings, **drift)), settings)

    def test_same_volume_wrong_pitch_or_floor(self):
        pi = math.pi
        faces = []
        for x in (0, 8, 16):
            faces.append(dict(surface_kind="cylinder", area_mm2=16*pi, surface_geometry=dict(
                cylinder=dict(axis_point_mm=(x,0,0), axis_direction=(0,0,1), radius_mm=2))))
        for pos, normal, area in [
                ((-30,0,0), (-1,0,0), 300), ((30,0,0), (1,0,0), 300),
                ((0,-15,0), (0,-1,0), 600), ((0,15,0), (0,1,0), 600),
                ((0,0,0), (0,0,-1), 1800-12*pi), ((0,0,10), (0,0,1), 1800),
                *[((x,0,4), (0,0,-1), 4*pi) for x in (0,8,16)]]:
            faces.append(dict(surface_kind="plane", area_mm2=area, surface_geometry=dict(
                plane=dict(point_mm=pos, outward_normal=normal))))
        row = dict(face_count=12, body_count=1, entities=faces)
        v = 18000 - 48*pi
        metrics = dict(volume_mm3=v, surface_area_mm2=5400+48*pi,
                       centroid_mm=dict(x=-384*pi/v,y=0,z=(90000-96*pi)/v))
        mass = dict(method="native-body-mass-properties", metrics=dict(metrics,solid_body_count=1),
                    bodies=[dict(metrics,index=0)])
        for fn, arg in ((gate.verify_faces,row), (gate.verify_mass,mass)):
            fn(arg, [0,8,16])
            with self.assertRaises(RuntimeError):
                fn(arg, [0,10,20])
        faces[-1]["surface_geometry"]["plane"]["point_mm"] = (16,0,5)
        with self.assertRaises(RuntimeError):
            gate.verify_faces(row, [0,8,16])

    def test_reader_rejects_reuse_exit_one_and_changed_file(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            cases = []
            for name, pitch in gate.CASES:
                part = root / (name+".SLDPRT")
                part.write_bytes(name.encode()*128)
                cases.append(dict(case=name, pitch_mm=pitch, sha256=gate.digest(part)))
            report = dict(session="writer", success=True, native_after=[], cleanup_errors=[],
                          forced_cad=False, forced_daemon=False, cad_exit=0, daemon_exit=0,
                          business=dict(cases=cases))
            manifest = root/"report.json"
            manifest.write_text(json.dumps(report))
            self.assertEqual(gate.writer_manifest(root, "reader"), cases)
            with self.assertRaises(RuntimeError):
                gate.writer_manifest(root, "writer")
            manifest.write_text(json.dumps(dict(report, cad_exit=1)))
            with self.assertRaises(RuntimeError):
                gate.writer_manifest(root, "reader")
            manifest.write_text(json.dumps(report))
            part.write_bytes(b"x"*512)
            with self.assertRaises(RuntimeError):
                gate.writer_manifest(root, "reader")

    def test_native_open_trace_pair_order_and_repetition(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            rows = []
            for case, _ in gate.CASES:
                (root/(case+"-open.json")).write_text(json.dumps(dict(request_id=case)))
                for phase in ("begin", "end"):
                    rows.append(dict(event="swcli.native-call", stage="document-open", request_id=case,
                                     operation="document.open", sequence=2, phase=phase, worker_pid=11,
                                     call="SldWorks.OpenDoc7"))

            def check(events):
                (root/"daemon.stderr").write_text("\n".join(map(json.dumps, events)))
                return gate.trace(root, reader=True)

            self.assertEqual(check(rows)["worker_pid"], 11)
            for events in (rows[:-1], rows+rows, rows[::-1], [dict(rows[0], worker_pid=12), *rows[1:]],
                           [dict(rows[0], sequence=1), *rows[1:]]):
                with self.assertRaises(RuntimeError):
                    check(events)
