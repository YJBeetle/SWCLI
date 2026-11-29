"""Offline controls for the scheduled installed-wheel create/save/reopen gate."""
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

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
