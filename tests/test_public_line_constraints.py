"""Public two-line entry contracts and generated Windows scenario without CAD."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest import mock

from swcli import cli
from swcli.daemon import operations
from swcli.daemon.documents import DocumentLeaseNotFound
from swcli.hosts import windows_line_constraints as adapter
from swcli.line_constraints import CREATE, INSPECT, SOLVED
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from test_line_constraints_native import Fixture
from test_windows_sketches import Document

with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from gate_support import public_constraints as gate
    from gate_support.public_next_trace import planned, verify_edits


CTX = dict(document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd34ef56")
SKETCH = "s-123abc"
PARAMS = dict(plane="front")


def doc(reader=False):
    return dict(type=1, title="Part1", path="file.SLDPRT" if reader else "",
                document_id="d-222222" if reader else CTX["document_id"],
                current=True, active=True, modified=not reader, update_stamp=0)


def receipt(op, reader=False):
    result = dict(ok=True, action=op, session_id="agent", document=doc(reader), update_stamp=0,
                  sketch_id="s-222222" if reader else SKETCH, plane="front", constraint_status=2,
                  relation_count=2, modification_may_have_happened=op == CREATE)
    for role, (a, b) in SOLVED.items():
        result[role] = dict(start_mm=dict(zip("xyz", a)), end_mm=dict(zip("xyz", b)))
    return result


class PublicLineConstraintsTests(unittest.TestCase):
    def test_requests_and_typed_transports(self):
        read_context = dict(document_id=CTX["document_id"])
        query = dict(sketch_id=SKETCH)
        for name, params, context in ((CREATE, PARAMS, CTX), (INSPECT, query, read_context)):
            answer = dict(api_version="swcli/v1", request_id="r1", success=True,
                          duration_ms=1, result=receipt(name))
            with mock.patch("swcli.sdk.client.call_daemon", return_value=answer) as sdk:
                method = getattr(Client(session_id="agent").sketch, name.split(".")[1].replace("-", "_"))
                self.assertEqual(method(**params, **context, request_id="r1").result, receipt(name))
            with mock.patch("swcli.mcp.call_daemon", return_value=answer) as mcp:
                self.assertEqual(DaemonBridge(session_id="agent").call(
                    "execute", dict(operation=name, parameters=params, **context, request_id="r1")), answer)
            for wire in (sdk, mcp):
                wire.assert_called_once()
                self.assertEqual(wire.call_args.args, (name, params))
                for key, value in dict(session_id="agent", **context).items():
                    self.assertEqual(wire.call_args.kwargs[key], value)
        for params in (dict(plane="top"), {}, dict(PARAMS, sketch_id=SKETCH), dict(PARAMS, reverse=True)):
            with self.assertRaises(ValueError):
                validate_operation_request(CREATE, params, **CTX)
        for key, value in (("lease_id", None), ("expected_update_stamp", False), ("document_id", "active")):
            with self.assertRaises(ValueError):
                validate_operation_request(CREATE, PARAMS, **{**CTX, key: value})
        for context in (CTX, {}, dict(document_id="active"), dict(read_context, expected_update_stamp=True)):
            with self.assertRaises(ValueError):
                validate_operation_request(INSPECT, query, **context)

    def test_receipt_validation(self):
        for op in (CREATE, INSPECT):
            validate_operation_result(op, receipt(op))
            for mutate in (lambda r: r.update(relation_count=1), lambda r: r.update(constraint_status=3),
                           lambda r: r.update(vertical=r["horizontal"]),
                           lambda r: r["horizontal"]["end_mm"].update(x=float("nan")),
                           lambda r: r.update(modification_may_have_happened=op != CREATE),
                           lambda r: r["document"].update(active=False), lambda r: r.update(update_stamp=2)):
                result = receipt(op)
                mutate(result)
                with self.assertRaises(OperationResultInvalid):
                    validate_operation_result(op, result)

    def test_worker(self):
        for error in (None, "lease", "readonly", "unsupported", "occupied", "foreign", "register"):
            with self.subTest(error=error):
                self.worker(error)

    def worker(self, error):
        f, native = Fixture(), Document()
        native.IsOpenedReadOnly = error == "readonly"
        native.IsOpenedViewOnly = native.IsWeldment = False
        native.GetConfigurationCount = 1
        native.Extension = NS(HasDesignTable=False, NeedsRebuild2=0)
        native.SelectionManager = NS(GetSelectedObjectCount2=lambda mark: 0)
        native.GetPathName = ""
        native.GetSaveFlag = True
        native.GetBodies2 = lambda kind, visible: [object()] if error == "occupied" else []
        native.ConfigurationManager = NS(ActiveConfiguration=NS(Name="Default"))
        native.GetUpdateStamp = 0
        manager = native.SketchManager

        def add_line(*args):
            f.sketch = manager.ActiveSketch
            f.sketch.RelationManager = f.manager
            f.sketch.Is3D = False
            f.sketch.segments = f.lines
            native.features[-1].GetOwnerFeature = None
            return f.line(*args)

        def solve(entities, kind):
            relation = f.add(entities, kind)
            role = "horizontal" if kind == 4 else "vertical"
            x, y, _ = SOLVED[role][1]
            entities[0].GetEndPoint2.X = x / 1000
            entities[0].GetEndPoint2.Y = y / 1000
            return relation

        f.manager.AddRelation.side_effect = solve
        manager.CreateLine = mock.Mock(side_effect=add_line)
        if error == "foreign":
            f.counts[3] = 1
        f.app.ActiveDoc = native
        f.app.RevisionNumber = "33.5.0"
        registry = mock.Mock()
        registry.resolve.return_value = NS(document=native)
        registry.describe.return_value = doc()
        registry.register_sketch.return_value = SKETCH
        if error == "register":
            registry.register_sketch.side_effect = RuntimeError("registration failed")
        if error == "lease":
            def check(*args, **kwargs):
                if f.relations:
                    raise DocumentLeaseNotFound("lost")
                return {}
            registry.require_lease.side_effect = check

        with mock.patch.multiple(adapter, _native_windows=lambda: error != "unsupported",
                                 _running_command=lambda app: dict(ui_active=False),
                                 _variant=lambda name, items: items,
                                 _diagnose_features=lambda *a: dict(healthy=True, truncated=False)):
            def issue(name, params, **context):
                value = operations.execute_operation(f.app, name, params, session_id="agent",
                                                     documents=registry, **context)
                validate_operation_result(name, value)
                return value

            with self.assertRaises(operations.DocumentUpdateConflict):
                issue(CREATE, PARAMS, **dict(CTX, expected_update_stamp=1))
            manager.InsertSketch.assert_not_called()
            result = issue(CREATE, PARAMS, **CTX)
            self.assertEqual(result["ok"], error is None, result)
            self.assertFalse(manager.AddToDB)
            self.assertIsNone(manager.ActiveSketch)
            if error in ("readonly", "unsupported", "occupied"):
                manager.InsertSketch.assert_not_called()
                registry.register_sketch.assert_not_called()
                self.assertFalse(result["modification_may_have_happened"])
                return
            registry.register_sketch.assert_called_once_with(registry.resolve.return_value, native.features[-1])
            self.assertTrue(result["modification_may_have_happened"])
            if error in ("lease", "foreign"):
                self.assertEqual(f.manager.AddRelation.call_count, int(error == "lease"))
                self.assertEqual(result["sketch_id"], SKETCH)
            if error is None:
                self.assertEqual(result, receipt(CREATE))
                registry.resolve_sketch.return_value = native.features[-1]
                self.assertEqual(issue(INSPECT, dict(sketch_id=SKETCH), document_id=CTX["document_id"]),
                                 receipt(INSPECT))
                self.assertFalse(issue(CREATE, PARAMS, **CTX)["modification_may_have_happened"])
                native.IsOpenedReadOnly = True
                native.GetSaveFlag = False
                native.GetPathName = "file.SLDPRT"
                registry.describe.return_value = doc(reader=True)
                self.assertEqual(issue(INSPECT, dict(sketch_id="s-222222"), document_id="d-222222"),
                                 receipt(INSPECT, reader=True))
                f.relations[0].Suppressed = True
                self.assertFalse(issue(INSPECT, dict(sketch_id="s-222222"), document_id="d-222222")["ok"])
                self.assertEqual(f.manager.AddRelation.call_count, 2)

    def test_public_scenario(self):
        parser = cli.build_parser()
        labels = []

        def issue(label, name, params, **context):
            reader = label.endswith("-reader")
            expected = dict(document_id=doc(reader)["document_id"], expected_update_stamp=0)
            if name == CREATE:
                labels.append(label)
                self.assertEqual(params, PARAMS)
                expected.update(lease_id=CTX["lease_id"])
            else:
                self.assertEqual((name, params), (INSPECT, dict(sketch_id=receipt(name, reader)["sketch_id"])))
            self.assertEqual(context, expected)
            return receipt(name, reader)

        def command(label, *args, expected=0):
            name, params, _, document, stamp, lease = cli._typed_operation(parser.parse_args([*args, "--json"]))
            reader = document == "d-222222"
            state = doc(reader)
            if name in (CREATE, INSPECT):
                if expected:
                    if stamp == 1:
                        return dict(error=dict(type="DocumentUpdateConflict"))
                    return dict(error=dict(type="ValueError", message="blank unsaved part"))
                context = dict(document_id=document, expected_update_stamp=stamp)
                if lease is not None:
                    context.update(lease_id=lease)
                return issue(label, name, params, **context)
            if name == "document.lease.acquire":
                return dict(lease=dict(document_id=document, session_id="agent", lease_id=CTX["lease_id"]))
            if name == "document.save-as":
                Path(args[2]).write_bytes(bytes(1024))
                return dict(api_saved=True, save_errors=0, save_warnings=0,
                            document=dict(state, path=args[2], modified=False))
            if name == "document.open":
                return dict(api_errors=0, api_warnings=0, document=dict(doc(True), path=args[2]),
                            open_mode=dict(actual_read_only=True, actual="resolved", view_only=False,
                                           matches_request=True))
            return dict(count=0, closed=True, document=state,
                        sketches=[dict(sketch_id=receipt(INSPECT, reader)["sketch_id"], absorbed=False)])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = gate.run(NS(cli=command, sdk=issue, mcp=issue, session="agent"), root)
            self.assertEqual([item["route"] for item in report["cases"]], ["cli", "sdk", "mcp"])
            stage, steps = planned("constraints")
            self.assertEqual(set(labels), {name for name, method in steps})
            trace = []
            for i, (label, method) in enumerate(steps):
                (root / (label + ".json")).write_text(json.dumps(dict(request_id=label)))
                trace.extend(json.dumps(dict(event="swcli.native-call", request_id=label, stage=stage,
                                             call=method, sequence=i, worker_pid=42, phase=phase))
                             for phase in ("begin", "end"))
            log = root / "daemon.stderr"
            log.write_text("\n".join(trace))
            self.assertEqual(verify_edits(root, "constraints")["calls"], 12)
            log.write_text("\n".join(trace + trace[-2:]))
            with self.assertRaises(RuntimeError):
                verify_edits(root, "constraints")
