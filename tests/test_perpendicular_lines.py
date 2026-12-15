"""Synthetic COM fixtures only: no native SOLIDWORKS result is claimed."""
from contextlib import ExitStack
from copy import deepcopy
import json
from types import SimpleNamespace as NS
import unittest
from unittest import mock

from swcli import cli, perpendicular_lines as contract
from swcli.daemon import operations
from swcli.hosts import windows_perpendicular_lines as native
from swcli.hosts import windows_line_constraints as old
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from test_line_constraints_native import Fixture as UnaryFixture
from test_windows_sketches import Document

CREATE, INSPECT = contract.OPERATIONS
CTX = dict(document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd34ef56")
SKETCH = "s-ab12cd"


class Fixture(UnaryFixture):
    def __init__(self):
        super().__init__()
        self.document = d = Document()
        d.IsOpenedReadOnly = d.IsOpenedViewOnly = d.IsWeldment = False
        d.GetPathName = ""
        d.GetSaveFlag = True
        d.GetUpdateStamp = 0
        d.GetConfigurationCount = 1
        d.GetFirstAnnotation2 = None
        d.GetEquationMgr = NS(GetCount=0)
        d.Extension = NS(HasDesignTable=False, NeedsRebuild2=0)
        d.ConfigurationManager = NS(ActiveConfiguration=NS(Name="Default"))
        d.GetBodies2 = lambda *args: []
        d.SelectionManager = NS(GetSelectedObjectCount2=lambda mark: 0)
        self.app.ActiveDoc, self.app.RevisionNumber = d, "33.5.0"
        manager = d.SketchManager
        toggle = manager.toggle
        self.after_enter = lambda: None

        def enter(update):
            toggle(update)
            self.bump()
            if manager.ActiveSketch is not None:
                self.sketch = s = manager.ActiveSketch
                s.segments = self.lines
                s.RelationManager = self.manager
                s.Is3D = s.IsDerived = False
                s.GetAutomaticSolve = True
                s.GetSketchBlockInstanceCount = s.GetSketchPictureCount = s.GetSketchPathCount = 0
                s.GetSketchPoints2 = lambda: [p for line in self.lines
                                             for p in (line.GetStartPoint2, line.GetEndPoint2)]
                s.front = d.features[0]
                d.features[-1].GetOwnerFeature = None
                self.after_enter()
        manager.InsertSketch.side_effect = enter

        def create(*args):
            line = self.line(*args)
            line.GetStartPoint2._oleobj_ = line.GetEndPoint2._oleobj_ = True
            self.bump()
            return line
        manager.CreateLine = mock.Mock(side_effect=create)
        self.manager.AddRelation.side_effect = self.add_binary
        d.EditRebuild3 = mock.Mock(spec=lambda: True, return_value=True)
        self.registry = mock.Mock()
        self.entry = NS(document=d)
        self.registry.resolve.return_value = self.entry
        self.registry.describe.side_effect = lambda *args, **kwargs: self.doc()
        self.registry.register_sketch.return_value = SKETCH
        self.registry.resolve_sketch.side_effect = lambda *args: d.features[-1]

    def bump(self):
        self.document.GetUpdateStamp += 1

    def doc(self):
        d = self.document
        return dict(type=1, title="Part1", path=d.GetPathName, document_id=CTX["document_id"],
                    current=True, active=self.app.ActiveDoc is d, modified=d.GetSaveFlag,
                    update_stamp=d.GetUpdateStamp)

    def add_binary(self, entities, kind):
        a, b = entities
        # Synthetic mathematical solution, NOT a prediction of native solver movement.
        b.GetEndPoint2.X = .0209
        relation = NS(_oleobj_=True, GetRelationType=kind, Suppressed=False, GetEntitiesCount=2,
                      GetEntitiesType=(3, 3), GetEntities=entities, GetDefinitionEntities2=entities)
        self.relations.append(relation)
        self.bump()
        return relation

    def patches(self):
        stack = ExitStack()
        stack.enter_context(mock.patch.multiple(old, _native_windows=lambda: True,
            _running_command=lambda app: dict(ui_active=False),
            _diagnose_features=lambda *args: dict(healthy=True, truncated=False)))
        stack.enter_context(mock.patch.object(native, "_native_amd64", return_value=True))
        stack.enter_context(mock.patch.object(native, "_variant", side_effect=lambda name, group: group))
        # Synthetic references resolve to the same canonical fake object. Native
        # identity behavior is tested separately; this is not CAD evidence.
        stack.enter_context(mock.patch.object(native, "_persist_resolved", side_effect=lambda extension, entity: entity))
        stack.enter_context(mock.patch.object(native, "_sketch_has_plane",
            side_effect=lambda app, sketch, plane, **kwargs: sketch.front is plane))
        return stack

    def issue(self, name=CREATE, params=None, **context):
        context = context or (CTX if name == CREATE else dict(document_id=CTX["document_id"]))
        params = params or (dict(plane="front") if name == CREATE else dict(sketch_id=SKETCH))
        value = operations.execute_operation(self.app, name, params, session_id="g19",
                                            documents=self.registry, **context)
        validate_operation_result(name, value)
        json.dumps(value, allow_nan=False)
        return value


class NativePerpendicularTests(unittest.TestCase):
    def test_actual_adapter_creation_and_read_only_inspect(self):
        f = Fixture()
        with f.patches():
            made = f.issue()
            self.assertTrue(made["ok"], made)
            self.assertEqual((made["relation_type"], made["relation_count"]), (8, 1))
            self.assertFalse(made["native_verified"])
            self.assertEqual(f.manager.AddRelation.call_count, 1)
            self.assertEqual(f.manager.AddRelation.call_args.args[1], 8)
            self.assertEqual(len(f.manager.AddRelation.call_args.args[0]), 2)
            self.assertFalse(f.document.SketchManager.AddToDB)
            self.assertIsNone(f.document.SketchManager.ActiveSketch)
            self.assertEqual(made["cleanup_errors"], [])
            f.document.IsOpenedReadOnly = True
            f.document.GetSaveFlag = False
            f.document.GetPathName = "G19.SLDPRT"
            stamp = f.document.GetUpdateStamp
            value = f.issue(INSPECT)
            self.assertTrue(value["ok"], value)
            self.assertFalse(value["modification_may_have_happened"])
            self.assertEqual(stamp, f.document.GetUpdateStamp)
            self.assertEqual(made["line_b"], value["line_b"])

    def test_fresh_stamp_duplicate_refused_without_native_write(self):
        f = Fixture()
        with f.patches():
            self.assertTrue(f.issue()["ok"])
            before = f.document.GetUpdateStamp
            calls = f.document.SketchManager.InsertSketch.call_count
            result = f.issue(**dict(CTX, expected_update_stamp=before))
            self.assertFalse(result["ok"])
            self.assertFalse(result["modification_may_have_happened"])
            self.assertEqual(f.document.GetUpdateStamp, before)
            self.assertEqual(f.document.SketchManager.InsertSketch.call_count, calls)
            self.assertEqual(f.manager.AddRelation.call_count, 1)

    def test_stale_before_edit(self):
        f = Fixture()
        with f.patches(), self.assertRaises(operations.DocumentUpdateConflict):
            f.issue(**dict(CTX, expected_update_stamp=1))
        f.document.SketchManager.InsertSketch.assert_not_called()

    def test_preflight_guards(self):
        cases = (("IsOpenedReadOnly", True), ("IsOpenedViewOnly", True),
                 ("GetPathName", "foreign.SLDPRT"), ("GetConfigurationCount", 2),
                 ("GetFirstAnnotation2", object()), ("GetEquationMgr", NS(GetCount=1)),
                 ("Extension", NS(HasDesignTable=True, NeedsRebuild2=0)),
                 ("SelectionManager", NS(GetSelectedObjectCount2=lambda mark: 1)))
        for attr, value in cases:
            with self.subTest(attr=attr):
                f = Fixture()
                setattr(f.document, attr, value)
                with f.patches():
                    result = f.issue()
                self.assertFalse(result["ok"], result)
                self.assertFalse(result["modification_may_have_happened"])
                f.document.SketchManager.InsertSketch.assert_not_called()
                f.manager.AddRelation.assert_not_called()

    def test_unknown_platform_version_and_occupied_part_refused(self):
        for change in ("architecture", "platform", "version", "body", "command", "solver-mode"):
            with self.subTest(change=change):
                f = Fixture()
                with f.patches(), ExitStack() as stack:
                    if change == "architecture":
                        stack.enter_context(mock.patch.object(native, "_native_amd64", return_value=False))
                    elif change == "platform":
                        stack.enter_context(mock.patch.object(old, "_native_windows", return_value=False))
                    elif change == "version":
                        f.app.RevisionNumber = "33.4.0"
                    elif change == "body":
                        f.document.GetBodies2 = lambda *args: [object()]
                    elif change == "command":
                        stack.enter_context(mock.patch.object(old, "_running_command", return_value=dict(ui_active=True)))
                    else:
                        f.document.SketchManager.AddToDB = True
                    result = f.issue()
                self.assertFalse(result["modification_may_have_happened"])
                f.manager.AddRelation.assert_not_called()

    def test_seed_census_failures_never_call_relation(self):
        for change in ("3d", "derived", "solve-off", "blocks", "points", "shared", "arc", "construction",
                       "nan", "degenerate", "support", "existing-graph", "bool-count", "overconstrained"):
            with self.subTest(change=change):
                f = Fixture()
                create = f.document.SketchManager.CreateLine.side_effect
                def damaged(*args):
                    obj = create(*args)
                    s = f.sketch
                    if change == "3d": s.Is3D = True
                    if change == "derived": s.IsDerived = True
                    if change == "solve-off": s.GetAutomaticSolve = False
                    if change == "blocks": s.GetSketchBlockInstanceCount = 1
                    if change == "points": s.GetSketchPoints2 = lambda: []
                    if change == "shared": obj.GetStartPoint2.GetID = (0, 0)
                    if change == "arc": obj.GetType = 1
                    if change == "construction": obj.ConstructionGeometry = True
                    if change == "nan": obj.GetEndPoint2.X = float("nan")
                    if change == "degenerate": obj.GetEndPoint2 = obj.GetStartPoint2
                    if change == "support": s.front = object()
                    if change == "existing-graph": f.counts[0] = 1
                    if change == "bool-count": f.counts[0] = False
                    if change == "overconstrained": s.GetConstrainedStatus = 4
                    return obj
                f.document.SketchManager.CreateLine.side_effect = damaged
                with f.patches():
                    result = f.issue()
                self.assertFalse(result["ok"], result)
                f.manager.AddRelation.assert_not_called()
                self.assertTrue(result["modification_may_have_happened"])

    def test_postwrite_failures_are_not_retried_or_claimed_rollback(self):
        for change in ("null", "exception", "unsolved", "status", "kind", "hv", "suppressed", "duplicate",
                       "count", "types", "entities", "definitions", "identity", "returned", "annotation", "rebuild"):
            with self.subTest(change=change):
                f = Fixture()
                def add(entities, kind):
                    r = f.add_binary(entities, kind)
                    if change == "null": return None
                    if change == "exception": raise RuntimeError("first-write-error")
                    if change == "unsolved": entities[1].GetEndPoint2.X = .023
                    if change == "status": f.sketch.GetConstrainedStatus = 7
                    if change == "kind": r.GetRelationType = 7
                    if change == "hv": r.GetRelationType = 4
                    if change == "suppressed": r.Suppressed = True
                    if change == "duplicate": f.relations.append(r)
                    if change == "count": r.GetEntitiesCount = 1
                    if change == "types": r.GetEntitiesType = (2, 3)
                    if change == "entities": r.GetEntities = (entities[0], entities[0])
                    if change == "definitions": r.GetDefinitionEntities2 = None
                    if change == "identity": entities[1].GetID = (90, 0)
                    if change == "returned": return NS(**vars(r))
                    if change == "annotation": f.document.GetFirstAnnotation2 = object()
                    return r
                f.manager.AddRelation.side_effect = add
                if change == "rebuild": f.document.EditRebuild3.return_value = False
                with f.patches():
                    result = f.issue()
                self.assertFalse(result["ok"], result)
                self.assertTrue(result["modification_may_have_happened"])
                f.manager.AddRelation.assert_called_once()
                self.assertIsNotNone(result.get("sketch_id"))

    def test_relation_binding_order_and_endpoint_direction_invariant(self):
        f = Fixture()
        with f.patches():
            self.assertTrue(f.issue()["ok"])
            f.lines.reverse()
            r = f.relations[0]
            r.GetEntities = r.GetEntities[::-1]
            for line in f.lines:
                line.GetStartPoint2, line.GetEndPoint2 = line.GetEndPoint2, line.GetStartPoint2
            self.assertTrue(f.issue(INSPECT)["ok"])
            r.GetDefinitionEntities2 = (r.GetDefinitionEntities2[0], r.GetDefinitionEntities2[0])
            self.assertFalse(f.issue(INSPECT)["ok"])

    def test_wrong_owners_and_equal_coordinates_not_identity(self):
        for change in ("owner", "point-owner", "same-coordinate-object"):
            f = Fixture()
            with self.subTest(change=change), f.patches():
                self.assertTrue(f.issue()["ok"])
                if change == "owner": f.lines[0].GetSketch = object()
                elif change == "point-owner": f.lines[0].GetEndPoint2.GetSketch = object()
                else:
                    a, b = f.relations[0].GetEntities
                    f.relations[0].GetEntities = (NS(**vars(a)), b)
                result = f.issue(INSPECT)
                self.assertFalse(result["ok"])
                if change == "same-coordinate-object":
                    self.assertIn("GetEntities[0] IsSame rejected", str(result))

    def test_registration_and_expired_lease(self):
        for error in ("register", "lease"):
            f = Fixture()
            if error == "register":
                f.registry.register_sketch.side_effect = RuntimeError("registration-error")
            else:
                f.registry.require_lease.side_effect = lambda *args, **kw: None if f.lines else {}
            with self.subTest(error=error), f.patches():
                result = f.issue()
            self.assertFalse(result["ok"])
            self.assertTrue(result["modification_may_have_happened"])
            self.assertLessEqual(f.manager.AddRelation.call_count, 1)

    def test_cleanup_preserves_first_error_and_never_exits_foreign_edit(self):
        f = Fixture()
        def fail(*args):
            f.document.SketchManager.ActiveSketch = object()
            raise RuntimeError("first-native-error")
        f.manager.AddRelation.side_effect = fail
        with f.patches():
            result = f.issue()
        self.assertIn("first-native-error", result["error"]["message"])
        self.assertTrue(result["cleanup_errors"])
        self.assertEqual(f.document.SketchManager.InsertSketch.call_count, 1)
        f.manager.AddRelation.assert_called_once()


    def test_relation_graph_and_read_only_observation_fail_closed(self):
        for change in ("missing", "dangling", "external", "overdefining", "null-array", "shared-point", "extra-point",
                       "dirty-during-read", "stamp-during-read", "configuration-during-read"):
            f = Fixture()
            with self.subTest(change=change), f.patches():
                self.assertTrue(f.issue()["ok"])
                calls = f.manager.AddRelation.call_count
                if change == "missing": f.relations.clear()
                elif change in ("dangling", "external", "overdefining"):
                    f.counts[{"dangling": 1, "external": 3, "overdefining": 2}[change]] = 1
                elif change == "null-array": f.manager.GetRelations = lambda mode: None
                elif change == "shared-point": f.lines[1].GetStartPoint2 = f.lines[0].GetStartPoint2
                elif change == "extra-point":
                    original = f.sketch.GetSketchPoints2
                    f.sketch.GetSketchPoints2 = lambda: original() + [f.lines[0].GetStartPoint2]
                else:
                    original = f.sketch.GetSketchPoints2
                    def mutate():
                        if change == "dirty-during-read": f.document.GetSaveFlag = False
                        elif change == "stamp-during-read": f.bump()
                        else: f.document.ConfigurationManager.ActiveConfiguration.Name = "Other"
                        return original()
                    f.sketch.GetSketchPoints2 = mutate
                result = f.issue(INSPECT)
                self.assertFalse(result["ok"], result)
                self.assertFalse(result["modification_may_have_happened"])
                self.assertEqual(f.manager.AddRelation.call_count, calls)

    def test_rebuild_drift_never_reports_success(self):
        f = Fixture()
        def rebuild():
            # Keep exactly perpendicular, but move both lines: graph alone is insufficient.
            for line in f.lines:
                line.GetStartPoint2.X += .00001
                line.GetEndPoint2.X += .00001
            return True
        f.document.EditRebuild3.side_effect = rebuild
        with f.patches():
            result = f.issue()
        self.assertFalse(result["ok"])
        self.assertIn("drift", result["error"]["message"])
        f.manager.AddRelation.assert_called_once()

    def test_first_error_survives_add_to_db_restore_failure(self):
        f = Fixture()
        f.document.SketchManager.CreateLine.side_effect = RuntimeError("first-create-error")
        def call(stage, label, fn):
            if label == "AddToDB.Restore": raise RuntimeError("restore-error")
            return fn()
        with f.patches(), mock.patch.object(native, "native_call", side_effect=call):
            result = f.issue()
        self.assertFalse(result["ok"])
        self.assertIn("first-create-error", result["error"]["message"])
        self.assertIn("restore-error", str(result["cleanup_errors"]))
        f.manager.AddRelation.assert_not_called()

    def test_active_document_loss_does_not_close_any_edit(self):
        f = Fixture()
        def lost(*args):
            f.app.ActiveDoc = object()
            raise RuntimeError("lost-document")
        f.manager.AddRelation.side_effect = lost
        with f.patches():
            result = f.issue()
        self.assertFalse(result["ok"])
        self.assertIn("lost-document", result["error"]["message"])
        self.assertTrue(result["cleanup_errors"])
        self.assertEqual(f.document.SketchManager.InsertSketch.call_count, 1)

    def test_seed_and_coordinate_only_solved_picture_both_refused(self):
        for solved in (False, True):
            f = Fixture()
            with self.subTest(solved=solved), f.patches():
                self.assertTrue(f.issue()["ok"])
                f.relations.clear()
                if not solved: f.lines[1].GetEndPoint2.X = .023
                self.assertFalse(f.issue(INSPECT)["ok"])


class PerpendicularPublicTests(unittest.TestCase):
    def receipt(self, operation):
        f = Fixture()
        with f.patches():
            made = f.issue()
            return made if operation == CREATE else f.issue(INSPECT)

    def test_cli_sdk_mcp_same_contract(self):
        parser = cli.build_parser()
        for op in contract.OPERATIONS:
            context = CTX if op == CREATE else dict(document_id=CTX["document_id"])
            params = dict(plane="front") if op == CREATE else dict(sketch_id=SKETCH)
            args = ["sketch", op.split(".")[1]]
            args += ["--plane", "front", "--lease", CTX["lease_id"], "--if-update-stamp", "0"] if op == CREATE else [SKETCH]
            typed = cli._typed_operation(parser.parse_args([*args, "--document", CTX["document_id"], "--json"]))
            self.assertEqual(typed[:2], (op, params))
            answer = dict(api_version="swcli/v1", request_id="g19-request", success=True,
                          duration_ms=1, result=self.receipt(op))
            with mock.patch("swcli.sdk.client.call_daemon", return_value=answer) as sdk:
                method = getattr(Client(session_id="g19").sketch, op.split(".")[1].replace("-", "_"))
                self.assertEqual(method(**params, **context, request_id="g19-request").result, answer["result"])
            with mock.patch("swcli.mcp.call_daemon", return_value=answer) as mcp:
                self.assertEqual(DaemonBridge(session_id="g19").call("execute", dict(operation=op, parameters=params, request_id="g19-request", **context)), answer)
            for wire in (sdk, mcp):
                self.assertEqual(wire.call_args.args, (op, params))
                for key, value in context.items(): self.assertEqual(wire.call_args.kwargs[key], value)
            self.assertIn(op, OPERATION_CATALOG)

    def test_request_negative_controls(self):
        for params in ({}, dict(plane="top"), dict(plane="front", line_ids=["a", "b"]),
                       dict(plane="front", angle=90), dict(plane="front", force=True)):
            with self.subTest(params=params), self.assertRaises(ValueError):
                validate_operation_request(CREATE, params, **CTX)
        for key, value in (("document_id", "active"), ("lease_id", None), ("expected_update_stamp", True),
                           ("expected_update_stamp", -1)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_operation_request(CREATE, dict(plane="front"), **dict(CTX, **{key: value}))
        for params, ctx in ((dict(sketch_id="s-unknown"), dict(document_id=CTX["document_id"])),
                            (dict(sketch_id=SKETCH), CTX), (dict(sketch_id=SKETCH), {})):
            with self.assertRaises(ValueError): validate_operation_request(INSPECT, params, **ctx)

    def test_success_receipt_is_not_geometry_only_or_native_certification(self):
        for op in contract.OPERATIONS:
            good = self.receipt(op)
            for changes in (dict(relation_type=4), dict(relation_count=2), dict(relation_entity_count=1),
                            dict(native_verified=True), dict(full_acceptance_eligible=True), dict(constraint_status=4),
                            dict(point_count=3), dict(dimension_count=1), dict(perpendicular_residual=float("nan")),
                            dict(modification_may_have_happened=op != CREATE),
                            dict(cleanup_errors=[dict(stage="exit", error="failed")])):
                bad = deepcopy(good)
                bad.update(changes)
                with self.subTest(op=op, changes=changes), self.assertRaises(OperationResultInvalid):
                    validate_operation_result(op, bad)
            bad = deepcopy(good)
            bad["line_b"] = deepcopy(bad["line_a"])
            with self.assertRaises(OperationResultInvalid): validate_operation_result(op, bad)

    def test_residual_normalized_and_degenerate_inputs_rejected(self):
        points = [[(0., 0., 0.), (10., 1., 0.)], [(0., 0., 0.), (-1., 10., 0.)]]
        self.assertAlmostEqual(contract.residual(points), 0.)
        for value in (float("nan"), float("inf"), True):
            with self.assertRaises(ValueError): contract.residual([[(value, 0, 0), (1, 0, 0)], points[1]])
        with self.assertRaises(ValueError): contract.residual([[(0, 0, 0), (0, 0, 0)], points[1]])
