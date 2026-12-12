"""Offline hosted scenario. Validate every CLI using the installed contract."""
from contextlib import redirect_stderr
from importlib import import_module
import io
import os
import json
from pathlib import Path
import sys
import tempfile
from unittest import TestCase, mock

from swcli import cli, drawing_view
from swcli.daemon import view_generation
from swcli.hosts.native_trace import native_call, trace_native_request
from swcli.operation_schemas import validate_operation_request


class HostedView(TestCase):
    @classmethod
    def setUpClass(cls):
        with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
            cls.gate = import_module("verify-drawing-view-public")

    def test_public_recipe_argv_and_saved_pair(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            parser = cli.build_parser()
            recipe = None
            is_reader = False
            moved = False
            def result(token):
                dx = .001 if moved else 0.
                value = dict(sheet="Sheet1", view="Drawing View1", configuration="Default",
                             position_m=[.1485+dx,.125], outline_m=[.1363+dx,.0908,.1607+dx,.1592],
                             transform=[0,0,1,0,1,0,-1,0,0,.1565+dx,.125,0,2,0,0,0],
                             scale_ratio=[2,1], use_sheet_scale=True, use_parent_scale=False, read_only=is_reader)
                if not is_reader:
                    value["snapshot_id"] = "dv-" + token*64
                return value

            def call(label, *args, expected=0):
                nonlocal recipe, moved
                op, params, _, doc, stamp, lease = cli._typed_operation(parser.parse_args([*args,"--json"]))
                validate_operation_request(op, params, document_id=doc, expected_update_stamp=stamp, lease_id=lease)
                request = dict(operation=op, parameters=params, document_id=doc, session_id="test")
                if op == "document.list":
                    return dict(count=1, documents=[dict(document_id="d-000002")])
                key = dict(part="d-000001", source="d-000002", drawing="d-000003", reopen="d-000004",
                           three="d-000005").get(label, doc or "d-000005")
                reply = dict(ok=True, session_id="test", document=dict(document_id=key, active=True, modified=False,
                                                   path="", update_stamp=7))
                if op == "document.close":
                    reply["closed"] = True
                elif op == "document.lease.acquire":
                    reply["lease"] = dict(lease_id="l-123456789012", document_id=key,
                                          session_id="test", expires_in_seconds=599.99)
                elif op.startswith("sketch."):
                    reply["sketch"] = dict(sketch_id="s-123456")
                elif op == "document.save-as":
                    Path(params["output"]).write_bytes(label.encode())
                    reply["document"]["path"] = params["output"]
                    reply.update(api_saved=True, save_errors=0, save_warnings=0)
                elif op == "document.open":
                    reply["document"]["path"] = params["path"]
                    reply.update(api_errors=0, open_mode=dict(actual="resolved", actual_read_only=True, view_only=False))
                elif op == "drawing.standard-views":
                    reply["views"] = [{}, {}, {}]
                elif label == "stale":
                    self.assertEqual(expected, 1)
                    return dict(mutation=dict(attempted=False), error=dict(message="stale view ticket"))
                elif label == "three-refused":
                    self.assertEqual(expected, 1)
                    return dict(error=dict(message="expected exactly one independent right view"))
                elif op in drawing_view.OPERATIONS:
                    if not is_reader:
                        self.assertEqual(recipe["step"], view_generation.BLANK if op == drawing_view.INSERT
                                         else view_generation.READY)
                    moved = moved or op == drawing_view.MOVE
                    reply.update(result("c"))
                if op not in (drawing_view.POSITION, drawing_view.MOVE):
                    recipe = view_generation.advance(view_generation.pending(recipe, request), request, reply)
                return reply
            client = mock.Mock(session="test", cli=call, sdk=lambda *a, **kw: result("a"), mcp=lambda *a, **kw: result("b"))
            with mock.patch.object(self.gate, "drawing_template", return_value=root / "template.drwdot"):
                written = self.gate.exercise(client, root, False, {})
            self.gate.durable(root / "report.json", {"success": True, "business": written})
            is_reader = True
            self.assertEqual(self.gate.exercise(client, root, True, {}), written)

    def build_trace(self, root, reader):
        stream = io.StringIO()

        def request(label, op, calls):
            self.gate.durable(root / (label + ".json"), dict(request_id=label))
            with trace_native_request(label, op):
                for stage, name in calls:
                    value = (["*Right"] if name == self.gate.NAMES else
                             list(map(float, self.gate.ROTATIONS[name])) if name in self.gate.ROTATIONS else 0)
                    native_call(stage, name, lambda: value)
                    native_call("drawing-sheet", "GetSelectedObjectCount2", lambda: 0)

        def save(label):
            request(label, "document.save-as", [("native-save-as", "IModelDocExtension.SaveAs3")])

        count = ("view-move", "GetDependentViewCount")
        selection = ("view-insert-selection", "GetSelectedObjectCount2")
        with mock.patch.dict(os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), redirect_stderr(stream):
            if not reader:
                save("save-part")
                request("insert", drawing_view.INSERT, [
                    *(("view-standard", key) for key in (self.gate.NAMES, *self.gate.ROTATIONS)),
                    selection, ("view-insert", "CreateDrawViewFromModelView3"),
                    count, selection, count])
                save("save-before")
            for label in ("position-sdk", "position-mcp", "position"):
                request(label, drawing_view.POSITION, [count, count])
            if not reader:
                request("move", drawing_view.MOVE, [count, count, ("view-move", "Position.put"), count])
                save("save-after")
                request("three", "drawing.standard-views", [("drawing-insert", "Create3rdAngleViews2")])
                save("save-three")
        return [json.loads(line) for line in stream.getvalue().splitlines()]

    def test_native_trace_writer_and_reader(self):
        for reader in (True, False):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                rows = self.build_trace(root, reader)

                def audit(records):
                    (root / "daemon.stderr").write_text("".join(json.dumps(row)+"\n" for row in records))
                    return self.gate.trace(root, reader)

                result = audit(rows)
                self.assertEqual(len(result["edits"]), 0 if reader else 7)
                self.assertEqual(len(result["selection"]), 0 if reader else 2)
                if not reader:
                    for row in rows:
                        if "right_matches" in row:
                            row["right_matches"] = ["*Right", "*右视"]
                            with self.assertRaises(RuntimeError):
                                audit(rows)
                            row["right_matches"] = ["*右视"]
                            audit(rows)
                        if "rotation" in row:
                            first = row["rotation"][0]
                            row["rotation"][0] = bool(first)
                            with self.assertRaises(RuntimeError):
                                audit(rows)
                            row["rotation"][0] = first
                i, j, k, last = [i for i, row in enumerate(rows)
                                 if row["request_id"] == "position-sdk"
                                 and row["call"] == "GetDependentViewCount"]
                for index, change in (
                    (i, dict(operation=drawing_view.INSERT)), (j, dict(worker_pid=0)),
                    (i, dict(request_id="position")), (j, dict(stage="read")), (j, dict(phase="error")),
                    (i, dict(sequence=True)), (j, dict(sequence=3)), (k, dict(sequence=1)),
                    (last, dict(call="Position.put")), (last, dict(call="IModelDocExtension.SaveAs3")),
                ):
                    changed = rows.copy()
                    changed[index] = dict(changed[index], **change)
                    with self.subTest(reader=reader, index=index, change=change), self.assertRaises(RuntimeError):
                        audit(changed)
                for altered in (rows[:i] + rows[j+1:], rows + rows[i:j+1],
                                rows + [dict(rows[i], call="Position.put")],
                                rows + [dict(rows[i], call="IModelDocExtension.SaveAs3")]):
                    with self.assertRaises(RuntimeError):
                        audit(altered)
                (root / "position-mcp.json").write_text(json.dumps({"request_id": "position-sdk"}))
                with self.assertRaisesRegex(RuntimeError, "reused"):
                    audit(rows)

    def test_reader_requires_complete_writer_before_opening(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            for name in self.gate.FILES:
                (base / name).write_bytes(name.encode())
            files = {name: self.gate.digest(base / name) for name in self.gate.FILES}
            self.gate.check_files(base, files)
            client = mock.Mock()
            for success, hashes in ((False, files), (True, {}), (True, dict(files, extra="x")),
                                    (True, dict(files, **{"original.SLDDRW": "f"*64}))):
                (base / "report.json").write_text(json.dumps(dict(success=success, business=dict(files=hashes))))
                with self.assertRaises(RuntimeError):
                    self.gate.exercise(client, base, True, {})
                client.cli.assert_not_called()
            (base / "three.SLDDRW").write_bytes(b"")
            with self.assertRaises(RuntimeError):
                self.gate.check_files(base, files)

    def test_lease_binding(self):
        doc = dict(document_id="d-4qbm5w", modified=False, update_stamp=103)
        lease = dict(document_id=doc["document_id"], session_id="test",
                     lease_id="l-qz155mhqx5p4", expires_in_seconds=599.9999922999998)
        client = mock.Mock(session="test")
        # The real creation and lease receipts can disagree on dirty at stamp 103.
        client.cli.return_value = dict(session_id="test", document=dict(doc, modified=True), lease=lease)
        self.gate.acquire(client, "lease", doc, {})
        for change in (dict(document_id="other"), dict(session_id="other"), dict(lease_id=""),
                       dict(expires_in_seconds=0), dict(expires_in_seconds=True)):
            client.cli.return_value["lease"] = dict(lease, **change)
            leases = {}
            with self.assertRaises(RuntimeError):
                self.gate.acquire(client, "lease", doc, leases)
            self.assertEqual(leases, {})

    def test_save_requires_same_document_and_session(self):
        with tempfile.TemporaryDirectory() as temp:
            for key, session in (("d-000002", "trial"), ("d-000001", "other")):
                path = Path(temp) / (key + ".SLDDRW")

                def cli(*args):
                    path.write_bytes(b"output")
                    return dict(api_saved=True, save_errors=0, save_warnings=0, session_id=session,
                                document=dict(document_id=key, path=str(path), modified=False, update_stamp=103))

                with self.assertRaises(RuntimeError):
                    self.gate.save(cli, "after", path, ("--document", "d-000001"), "trial")

    def test_cleanup_reenumerates_after_drawing_close(self):
        drawing, part = dict(document_id="d-draw", type=3), dict(document_id="d-part", type=1)
        for remains in (False, True):
            responses = [dict(documents=[part, drawing]), dict(closed=True)]
            if remains:
                responses += [dict(documents=[part]), dict(closed=True)]
            cli = mock.Mock(side_effect=[*responses, dict(documents=[])])
            self.gate.discard_remaining(cli, {"d-draw": "token"})
            closed = [call.args[0] for call in cli.call_args_list if call.args[2] == "close"]
            self.assertEqual(closed, ["cleanup-d-draw"] + (["cleanup-d-part"] if remains else []))

    def test_selection_audit_requires_real_integer_identity_and_zero_after(self):
        rows = []
        for call, value in (("GetSelectedObjectCount2", 0), ("GetSelectedObjectCount2", 1),
                            ("GetSelectedObjectType3", 12), ("GetSelectedObject6", None),
                            ("IsSame", 1), ("DeSelect2", -1), ("GetSelectedObjectCount2", 0)):
            sequence = len(rows)//2
            for phase in ("begin", "end"):
                rows.append(dict(call=call, value=value, phase=phase, return_type="int",
                                 worker_pid=23, request_id="create", sequence=sequence))
        self.assertEqual(len(self.gate.selection_trace(rows, "create", 23)), 7)
        self.assertEqual(len(self.gate.selection_trace(rows[:2]+rows[-2:], "create", 23)), 2)
        for i, change in ((9, {"value": True}), (9, {"value": 0}), (13, {"value": 1}),
                          (11, {"worker_pid": 42}), (5, {"value": 11})):
            altered = rows[:]
            altered[i] = dict(altered[i], **change)
            with self.assertRaises(RuntimeError):
                self.gate.selection_trace(altered, "create", 23)
