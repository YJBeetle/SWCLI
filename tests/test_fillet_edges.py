"""Uniform edge-set fillet public contract and native transaction controls."""
from contextlib import ExitStack
from copy import deepcopy
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli import PROTOCOL_VERSION, fillet_edges as c
from swcli.cli import build_parser, _typed_operation
from swcli.hosts import windows_fillet_edges as host, windows_fillet_radius_edit as radius
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk._generated import FeatureOperations
from test_fillet_radius_edit import Data, CONTEXT


SOURCE = dict(fillet="Zg==", edges=["YQ==", "Yg=="], radius_mm=2, tangent_propagation=False)
EDIT = dict(mode="edit", feature_id="f-abc123", expected=SOURCE, add_entity_ids=["e-abc123"],
            remove_references=["YQ=="], radius_mm=.65, tangent_propagation=True)
CREATE = dict(mode="create", radius_mm=.65, tangent_propagation=False,
              add_entity_ids=["e-abc123", "e-def123", "e-ghi123"])
INSPECT = dict(mode="inspect", feature_id="f-abc123")
TARGET = dict(SOURCE, edges=["Yg==", "Yw=="], radius_mm=.65, tangent_propagation=True)


def result():
    return dict(action=c.OP, requested=deepcopy(EDIT), feature_id=EDIT["feature_id"], ok=True,
                mutation={key: not key.startswith(("selection_attempted", "creation_")) for key in c.FLAGS},
                before=deepcopy(SOURCE), after=deepcopy(TARGET), before_volume_mm3=122, after_volume_mm3=123,
                cleanup_errors=[], rebuilt=True, rollback_restored=True, native_acceptance=False, session_id="edges",
                document=dict(document_id=CONTEXT["document_id"], title="Part", path="", type=1,
                              update_stamp=18, active=True, current=True, modified=True))


class Contract(unittest.TestCase):
    def test_three_routes(self):
        for params, args in (
            (CREATE, ["create", "--radius-mm", ".65", "--no-tangent-propagation", "--add-edge", "e-abc123",
                      "--add-edge", "e-def123", "--add-edge", "e-ghi123"]),
            (INSPECT, ["inspect", "--feature-id", "f-abc123"]),
            (EDIT, ["edit", "--feature-id", "f-abc123", "--radius-mm", ".65", "--tangent-propagation",
                    "--add-edge", "e-abc123", "--remove-reference", "YQ==", "--expected", json.dumps(SOURCE)]),
        ):
            validate_operation_request(c.OP, params, **CONTEXT)
            parsed = build_parser().parse_args(["feature", "fillet-edges", *args, "--json",
                "--document", CONTEXT["document_id"], "--lease", CONTEXT["lease_id"], "--if-update-stamp", "12"])
            self.assertEqual(_typed_operation(parsed), (c.OP, params, True, CONTEXT["document_id"], 12, CONTEXT["lease_id"]))
            client = Mock()
            FeatureOperations(client).fillet_edges(**params, **CONTEXT)
            client._execute.assert_called_once_with(c.OP, params, request_id=None, **CONTEXT)
            stale = dict(api_version=PROTOCOL_VERSION, request_id="test", success=False, duration_ms=0,
                         error=dict(code="DocumentUpdateConflict", message="stale"))
            with patch("swcli.mcp.call_daemon", return_value=stale) as call:
                self.assertEqual(DaemonBridge(session_id="edges").call("execute", dict(
                    operation=c.OP, parameters=params, request_id="test", **CONTEXT)), stale)
                self.assertEqual(call.call_args.args, (c.OP, params))

    def test_invalid_inputs(self):
        for bad in (dict(EDIT, expected=None), dict(INSPECT, radius_mm=1), dict(CREATE, feature_id="f-abc123"),
                    dict(EDIT, remove_references=["Yw=="]), dict(CREATE, add_entity_ids=["e-abc123"]*2),
                    dict(EDIT, expected=dict(SOURCE, edges=["YQ==", "YR=="])),
                    dict(EDIT, expected=dict(SOURCE, edges=[SOURCE["fillet"]])),
                    dict(INSPECT, mode="edit", expected=SOURCE),
                    dict(INSPECT, mode="edit", expected=SOURCE, remove_references=SOURCE["edges"]),
                    dict(CREATE, tangent_propagation=0), dict(EDIT, radius_mm=float("inf")),
                    dict(CREATE, add_entity_ids=["e-%06d" % i for i in range(65)])):
            with self.subTest(params=bad), self.assertRaises(ValueError):
                validate_operation_request(c.OP, bad, **CONTEXT)
        for field in CONTEXT:
            with self.assertRaises(ValueError):
                validate_operation_request(c.OP, CREATE, **dict(CONTEXT, **{field: None}))

    def test_reply(self):
        request = dict(parameters=EDIT, request_id="test", session_id="edges", **CONTEXT)
        response = dict(api_version=PROTOCOL_VERSION, request_id="test", success=True, result=result(), duration_ms=0)
        c.validate_reply(c.OP, response, request)
        for path, value in ((("requested", "add_entity_ids"), ["e-def456"]), (("after", "edges"), SOURCE["edges"]),
                            (("after", "radius_mm"), 2), (("after", "tangent_propagation"), False),
                            (("mutation", "committed"), False), (("document", "update_stamp"), 12),
                            (("document", "document_id"), "d-def456"), (("before", "radius_mm"), 1)):
            changed = deepcopy(response)
            changed["result"][path[0]][path[1]] = value
            with self.subTest(path=path), self.assertRaises((OperationResultInvalid, ValueError)):
                c.validate_reply(c.OP, changed, request)

    def test_partial_failure(self):
        failure = dict(ok=False, action=c.OP, requested=EDIT, feature_id=EDIT["feature_id"],
                       mutation=dict.fromkeys(c.FLAGS, False), rollback_restored=None, native_acceptance=False,
                       cleanup_errors=[], error=dict(type="AccessError", message="uncertain"))
        validate_operation_result(c.OP, failure)


class EdgeTransaction(unittest.TestCase):
    def setUp(self):
        self.app = NS(IsSame=lambda a, b: int(a is b))
        body = self.body = object()
        faces = (NS(GetBody=body), NS(GetBody=body))
        self.edges = {char: NS(GetBody=body, GetTwoAdjacentFaces2=faces) for char in b"abc"}
        self.ext = object()
        self.doc = NS(Extension=self.ext, SelectionManager=NS(GetSelectedObjectCount2=lambda mark: 0))
        self.data = Data(self.edges[97])
        self.data.Edges = [self.edges[98], self.edges[97]]
        self.data.GetEdgeCount = 2
        self.feature = NS(GetDefinition=lambda: self.data, ModifyDefinition=Mock(return_value=True))
        self.mutation = dict.fromkeys(c.FLAGS, False)
        self.result = dict(mutation=self.mutation, cleanup_errors=[], rollback_restored=True)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        for mod, key, value in ((radius, "_null_dispatch", lambda: None), (host, "_null_dispatch", lambda: None),
                                (host, "_single_body", lambda d: self.body),
                                (host, "resolve_verified_reference", lambda e, raw: self.edges[raw[0]]),
                                (host, "capture_verified_reference", lambda a, e, obj: next(
                                    bytes([k]) for k, v in self.edges.items() if v is obj))):
            self.stack.enter_context(patch.object(mod, key, value))
        self.setter = self.stack.enter_context(patch.object(host, "_put",
            side_effect=lambda d, k, v: setattr(d, k, v)))
        self.guard = Mock()

    def edit(self):
        return host._edit(self.app, self.doc, self.feature, EDIT, ["Yw=="], self.guard, dict(update_stamp=12), self.result)

    def test_commit_and_fresh_edge_read(self):
        self.assertEqual(self.edit(), TARGET)
        self.assertEqual([item.args[1] for item in self.setter.call_args_list],
                         ["Edges", "DefaultRadius", "PropagateToTangentFaces"])
        self.feature.ModifyDefinition.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_not_called()
        self.assertTrue(self.mutation["committed"])
        self.assertEqual(host._read(self.app, self.doc, self.data, "Zg==", TARGET), TARGET)
        self.data.Edges.reverse()
        self.assertEqual(host._read(self.app, self.doc, self.data, "Zg==", TARGET), TARGET)
        self.data.Edges[0] = self.edges[97]
        with self.assertRaisesRegex(Exception, "identity"):
            host._read(self.app, self.doc, self.data, "Zg==", TARGET)

    def test_append_fourth_edge_preserves_three_original_references(self):
        self.edges[100] = NS(GetBody=self.body, GetTwoAdjacentFaces2=self.edges[97].GetTwoAdjacentFaces2)
        self.data.Edges = [self.edges[i] for i in b"cba"]
        self.data.GetEdgeCount = 3
        source = dict(SOURCE, edges=["YQ==", "Yg==", "Yw=="], tangent_propagation=False)
        values = dict(mode="edit", feature_id=EDIT["feature_id"], expected=source, radius_mm=0.17321)
        target = dict(source, edges=["YQ==", "Yg==", "Yw==", "ZA=="], radius_mm=0.17321)

        def put(data, key, value):
            setattr(data, key, value)
            data.GetEdgeCount = len(data.Edges)

        self.setter.side_effect = put
        self.assertEqual(host._edit(self.app, self.doc, self.feature, values, ["ZA=="], self.guard,
                                    dict(update_stamp=12), self.result), target)
        self.assertEqual(self.result["before"], source)
        self.assertEqual([item.args[1] for item in self.setter.call_args_list], ["Edges", "DefaultRadius"])
        self.feature.ModifyDefinition.assert_called_once()
        self.data.Edges.reverse()
        self.assertEqual(host._read(self.app, self.doc, self.data, "Zg==", target), target)
        self.data.Edges[0] = self.edges[97]
        with self.assertRaisesRegex(Exception, "duplicate edge"):
            host._read(self.app, self.doc, self.data, "Zg==", target)

    def test_stale_source_or_unsupported_modes_release_before_set(self):
        for key, value in (("GetEdgeCount", True), ("PropagateToTangentFaces", True), ("Type", 1),
                           ("EnablePartialEdgeParameters", True), ("Edges", [self.edges[98]]*2)):
            with self.subTest(key=key), patch.object(self.data, key, value), self.assertRaises(Exception):
                self.edit()
        self.assertEqual(self.data.ReleaseSelectionAccess.call_count, 5)
        self.setter.assert_not_called()
        self.feature.ModifyDefinition.assert_not_called()

    def test_aliased_addition(self):
        self.edges[99] = self.edges[97]
        with self.assertRaisesRegex(Exception, "duplicate"):
            self.edit()
        self.setter.assert_not_called()

    def test_foreign_body(self):
        self.edges[99].GetBody = object()
        with self.assertRaisesRegex(Exception, "foreign"):
            self.edit()
        self.setter.assert_not_called()

    def test_context_drift_before_first_setter(self):
        self.guard.side_effect = [None, None, RuntimeError("changed")]
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.edit()
        self.setter.assert_not_called()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_uncertain_commit_never_retries_or_releases(self):
        self.feature.ModifyDefinition.return_value = False
        with self.assertRaisesRegex(Exception, "uncertain"):
            self.edit()
        self.feature.ModifyDefinition.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_not_called()
        self.assertIsNone(self.result["rollback_restored"])

    def test_primary_retained_with_cleanup_failure(self):
        self.setter.side_effect = RuntimeError("primary")
        self.data.ReleaseSelectionAccess.side_effect = RuntimeError("secondary")
        with self.assertRaisesRegex(RuntimeError, "primary"):
            self.edit()
        self.assertEqual(self.result["cleanup_errors"], [dict(stage="ReleaseSelectionAccess", error="secondary")])
        self.feature.ModifyDefinition.assert_not_called()


class WorkspaceProcedure(unittest.TestCase):
    def test_generated_sdk_requests_and_reader_integrity(self):
        import math
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from scripts.ci import verify_fillet_130 as gate
        from swcli.sdk.runtime import Response

        with TemporaryDirectory() as temp:
            base = Path(temp)
            path = base / "fillet-130.SLDPRT"
            doc = dict(document_id=CONTEXT["document_id"], active=True, type=1, update_stamp=12, modified=False)
            definition = dict(SOURCE, edges=["YQ==", "Yg==", "Yw=="], radius_mm=1.15)
            edited = dict(TARGET, edges=["Yg==", "Yw==", "ZA=="])
            receipts, calls = [], []
            corners = gate.CORNERS
            radii = [1.15, .65, .65]

            def dispatch(envelope):
                op = envelope["operation"]
                calls.append(op)
                params = envelope["parameters"]
                payload = dict(ok=True, document=dict(doc))
                if op == "document.list":
                    payload["count"] = 0
                elif op == "document.lease.acquire":
                    payload["lease"] = dict(lease_id=CONTEXT["lease_id"])
                elif op == "sketch.rectangle":
                    payload["sketch"] = dict(sketch_id="s-abc123")
                elif op == "entity.list":
                    if params["kind"] == "edge":
                        rows = [dict(curve_kind="line", entity_id="e-%06d" % i,
                                parameter_data=dict(start_point_mm=[18, *yz], end_point_mm=[-18, *yz]))
                                for i, yz in enumerate(corners)]
                    else:
                        r = radii.pop(0)
                        rows = [dict(surface_kind="plane")]*6 + [
                            dict(surface_kind="cylinder", surface_geometry=dict(cylinder=dict(
                                axis_direction=[1, 0, 0], radius_mm=r,
                                axis_point_mm=[0, math.copysign(13-r, y), r if not z else 12-r])))
                            for y, z in (corners[:3] if r == 1.15 else corners[1:])]
                    payload["entities"] = rows
                elif op == c.OP:
                    after = definition if params["mode"] == "create" else edited
                    r = after["radius_mm"]
                    payload.update(after=after, feature_id=EDIT["feature_id"],
                                   after_volume_mm3=36*(312 - 3*(1-math.pi/4)*r*r))
                elif op == "document.save-as":
                    path.write_bytes(b"part")
                    payload["document"]["path"] = str(path)
                    payload.update(api_saved=True, save_errors=0, save_warnings=0)
                elif op == "document.close":
                    payload["closed"] = True
                elif op == "document.open":
                    payload["document"]["path"] = str(path)
                    payload["open_mode"] = dict(actual="resolved", actual_read_only=True, view_only=False)
                elif op == "feature.list":
                    payload["features"] = [dict(feature_id=EDIT["feature_id"])]
                return Response(dict(request_id=envelope["request_id"], success=True, result=payload))

            def record(**kwargs):
                receipts.append(kwargs)

            with patch.object(gate.Client, "_dispatch", side_effect=dispatch):
                saved = gate.run("write", "127.0.0.1:12345", base, record)
                self.assertEqual(gate.run("read", "127.0.0.1:12345", base, record), saved)
                self.assertEqual(calls.count(c.OP), 3)
                self.assertEqual(calls.count("document.save-as"), 1)
                before = len(calls)
                path.write_bytes(b"changed")
                with self.assertRaisesRegex(RuntimeError, "SHA"):
                    gate.run("read", "127.0.0.1:12345", base, record)
                self.assertEqual(len(calls), before)
            self.assertEqual(sum("response" in rec for rec in receipts), len(calls))

    def test_gate_stops_on_first_error(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from scripts.ci import verify_fillet_130 as gate
        with TemporaryDirectory() as temp, patch.object(gate.Client, "_dispatch", side_effect=RuntimeError("first")) as dispatch:
            with self.assertRaisesRegex(RuntimeError, "first"):
                gate.run("write", "127.0.0.1:12345", Path(temp), Mock())
            dispatch.assert_called_once()


class Dispatch(unittest.TestCase):
    def setUp(self):
        from swcli.daemon.documents import DocumentEntry
        from swcli.daemon.operations import execute_operation
        from swcli.daemon import fillet_edges as wiring
        from swcli.hosts import windows_paired_fillet as pair

        self.stamp = 12
        self.selected = []
        self.tree = []
        self.selection = NS(GetSelectedObjectCount2=lambda mark: len(self.selected),
                            GetSelectedObjectMark=lambda i: 1, GetSelectedObjectType3=lambda i, m: 1,
                            GetSelectedObject6=lambda i, m: self.selected[i-1], CreateSelectData=NS())
        body = object()
        self.edges = [NS(GetBody=body, GetTwoAdjacentFaces2=[NS(GetBody=body), NS(GetBody=body)])
                      for _ in range(3)]
        for edge in self.edges:
            edge.Select4 = Mock(side_effect=lambda append, data, e=edge: self.selected.append(e) or True)
        data = Data(self.edges[0])
        self.data = data
        data.Initialize = lambda kind: True
        data.Edges, data.GetEdgeCount = self.edges[::-1], 3
        data.AccessSelections.side_effect = self.advance
        data.ReleaseSelectionAccess.side_effect = self.advance
        self.feature = NS(GetTypeName2="Fillet", GetDefinition=data)
        self.create = Mock(side_effect=self.create_feature)
        self.doc = NS(GetType=1, GetConfigurationCount=1, GetConfigurationNames=["Default"], GetSaveFlag=False,
                      IsOpenedReadOnly=False, IsOpenedViewOnly=False, GetUpdateStamp=lambda: self.stamp,
                      SketchManager=NS(ActiveSketch=None), ConfigurationManager=NS(ActiveConfiguration=NS(Name="Default")),
                      Extension=object(), SelectionManager=self.selection, FeatureManager=NS(
                          CreateDefinition=lambda kind: data, CreateFeature=self.create),
                      ClearSelection2=Mock(side_effect=lambda _: self.selected.clear()), EditRebuild3=True)
        self.app = NS(IsSame=lambda a, b: int(a is b), ActiveDoc=self.doc)
        self.entry = DocumentEntry(CONTEXT["document_id"], self.doc)
        self.entry.entities = Mock()
        bindings = {token: host.EdgeBinding(edge, body, bytes([i]))
                    for i, (token, edge) in enumerate(zip(CREATE["add_entity_ids"], self.edges))}
        self.entry.entities.resolve.side_effect = lambda token, **kw: NS(binding=bindings[token])
        self.registry = Mock()
        self.registry.resolve.return_value = self.entry
        self.registry.resolve_feature.return_value = self.feature
        self.registry.register_feature.return_value = EDIT["feature_id"]
        self.registry.describe.side_effect = lambda *a, **kw: dict(result()["document"], update_stamp=self.stamp,
                                                                    modified=self.doc.GetSaveFlag)
        self.registry.require_lease.return_value = CONTEXT["lease_id"]
        self.execute = lambda args, stamp=12: execute_operation(
            self.app, c.OP, args, documents=self.registry, session_id="edges",
            **dict(CONTEXT, expected_update_stamp=stamp))
        stack = ExitStack()
        self.addCleanup(stack.close)
        refs = {b.reference: b.edge for b in bindings.values()}
        refs[b"f"] = self.feature
        for mod, key, value in (
                (pair, "_running_command", lambda a: {"ui_active": False}),
                (host, "supported_host", lambda a: True), (host, "diagnose", Mock()),
                (host, "_single_body", lambda d: body), (host, "_list_features", lambda a, d: self.tree),
                (host, "_volume", lambda doc, stage: 123), (radius, "_null_dispatch", lambda: None),
                (host, "observe_part_edges_with_handles", lambda a, d: (dict(ok=True, edge_count=3), list(bindings.values()))),
                (host, "capture_verified_reference", lambda a, e, obj: next(k for k, v in refs.items() if v is obj)),
                (host, "resolve_verified_reference", lambda e, ref: refs[ref])):
            stack.enter_context(patch.object(mod, key, value))
        self.assertIs(wiring.host, host)

    def advance(self, *args):
        self.stamp += 1
        return True

    def create_feature(self, data):
        self.advance()
        self.doc.GetSaveFlag = True
        self.tree.append(self.feature)
        return self.feature

    def test_created_then_inspected_in_reverse_native_order(self):
        created = self.execute(CREATE)
        self.assertTrue(created["ok"], created)
        validate_operation_result(c.OP, created)
        self.assertEqual(created["after"]["edges"], ["AA==", "AQ==", "Ag=="])
        self.assertEqual(created["document"]["update_stamp"], 15)
        self.doc.IsOpenedReadOnly = True
        self.doc.GetSaveFlag = False
        read = self.execute(dict(INSPECT, expected=created["after"]), 15)
        self.assertTrue(read["ok"], read)
        validate_operation_result(c.OP, read)
        self.assertEqual(read["after"], created["after"])
        self.assertEqual(read["document"]["update_stamp"], 17)
        self.assertEqual(self.entry.entities.retire_scope.call_count, 2)
        self.assertEqual(self.data.ReleaseSelectionAccess.call_count, 2)
        self.create.assert_called_once()

    def test_foreign_selection_preserved(self):
        self.selected.append(object())
        reply = self.execute(CREATE)
        self.assertFalse(reply["ok"])
        self.assertFalse(reply["mutation"]["may_have_changed"])
        self.doc.ClearSelection2.assert_not_called()
        self.create.assert_not_called()

    def test_expired_lease_during_selection(self):
        self.registry.require_lease.side_effect = [True, True, True, None]
        reply = self.execute(CREATE)
        self.assertFalse(reply["ok"])
        self.assertTrue(reply["mutation"]["selection_attempted"])
        self.assertFalse(reply["mutation"]["creation_attempted"])
        self.doc.ClearSelection2.assert_called_once()
        self.assertEqual(self.selected, [])
        self.create.assert_not_called()

    def test_creation_uncertain(self):
        self.create.side_effect = RuntimeError("unexpected failure")
        reply = self.execute(CREATE)
        validate_operation_result(c.OP, reply)
        self.assertFalse(reply["ok"])
        self.assertTrue(reply["mutation"]["creation_attempted"])
        self.assertFalse(reply["mutation"]["creation_returned"])
        self.assertEqual(reply["error"]["message"], "unexpected failure")
        self.entry.entities.retire_scope.assert_called_once()
        self.create.assert_called_once()


    def test_edit_releases_only_the_modified_feature_before_rebuild(self):
        from io import StringIO
        import os
        from swcli.hosts.native_trace import trace_native_request

        created = self.execute(CREATE)
        self.assertTrue(created["ok"], created)
        self.doc.ClearSelection2.reset_mock()
        self.selection.GetSelectedObjectCount2 = lambda mark: len(self.selected) if mark in (-1, 0) else 0
        self.selection.GetSelectedObjectType3 = lambda i, m: 22
        self.selection.GetSelectedObjectMark = lambda i: 0
        self.doc.EditRebuild3 = Mock(spec=[], side_effect=lambda: not self.selected)

        def commit(*args):
            self.stamp += 4
            self.selected.append(self.feature)
            return True

        self.feature.ModifyDefinition = Mock(side_effect=commit)
        edit = dict(INSPECT, mode="edit", expected=created["after"], radius_mm=1.35)
        log = StringIO()
        with patch.object(host, "_null_dispatch", return_value=None), patch.object(
                host, "_put", side_effect=lambda d, k, v: setattr(d, k, v)), patch.object(
                host, "_deselect_first", side_effect=lambda manager: self.selected.clear() or 1) as deselect, patch.dict(
                os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), patch("sys.stderr", log), trace_native_request("edit", c.OP):
            reply = self.execute(edit, 15)
        self.assertTrue(reply["ok"], reply)
        validate_operation_result(c.OP, reply)
        self.assertTrue(reply["mutation"]["committed"])
        self.assertEqual(reply["after"]["radius_mm"], 1.35)
        self.assertEqual(reply["document"]["update_stamp"], 22)
        self.feature.ModifyDefinition.assert_called_once()
        self.doc.EditRebuild3.assert_called_once()
        self.doc.ClearSelection2.assert_not_called()
        deselect.assert_called_once_with(self.selection)
        rows = [json.loads(line) for line in log.getvalue().splitlines()]
        events = [(item["call"], item.get("value")) for item in rows if item["phase"] == "end"
                  and item["stage"] == "fillet-commit-selection"]
        self.assertEqual(events.count(("IsSame", 1)), 8)
        self.assertEqual(events[-2:], [("DeSelect2", 1), ("GetSelectedObjectCount2", 0)])


class CommitSelection(unittest.TestCase):
    def setUp(self):
        self.feature = object()
        self.selected = [self.feature]
        self.app = NS(IsSame=lambda a, b: int(a is b))
        self.manager = NS(GetSelectedObjectCount2=lambda mark: len(self.selected) if mark in (-1, 0) else 0,
                          GetSelectedObjectType3=lambda i, m: 22, GetSelectedObjectMark=lambda i: 0,
                          GetSelectedObject6=lambda i, m: self.selected[i-1])
        self.doc = NS(SelectionManager=self.manager, ClearSelection2=Mock())
        self.guard, self.confirm = Mock(), Mock()
        patcher = patch.object(host, "_deselect_first", side_effect=lambda m: self.selected.clear() or -1)
        self.deselect = patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.doc.ClearSelection2.assert_not_called)

    def finish(self):
        host._finish_commit_selection(self.app, self.doc, self.feature, self.guard, self.confirm)

    def test_empty_noop(self):
        self.selected.clear()
        self.finish()
        self.deselect.assert_not_called()

    def test_extra_or_foreign_selection_never_cleared(self):
        for selection in ([self.feature, object()], [object()]):
            self.selected = selection
            with self.assertRaises(Exception):
                self.finish()
        self.deselect.assert_not_called()

    def test_metadata_mismatch_never_cleared(self):
        for key, value in (("GetSelectedObjectCount2", lambda mark: True),
                           ("GetSelectedObjectCount2", lambda mark: 1),
                           ("GetSelectedObjectType3", lambda *a: 1),
                           ("GetSelectedObjectMark", lambda i: False),
                           ("GetSelectedObjectMark", lambda i: 1),
                           ("GetSelectedObject6", lambda i, mark: self.feature if mark == -1 else object())):
            with self.subTest(key=key), patch.object(self.manager, key, value), self.assertRaises(Exception):
                self.finish()
        self.deselect.assert_not_called()

    def test_asymmetric_and_unknown_identity_never_cleared(self):
        for status in (0, 2, True, None):
            self.app.IsSame = Mock(side_effect=[1, status])
            with self.subTest(status=status), self.assertRaisesRegex(Exception, "identity"):
                self.finish()
        self.deselect.assert_not_called()

    def test_same_size_replacement_during_guard(self):
        self.guard.side_effect = lambda: self.selected.__setitem__(0, object())
        with self.assertRaisesRegex(Exception, "identity"):
            self.finish()
        self.deselect.assert_not_called()

    def test_lost_identity_or_context(self):
        for fn in (self.confirm, self.guard):
            fn.side_effect = RuntimeError("changed")
            with self.assertRaisesRegex(RuntimeError, "changed"):
                self.finish()
            fn.side_effect = None
        self.deselect.assert_not_called()

    def test_ambiguous_deselection_never_retried(self):
        for status in (0, True, 1, None):
            self.deselect.reset_mock()
            self.deselect.side_effect = lambda m: status
            with self.subTest(status=status), self.assertRaisesRegex(Exception, "returned|remains"):
                self.finish()
            self.deselect.assert_called_once_with(self.manager)


class TangentGate(unittest.TestCase):
    def test_single_seed_needs_four_verified_cylinders_and_volume(self):
        import math
        from scripts.ci.verify_fillet_130 import chain_geometry, chain_seed

        line = dict(entity_id="e-abc123", curve_kind="line",
                    parameter_data=dict(start_point_mm=[18, 13, 10.85], end_point_mm=[18, 13, 1.15]))
        self.assertEqual(chain_seed([line]), "e-abc123")
        with self.assertRaises(RuntimeError):
            chain_seed([line, line])

        def cylinder(axis, point):
            return dict(surface_kind="cylinder", surface_geometry=dict(cylinder=dict(
                axis_direction=axis, axis_point_mm=point, radius_mm=.65)))

        faces = [cylinder([0, -1, 0], [17.35, 0, .65]), cylinder([0, 1, 0], [17.35, 0, 11.35]),
                 cylinder([0, 0, 1], [17.35, -12.35, 0]), cylinder([0, 0, -1], [17.35, 12.35, 0])]
        # Integrate the rounded cross-section independently in angular coordinates.
        n = 2000
        step = math.pi/(2*n)
        area = lambda d: (26-2*d)*(12-2*d) - (4-math.pi)*(1.15-d)**2
        volume = area(0)*(36-.65)
        for i in range(n):
            angle = (i+.5)*step
            volume += area(.65*(1-math.cos(angle))) * .65*math.cos(angle)*step
        measured = dict(after=dict(edges=["YQ=="], tangent_propagation=True), after_volume_mm3=volume)
        chain_geometry(measured, faces)
        for wrong in (faces[:-1], faces[:-1]+faces[:1]):
            with self.assertRaises(RuntimeError):
                chain_geometry(measured, wrong)
        with self.assertRaisesRegex(RuntimeError, "volume"):
            chain_geometry(dict(measured, after_volume_mm3=area(0)*36), faces)
