"""Offline controls for the scheduled installed-wheel create/save/reopen gate."""
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from swcli import cli

CI = Path(__file__).resolve().parents[1] / "scripts" / "ci"
spec = importlib.util.spec_from_file_location("assembly_mate_create_gate", CI / "verify-assembly-mates-public.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
creation = gate.creation


class AssemblyMateCreateGateTests(unittest.TestCase):
    def test_write_packet_and_grant_bind_exact_case_and_mode(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = "create-coincident"
            data = dict(case=case, fixtures={creation.SOURCE:"mock"}, configuration="Default",
                        admission_only=False, write_authorized=True, source_commit="a"*40, files={},
                        budgets_seconds=dict(native=600, group=1800, outer=1840))
            manifest = root / "packet.json"
            manifest.write_text(json.dumps(data))
            args = SimpleNamespace(packet=root, packet_sha=gate.digest(manifest), case=case)
            self.assertEqual(gate.plan(args), data)
            grant = dict(authorized=True, write_authorized=True, case=case, packet_sha=args.packet_sha,
                         source_commit=data["source_commit"], admission_only=False)
            gate.require_grant(grant, data, args.packet_sha)
            for changed in (dict(grant, write_authorized=False), dict(grant, case="create-concentric"),
                            dict(grant, admission_only=True)):
                with self.assertRaisesRegex(RuntimeError, "exact packet"):
                    gate.require_grant(changed, data, args.packet_sha)
            manifest.write_text(json.dumps(dict(data, admission_only=True)))
            args.packet_sha = gate.digest(manifest)
            with self.assertRaisesRegex(RuntimeError, "packet scope"):
                gate.plan(args)

    def test_lease_acquire_release_and_save_commands_match_cli_wire(self):
        parser = cli.build_parser()
        doc = dict(document_id="d-000000")
        token = "l-000000000000"

        def check(label, argv, *, expected, operation, wire):
            parsed = cli._typed_operation(parser.parse_args([*argv, "--json"]))
            self.assertEqual(parsed, (operation, wire["parameters"], True, wire["document_id"],
                                      wire["expected_update_stamp"], wire["lease_id"]))
            return expected
        run = SimpleNamespace(cli=check)
        command = creation._command
        command(run, "lease", ["document", "lease", "acquire", "--ttl-seconds", "600"],
                "document.lease.acquire", {"ttl_seconds":600}, doc=doc)
        command(run, "save", ["document", "save"], "document.save", {}, doc=doc, lease=token, stamp=8)
        command(run, "release", ["document", "lease", "release", token], "document.lease.release", {}, lease=token)

    def test_distance_cli_wire_and_pinned_solve_controls(self):
        snapshot = "mc-" + "1" * 64
        ends = [dict(face_index=index, surface_kind="plane") for index in (2, 3)]
        doc, lease = "d-000000", "l-000000000000"
        parsed = cli._typed_operation(cli.build_parser().parse_args([
            "assembly", "mates", "create", "distance", "--distance-mm", "7.5", "--snapshot-id", snapshot,
            "--fixed-face-index", "2", "--floating-face-index", "3", "--document", doc,
            "--if-update-stamp", "7", "--lease", lease, "--json",
        ]))
        self.assertEqual(parsed, (creation.CREATE, creation._parameters("distance", snapshot, ends),
                                  True, doc, 7, lease))
        rotation = [1, 0, 0, 0, 1, 0, 0, 0, 1]
        fixed = dict(transform=rotation + [0, 0, 0, 1, 0, 0, 0])
        floating = dict(transform=rotation + [.03, .01, .02, 1, 0, 0, 0])
        census = dict(components=[fixed, floating])
        self.assertEqual(creation._distance_baseline(census, "distance"), {"initial_plane_gap_mm": 20})
        floating["transform"][11] = .0075
        with self.assertRaisesRegex(RuntimeError, "20 mm"):
            creation._distance_baseline(census, "distance")
        mate = dict(kind="distance", alignment="aligned", endpoints=ends, name="Distance1",
                    distance_mm=7.5, solved_distance_mm=7.5)
        self.assertEqual(creation._mate_definition(mate, "distance", ends), mate)
        with self.assertRaisesRegex(RuntimeError, "independent solved gap"):
            creation._mate_definition(dict(mate, solved_distance_mm=20), "distance", ends)

    def test_audit_rejects_missing_repeated_or_early_native_mutation(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = root / "daemon.stderr"
            labels = ("setup-save-as", "create-mate", "save-mate", "targets", "wrong-stamp",
                      "stale-snapshot", "list-reopened")
            report = {"case":"create-concentric", "requests":{label:label for label in labels}}
            names = (
                ("native-save-as", "IModelDocExtension.SaveAs3", "setup-save-as"),
                ("assembly-mates", "CreateMateData", "create-mate"),
                ("assembly-mate-create", "MateFeatureData.EntitiesToMate.set", "create-mate"),
                ("assembly-mate-create", "MateFeatureData.MateAlignment.set", "create-mate"),
                ("assembly-mate-create", "ConcentricMateFeatureData.LockRotation.set", "create-mate"),
                ("assembly-mates", "CreateMate", "create-mate"),
                ("assembly-mates", "EditRebuild3", "create-mate"),
                ("document-save", "ModelDoc2.Save3", "save-mate"),
            )
            rows = [dict(event="swcli.native-call", stage=stage, call=call, request_id=label, phase=phase)
                    for stage,call,label in names for phase in ("begin", "end")]

            def write(events):
                log.write_text("".join(json.dumps(row) + "\n" for row in events))

            write(rows)
            self.assertEqual(creation.audit_trace(root, report)["CreateMate"], 1)
            for invalid in (rows[:-2], rows + rows[-2:],
                            [dict(row, request_id="wrong-stamp") if row["call"] == "CreateMate" else row for row in rows],
                            rows[-2:] + rows[:-2]):
                write(invalid)
                with self.assertRaises(RuntimeError):
                    creation.audit_trace(root, report)

    def test_angle_audit_requires_typed_and_three_imates_for_create_and_reopen(self):
        labels = ("setup-save-as", "create-mate", "save-mate", "targets", "wrong-stamp",
                  "stale-snapshot", "list-reopened", "wrong-direction-face")
        report = {"case": "create-angle", "requests": {label: label for label in labels}}
        observed = ("create-mate", "list-reopened")
        calls = [
            ("native-save-as", "IModelDocExtension.SaveAs3", "setup-save-as"),
            ("assembly-mates", "CreateMateData", "create-mate"),
            ("assembly-mate-create", "MateFeatureData.EntitiesToMate.set", "create-mate"),
            ("assembly-mate-create", "MateFeatureData.MateAlignment.set", "create-mate"),
            *(("assembly-mate-create", f"AngleMateFeatureData.{field}.set", "create-mate")
              for field in ("IsAdvancedMate", "FlipDimension", "Angle", "ReferenceEntity")),
            ("assembly-mates", "CreateMate", "create-mate"),
            ("assembly-mates", "EditRebuild3", "create-mate"),
            ("document-save", "ModelDoc2.Save3", "save-mate"),
            *(("assembly-mates", role, label) for label in observed
              for role in ("AngleMateFeatureData.EntityRoles", "Angle.IMate2.EntityRoles",
                           "Angle.IMate2.EntityRoles", "Angle.IMate2.EntityRoles")),
        ]
        rows = [dict(event="swcli.native-call", stage=stage, call=call, request_id=request, phase=phase)
                for stage, call, request in calls for phase in ("begin", "end")]
        with TemporaryDirectory() as path:
            root = Path(path)
            log = root/"daemon.stderr"

            def write(events):
                log.write_text("".join(json.dumps(row) + "\n" for row in events))

            write(rows)
            facts = creation.audit_trace(root, report)["angle_role_observations"]
            self.assertEqual(facts["create-mate"], facts["list-reopened"])
            self.assertEqual(facts["list-reopened"]["Angle.IMate2.EntityRoles"], 3)
            write(rows[:-2])
            with self.assertRaisesRegex(RuntimeError, "angle role observations are incomplete"):
                creation.audit_trace(root, report)
            write(rows + [dict(rows[-1], request_id="wrong-direction-face")])
            with self.assertRaisesRegex(RuntimeError, "outside a verified create or readonly list"):
                creation.audit_trace(root, report)

    def test_audit_expects_wrong_direction_face_to_exit_one(self):
        label, request_id = "wrong-direction-face", "angle-negative-control"

        def write(path, row):
            path.write_text(json.dumps(row), encoding="utf-8")

        def inspect_control(_parent, _report, _data, result):
            return {"negative_control": result(label)}

        with TemporaryDirectory() as tmp:
            output = Path(tmp)
            parent = output / "parent"
            cli = parent / label
            wire = parent / "wire" / request_id
            cli.mkdir(parents=True)
            wire.mkdir(parents=True)

            data = {"case": "create-angle", "write_authorized": True, "source_commit": "a" * 40,
                    "fixtures": {creation.ANGLE_SOURCE: "fixture-hash"}}
            write(output / "supervisor-report.json", {"success": True, "parent_exit": 0})
            write(parent / "parent-report.json", {
                "success": True, "daemon_exit": 0, "held_cad_exit": 0, "cleanup_errors": [], "first_error": None,
                "files_before": data["fixtures"], "files_after": data["fixtures"],
                "native_before": [], "native_after": [], "requests": {label: request_id},
            })
            failure = {"request_id": request_id, "error": {"type": "MateTargetMismatch"},
                       "mutation": dict.fromkeys(creation.MUTATION, False)}
            write(cli / "stdout.bin", failure)
            write(wire / "request.bin", {"request_id": request_id})
            write(wire / "response.bin", {"request_id": request_id, "success": False,
                                         "error": {"code": "MateTargetMismatch"}})
            write(wire / "receipt.json", {"forward_attempts": 1,
                                          "request_sha256": gate.digest(wire / "request.bin"),
                                          "response_sha256": gate.digest(wire / "response.bin")})
            with patch.object(gate, "admission_evidence", return_value={}), \
                    patch.object(creation, "audit", side_effect=inspect_control), \
                    patch.object(creation, "audit_trace", return_value={}):
                write(cli / "exit.json", {"exit": 1, "unknown": False})
                self.assertEqual(gate.audit(output, data)["negative_control"], failure)
                with self.assertRaisesRegex(RuntimeError, "CLI exit differs: wrong-direction-face"):
                    gate.audit(output, dict(data, case="create-distance"))
                write(cli / "exit.json", {"exit": 0, "unknown": False})
                with self.assertRaisesRegex(RuntimeError, "CLI exit differs: wrong-direction-face"):
                    gate.audit(output, data)
