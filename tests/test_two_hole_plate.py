"""Public plate contracts and offline checks of the installed Windows scenario."""
from contextlib import redirect_stderr
import io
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
from swcli.hosts import windows_two_hole_plate as adapter
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from swcli.two_hole_plate import OPERATION as OP, parameters
from test_multi_loop_native import faces, metrics, profile
from test_windows_sketches import Document

with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from gate_support import public_plate as gate
    from gate_support.public_next_trace import planned, verify_edits


CTX = dict(document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd34ef56")


def document():
    return dict(type=1, title="Part1", path="", document_id=CTX["document_id"], current=True,
                modified=True, update_stamp=0, active=True)


def receipt():
    return dict(ok=True, action=OP, sketch_id="s-111111", feature_id="f-111111", dimensions=parameters(),
                closed_contours=3, topology_verified=True, metrics=metrics(), rebuilt=True, update_stamp=0,
                modification_may_have_happened=True, document=document(), session_id="agent")


class PlateTests(unittest.TestCase):
    def test_strict_request_and_real_sdk_mcp_transport(self):
        self.assertEqual(validate_operation_request(OP, parameters(), **CTX), gate.request())
        for key, invalid in (("document_id", "active"), ("expected_update_stamp", True), ("lease_id", None)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_operation_request(OP, parameters(), **{**CTX, key: invalid})
        for mutate in (lambda p: p.update(plane="top"), lambda p: p.update(depth_mm=51),
                       lambda p: p.update(reverse=True), lambda p: p["lower_left_mm"].update(x=-11),
                       lambda p: p["holes"].reverse(), lambda p: p["holes"][0].update(radius_mm=True),
                       lambda p: p["holes"][0]["center_mm"].update(x=9), lambda p: p["holes"].pop()):
            params = parameters()
            mutate(params)
            with self.subTest(params=params), self.assertRaises(ValueError):
                validate_operation_request(OP, params, **CTX)
        envelope = dict(api_version="swcli/v1", success=True, duration_ms=12,
                        request_id="plate-1", result=receipt())
        with mock.patch("swcli.sdk.client.call_daemon", return_value=envelope) as sdk:
            result = Client(session_id="agent").feature.two_hole_plate(
                **parameters(), **CTX, request_id="plate-1")
            self.assertEqual(result.result, receipt())
        with mock.patch("swcli.mcp.call_daemon", return_value=envelope) as mcp:
            self.assertEqual(DaemonBridge(session_id="agent").call(
                "execute", dict(operation=OP, parameters=parameters(), **CTX, request_id="plate-1")), envelope)
        for wire in (sdk, mcp):
            wire.assert_called_once()
            self.assertEqual(wire.call_args.args, (OP, parameters()))
            for key, value in dict(session_id="agent", **CTX).items():
                self.assertEqual(wire.call_args.kwargs[key], value)

    def test_cli_refuses_duplicate_coordinate_before_transport(self):
        with redirect_stderr(io.StringIO()), mock.patch("swcli.cli.call_daemon") as transport, \
             self.assertRaises(SystemExit):
            cli.main(["feature", "two-hole-plate", "--plane", "front", "--depth-mm", "10",
                      "--lower-left-mm", '{"x":1,"x":-10,"y":-5}', "--upper-right-mm", '{"x":10,"y":5}',
                      "--holes", json.dumps(parameters()["holes"]), "--document", CTX["document_id"],
                      "--if-update-stamp", "0", "--lease", CTX["lease_id"]])
        transport.assert_not_called()

    def test_proof_and_context(self):
        validate_operation_result(OP, receipt())
        for mutate in (lambda r: r.pop("sketch_id"), lambda r: r.pop("feature_id"),
                       lambda r: r["metrics"]["centroid_mm"].update(x=0), lambda r: r.update(closed_contours=2),
                       lambda r: r.update(topology_verified=False), lambda r: r["dimensions"].update(depth_mm=20),
                       lambda r: r["document"].update(active=False), lambda r: r.update(update_stamp=1)):
            result = receipt()
            mutate(result)
            with self.subTest(mutate=mutate), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, result)

    def test_worker_guards_and_exact_partial_handles(self):
        for error in (None, "unsupported", "readonly", "saved", "occupied", "lease", "circle", "preboss",
                      "extrude", "identity", "volume", "register"):
            with self.subTest(error=error):
                self.worker(error)

    def worker(self, error):
        doc = Document()
        doc.IsOpenedReadOnly = error == "readonly"
        doc.IsOpenedViewOnly = doc.IsWeldment = False
        doc.GetConfigurationCount = 1
        doc.Extension = NS(HasDesignTable=False, NeedsRebuild2=0)
        doc.SelectionManager = NS(GetSelectedObjectCount2=lambda mark: 0)
        doc.GetPathName = "old.SLDPRT" if error == "saved" else ""
        doc.GetBodies2 = lambda kind, visible: [object()] if error == "occupied" else []
        doc.ConfigurationManager = NS(ActiveConfiguration=NS(Name="Default"))
        doc.GetUpdateStamp = 0
        manager = doc.SketchManager
        manager.CreateLine = mock.Mock()
        manager.CreateCircleByRadius = mock.Mock(return_value=None if error == "circle" else object())
        manager.on_close = lambda: vars(manager.ActiveSketch).update(vars(profile()))
        app = NS(ActiveDoc=doc, IsSame=lambda x, y: int(x is y), RevisionNumber="33.5.0")
        registry = mock.Mock()
        registry.resolve.return_value = NS(document=doc)
        registry.describe.return_value = document()
        registry.register_sketch.return_value = "s-111111"
        registry.register_feature.return_value = "f-111111"
        if error == "register":
            registry.register_sketch.side_effect = RuntimeError("lost handle")
        if error in ("lease", "preboss"):
            registry.require_lease.side_effect = [{}] * (3 if error == "lease" else 4) + [DocumentLeaseNotFound("lost")]
        boss = object()
        data = metrics()
        if error == "volume":
            data["volume_mm3"] += 1
        rows = faces()
        handles = [NS(face=NS(GetLoopCount=row.pop("loop_count", None))) for row in rows]
        built = dict(ok=True, rebuilt=True, diagnostics=dict(truncated=False))
        if error == "extrude":
            built.update(ok=False, error=dict(type="ExtrusionFailed", message="native failed"))
        with mock.patch.multiple(adapter, _native_windows=lambda: error != "unsupported",
            _running_command=lambda app: dict(ui_active=False),
            extrude_sketch_windows_with_handle=mock.Mock(return_value=(built, boss)),
            _owned_profile=lambda *a: (object() if error == "identity" else doc.features[-1], [], profile()),
            measure_part_windows=lambda **kw: dict(ok=True, metrics=data),
            observe_part_faces_with_handles=lambda *a: (dict(ok=True, faces=rows), handles)):
            with self.assertRaises(operations.DocumentUpdateConflict):
                operations.execute_operation(app, OP, parameters(), session_id="agent", documents=registry,
                                             **{**CTX, "expected_update_stamp": 1})
            manager.InsertSketch.assert_not_called()
            result = operations.execute_operation(app, OP, parameters(), session_id="agent", documents=registry, **CTX)
            validate_operation_result(OP, result)
            self.assertEqual(result["ok"], error is None, result)
            self.assertFalse(manager.AddToDB)
            self.assertIsNone(manager.ActiveSketch)
            if error in ("unsupported", "readonly", "saved", "occupied", "lease"):
                manager.InsertSketch.assert_not_called()
                registry.register_sketch.assert_not_called()
                adapter.extrude_sketch_windows_with_handle.assert_not_called()
                return
            registry.register_sketch.assert_called_once_with(registry.resolve.return_value, doc.features[-1])
            if error in ("circle", "preboss"):
                adapter.extrude_sketch_windows_with_handle.assert_not_called()
                self.assertEqual(result["sketch_id"], "s-111111")
                return
            adapter.extrude_sketch_windows_with_handle.assert_called_once_with(
                app=app, document=doc, sketch_feature=doc.features[-1], depth_mm=parameters()["depth_mm"], reverse=False)
            registry.register_feature.assert_called_once_with(registry.resolve.return_value, boss)
            self.assertEqual(result["feature_id"], "f-111111")
            if error is None:
                self.assertEqual(result, receipt())

    def test_reopened_hole_shift_rejected_even_with_same_face_count_and_areas(self):
        observed = dict(face_count=8, entities=faces())
        gate.verify_faces(observed)
        observed["entities"][-1]["surface_geometry"]["cylinder"]["axis_point_mm"][0] += 0.1
        with self.assertRaisesRegex(RuntimeError, "through-hole wall"):
            gate.verify_faces(observed)

    def test_public_scenario_and_trace(self):
        parser = cli.build_parser()
        owner = dict(name="plate boss", type="Extrusion")
        routes = []

        def issue(label, name, params, **context):
            self.assertEqual((name, params, context), (OP, parameters(), CTX))
            routes.append(label)
            return receipt()

        def command(label, *args, expected=0):
            name, params, _, *context = cli._typed_operation(parser.parse_args([*args, "--json"]))
            reader = "-reader-" in label
            doc = dict(document(), document_id=context[0] or CTX["document_id"], modified=False)
            sketch = dict(sketch_id="s-222222" if reader else "s-111111", owner=owner, absorbed=True)
            if name == OP:
                if expected:
                    self.assertEqual(context[1], 1)
                    return dict(error=dict(type="DocumentUpdateConflict"))
                return issue(label, name, params, **dict(zip(CTX, context)))
            if name == "document.lease.acquire":
                return dict(lease=dict(document_id=doc["document_id"], session_id="agent", lease_id=CTX["lease_id"]))
            if name == "document.save-as":
                Path(args[2]).write_bytes(bytes(1024))
                return dict(api_saved=True, save_errors=0, save_warnings=0, document=dict(doc, path=args[2]))
            if name == "document.open":
                return dict(api_errors=0, api_warnings=0, document=dict(doc, document_id="d-222222", path=args[2]),
                            open_mode=dict(actual_read_only=True, actual="resolved", view_only=False, matches_request=True))
            if name == "entity.list":
                return dict(face_count=8, entities=faces())
            if name == "sketch.inspect":
                from swcli.hosts.windows_sketch_inspection import _segment
                rows = [_segment(s, i) for i, s in enumerate(profile().GetSketchSegments)]
                return dict(document=doc, sketch=sketch, segments=rows, editing=False, geometry_complete=True,
                            segment_count=6, profile_segment_count=6)
            return dict(count=0, closed=True, document=doc, sketches=[sketch], metrics=metrics(),
                        features=[dict(owner, feature_id="f-222222" if reader else "f-111111", kind="boss-extrude")],
                        definition=dict(depth_mm=parameters()["depth_mm"], end_condition=0, reverse_direction=False,
                                        both_directions=False, thin=False),
                        diagnostics=dict(healthy=True, truncated=False), needs_rebuild=0)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = gate.run(NS(cli=command, sdk=issue, mcp=issue, session="agent"), root)
            self.assertEqual([r["route"] for r in result["cases"]], ["cli", "sdk", "mcp"])
            stage, steps = planned("plate")
            self.assertEqual(set(routes), {s[0] for s in steps})
            lines = []
            for index, (label, method) in enumerate(steps):
                (root / (label + ".json")).write_text(json.dumps(dict(request_id=label)))
                for phase in ("begin", "end"):
                    lines.append(json.dumps(dict(kind="swcli.native-call", request_id=label,
                        worker_pid=123, stage=stage, call=method, sequence=index, phase=phase)))
            trace = root / "daemon.stderr"
            trace.write_text("\n".join(lines))
            self.assertEqual(verify_edits(root, "plate")["calls"], 21)
            trace.write_text("\n".join(lines[:-2]))
            with self.assertRaises(RuntimeError):
                verify_edits(root, "plate")
