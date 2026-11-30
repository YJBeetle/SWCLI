"""Portable proof of the hole-table public gate's client and evidence boundaries."""

import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli.document_tables import HOLE_TABLE_FIELDS, HOLE_TABLE_SNAPSHOT_FIELDS

path = Path(__file__).resolve().parents[1] / "scripts/ci/verify-hole-table-defaults-public.py"
spec = importlib.util.spec_from_file_location("hole_public_gate_test", path)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class HolePublicGateTests(unittest.TestCase):
    def test_untrusted_private_file_fails_before_constructing_daemon_client(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            file = root / next(iter(gate.PRIVATE_FILES))
            file.parent.mkdir(parents=True)
            file.write_text("{}")
            with patch.object(gate.tables, "TableSmoke") as daemon:
                with self.assertRaisesRegex(RuntimeError, "private original digest mismatch"):
                    gate.main(["--fixture-dir", directory, "--preflight-only"])
                daemon.assert_not_called()

    def test_first_checkpoint_creates_a_record_before_any_public_case(self):
        with TemporaryDirectory() as directory:
            out = Path(directory) / "new"
            native_trace = Path(directory) / "native.jsonl"
            native_trace.touch()

            def failed_after_initialization(instance, *_):
                self.assertTrue(instance.record_path.is_file())
                raise RuntimeError("first case failure")

            with patch.object(gate, "check_private", return_value={}), patch.object(
                    gate, "run", side_effect=failed_after_initialization) as run:
                with self.assertRaisesRegex(RuntimeError, "first case failure"):
                    gate.main(["--fixture-dir", directory, "--output-dir", str(out), "--native-trace", str(native_trace)])
                run.assert_called_once()
            result = json.loads((out / "hole-table-defaults-public.json").read_text())
            self.assertEqual(result["error"]["message"], "first case failure")
            self.assertFalse(result["success"])

    def test_client_calls_include_both_fields_and_share_the_same_drawing_context(self):
        document = dict(document_id="d-abcdef", update_stamp=17, modified=True, active=False, type=3, current=False,
                        title="Source", path=r"C:\evidence\source.SLDDRW")
        options = {
            name: dict(value=False, native_value=False) if spec["kind"] == "Toggle" else dict(value="normal", native_value=1)
            for name, spec in HOLE_TABLE_SNAPSHOT_FIELDS.items()
        }
        manager = SimpleNamespace(endpoint="127.0.0.1:18495", session="owner", record={},
                                  renew=Mock(return_value="l-0123456789ab"), checkpoint=Mock())
        trace = Mock()

        def response(operation, params, request_id):
            result = dict(ok=True, session_id="owner", action=operation, options=options, document=document)
            if operation == gate.WRITE:
                result.update(field=params["field"], before=options, changed=False, mutation=gate.IDLE)
            return dict(api_version="swcli/v1", success=True, result=result, request_id=request_id, duration_ms=0.0)

        with patch("swcli.sdk.client.call_daemon", side_effect=lambda operation, params, **context:
                   response(operation, params, context["request_id"])) as sdk, \
             patch("swcli.mcp.call_daemon", side_effect=lambda operation, params, **context:
                   response(operation, params, "mcp-" + str(len(manager.record.get("client_receipts", []))))) as mcp:
            gate.verify_clients(manager, trace, "d-abcdef", dict(options=options, document=document))
        for transport in (sdk, mcp):
            self.assertEqual([call.args[0] for call in transport.call_args_list], [gate.READ, gate.WRITE, gate.WRITE])
            self.assertEqual([call.args[1]["field"] for call in transport.call_args_list[1:]], list(HOLE_TABLE_FIELDS))
            for call in transport.call_args_list:
                self.assertEqual(call.kwargs["document_id"], "d-abcdef")
                self.assertEqual(call.kwargs["expected_update_stamp"], 17)
            for call in transport.call_args_list[1:]:
                self.assertEqual(call.kwargs["lease_id"], "l-0123456789ab")
                self.assertEqual(call.args[1]["expected_options"], options)
        self.assertEqual(trace.verify.call_count, 6)
        self.assertEqual(len(manager.record["client_receipts"]), 6)

    def test_hole_trace_requires_seven_field_cycle_and_zero_write_for_control(self):
        base = dict(event="swcli.native-call", request_id="hole-noop", operation=gate.WRITE, worker_pid=83)
        cycle = ["IModelDocExtension.GetUserPreference" + spec["kind"] for spec in HOLE_TABLE_SNAPSHOT_FIELDS.values()]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "trace.jsonl"
            for calls in (cycle, cycle[:-1], cycle + ["IModelDocExtension.SetUserPreferenceInteger"]):
                rows = [dict(base, phase="begin", sequence=0, call=gate.WRITE)]
                for index, name in enumerate(calls, 1):
                    rows.extend(dict(base, phase=phase, sequence=index, call=name) for phase in ("begin", "end"))
                rows.append(dict(base, phase="end", sequence=0, call=gate.WRITE))
                path.write_text("".join(json.dumps(row) + "\n" for row in rows))
                tracer = gate.tables.NativeTrace(path, fields=HOLE_TABLE_SNAPSHOT_FIELDS)
                kwargs = dict(operation=gate.WRITE, result={"ok": True}, request_id="hole-noop", kind=3)
                if calls == cycle:
                    proof = tracer.verify(SimpleNamespace(record={}), **kwargs)
                    self.assertEqual(proof["native_getter_calls"], 7)
                    self.assertEqual(proof["native_setter_calls"], 0)
                else:
                    with self.assertRaisesRegex(RuntimeError, "getter/setter/dirty count"):
                        tracer.verify(SimpleNamespace(record={}), **kwargs)
