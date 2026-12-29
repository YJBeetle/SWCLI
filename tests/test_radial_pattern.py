"""Portable radial pattern contract, geometry and native selection ownership."""
import io
import math
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from swcli import cli, radial_pattern as radial
from swcli.hosts import windows_radial_pattern as host
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.reply_contracts import CONTRACTS
from swcli.sdk import Client
from swcli.result_schemas import OperationResultInvalid
from test_full_circle_geometry import sample
from test_full_circle_routes import CONTEXT, REQUEST_ID, stale_reply

BASE = dict(axis_id="f-000001", seed_ids=["f-000002", "f-000003"], geometry_pattern=True, total_instances=7)


def proof():
    return dict(BASE, normal=[0., .6, .8], axis_mm=[1., 0., 0.], disk_mm=[0., 0., 0.],
                depth_mm=6., radius_mm=30., seeds=[
                    dict(center_mm=[11., 0., 0.], radius_mm=1.),
                    dict(center_mm=[1., 16., -12.], radius_mm=1.5)])


def example(operation):
    request, reply = sample()
    result = reply["result"]
    result.pop("feature")
    create = operation == radial.CREATE
    request["parameters"] = dict(BASE) if create else dict(BASE, feature_id="f-000004")
    result.pop("entity_id")
    result.update(BASE, action=operation, feature_id="f-000004", rebuilt=create)
    p = proof()
    result["verification"] = dict(p, holes=radial.plan(p), equal_spacing=True, released=True)
    result["mutation"] = dict(attempted=create, creation_returned=create,
                              selection_access_attempted=True, may_have_changed=True)
    result["after_volume_mm3"] = radial.area(p, radial.plan(p))*6
    result["before_volume_mm3"] = radial.area(p, p["seeds"] if create else radial.plan(p))*6
    return request, reply


class Radial(unittest.TestCase):
    def test_rotation_and_shift(self):
        p = dict(proof(), total_instances=4)
        points = radial.plan(p)
        self.assertLess(math.dist(points[1]["center_mm"], [1, 8, -6]), 1e-8)
        self.assertLess(math.dist(points[5]["center_mm"], [-19, 0, 0]), 1e-8)
        radial.compare(points[::-1], points)
        with self.assertRaises(ValueError):
            radial.compare(points[1:]+points[1:2], points)

    def test_clearance(self):
        for xyz in ([1, 0, 0], [11, 0, 0], [1, 24, -18], [5, 2, 0]):
            p = proof()
            p["seeds"][1]["center_mm"] = xyz
            with self.assertRaises(ValueError):
                radial.plan(p)

    def test_requests(self):
        for change in (dict(total_instances=31), dict(seed_ids=["f-000001"]), dict(geometry_pattern=1),
                       dict(seed_ids=["f-000002"]*2), dict(total_instances=2.0), dict(seed_ids=[]),
                       dict(axis_id="x-000001"), dict(seed_ids=None)):
            with self.assertRaises(ValueError):
                validate_operation_request(radial.CREATE, dict(BASE, **change), **CONTEXT)
        with self.assertRaises(ValueError):
            validate_operation_request(radial.CREATE, BASE, **dict(CONTEXT, document_id="active"))
        with self.assertRaises(ValueError):
            validate_operation_request("feature.list", dict(reference_axes=True, circular_patterns=True))

    def test_stationary_ids_are_explicit_distinct_and_bounded(self):
        ids = ["f-000005", "f-000006"]
        for op in radial.OPERATIONS:
            values = dict(BASE, total_instances=29)
            if op == radial.VERIFY:
                values["feature_id"] = "f-000004"
            validate_operation_request(op, dict(values, stationary_ids=ids), **CONTEXT)
            for bad in (None, [], [None], ["e-000005"], ["f-000001"], ["f-000003"],
                        ids*2, ids+["f-000007"], ["f-%06d" % i for i in range(10,19)]):
                with self.subTest(op=op, ids=bad), self.assertRaises(ValueError):
                    validate_operation_request(op, dict(values, stationary_ids=bad), **CONTEXT)
        with self.assertRaises(ValueError):
            validate_operation_request(radial.VERIFY, dict(values, stationary_ids=["f-000004"]), **CONTEXT)

    def test_stationary_geometry_clearance(self):
        p = proof()
        for center in ([29,0,0], [11,0,0], [0,1,0], [0,0,math.inf]):
            with self.subTest(center=center), self.assertRaises(ValueError):
                radial.plan(dict(p, stationary_holes=[dict(center_mm=center, radius_mm=1)]))
        with self.assertRaisesRegex(ValueError, "overlap"):
            radial.plan(dict(p, stationary_holes=[dict(center_mm=[x,0,0], radius_mm=1) for x in (-1,1)]))

    def test_stationary_reply_binding_and_volume(self):
        for op in radial.OPERATIONS:
            request, reply = example(op)
            original = deepcopy(request)
            result = reply["result"]
            ids = ["f-000005"]
            request["parameters"]["stationary_ids"] = ids
            result["stationary_ids"] = ids
            result["verification"].update(stationary_ids=ids,
                                          stationary_holes=[dict(center_mm=[0,0,0], radius_mm=2)])
            with self.assertRaises(OperationResultInvalid):
                radial.validate_reply(op, reply, request)
            for key in ("before_volume_mm3", "after_volume_mm3"):
                result[key] -= math.pi * 4 * 6
            radial.validate_reply(op, reply, request)
            with self.assertRaisesRegex(ValueError, "wrong pattern reply"):
                radial.validate_reply(op, reply, original)
            for bad in (dict(stationary_ids=["f-000006"]), dict(stationary_holes=[]),
                        dict(stationary_holes=[dict(center_mm=[10,0,0], radius_mm=2)])):
                changed = deepcopy(reply)
                changed["result"]["verification"].update(bad)
                with self.assertRaises(OperationResultInvalid):
                    radial.validate_reply(op, changed, request)
            del result["verification"]["stationary_holes"]
            with self.assertRaises(OperationResultInvalid):
                radial.validate_reply(op, reply, request)

    def test_binding(self):
        for op in radial.OPERATIONS:
            req, reply = example(op)
            CONTRACTS[op].validate_reply(op, reply, req)
            for key, value in (("axis_id", "e-000001"), ("seed_ids", BASE["seed_ids"][::-1]),
                               ("geometry_pattern", False), ("total_instances", 8)):
                with self.assertRaises(ValueError):
                    CONTRACTS[op].validate_reply(op, reply, dict(req, parameters=dict(req["parameters"], **{key:value})))
            for field, bad in (("after_volume_mm3", 1.), ("mutation", dict.fromkeys(radial.FLAGS, False)),
                               ("verification", dict(reply["result"]["verification"], holes=[]))):
                changed = deepcopy(reply)
                changed["result"][field] = bad
                with self.assertRaises(OperationResultInvalid):
                    CONTRACTS[op].validate_reply(op, changed, req)

    def test_routes(self):
        for op in radial.OPERATIONS:
            for switch, fixed in ((True, False), (False, False), (True, True)):
                name = op.split(".")[1]
                params = dict(BASE, geometry_pattern=switch)
                argv = ["--request-id", REQUEST_ID, "feature", name]
                if op == radial.VERIFY:
                    params["feature_id"] = "f-000004"
                    argv.append(params["feature_id"])
                if fixed:
                    params["stationary_ids"] = ["f-000005", "f-000006"]
                    argv += ["--stationary-id", "f-000005", "--stationary-id", "f-000006"]
                argv += ["--axis-id", BASE["axis_id"], "--seed-id", BASE["seed_ids"][0],
                         "--seed-id", BASE["seed_ids"][1], "--geometry-pattern", "on" if switch else "off",
                         "--total-instances", "7", "--document", CONTEXT["document_id"], "--if-update-stamp", "12",
                         "--lease", CONTEXT["lease_id"], "--json"]
                for route in ("cli", "sdk.client", "mcp"):
                    with patch("swcli."+route+".call_daemon", side_effect=stale_reply) as wire:
                        if route == "cli":
                            with redirect_stdout(io.StringIO()):
                                self.assertEqual(cli.main(argv), 1)
                        elif route == "mcp":
                            DaemonBridge().call("execute", dict(operation=op, parameters=params,
                                                               request_id=REQUEST_ID, **CONTEXT))
                        elif fixed:
                            Client().execute(op, params, **CONTEXT, request_id=REQUEST_ID)
                        else:
                            getattr(Client().feature, name.replace("-", "_"))(**params, **CONTEXT, request_id=REQUEST_ID)
                        wire.assert_called_once()
                        self.assertEqual(wire.call_args.args, (op, params))

    def test_definition_failure_keeps_first_and_releases(self):
        axis, a, b = object(), object(), object()
        data = NS(AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=Mock(side_effect=ValueError("end")),
                  GetPatternFeatureCount=2, GetPatternFaceCount=0, GetPatternBodyCount=0, GetSkippedItemCount=0,
                  PatternFeatureArray=[a, a], Axis=axis)
        app = NS(IsSame=lambda a, b: int(a is b))
        result = dict(action=radial.VERIFY, mutation={}, cleanup_errors=[])
        with patch.object(host, "_null_dispatch", return_value=None), self.assertRaisesRegex(ValueError, "membership"):
            host._definition(app, NS(), NS(GetDefinition=data), b"x", [a,b], {}, result, False)
        data.ReleaseSelectionAccess.assert_called_once()
        self.assertEqual(result["cleanup_errors"][0]["error"], "end")
        self.assertTrue(result["mutation"]["selection_access_attempted"])

    def test_foreign_selection_preserved(self):
        app = NS(IsSame=lambda a,b: int(a is b))
        sel = NS(GetSelectedObjectCount2=lambda m: int(m in (-1,1)), GetSelectedObjectMark=lambda i:1,
                 GetSelectedObject6=lambda i,m:object())
        doc = NS(FeatureManager=Mock(), ClearSelection2=Mock())
        result = dict(action=radial.CREATE, mutation={}, cleanup_errors=[])
        with self.assertRaisesRegex(ValueError, "empty selection"):
            host._create(app, doc, sel, object(), False, [object()], {}, result, lambda _: None)
        doc.ClearSelection2.assert_not_called()
        doc.FeatureManager.CreateFeature.assert_not_called()
        self.assertTrue(result["cleanup_errors"])

    def test_axis_line(self):
        for raw in (None, [0]*6, [True]*6):
            with self.assertRaises(ValueError):
                host._line(NS(GetSpecificFeature2=NS(GetRefAxisParams=raw)))
        self.assertEqual(host._line(NS(GetSpecificFeature2=NS(GetRefAxisParams=[.001, 0, 0, .001, .006, .008]))),
                         ([1., 0., 0.], [0., .6, .8]))


class HostLifecycle(unittest.TestCase):
    """Run complete binding, selection, creation, access and second census offline."""

    def setUp(self):
        self.values = dict(BASE, axis_id="e-000001")
        self.selection = []
        self.axis = NS(Select4=lambda append, mark: self.choose(mark.Mark, self.axis))
        self.body = object()
        self.seeds = [NS(GetTypeName2="Cut", GetFaces=[object()], GetFaceCount=1,
                         GetDefinition=NS(GetEndCondition=lambda _: 1, BothDirections=False)) for _ in range(2)]
        for seed in self.seeds:
            seed.Select2 = lambda append, mark, item=seed: self.choose(mark, item)
        self.data = NS(AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=Mock(),
                       GetSkippedItemCount=0, GetPatternFeatureCount=2, GetPatternFaceCount=0, GetPatternBodyCount=0,
                       Axis=self.axis, PatternFeatureArray=self.seeds[::-1])
        self.feature = NS(GetTypeName2="CirPattern", GetDefinition=self.data)
        self.fixed = []
        self.tree = self.seeds.copy()
        self.registry = dict(zip(BASE["seed_ids"], self.seeds))
        self.registry["f-000004"] = self.feature
        self.manager = NS(CreateDefinition=lambda _: NS(), CreateFeature=Mock(side_effect=self.create))
        self.doc = NS(GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False, GetConfigurationCount=1,
                      GetSaveFlag=False, GetUpdateStamp=12, FeatureManager=self.manager, Extension=object(),
                      ConfigurationManager=NS(ActiveConfiguration=NS(Name="Default")), SketchManager=NS(ActiveSketch=None),
                      SelectionManager=NS(CreateSelectData=NS(),
                          GetSelectedObjectCount2=lambda m: sum(m in (-1, mark) for mark, _ in self.selection),
                          GetSelectedObjectMark=lambda i: self.selection[i-1][0],
                          GetSelectedObject6=lambda i, m: self.selection[i-1][1]),
                      ClearSelection2=lambda _: self.selection.clear(), ForceRebuild3=Mock(return_value=True))
        entry = NS(document=self.doc, entities=NS(retire_scope=Mock(), resolve=Mock(
            return_value=NS(binding=NS(face=self.axis, reference=b"ref", body=self.body)))))
        self.ctx = NS(app=NS(ActiveDoc=self.doc, IsSame=lambda a, b: int(a is b)), entry=entry,
                      documents=NS(resolve=lambda *args, **kw: entry, require_lease=lambda *args, **kw: {},
                                   resolve_feature=lambda _, key: self.registry[key],
                                   register_feature=lambda *_: "f-000004"),
                      operation=radial.CREATE, session_id="test", **CONTEXT)
        self.p = dict(proof(), axis_mm=[0,0,0], normal=[0,0,1],
                      seeds=[dict(center_mm=[10,0,0], radius_mm=1), dict(center_mm=[0,20,0], radius_mm=1.5)])
        mocks = patch.multiple(host, _supported_chamfer_host=lambda app: True, _null_dispatch=lambda: None,
                               _list_features=lambda *_: self.tree, _controls=lambda *_: dict.fromkeys(
                                   ("suppressed","frozen","rolled_back","equation_count","has_design_table","view_only"),False),
                               _running_command=lambda _: dict(ui_active=False), _healthy=lambda _: dict(
                                   healthy=True,truncated=False,issues=[],issue_count=0,limit=500,scanned_feature_count=6),
                               observe_part_faces_with_handles=self.observe,
                               resolve_verified_reference=lambda *_: self.axis,
                               _volume=lambda *_: 6*radial.area(self.p, self.holes()))
        mocks.start()
        self.addCleanup(mocks.stop)

    def choose(self, mark, item):
        self.selection.append((mark, item))
        return True

    def create(self, definition):
        self.doc.GetUpdateStamp += 1
        self.doc.GetSaveFlag = True
        self.tree.append(self.feature)
        vars(self.data).update(vars(definition))
        return self.feature

    def holes(self):
        return radial.plan(self.p) if self.manager.CreateFeature.called else self.p["seeds"]

    def add_stationary(self, center=(0, 0, 0), radius=2.):
        key = "f-%06d" % (5+len(self.fixed))
        cut = NS(GetTypeName2="Cut", GetFaces=[object()], GetFaceCount=1, Select2=Mock(),
                 GetDefinition=NS(GetEndCondition=lambda _: 1, BothDirections=False))
        self.fixed.append(cut)
        self.tree.insert(0, cut)
        self.registry[key] = cut
        self.values.setdefault("stationary_ids", []).append(key)
        self.p.setdefault("stationary_holes", []).append(dict(center_mm=list(center), radius_mm=radius))
        return cut

    def observe(self, *_):
        holes = self.holes()
        stationary = self.p.get("stationary_holes", [])
        rows, handles = [], []
        for sign, z in ((-1, 0), (1, 6)):
            rows.append(dict(surface_kind="plane", area_mm2=radial.area(self.p, holes),
                             surface_geometry=dict(plane=dict(point_mm=[0,0,z], outward_normal=[0,0,sign]))))
            handles.append(NS(face=object()))
        for i, item in enumerate([dict(center_mm=[0,0,0],radius_mm=30), *stationary, *holes]):
            rows.append(dict(surface_kind="cylinder", area_mm2=math.tau*item["radius_mm"]*6,
                             surface_geometry=dict(cylinder=dict(axis_point_mm=item["center_mm"], axis_direction=[0,0,-1],
                                                                 radius_mm=item["radius_mm"]))))
            face = self.axis if not i else object()
            for seed, h in zip(self.seeds+self.fixed, self.p["seeds"]+stationary):
                if item == h:
                    face = seed.GetFaces[0]
            handles.append(NS(face=face,body=self.body))
        return dict(ok=True, faces=rows), handles

    def invoke(self):
        def finish(r, ctx):
            r.update(document=dict(document_id=ctx.document_id, active=True, modified=self.doc.GetSaveFlag,
                                   update_stamp=self.doc.GetUpdateStamp))
            return r
        return host.execute(self.ctx, self.values, finish)

    def write_and_read(self):
        result = self.invoke()
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(result["verification"]["holes"]), 14)
        self.assertFalse(self.selection)
        self.ctx.operation = radial.VERIFY
        self.ctx.expected_update_stamp = 13
        self.doc.GetSaveFlag = False
        self.doc.IsOpenedReadOnly = True
        self.values.update(feature_id="f-000004")
        verified = self.invoke()
        self.assertTrue(verified["ok"], verified)
        self.assertFalse(verified["mutation"]["attempted"])
        self.assertEqual(self.data.ReleaseSelectionAccess.call_count, 2)
        self.assertEqual(self.ctx.entry.entities.retire_scope.call_count, 2)
        self.manager.CreateFeature.assert_called_once()
        self.doc.ForceRebuild3.assert_called_once_with(False)
        return result, verified

    def test_write_and_read(self):
        result, verified = self.write_and_read()
        for receipt in (result, verified):
            self.assertNotIn("stationary_ids", receipt)
            self.assertNotIn("stationary_holes", receipt["verification"])

    def test_stationary_cut_excluded_from_pattern_and_preserved_on_verify(self):
        cut = self.add_stationary()
        for result in self.write_and_read():
            self.assertEqual(result["verification"]["stationary_holes"], [dict(center_mm=[0,0,0], radius_mm=2.)])
            self.assertAlmostEqual(result["after_volume_mm3"], math.pi * (900-7*3.25-4)*6)
        cut.Select2.assert_not_called()

    def test_undeclared_cut_remains_forbidden(self):
        self.add_stationary()
        del self.values["stationary_ids"]
        result = self.invoke()
        self.assertIn("unexpected cuts", result["error"]["message"])
        self.assertFalse(any(result["mutation"].values()))
        self.manager.CreateFeature.assert_not_called()

    def test_duplicate_feature_and_wall_refused_before_selection(self):
        cut = self.add_stationary()
        self.registry["f-000005"] = self.seeds[0]
        self.assertIn("duplicate native cuts", self.invoke()["error"]["message"])
        self.registry["f-000005"] = cut
        snapshot = self.observe()
        cut.GetFaces = self.seeds[0].GetFaces
        with patch.object(host, "observe_part_faces_with_handles", return_value=snapshot):
            self.assertIn("duplicate cut wall", self.invoke()["error"]["message"])
        self.manager.CreateFeature.assert_not_called()
        self.assertFalse(self.selection)

    def test_predicted_copy_touches_fixed_hole_before_selection(self):
        self.add_stationary((13*math.cos(math.tau/7), 13*math.sin(math.tau/7), 0))
        result = self.invoke()
        self.assertIn("overlap", result["error"]["message"])
        self.assertFalse(any(result["mutation"].values()))
        self.manager.CreateFeature.assert_not_called()

    def test_stationary_cut_in_definition_is_not_a_seed(self):
        cut = self.add_stationary()
        self.data.PatternFeatureArray = [cut, self.seeds[1]]
        result = self.invoke()
        self.assertIn("expected one exact native match", result["error"]["message"])
        self.assertTrue(all(result["mutation"].values()))
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.manager.CreateFeature.assert_called_once()

    def test_swap_of_equal_stationary_holes_fails_after_one_creation(self):
        a = self.add_stationary((-3,0,0))
        b = self.add_stationary((3,0,0))
        def swapped(*_):
            self.p["stationary_holes"].reverse()
            return True
        self.data.AccessSelections.side_effect = swapped
        result = self.invoke()
        self.assertFalse(result["ok"], result)
        self.assertTrue(all(result["mutation"].values()))
        self.assertIn("missing or ambiguous", result["error"]["message"])
        self.manager.CreateFeature.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_called_once()
        a.Select2.assert_not_called()
        b.Select2.assert_not_called()

    def test_reference_axis_reaches_creation(self):
        axis = NS(GetTypeName2="RefAxis", GetSpecificFeature2=NS(GetRefAxisParams=[0.,0.,0.,0.,0.,.012]))
        axis.Select2 = lambda append, m: self.choose(m, axis)
        self.registry["f-000001"] = axis
        self.tree.insert(0, axis)
        self.values.update(axis_id="f-000001", geometry_pattern=False)
        self.data.Axis = axis.GetSpecificFeature2
        with patch.object(host, "capture_verified_reference", return_value=b"axis"), \
                patch.object(host, "resolve_verified_reference", return_value=axis):
            result = self.invoke()
        self.assertTrue(result["ok"], result)
        self.assertFalse(self.data.GeometryPattern)
        self.manager.CreateFeature.assert_called_once()

    def test_wrong_axis_stops_before_selection(self):
        self.ctx.entry.entities.resolve.return_value.binding.face = object()
        self.assertFalse(any(self.invoke()["mutation"].values()))
        self.manager.CreateFeature.assert_not_called()
        self.assertFalse(self.selection)

    def test_changed_geometry_flag_stops_after_one_creation(self):
        self.data.AccessSelections.side_effect = lambda *_: setattr(self.data, "GeometryPattern", False) or True
        result = self.invoke()
        self.assertFalse(result["ok"])
        self.assertIn("GeometryPattern", result["error"]["message"])
        self.assertTrue(all(result["mutation"].values()))
        self.manager.CreateFeature.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_selection_owner_drift(self):
        self.seeds[1].Select2 = lambda *args: self.choose(4, object())
        result = self.invoke()
        self.assertFalse(result["ok"])
        self.manager.CreateFeature.assert_not_called()
        self.assertEqual(len(self.selection), 3)
        self.assertEqual(result["cleanup_errors"][0]["stage"], "ClearSelection2")


class RegisteredAxis(unittest.TestCase):
    def test_discover_only_refaxis_without_activation(self):
        from test_feature_observation_operations import Feature, FeatureObservationOperationTests
        from swcli.result_schemas import validate_operation_result
        fixture = FeatureObservationOperationTests()
        fixture.setUp()
        fixture.cut.next = axis = Feature(3, "RefAxis")
        listed = fixture.call(parameters=dict(reference_axes=True))
        validate_operation_result("feature.list", listed)
        item, = listed["features"]
        self.assertEqual(item["kind"], "reference-axis")
        self.assertIs(fixture.registry.resolve_feature(fixture.entry, item["feature_id"]), axis)
        fixture.app.ActivateDoc3.assert_not_called()


class Fixture(unittest.TestCase):
    def test_writer_and_reader_request_recording(self):
        from scripts.ci.verify_pattern_130 import Recorder
        for op in radial.OPERATIONS:
            request, reply = example(op)
            events = []
            client = Recorder("127.0.0.1:55555", lambda **kw: events.append(kw))
            client.session_id = "test"
            with patch("swcli.sdk.client.call_daemon", return_value=reply) as wire:
                method = getattr(client.feature, op.split(".")[1].replace("-", "_"))
                self.assertTrue(method(request_id="ring", **request["parameters"], **CONTEXT).ok)
                wire.assert_called_once()
            self.assertEqual(events[0]["request"]["operation"], op)
            self.assertEqual(events[1]["response"], reply)

    def test_partial_refusal_must_still_match_request(self):
        req, reply = example(radial.CREATE)
        result = reply["result"]
        result.pop("verification")
        result.update(ok=False, error=dict(type="RuntimeError", message="native readback failed"))
        reply.update(success=False, error=dict(code="RuntimeError", message="native readback failed"))
        radial.validate_reply(radial.CREATE, reply, req)
        result["geometry_pattern"] = False
        with self.assertRaises(ValueError):
            radial.validate_reply(radial.CREATE, reply, req)

    def test_fixture_independent_hole_check(self):
        from scripts.ci.verify_pattern_130 import geometry
        for repeated in (False, True):
            p = dict(proof(), disk_mm=[2,1,0], axis_mm=[2,1,0], normal=[0,0,1], seeds=[
                dict(center_mm=[13,4,0],radius_mm=1),dict(center_mm=[-2,21,0],radius_mm=1.5)])
            holes = radial.plan(p) if repeated else p["seeds"]
            rows = [dict(surface_kind="plane")]*2
            for i,h in enumerate([dict(center_mm=[2,1,0],radius_mm=30), *holes]):
                rows.append(dict(surface_kind="cylinder",entity_id=str(i),surface_geometry=dict(cylinder=dict(
                    axis_point_mm=h["center_mm"],radius_mm=h["radius_mm"],axis_direction=[0,0,-1]))))
            self.assertEqual(geometry(rows[::-1], repeated)[0],"0")
            with self.assertRaises(ValueError):
                geometry(rows[:-1]+[rows[-2]], repeated)
