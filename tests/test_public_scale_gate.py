"""Exercise the disposable right-view writer/reader contract without CAD."""
from contextlib import redirect_stderr
from importlib import import_module
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest import TestCase, mock

from swcli import cli, drawing_view
from swcli.daemon import view_generation
from swcli.hosts.native_trace import native_call, trace_native_request
from swcli.operation_schemas import validate_operation_request


class ScaleGate(TestCase):
    @classmethod
    def setUpClass(cls):
        ci = Path(__file__).resolve().parents[1] / "scripts/ci"
        with mock.patch.object(sys, "path", [str(ci), *sys.path]):
            cls.gate = import_module("verify-drawing-scale-public")

    def test_fresh_writer_and_reader_recipes(self):
        gate = self.gate
        parser = cli.build_parser()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            files, prior = {}, None
            for reader in (False, True):
                identities = {}
                for route in ("cli", "sdk", "mcp"):
                    recipe = None
                    seen = []

                    def invoke(surface, label, op, params, document_id=None, expected_update_stamp=None,
                               lease_id=None, expected=0):
                        nonlocal recipe
                        validate_operation_request(op, params, document_id=document_id,
                                                   expected_update_stamp=expected_update_stamp, lease_id=lease_id)
                        self.assertTrue(label.startswith(route + "-"))
                        name = label[len(route)+1:]
                        request = dict(operation=op, parameters=params, document_id=document_id, session_id="test")
                        if op == "document.list":
                            return dict(count=0, documents=[])
                        key = dict(part="d-000001", source="d-000002", drawing="d-000003",
                                   reopen="d-000004").get(name, document_id or "d-000005")
                        reply = dict(ok=True, session_id="test", document=dict(document_id=key, active=True,
                                     modified=False, path="", update_stamp=7))
                        if op == "document.close":
                            reply["closed"] = True
                        elif op == "document.lease.acquire":
                            reply["lease"] = dict(lease_id="l-123456789012", document_id=key,
                                                  session_id="test", expires_in_seconds=599.99)
                        elif op.startswith("sketch."):
                            reply["sketch"] = dict(sketch_id="s-123456")
                        elif op == "document.save-as":
                            self.assertFalse(reader)
                            Path(params["output"]).write_bytes(label.encode())
                            reply["document"]["path"] = params["output"]
                            reply.update(api_saved=True, save_errors=0, save_warnings=0)
                        elif op == "document.open":
                            self.assertTrue(params["read_only"])
                            reply["document"]["path"] = params["path"]
                            reply.update(api_errors=0, open_mode=dict(actual="resolved", actual_read_only=True,
                                                                      view_only=False))
                        elif op == "drawing.standard-views":
                            reply["views"] = [{}, {}, {}]
                        elif name == "stale":
                            self.assertEqual((expected, op, params["snapshot_id"]), (1, gate.SCALE, "dv-"+"a"*64))
                            return dict(mutation=dict(attempted=False, native_succeeded=False, may_have_changed=False),
                                        error=dict(message="stale view ticket"))
                        elif name == "three-refused":
                            self.assertEqual((expected, op), (1, gate.view.POSITION))
                            return dict(error=dict(message="expected exactly one independent right view"))
                        elif op in drawing_view.OPERATIONS:
                            if not reader:
                                self.assertEqual(recipe["step"], view_generation.BLANK if op == drawing_view.INSERT
                                                 else view_generation.READY)
                            if name in ("position", "scale"):
                                seen.append((surface, op))
                            scaled = reader or name == "scale"
                            reply.update(sheet="Sheet1", view="Drawing View1", configuration="Default",
                                         position_m=[.1485, .125], read_only=reader, source_document_id="d-000002",
                                         use_parent_scale=False, use_sheet_scale=not scaled,
                                         scale_ratio=[1 if scaled else 2, 1], update_stamp=7,
                                         transform=[0,0,1,0,1,0,-1,0,0,.1525 if scaled else .1565,.125,0,
                                                    1 if scaled else 2,0,0,0],
                                         outline_m=[.1403,.1058,.1567,.1442] if scaled else [.1363,.0908,.1607,.1592])
                            if not reader:
                                reply["snapshot_id"] = "dv-" + ("a" if name == "old" else "b") * 64
                            if name == "scale":
                                self.assertFalse(reader)
                                self.assertEqual(params["snapshot_id"], reply["snapshot_id"])
                                reply["document"]["modified"] = True
                                reply.update(mutation=dict(attempted=True, native_succeeded=True, may_have_changed=True),
                                             cleanup_errors=[])
                        if op not in (drawing_view.POSITION, gate.SCALE):
                            recipe = view_generation.advance(view_generation.pending(recipe, request), request, reply)
                        return reply

                    def call(label, *args, expected=0):
                        op, params, _, doc, stamp, lease = cli._typed_operation(parser.parse_args([*args, "--json"]))
                        return invoke("cli", label, op, params, doc, stamp, lease, expected)

                    client = mock.Mock(session="test", cli=call,
                                       sdk=lambda *a, **kw: invoke("sdk", *a, **kw),
                                       mcp=lambda *a, **kw: invoke("mcp", *a, **kw))
                    with mock.patch.object(gate.view, "drawing_template", return_value=root / "template.drwdot"):
                        identities[route] = gate.route_case(client, root, route, {}, files, prior)
                    self.assertEqual(seen, [(route, gate.view.POSITION)] + ([] if reader else [(route, gate.SCALE)]))
                gate.check_files(root, files)
                if reader:
                    self.assertEqual(prior, identities)
                prior = identities
            (root / "sdk-original.SLDDRW").write_bytes(b"changed")
            with self.assertRaises(RuntimeError):
                gate.check_files(root, files)

    def test_geometry_rejects_shifted_or_inherited_and_malformed_frames(self):
        value = dict(sheet="Sheet1", view="View1", configuration="Default",
                     position_m=[.1485, .125], outline_m=[.1403,.1058,.1567,.1442],
                     transform=[0,0,1,0,1,0,-1,0,0,.1525,.125,0,1,0,0,0],
                     scale_ratio=[1,1], use_sheet_scale=False, use_parent_scale=False)
        self.gate.geometry(value, True)
        for key, replacement in (("position_m", [.1495, .125]), ("outline_m", [.1363,.0908,.1607,.1592]),
                                 ("transform", value["transform"][:9] + [.1565] + value["transform"][10:]),
                                 ("scale_ratio", [True,1]), ("use_sheet_scale", True), ("use_parent_scale", True)):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                self.gate.geometry(dict(value, **{key: replacement}), True)

    def test_trace_rejects_extra_writes_cross_worker_and_broken_rebuild(self):
        gate = self.gate
        for reader in (False, True):
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                stream = io.StringIO()
                groups = {}
                for label, op, stage, call in gate.planned(reader):
                    groups.setdefault((label, op), []).append((stage, call))
                for label in (["cli-three-refused"] if reader else [r + "-stale" for r in gate.ROUTES]):
                    gate.durable(root / (label + ".json"), dict(request_id=label))
                with mock.patch.dict(os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), redirect_stderr(stream):
                    for (label, op), steps in groups.items():
                        gate.durable(root / (label + ".json"), dict(request_id=label))
                        with trace_native_request(label, op):
                            for stage, call in steps:
                                if call == gate.REBUILD:
                                    native_call(stage, call, lambda: native_call("read", gate.REBUILD, lambda: True))
                                else:
                                    native_call(stage, call, lambda: None)
                rows = [json.loads(line) for line in stream.getvalue().splitlines()]

                def check(data):
                    (root / "daemon.stderr").write_text("".join(json.dumps(row)+"\n" for row in data))
                    return gate.trace(root, reader)

                self.assertEqual(check(rows)["calls"], 6 if reader else 54)
                targets = [i for i, row in enumerate(rows) if row["call"] == gate.PUT and row["phase"] == "begin"]
                self.assertEqual(len(targets), 0 if reader else 3)
                for key, replacement in (("request_id", "another"), ("worker_pid", 0), ("sequence", True),
                                         ("call", "Position.put"), ("phase", "error")):
                    with self.subTest(key=key), self.assertRaises(RuntimeError):
                        j = next(i for i, row in enumerate(rows) if row["call"] == gate.view.DEPENDENTS)
                        check(rows[:j] + [dict(rows[j], **{key: replacement})] + rows[j+1:])
                with self.assertRaises(RuntimeError):
                    check(rows + [dict(rows[0], call="UseSheetScale.put")])
                if targets:
                    start = targets[0]
                    with self.assertRaises(RuntimeError):
                        check(rows[:start] + rows[start+2:])
                    with self.assertRaises(RuntimeError):
                        check(rows[:start] + rows[start:start+2] + rows[start:])
                    inner = next(i for i, row in enumerate(rows) if row["stage"] == "read")
                    with self.assertRaises(RuntimeError):
                        check(rows[:inner] + rows[inner:inner+2][::-1] + rows[inner+2:])

    def test_failed_writer_never_starts_reader(self):
        gate = self.gate
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(gate.view.host, "run_host", return_value=1) as run, \
                mock.patch.object(sys, "argv", ["script", "--output", str(Path(folder) / gate.ROOT)]), \
                mock.patch.object(sys, "version_info", (3, 14)), \
                mock.patch.dict(os.environ, RUNNER_ARCH="X64", GITHUB_SHA="a"*40):
            self.assertEqual(gate.main(), 1)
            run.assert_called_once()
