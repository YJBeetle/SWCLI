"""Public radial Cut + rim checks using the independent private disk fixture."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli import cli, radial_pattern as radial
from swcli.hosts import windows_radial_chamfer as rim
from swcli.hosts import windows_radial_pattern as host
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid
from swcli.sdk import Client
from test_full_circle_routes import CONTEXT, REQUEST_ID, stale_reply
import test_radial_pattern
import test_rim_pattern_probe


PARAMS = dict(axis_id="e-000001", seed_ids=["f-000002"], stationary_ids=["f-000003"],
              chamfer_id="f-000005", geometry_pattern=True, total_instances=7)


class PublicRim(unittest.TestCase):
    def setUp(self):
        self.t = t = test_radial_pattern.HostLifecycle()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.disks = {}
        for count in (0, 1, 7):
            g = test_rim_pattern_probe.Geometry()
            g.setUp()
            self.addCleanup(g.doCleanups)
            g.build(count or 1, count != 0)
            g.handles[0].face.Select4 = lambda append, mark: t.choose(mark.Mark, t.axis)
            for h in g.handles:
                h.body = t.body
            self.disks[count] = g
        t.axis = self.disks[1].handles[0].face
        t.data.Axis = t.axis
        self.disks[7].handles[0].face = t.axis
        for cap, edge in zip(self.disks[7].handles[-2:], t.axis.GetEdges):
            cap.face.GetEdges[0] = edge
        t.ctx.entry.entities.resolve.return_value.binding.face = t.axis
        t.doc.IsOpenedReadOnly = False
        t.doc.GetPathName = "chamfer.SLDPRT"
        t.ctx.app.Visible = False
        t.ctx.app.GetDocumentCount = 1
        self.distance = .0005
        self.preflight = False
        self.settings = NS(Type=2, EqualDistance=False, TangentPropagation=False, GetEdgeCount=1,
                           GetFaceCount=0, LoopCount=0, GetEdgeChamferDistance=lambda _: self.distance,
                           AccessSelections=Mock(side_effect=self.access),
                           ReleaseSelectionAccess=Mock(spec=self.release, side_effect=self.release),
                           Edges=[self.disks[0].cuts[0].GetFaces[0].GetEdges[1]])
        self.bevel = bevel = NS(GetTypeName2="Chamfer", GetDefinition=self.settings,
                                Select2=lambda append, mark: t.choose(mark, bevel))
        t.registry[PARAMS["chamfer_id"]] = bevel
        t.tree.append(bevel)
        t.data.PatternFeatureArray = [bevel, t.seeds[0]]
        t.values = deepcopy(PARAMS)
        self.bind()
        for p in (patch.multiple(rim, _null_dispatch=lambda: None,
                                 observe_part_faces_with_handles=self.observe,
                                 observe_edge_geometry=test_rim_pattern_probe.probe.observe_edge_geometry,
                                 _list_features=host._list_features, _controls=host._controls),
                  patch.object(host.simple, "_guard", return_value={}),
                  patch.object(host, "_volume", lambda *_: self.disk().volume)):
            p.start()
            self.addCleanup(p.stop)

    def disk(self):
        return self.disks[0 if self.preflight else 7 if self.t.manager.CreateFeature.called else 1]

    def bind(self):
        disk = self.disk()
        for cut, real in zip(self.t.seeds, disk.cuts):
            cut.GetFaces = real.GetFaces
        if disk.bevel:
            self.bevel.GetFaceCount = 1
            self.bevel.GetFaces = disk.bevel.GetFaces

    def observe(self, *_):
        self.bind()
        return dict(ok=True, faces=self.disk().rows), self.disk().handles

    def access(self, doc, component):
        self.preflight = True
        self.bind()
        doc.GetUpdateStamp += 1
        return True

    def release(self):
        self.preflight = False
        self.bind()
        self.t.doc.GetUpdateStamp += 1

    def test_create_and_read_contract(self):
        self.contract()

    def two_cuts(self, reverse=False):
        t = self.t
        t.values.pop("stationary_ids")
        t.values.update(chamfer_cut_id="f-000002", seed_ids=["f-000003", "f-000002"])
        if reverse:
            t.values["seed_ids"].reverse()
        t.data.GetPatternFeatureCount = 3
        t.data.PatternFeatureArray = [t.seeds[0], self.bevel, t.seeds[1]]
        disk = self.disks[7]
        for i in range(1, 7):
            a = i*math.tau/7
            x, y = 2+11*math.cos(a)-3*math.sin(a), 1+11*math.sin(a)+3*math.cos(a)
            self.add_bore(disk, x, y, 1)

    def add_bore(self, disk, x, y, radius):
        edges = [test_rim_pattern_probe.circle(x, y, z, radius) for z in (0, 6)]
        area = math.pi * radius**2
        for cap, row, edge in zip(disk.handles[-2:], disk.rows[-2:], edges):
            cap.face.GetEdges.append(edge)
            cap.face.GetEdgeCount += 1
            row["area_mm2"] -= area
        wall = NS(GetEdges=edges, GetEdgeCount=2)
        disk.handles.insert(-2, NS(face=wall, body=self.t.body))
        disk.rows.insert(-2, dict(surface_kind="cylinder", area_mm2=math.tau*radius*6,
                                  surface_geometry={"cylinder": dict(axis_point_mm=[x, y, 0],
                                                                      radius_mm=radius, axis_direction=(0, 0, 1))}))
        disk.volume -= 6*area
        return NS(GetFaces=[wall])

    def test_two_cuts_read_and_create(self):
        self.two_cuts()
        self.contract()

    def test_order_independent_owner(self):
        self.two_cuts(reverse=True)
        self.contract()

    def test_wrong_chamfer_owner_never_writes(self):
        self.two_cuts()
        self.t.values["chamfer_cut_id"] = "f-000003"
        result = self.t.invoke()
        self.assertFalse(result["ok"])
        self.settings.AccessSelections.assert_not_called()
        self.t.manager.CreateFeature.assert_not_called()

    def test_plain_copy_missing_after_create(self):
        self.two_cuts()
        self.disks[7].rows.pop(-3)
        result = self.t.invoke()
        self.assertIn("face count", result["error"]["message"])
        self.t.manager.CreateFeature.assert_called_once()

    def test_mouth_intersection_with_plain_copy(self):
        proof = dict(axis_mm=[0, 0, 0], disk_mm=[0, 0, 0], normal=[0, 0, 1], radius_mm=30, depth_mm=6,
                     seeds=[dict(center_mm=[-10, 0, 0], radius_mm=1),
                            dict(center_mm=[12.1, 0, 0], radius_mm=1)], total_instances=2)
        self.assertEqual(len(radial.plan(proof)), 4)
        with self.assertRaisesRegex(ValueError, "overlap"):
            radial.rim_plan(proof, {1: (.5, False)})

    def fillet(self):
        self.t.values["fillet_id"] = self.t.values.pop("chamfer_id")
        self.bevel.GetTypeName2 = "Fillet"
        vars(self.settings).update(Type=0, ConicTypeForCrossSectionProfile=0, GetLoopCount=0,
                                   GetFeatureCount=0, GetHoldLineCount=0, GetSetbackVerticesCount=0,
                                   GetFaceCount=lambda _: 0, DefaultRadius=.0005, PropagateToTangentFaces=False,
                                   AsymmetricFillet=False, IsMultipleRadius=False, ConstantWidth=False,
                                   CurvatureContinuous=False, EnablePartialEdgeParameters=False)
        for n in (1, 7):
            g = self.disks[n]
            for row, handle in zip(g.rows, g.handles):
                if row["surface_kind"] != "cone":
                    continue
                x, y, _ = row["surface_geometry"]["cone"]["axis_point_mm"]
                handle.face.GetSurface = NS(IsTorus=True, TorusParams=[
                    x/1000, y/1000, .0055, 0., 0., -1., .002, .0005])
                row.update(surface_kind="unclassified", surface_geometry=dict(available=False),
                           area_mm2=math.pi*(math.pi-.5))
            g.volume = math.pi*(6*899-n*(1.5**2*5.5+2**2*.5-math.pi*.25+.5**3*2/3))

    def test_fillet_create_and_read_contract(self):
        self.fillet()
        self.contract("fillet", "radius_mm", "rounds")

    def mixed(self):
        self.two_cuts()
        t = self.t
        t.values["fillet_id"] = "f-000006"
        self.round_settings = NS(
            Type=0, ConicTypeForCrossSectionProfile=0, GetLoopCount=0, GetFeatureCount=0,
            GetHoldLineCount=0, GetSetbackVerticesCount=0, GetEdgeCount=1, GetFaceCount=lambda _: 0,
            DefaultRadius=.0004, PropagateToTangentFaces=False, AsymmetricFillet=False, IsMultipleRadius=False,
            ConstantWidth=False, CurvatureContinuous=False, EnablePartialEdgeParameters=False,
            AccessSelections=Mock(side_effect=self.access),
            ReleaseSelectionAccess=Mock(spec=self.release, side_effect=self.release),
            Edges=[self.disks[0].cuts[1].GetFaces[0].GetEdges[1]])
        self.round = rounded = NS(GetTypeName2="Fillet", GetDefinition=self.round_settings,
                                  Select2=lambda append, mark: t.choose(mark, rounded))
        t.registry[t.values["fillet_id"]] = rounded
        t.tree.insert(2, rounded)
        t.data.GetPatternFeatureCount = 4
        t.data.PatternFeatureArray = [self.bevel, t.seeds[1], rounded, t.seeds[0]]
        for n in (1, 7):
            g = self.disks[n]
            for row, h in list(zip(g.rows, g.handles)):
                cylinder = row["surface_geometry"].get("cylinder")
                if not cylinder or cylinder["radius_mm"] != 1:
                    continue
                x, y, _ = cylinder["axis_point_mm"]
                upper = h.face.GetEdges[1]
                trim = test_rim_pattern_probe.circle(x, y, 5.6, 1)
                h.face.GetEdges[1] = trim
                row["area_mm2"] -= math.tau*.4
                upper.radius_mm = 1.4
                surface = NS(IsTorus=True, TorusParams=[x/1000, y/1000, .0056, 0, 0, -1, .0014, .0004])
                face = NS(GetSurface=surface, GetEdges=[trim, upper], GetEdgeCount=2)
                g.rows[-1]["area_mm2"] -= math.pi*(1.4**2-1)
                g.rows.insert(-2, dict(surface_kind="unclassified", surface_geometry=dict(available=False),
                                       area_mm2=math.tau*.4*(1.4*math.pi/2-.4)))
                g.handles.insert(-2, NS(face=face, body=t.body))
                g.volume -= math.tau*.4**2*(1.4*(1-math.pi/4)-.4/6)
                if h.face is g.cuts[1].GetFaces[0]:
                    g.rounded = face

        def observe(*args):
            rows, handles = self.observe(*args)
            disk = self.disk()
            if disk is not self.disks[0]:
                self.round.GetFaceCount = 1
                self.round.GetFaces = [disk.rounded]
            return rows, handles

        p = patch.object(rim, "observe_part_faces_with_handles", side_effect=observe)
        p.start()
        self.addCleanup(p.stop)

    def test_mixed_create_and_verify_bind_both_rims(self):
        self.mixed()
        self.check_mixed()

    def add_cut(self, feature_id, distance, radius, *, stationary=False):
        t = self.t
        cut = NS(GetTypeName2="Cut", GetFaceCount=1, GetDefinition=t.seeds[0].GetDefinition)
        cut.Select2 = lambda append, mark: t.choose(mark, cut)
        t.registry[feature_id] = cut
        t.tree.append(cut)
        if stationary:
            t.values["stationary_ids"] = [feature_id]
        else:
            t.values["seed_ids"].insert(0, feature_id)
            t.data.GetPatternFeatureCount += 1
            t.data.PatternFeatureArray.insert(0, cut)
        for count, disk in self.disks.items():
            for i in range(1 if stationary else count or 1):
                a = i*math.tau/7
                bore = self.add_bore(disk, 2-distance*math.sin(a), 1+distance*math.cos(a), radius)
                if i == 0:
                    disk.cuts.append(bore)
        t.seeds.append(cut)

    def test_explicit_mixed_create_and_verify_with_plain_and_stationary_cuts(self):
        self.mixed()
        self.t.values["fillet_cut_id"] = "f-000003"
        self.add_cut("f-000007", 16, .75)
        self.add_cut("f-000008", 0, .5, stationary=True)
        self.check_mixed()

    def test_explicit_mixed_rejects_wrong_owner_among_three_before_write(self):
        self.mixed()
        self.t.values["fillet_cut_id"] = "f-000007"
        self.add_cut("f-000007", 16, .75)
        result = self.t.invoke()
        self.assertFalse(result["ok"])
        self.assertFalse(result["mutation"]["attempted"])
        self.t.manager.CreateFeature.assert_not_called()

    def check_mixed(self):
        t = self.t
        for operation in radial.OPERATIONS:
            if operation == radial.VERIFY:
                t.doc.IsOpenedReadOnly = True
                t.doc.GetSaveFlag = False
                t.values["feature_id"] = "f-000004"
                t.ctx.operation = operation
                t.ctx.expected_update_stamp = t.doc.GetUpdateStamp
            result = t.invoke()
            self.assertTrue(result["ok"], result.get("error"))
            verification = result["verification"]
            self.assertEqual(verification["chamfer"]["cut_id"], "f-000002")
            self.assertEqual(verification["fillet"]["cut_id"], "f-000003")
            self.assertEqual(len(verification["chamfer"]["cones"]), 7)
            self.assertEqual(len(verification["fillet"]["rounds"]), 7)
            self.assertEqual(len(verification["holes"]), 7*len(t.values["seed_ids"]))
            if "stationary_ids" in t.values:
                self.assertEqual(verification["stationary_holes"], [dict(center_mm=[2, 1, 0], radius_mm=.5)])
            request, reply = test_radial_pattern.example(operation)
            request["parameters"] = t.values
            original = reply["result"]
            original.update({k: deepcopy(v) for k, v in result.items() if k != "document"})
            original["document"].update(path=t.doc.GetPathName, modified=t.doc.GetSaveFlag,
                                        update_stamp=t.doc.GetUpdateStamp)
            radial.validate_reply(operation, reply, request)
            for key, value in (("cut_id", "f-000002"), ("radius_mm", .5)):
                with patch.dict(original["verification"]["fillet"], {key: value}):
                    with self.assertRaises(OperationResultInvalid):
                        radial.validate_reply(operation, reply, request)
        t.manager.CreateFeature.assert_called_once()
        self.assertEqual(self.settings.ReleaseSelectionAccess.call_count, 2)
        self.assertEqual(self.round_settings.ReleaseSelectionAccess.call_count, 2)

    def test_mixed_second_wrong_definition_releases_without_creation(self):
        self.mixed()
        self.round_settings.Edges = self.settings.Edges
        result = self.t.invoke()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["selection_access_attempted"])
        self.settings.ReleaseSelectionAccess.assert_called_once()
        self.round_settings.ReleaseSelectionAccess.assert_called_once()
        self.t.manager.CreateFeature.assert_not_called()

    def test_mixed_wrong_native_seed_membership_stops_after_single_creation(self):
        self.mixed()
        self.t.data.PatternFeatureArray[2] = self.bevel
        result = self.t.invoke()
        self.assertFalse(result["ok"])
        self.assertIn("membership", result["error"]["message"])
        self.assertTrue(result["mutation"]["creation_returned"])
        self.t.data.ReleaseSelectionAccess.assert_called_once()
        self.t.manager.CreateFeature.assert_called_once()

    def test_mixed_both_enlarged_mouths_must_clear(self):
        proof = dict(axis_mm=[0, 0, 0], disk_mm=[0, 0, 0], normal=[0, 0, 1],
                     radius_mm=30, depth_mm=6, total_instances=2, seeds=[
                         dict(center_mm=[10, 0, 0], radius_mm=1),
                         dict(center_mm=[12.8, 0, 0], radius_mm=1)])
        self.assertEqual(len(radial.rim_plan(proof, {0: (.5, False)})[0]), 2)
        self.assertEqual(len(radial.rim_plan(proof, {1: (.5, True)})[1]), 2)
        with self.assertRaisesRegex(ValueError, "overlap"):
            radial.rim_plan(proof, {0: (.5, False), 1: (.5, True)})

    def test_fillet_wrong_original_edge(self):
        self.fillet()
        self.test_wrong_chamfer_edge_releases_without_creation()

    def test_fillet_bad_radius_or_tangent_releases(self):
        self.fillet()
        for key, value in (("PropagateToTangentFaces", True), ("DefaultRadius", .0006)):
            with patch.object(self.settings, key, value):
                self.t.ctx.expected_update_stamp = self.t.doc.GetUpdateStamp
                self.assertFalse(self.t.invoke()["ok"])
        self.assertEqual(self.settings.ReleaseSelectionAccess.call_count, 2)
        self.t.manager.CreateFeature.assert_not_called()

    def test_foreign_unclassified_surface_is_not_a_torus(self):
        self.fillet()
        self.disks[1].handles[3].face.GetSurface.IsTorus = False
        self.assertFalse(self.t.invoke()["ok"])
        self.settings.AccessSelections.assert_not_called()
        self.t.manager.CreateFeature.assert_not_called()

    def test_wrong_last_torus_not_retried(self):
        self.fillet()
        self.disks[7].handles[-3].face.GetSurface.TorusParams[6] *= 1.1
        self.assertIn("torus", self.t.invoke()["error"]["message"])
        self.t.manager.CreateFeature.assert_called_once()

    def contract(self, family="chamfer", measure="distance_mm", surfaces="cones"):
        t = self.t
        for operation in radial.OPERATIONS:
            if operation == radial.VERIFY:
                t.doc.IsOpenedReadOnly = True
                t.doc.GetSaveFlag = False
                t.values["feature_id"] = "f-000004"
                t.ctx.operation = operation
                t.ctx.expected_update_stamp = t.doc.GetUpdateStamp
            result = t.invoke()
            self.assertTrue(result["ok"], result.get("error"))
            self.assertEqual(result["verification"][family][measure], .5)
            self.assertEqual(len(result["verification"][family][surfaces]), 7)
            self.assertEqual(len(result["verification"]["holes"]), 7*len(t.values["seed_ids"]))
            self.assertEqual(result["verification"][family]["cut_id"], "f-000002")
            request, reply = test_radial_pattern.example(operation)
            request["parameters"] = t.values
            original = reply["result"]
            original.update({k: deepcopy(v) for k, v in result.items() if k != "document"})
            original["document"].update(path=t.doc.GetPathName, modified=t.doc.GetSaveFlag,
                                        update_stamp=t.doc.GetUpdateStamp)
            radial.validate_reply(operation, reply, request)
            for field, bad in (("cut_id", "f-000003"), (measure, .4), (surfaces, [])):
                with patch.dict(original["verification"][family], {field: bad}):
                    with self.assertRaises(OperationResultInvalid):
                        radial.validate_reply(operation, reply, request)
            original["verification"][family][surfaces][3]["center_mm"][1] += .01
            with self.assertRaises(OperationResultInvalid):
                radial.validate_reply(operation, reply, request)
        t.manager.CreateFeature.assert_called_once()
        self.assertEqual(self.settings.ReleaseSelectionAccess.call_count, 2)
        self.assertEqual(t.ctx.entry.entities.retire_scope.call_count, 2)

    def test_wrong_chamfer_edge_releases_without_creation(self):
        self.settings.Edges = [deepcopy(self.settings.Edges[0])]
        result = self.t.invoke()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["selection_access_attempted"])
        self.settings.ReleaseSelectionAccess.assert_called_once()
        self.t.manager.CreateFeature.assert_not_called()

    def test_mouth_collision_before_access(self):
        # A 0.5 mm setback keeps 30 positions clear at R20.4. A larger one does not.
        proof = dict(axis_mm=[2, 1, 0], disk_mm=[2, 1, 0], normal=[0, 0, 1], radius_mm=30, depth_mm=6,
                     seeds=[dict(center_mm=[-2, 21, 0], radius_mm=1.5)], total_instances=30)
        self.assertEqual(len(radial.plan(proof)), 30)
        with self.assertRaisesRegex(ValueError, "overlap"):
            radial.rim_plan(proof, {0: (.7, False)})

    def test_unverified_equal_distance_mode_releases_without_creating(self):
        self.settings.EqualDistance = True
        self.assertIn("equal distance", self.t.invoke()["error"]["message"])
        self.settings.ReleaseSelectionAccess.assert_called_once()
        self.t.manager.CreateFeature.assert_not_called()

    def test_release_error_does_not_mask_first_failure(self):
        self.distance = .0006
        self.settings.ReleaseSelectionAccess.side_effect = RuntimeError("release refused")
        result = self.t.invoke()
        self.assertIn("distance", result["error"]["message"])
        self.assertEqual(result["cleanup_errors"], [dict(stage="release-chamfer", error="release refused")])
        self.t.manager.CreateFeature.assert_not_called()
        self.t.ctx.entry.entities.retire_scope.assert_called_once()

    def test_wrong_distance_stops(self):
        self.distance = .0006
        self.assertIn("distance", self.t.invoke()["error"]["message"])
        self.settings.ReleaseSelectionAccess.assert_called_once()
        self.t.manager.CreateFeature.assert_not_called()

    def test_omitted_or_reversed_roles_reject(self):
        with patch.dict(self.t.values):
            del self.t.values["chamfer_id"]
            self.assertFalse(self.t.invoke()["ok"])
        self.t.values["seed_ids"], self.t.values["stationary_ids"] = (
            self.t.values["stationary_ids"], self.t.values["seed_ids"])
        self.assertFalse(self.t.invoke()["ok"])
        self.settings.AccessSelections.assert_not_called()
        self.t.manager.CreateFeature.assert_not_called()

    def test_reject_foreign_cone_after_create(self):
        self.disks[7].bevel.GetFaces = [self.disks[7].handles[5].face]
        result = self.t.invoke()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["creation_returned"])
        self.t.manager.CreateFeature.assert_called_once()

    def test_refresh_rejects_foreign_face_before_creation(self):
        with patch.object(host, 'resolve_verified_reference', side_effect=[self.t.axis, object()]):
            result = self.t.invoke()
        self.assertIn("outer cylinder", result["error"]["message"])
        self.settings.ReleaseSelectionAccess.assert_called_once()
        self.t.manager.CreateFeature.assert_not_called()

    def test_partial_cone_rejected_before_selection(self):
        self.disks[1].rows[3]["area_mm2"] -= .1
        self.assertIn("cone", self.t.invoke()["error"]["message"])
        self.settings.AccessSelections.assert_not_called()
        self.t.manager.CreateFeature.assert_not_called()

    def test_wrong_input_mode(self):
        for target, attr, value in ((self.t.ctx.app, "Visible", True), (self.t.doc, "IsOpenedReadOnly", True),
                                     (self.t.doc, "GetSaveFlag", True), (self.t.doc, "GetPathName", "")):
            with patch.object(target, attr, value):
                self.assertFalse(self.t.invoke()["ok"])
        self.settings.AccessSelections.assert_not_called()
        self.t.manager.CreateFeature.assert_not_called()


class Routes(unittest.TestCase):
    def test_rim_owner_count_and_face_limit(self):
        one = dict(PARAMS, chamfer_cut_id="f-000002")
        eight = dict(one, seed_ids=["f-000002", *(f"f-{i:06}" for i in range(20, 27))],
                     total_instances=6, fillet_id="f-000006", fillet_cut_id="f-000026")
        for params in (one, eight):
            validate_operation_request(radial.CREATE, params, **CONTEXT)
        with self.assertRaisesRegex(ValueError, "64 faces"):
            validate_operation_request(radial.CREATE, dict(eight, total_instances=7), **CONTEXT)

    def test_explicit_owner_routes_and_preflight(self):
        values = dict(PARAMS, seed_ids=["f-000007", "f-000003", "f-000002"], stationary_ids=["f-000008"],
                      chamfer_cut_id="f-000002", fillet_id="f-000006", fillet_cut_id="f-000003")
        for operation in radial.OPERATIONS:
            params = dict(values, feature_id="f-000004") if operation == radial.VERIFY else values
            validate_operation_request(operation, params, **CONTEXT)
            self.assertEqual(radial.rim_owners(params), {"chamfer": 2, "fillet": 1})
            for key in ("chamfer_id", "fillet_id", "chamfer_cut_id", "fillet_cut_id"):
                with self.subTest(operation=operation, omitted=key), self.assertRaises(ValueError):
                    validate_operation_request(operation, {k: v for k, v in params.items() if k != key}, **CONTEXT)
            for owner in (params["chamfer_cut_id"], "f-000008", "f-000009"):
                with self.assertRaises(ValueError):
                    validate_operation_request(operation, dict(params, fillet_cut_id=owner), **CONTEXT)
            with self.assertRaises(ValueError):
                validate_operation_request(operation, dict(params, total_instances=13), **CONTEXT)
            argv = ["--request-id", REQUEST_ID, "feature", operation.split(".")[1]]
            if operation == radial.VERIFY:
                argv.append(params["feature_id"])
            argv += ["--axis-id", params["axis_id"], "--geometry-pattern", "on", "--total-instances", "7",
                     "--document", CONTEXT["document_id"], "--if-update-stamp", "12", "--lease", CONTEXT["lease_id"],
                     "--json", "--stationary-id", "f-000008"]
            for key in ("chamfer_id", "chamfer_cut_id", "fillet_id", "fillet_cut_id"):
                argv += ["--"+key.replace("_", "-"), params[key]]
            for seed in params["seed_ids"]:
                argv += ["--seed-id", seed]
            for route in ("cli", "mcp", "sdk.client"):
                with patch("swcli."+route+".call_daemon", side_effect=stale_reply) as wire:
                    if route == "cli":
                        with redirect_stdout(io.StringIO()):
                            self.assertEqual(cli.main(argv), 1)
                    elif route == "mcp":
                        DaemonBridge().call("execute", dict(operation=operation, parameters=params,
                                                           request_id=REQUEST_ID, **CONTEXT))
                    else:
                        Client().execute(operation, params, **CONTEXT, request_id=REQUEST_ID)
                    wire.assert_called_once()
                    self.assertEqual(wire.call_args.args, (operation, params))

    def test_contracts(self):
        for operation in radial.OPERATIONS:
            for multi in (False, True):
                self.route(operation, multi)

            self.route(operation, False, rounded=True)
            self.route(operation, True, rounded=True)

    def route(self, operation, multi, rounded=False):
        args = ["--request-id", REQUEST_ID, "feature", operation.split(".")[1]]
        params = deepcopy(PARAMS)
        if rounded and multi:
            params["fillet_id"] = "f-000006"
            args += ["--fillet-id", "f-000006"]
        elif rounded:
            params["fillet_id"] = params.pop("chamfer_id")
        if multi:
            params.pop("stationary_ids")
            params.update(seed_ids=["f-000002", "f-000003"], chamfer_cut_id="f-000002")
            for bad in (dict(chamfer_cut_id="f-000004"), dict(seed_ids=["f-000003"]), dict(total_instances=21)):
                with self.assertRaises(ValueError):
                    validate_operation_request(operation, dict(params, **bad), **CONTEXT)
            args += ["--chamfer-cut-id", "f-000002"]
        if operation == radial.VERIFY:
            params["feature_id"] = "f-000004"
            args.append(params["feature_id"])
        if rounded and multi:
            for bad in (dict(fillet_id=params["chamfer_id"]), dict(total_instances=16)):
                with self.assertRaises(ValueError):
                    validate_operation_request(operation, dict(params, **bad), **CONTEXT)
            missing_owner = {k: v for k, v in params.items() if k != "chamfer_cut_id"}
            with self.assertRaises(ValueError):
                validate_operation_request(operation, missing_owner, **CONTEXT)
        for bad in (dict(geometry_pattern=False), dict(seed_ids=["f-000001", "f-000003"]),
                    dict(simple_hole_id="f-000002"), dict(chamfer_id="f-000003"),
                    dict(axis_id="f-000007"), dict(total_instances=31)):
            with self.assertRaises(ValueError):
                validate_operation_request(operation, dict(params, **bad), **CONTEXT)
        args += ["--axis-id", params["axis_id"], "--seed-id", "f-000002",
                 "--seed-id" if multi else "--stationary-id", "f-000003",
                 "--fillet-id" if rounded and not multi else "--chamfer-id", "f-000005", "--geometry-pattern", "on", "--total-instances", "7",
                 "--document", CONTEXT["document_id"], "--if-update-stamp", "12",
                 "--lease", CONTEXT["lease_id"], "--json"]
        for route in ("cli", "sdk.client", "mcp"):
            with patch("swcli."+route+".call_daemon", side_effect=stale_reply) as wire:
                if route == "cli":
                    with redirect_stdout(io.StringIO()):
                        self.assertEqual(cli.main(args), 1)
                elif route == "mcp":
                    DaemonBridge().call("execute", dict(operation=operation, parameters=params,
                                                       request_id=REQUEST_ID, **CONTEXT))
                else:
                    method = getattr(Client().feature, operation.split(".")[1].replace("-", "_"))
                    method(**params, request_id=REQUEST_ID, **CONTEXT)
                wire.assert_called_once()
                self.assertEqual(wire.call_args.args, (operation, params))
