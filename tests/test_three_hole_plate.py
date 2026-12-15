"""K20 public contracts and fail-closed native-shaped doubles, not CAD proof."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import itertools
import json
import math
import unittest
from unittest import mock
from types import SimpleNamespace as NS

from swcli import cli, three_hole_plate as contract
from swcli.daemon import operations, three_hole_operations as worker
from swcli.hosts import windows_three_hole_plate as adapter, windows_three_hole_topology as topology
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from k20_fixtures import APP, obj, sketch, solid, metrics
from test_two_hole_plate import CTX, document

OP = contract.OPERATION


def receipt(readonly=False):
    r = dict(ok=True, action=contract.INSPECT if readonly else OP, sketch_id="s-111111", feature_id="f-111111",
             dimensions=contract.parameters(), qualification=contract.QUALIFICATION, metrics=metrics(),
             closed_contours=4, segment_count=7, material_region_count=1, observed_region_count=4,
             face_count=9, through_hole_count=3, end_face_inner_loops=3, topology_verified=True,
             update_stamp=0, document=document(), session_id="agent")
    if readonly:
        r["document"]["modified"] = False
        state = dict(configuration="Default", update_stamp=0, modified=False, editing=False, foreground_present=True)
        r["observation"] = dict(before=state.copy(), after=state.copy(), unchanged=True)
    else:
        r.update(rebuilt=True, modification_may_have_happened=True)
    return r


def args(p=None):
    p = p or contract.parameters()
    return ["feature", "three-hole-plate", "--plane", p["plane"], "--depth-mm", str(p["depth_mm"]),
            "--lower-left-mm", json.dumps(p["lower_left_mm"]), "--upper-right-mm", json.dumps(p["upper_right_mm"]),
            "--holes", json.dumps(p["holes"]), "--document", CTX["document_id"], "--if-update-stamp", "0",
            "--lease", CTX["lease_id"], "--json"]


class Contracts(unittest.TestCase):
    def test_fixed_geometry_permutations_and_gold(self):
        for holes in itertools.permutations(contract.parameters()["holes"]):
            p = dict(contract.parameters(), holes=list(holes))
            section = contract.validate(**p)
            contract.verify_metrics(metrics(), section)
            validate_operation_request(OP, p, **CTX)
        self.assertAlmostEqual(section.area_mm2, 1200 - 14 * math.pi)
        self.assertIn("unqualified", OPERATION_CATALOG[OP].parameters["description"])

    def test_strict_input_refusals_before_transport(self):
        changes = [lambda p, v=v: p.update(depth_mm=v) for v in (True, math.nan, math.inf, 25, 9.99, "10")]
        changes += [lambda p: p.update(plane="top"), lambda p: p.update(reverse=False),
                    lambda p: p["holes"].pop(), lambda p: p["holes"].append(deepcopy(p["holes"][0])),
                    lambda p: p["holes"][0].update(radius_mm=True),
                    lambda p: p["holes"][0]["center_mm"].update(x=17),  # tangent to frame
                    lambda p: p["holes"][1]["center_mm"].update(x=-5, y=-5),  # tangent to first
                    lambda p: p["holes"][1]["center_mm"].update(x=-10, y=-5),  # nested
                    lambda p: p["holes"][0].update(radius_mm=2),
                    lambda p: p["lower_left_mm"].update(x=-19),
                    lambda p: p["holes"][0]["center_mm"].update(z=0)]
        for change in changes:
            p = contract.parameters(); change(p)
            with self.subTest(p=p), mock.patch("swcli.sdk.client.call_daemon") as transport:
                with self.assertRaises((ValueError, TypeError)):
                    Client(session_id="agent").feature.three_hole_plate(**p, **CTX)
                transport.assert_not_called()
        for key, bad in (("document_id", "active"), ("expected_update_stamp", True), ("lease_id", None)):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, contract.parameters(), **{**CTX, key: bad})
        with self.assertRaises(ValueError):
            validate_operation_request("feature.two-hole-plate", contract.parameters(), **CTX)

    def test_cli_sdk_mcp_both_operations_use_same_wire(self):
        envelope = dict(api_version="swcli/v1", success=True, duration_ms=1, request_id="k20-test", result=receipt())
        with mock.patch("swcli.sdk.client.call_daemon", return_value=envelope) as wire:
            reply = Client(session_id="agent").feature.three_hole_plate(**contract.parameters(), **CTX, request_id="k20-test")
            self.assertEqual(reply.result, receipt())
            self.assertEqual(wire.call_args.args, (OP, contract.parameters()))
        with mock.patch("swcli.mcp.call_daemon", return_value=envelope) as wire:
            reply = DaemonBridge(session_id="agent").call("execute", dict(operation=OP, parameters=contract.parameters(), **CTX))
            self.assertEqual(reply, envelope)
            self.assertEqual(wire.call_args.args, (OP, contract.parameters()))
        parser = cli.build_parser()
        self.assertEqual(cli._typed_operation(parser.parse_args(args())),
                         (OP, contract.parameters(), True, *CTX.values()))
        envelope["result"] = receipt(True)
        with mock.patch("swcli.sdk.client.call_daemon", return_value=envelope) as wire:
            Client(session_id="agent").feature.three_hole_plate_inspect(feature_id="f-111111", document_id=CTX["document_id"], request_id="k20-test")
            self.assertEqual(wire.call_args.args, (contract.INSPECT, {"feature_id": "f-111111"}))
        with mock.patch("swcli.mcp.call_daemon", return_value=envelope):
            self.assertEqual(DaemonBridge(session_id="agent").call("execute", dict(operation=contract.INSPECT,
                parameters=dict(feature_id="f-111111"), document_id=CTX["document_id"])), envelope)
        parsed = parser.parse_args(["feature", "three-hole-plate-inspect", "f-111111", "--document", CTX["document_id"]])
        self.assertEqual(cli._typed_operation(parsed)[0], contract.INSPECT)

    def test_cli_duplicate_json_and_nonfixed_depth_reject(self):
        for argv in (args(), args(dict(contract.parameters(), depth_mm=25))):
            if argv == args():
                argv[argv.index("--lower-left-mm")+1] = '{"x":-20,"x":-20,"y":-15}'
            with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()), mock.patch("swcli.cli.call_daemon") as wire:
                with self.assertRaises((SystemExit, ValueError)):
                    cli.main(argv)
                wire.assert_not_called()

    def test_result_proof_and_read_state_refusals(self):
        for reading in (False, True):
            good = receipt(reading)
            validate_operation_result(good["action"], good)
            changes = [lambda r: r.pop("sketch_id"), lambda r: r.pop("feature_id"),
                       lambda r: r.update(closed_contours=3), lambda r: r.update(through_hole_count=2),
                       lambda r: r.update(qualification="native-accepted"),
                       lambda r: r["metrics"]["centroid_mm"].update(x=0), lambda r: r.update(update_stamp=1),
                       lambda r: r["document"].update(active=False), lambda r: r.update(topology_verified=False)]
            if reading:
                changes += [lambda r: r["observation"].update(unchanged=False),
                            lambda r: r["observation"]["after"].update(modified=True)]
            for change in changes:
                r = deepcopy(good); change(r)
                with self.subTest(reading=reading, r=r), self.assertRaises(OperationResultInvalid):
                    validate_operation_result(r["action"], r)


class Topology(unittest.TestCase):
    def setUp(self):
        self.expected = contract.validate(**contract.parameters())

    def test_unreadable_pair_reports_first_failure_without_retry(self):
        regions = [obj() for _ in range(4)]
        for status in (3, -1, True, None):
            compare = mock.Mock(side_effect=[0, status])
            with self.subTest(status=status), self.assertRaisesRegex(
                RuntimeError, r"regions\[2,0\]"
            ) as failure:
                topology.distinct(NS(IsSame=compare), regions, "regions")
            if type(status) is int:
                self.assertIn(f"IsSame={status}", str(failure.exception))
            self.assertEqual(compare.call_count, 2)
            self.assertIs(compare.call_args.args[0], regions[2])
            self.assertIs(compare.call_args.args[1], regions[0])

    def test_region_unsupported_requires_canonical_identity(self):
        app = NS(IsSame=mock.Mock(return_value=2))
        regions = [obj(), obj()]
        shared = object()
        with mock.patch.object(topology, "_region_identity", side_effect=[shared, object()]):
            topology.distinct(app, regions, "regions")
        with mock.patch.object(topology, "_region_identity", side_effect=[shared, shared]):
            with self.assertRaisesRegex(RuntimeError, "repeats"):
                topology.distinct(app, regions, "regions")
        with mock.patch.object(topology, "_region_identity", side_effect=RuntimeError("QI failed")):
            with self.assertRaisesRegex(RuntimeError, "QI failed"):
                topology.distinct(app, regions, "regions")
            with self.assertRaisesRegex(RuntimeError, "IsSame=2"):
                topology.distinct(app, regions, "segments")

    def test_region_qi_absent_or_ambiguous_is_not_distinct(self):
        with mock.patch.dict("sys.modules", {"pythoncom": NS(IID_IUnknown=object())}):
            region = NS(_oleobj_=NS(QueryInterface=lambda iid: None))
            with self.assertRaisesRegex(RuntimeError, "missing region"):
                topology._region_identity(region)
        class Unknown:
            def __eq__(self, other):
                return None
        with mock.patch.object(topology, "_region_identity", side_effect=[Unknown(), Unknown()]):
            with self.assertRaisesRegex(RuntimeError, "ambiguous"):
                topology.distinct(NS(IsSame=lambda a, b: 2), [obj(), obj()], "regions")

    def test_trim_uses_curve_parameter_space_and_preserves_raw_data(self):
        import struct
        success = struct.unpack("<d", struct.pack("<ii", 1, 0))[0]
        for sense, lo, hi in ((True, 1., 3.), (False, -3., -1.)):
            params = dict(curve_and_edge_same_direction=sense, u_min_native=lo, u_max_native=hi,
                          start_point_mm=[1.,0.,0.], end_point_mm=[3.,0.,0.])
            raw = dict(parameter_data=params, curve_kind="circle")
            curve = NS(Evaluate2=mock.Mock(side_effect=lambda u,n:(u/1000,0.,0.,success)),
                       GetLength3=mock.Mock(return_value=.002))
            with mock.patch.object(topology, "observe_edge_with_curve", return_value=(raw, curve)):
                edge = NS(GetCurve=mock.Mock(side_effect=AssertionError("curve reacquired")))
                self.assertEqual(topology.edge_shape(edge)["length_mm"], 2.)
                self.assertEqual(curve.Evaluate2.call_args_list, [mock.call(1.,0),mock.call(3.,0)])
                curve.GetLength3.assert_called_once_with(1.,3.)
                self.assertEqual((params["u_min_native"],params["u_max_native"]), (lo,hi))
                params["end_point_mm"][0] = 4.
                with self.assertRaisesRegex(RuntimeError, "trim endpoints differ"):
                    topology.edge_shape(edge)
                curve.GetLength3.assert_called_once()

    def test_region_line_centered_interval_and_endpoint_origin(self):
        from k20_fixtures import line_edge
        edge = line_edge((20, 15, 0), (-20, 15, 0))
        data = edge.GetCurveParams3
        # Raw U and LineParams are centered, Evaluate2(0) is at x=20 mm.
        edge.GetCurve.LineParams = (0., .015, 0., -1., 0., 0.)
        data.UMinValue, data.UMaxValue = -.02, .02
        self.assertAlmostEqual(topology.edge_shape(edge)["length_mm"], 40)
        edge.GetCurve.LineParams = (0., .016, 0., -1., 0., 0.)
        with self.assertRaisesRegex(RuntimeError, "off native line"):
            topology.edge_shape(edge)
        edge.GetCurve.LineParams = (0., .015, 0., -1., 0., 0.)
        data.UMaxValue = .021
        with self.assertRaisesRegex(RuntimeError, "native line span"):
            topology.edge_shape(edge)
        data.UMaxValue = .02
        data.StartPoint = list(data.StartPoint)
        data.StartPoint[1] += .001
        data.EndPoint[1] += .001
        with self.assertRaisesRegex(RuntimeError, "trim endpoints differ"):
            topology.edge_shape(edge)

    def test_complete_sketch_order_does_not_assign_roles(self):
        s = sketch()
        s.GetSketchSegments.reverse(); s.GetSketchContours.reverse(); s.GetSketchRegions.reverse()
        self.assertEqual(topology.observe_sketch(APP, s, self.expected)["closed_contours"], 4)
        s.GetSketchRegions = [r for r in s.GetSketchRegions if r.GetFirstLoop.GetNext is not None]
        self.assertEqual(topology.observe_sketch(APP, s, self.expected)["observed_region_count"], 1)

    def test_sketch_negative_matrix(self):
        changes = [lambda s: s.GetSketchSegments.pop(), lambda s: s.GetSketchContours.pop(),
                   lambda s: setattr(s.GetSketchSegments[0], "GetSketch", obj()),
                   lambda s: setattr(s.GetSketchSegments[0], "ConstructionGeometry", True),
                   lambda s: setattr(s.GetSketchSegments[4], "IsCircle", 0),
                   lambda s: setattr(s.GetSketchSegments[4].GetCenterPoint2, "Z", 1),
                   lambda s: setattr(s.GetSketchSegments[5], "GetRadius", math.nan),
                   lambda s: setattr(s.GetSketchContours[0], "IsClosed", 1),
                   lambda s: s.GetSketchContours[1].GetSketchSegments.append(s.GetSketchSegments[0]),
                   lambda s: setattr(s.GetSketchRegions[0], "Sketch", obj()),
                   lambda s: setattr(s.GetSketchRegions[0].GetFirstLoop, "IsOuter", False),
                   lambda s: setattr(s.GetSketchRegions[0].GetFirstLoop.GetNext, "IsOuter", True),
                   lambda s: s.GetSketchRegions.pop(0),
                   lambda s: s.GetSketchRegions.append(s.GetSketchRegions[0]),
                   lambda s: setattr(s.GetSketchRegions[0].GetFirstLoop, "GetNext", s.GetSketchRegions[0].GetFirstLoop),
                   lambda s: setattr(s, "GetSketchRegions", None),
                   lambda s: s.ModelToSketchTransform.ArrayData.__setitem__(0, math.nan)]
        for change in changes:
            s = sketch(); change(s)
            with self.subTest(change=change), self.assertRaises((RuntimeError, ValueError)):
                topology.observe_sketch(APP, s, self.expected)

    def check_solid(self, case):
        with mock.patch.object(topology, "observe_part_faces_with_handles", return_value=(
                dict(ok=True, faces=case.rows), case.handles)):
            return topology.observe_solid(APP, case.document, case.metrics, self.expected)

    def test_full_body_and_rim_adjacency(self):
        self.assertTrue(self.check_solid(solid())["topology_verified"])
        c = solid(); c.rows.reverse(); c.handles.reverse()
        self.assertTrue(self.check_solid(c)["topology_verified"])

    def test_body_negative_matrix(self):
        changes = [lambda c: c.metrics.update(volume_mm3=12000),
                   lambda c: c.metrics.update(solid_body_count=True),
                   lambda c: c.metrics["centroid_mm"].update(x=math.nan),
                   lambda c: c.handles.pop(),
                   lambda c: setattr(c.document, "GetBodies2", lambda *a: [c.body, obj(GetType=1)]),
                   lambda c: setattr(c.handles[0].face, "GetLoopCount", 3),
                   lambda c: setattr(c.handles[0].face.GetLoops[1], "IsOuter", True),
                   lambda c: c.rows[-1]["surface_geometry"].update(face_normal_opposes_surface=False),
                   lambda c: c.rows[-1]["surface_geometry"]["cylinder"].update(axis_point_mm=[0, 7, 0]),
                   lambda c: c.rows[-1].update(area_mm2=1),
                   lambda c: setattr(c.handles[-1].face.GetEdges[0], "GetTwoAdjacentFaces2", [c.handles[0].face, c.handles[-2].face]),
                   lambda c: c.handles[-1].face.GetEdges.pop(1),
                   lambda c: setattr(c.handles[-1].face.GetEdges[2].GetCurveParams3, "EndPoint", [0, 0, .005]),
                   lambda c: setattr(c.handles[0].face.GetLoops[1].GetEdges[0].GetCurveParams3, "UMaxValue", math.pi),
                   lambda c: setattr(c.handles[0].face.GetLoops[1].GetEdges[0].GetCurve, "Evaluate2", lambda *a: [0, 0, 0, 0.]),
                   lambda c: setattr(c.handles[0].face.GetLoops[1].GetEdges[0].GetCurve, "GetLength3", lambda *a: math.nan)]
        for change in changes:
            c = solid(); change(c)
            with self.subTest(change=change), self.assertRaises((RuntimeError, ValueError)):
                self.check_solid(c)


class Worker(unittest.TestCase):
    def test_full_readonly_observation_never_selects_or_mutates(self):
        from test_windows_feature_inspection import Feature
        for error in (None, "depth", "draft", "foreign-owner", "region", "stamp-drift", "needs-rebuild"):
            with self.subTest(error=error):
                shape = solid()
                s = sketch()
                front, boss, profile = Feature(1, "RefPlane"), Feature(2, "Extrusion"), Feature(3, "ProfileFeature")
                for f in (front, boss, profile):
                    f._oleobj_ = True
                front.next, boss.sub = boss, profile
                boss.definition.GetDepth.return_value = .02 if error == "depth" else .01
                boss.definition.GetDraftWhileExtruding.return_value = error == "draft"
                boss.GetParents = [front, profile]
                profile.GetOwnerFeature = front if error == "foreign-owner" else boss
                profile.GetSpecificFeature2 = s
                if error == "region":
                    s.GetSketchRegions = []
                doc = shape.document
                doc.GetType = 1; doc.GetUpdateStamp = 4; doc.GetSaveFlag = False
                doc.IsOpenedReadOnly = True; doc.IsOpenedViewOnly = False; doc.GetConfigurationCount = 1
                doc.ConfigurationManager = NS(ActiveConfiguration=NS(Name="Default"))
                doc.SketchManager = NS(ActiveSketch=None)
                doc.SelectionManager = NS(GetSelectedObjectCount2=lambda mark: 0)
                doc.Extension = NS(NeedsRebuild2=1 if error == "needs-rebuild" else 0)
                doc.FirstFeature = front
                doc.ClearSelection2 = mock.Mock(); doc.EditRebuild3 = mock.Mock(); doc.Save3 = mock.Mock()
                app = NS(ActiveDoc=doc, IsSame=APP.IsSame, RevisionNumber="33.5.0", ActivateDoc3=mock.Mock())
                def measure(**kwargs):
                    if error == "stamp-drift":
                        doc.GetUpdateStamp += 1
                    return dict(ok=True, metrics=shape.metrics)
                with mock.patch.multiple(adapter, _native_windows=lambda: True,
                        _running_command=lambda a: dict(ui_active=False), _standard_plane=lambda *a, **k: front,
                        measure_part_windows=measure,
                        _diagnose_features=lambda *a: dict(healthy=True, truncated=False)), \
                     mock.patch.object(topology, "observe_part_faces_with_handles", return_value=(
                        dict(ok=True, faces=shape.rows), shape.handles)):
                    result, handle = adapter.inspect_plate(app=app, document=doc, feature=boss)
                self.assertEqual(result["ok"], error is None, result)
                if error is None:
                    self.assertIs(handle, profile)
                    self.assertTrue(result["observation"]["unchanged"])
                for setter in (doc.ClearSelection2, doc.EditRebuild3, doc.Save3, app.ActivateDoc3,
                               boss.Select2, boss.ModifyDefinition, boss.definition.AccessSelections,
                               boss.definition.SetDepth, boss.definition.ReleaseSelectionAccess):
                    setter.assert_not_called()

    def test_partial_handles_and_registration_first_error(self):
        registry = mock.Mock()
        entry = NS(document=object())
        registry.resolve.return_value = entry
        registry.describe.return_value = document()
        registry.register_sketch.return_value = "s-111111"
        registry.register_feature.return_value = "f-111111"
        context = operations.OperationContext(APP, OP, registry, "agent", CTX["document_id"], CTX["lease_id"], entry, 0)
        original = dict(ok=False, action=OP, modification_may_have_happened=True,
                        error=dict(type="NativeFirst", message="third circle failed"))
        with mock.patch.object(worker, "create_plate", return_value=(original, object(), object())):
            registry.register_sketch.side_effect = RuntimeError("registration lost")
            result = worker.create(context, contract.parameters())
        self.assertEqual(result["error"]["type"], "NativeFirst")
        self.assertIn("feature_id", result)
        self.assertEqual(len(result["warnings"]), 1)
        self.assertFalse(hasattr(entry, "plate_depth_binding"))
        validate_operation_result(OP, result)

    def test_create_calls_once_and_keeps_partial_state(self):
        from test_windows_sketches import Document
        for error in (None, "platform", "readonly", "occupied", "lease", "third-circle", "region", "boss", "postcheck"):
            with self.subTest(error=error):
                doc = Document()
                doc.IsOpenedReadOnly = error == "readonly"
                doc.IsOpenedViewOnly = doc.IsWeldment = False
                doc.GetConfigurationCount = 1
                doc.Extension = NS(HasDesignTable=False, NeedsRebuild2=0)
                doc.SelectionManager = NS(GetSelectedObjectCount2=lambda mark: 0)
                doc.GetPathName = ""
                doc.GetBodies2 = lambda *a: [object()] if error == "occupied" else []
                doc.ConfigurationManager = NS(ActiveConfiguration=NS(Name="Default"))
                doc.GetUpdateStamp = 0
                manager = doc.SketchManager
                manager.CreateLine = mock.Mock(return_value=object())
                manager.CreateCircleByRadius = mock.Mock(side_effect=[object(), object(), None if error == "third-circle" else object()])
                app = NS(ActiveDoc=doc, IsSame=APP.IsSame, RevisionNumber="33.5.0")
                target = mock.Mock(side_effect=RuntimeError("lease lost") if error == "lease" else None)
                boss = object()
                built = dict(ok=error != "boss", rebuilt=True, diagnostics=dict(truncated=False))
                if error == "boss":
                    built["error"] = dict(type="BossFailed", message="native failed")
                def payload(*a):
                    if error == "postcheck":
                        raise RuntimeError("postcheck failed")
                    r = receipt()
                    for key in ("ok", "action", "document", "session_id", "feature_id", "sketch_id", "modification_may_have_happened", "rebuilt"):
                        r.pop(key)
                    return r, doc.features[-1]
                with mock.patch.multiple(adapter, _native_windows=lambda: error != "platform",
                    _running_command=lambda app: dict(ui_active=False),
                    observe_sketch=mock.Mock(side_effect=RuntimeError("unknown region") if error == "region" else None,
                                            return_value=dict(passed=True)),
                    inspect_payload=payload,
                    extrude_sketch_windows_with_handle=mock.Mock(return_value=(built, boss))):
                    result, profile, retained = adapter.create_plate(app=app, document=doc, expected_stamp=0,
                        check_target=target, values=contract.parameters())
                    self.assertEqual(result["ok"], error is None, result)
                    if error in ("platform", "readonly", "occupied", "lease"):
                        self.assertFalse(result["modification_may_have_happened"])
                        manager.InsertSketch.assert_not_called()
                        manager.CreateLine.assert_not_called()
                    else:
                        self.assertTrue(result["modification_may_have_happened"])
                        self.assertIs(profile, doc.features[-1])
                        self.assertEqual(manager.CreateLine.call_count, 4)
                        self.assertEqual(manager.CreateCircleByRadius.call_count, 3)
                    if error in (None, "boss", "postcheck"):
                        adapter.extrude_sketch_windows_with_handle.assert_called_once()
                        self.assertIs(retained, boss)
                    else:
                        adapter.extrude_sketch_windows_with_handle.assert_not_called()
                    self.assertFalse(manager.AddToDB)
                    self.assertIsNone(manager.ActiveSketch)


if __name__ == "__main__":
    unittest.main()
