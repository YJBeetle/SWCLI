"""Both explicit targets must survive a single shared edit."""
from copy import deepcopy
from itertools import cycle
import json
import math
import sys
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

from swcli.cli import _typed_operation, build_parser
from swcli.daemon.operations import execute_operation
from swcli.hosts import windows_loft_configurations as configurations
from swcli.hosts.windows_circular_patterns import _settings
from swcli.hosts.windows_open_modes import open_modes_host_scope
from swcli.loft_edit import OP, digest
from swcli.loft_through_cut import CHECKS, CUT
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from swcli.sdk.runtime import ProtocolError
from tests.save_as_fixture import Variant
import test_loft_edit


class Configurations(test_loft_edit.LoftEditFixture):
    def setUp(self):
        super().setUp()
        self.prepare_resize("GHK", "GK")
        self.token = self.plan.pop("target_reference")
        self.plan.pop("target_body_index")
        self.plan["all_configurations"] = ["Default", "Peer"]
        self.stamps = {"Peer": 240}
        self.app.GetDocumentCount = 1
        self.app.Visible = False
        for feature in [self.cut, *self.profiles, *self.guides]:
            feature.reference = feature.Name.encode()
            self.objects[feature.reference] = feature
        self.doc.Extension.HasDesignTable = False
        self.doc.GetConfigurationByName = lambda n: Obj(Name=n, GetParent=None)
        self.doc.GetConfigurationCount = 2
        self.doc.GetConfigurationNames = ("Peer", "Default")
        self.doc.ShowConfiguration2 = Mock(side_effect=self.switch)
        self.doc.GetSaveFlag = lambda: self.cut.ModifyDefinition.called
        self.cut.GetDefinition.side_effect = [self.passive, self.data]*5
        self.start_patch("windows_loft_configurations._running_command", return_value=dict(ui_active=False))

    def switch(self, name):
        self.stamps[self.doc.ConfigurationManager.ActiveConfiguration.Name] = self.stamp
        self.doc.ConfigurationManager.ActiveConfiguration.Name = name
        self.stamp = self.stamps[name]
        return True

    def report(self, **kwargs):
        result = super().report()
        result["parametric"]["configuration"] = self.doc.ConfigurationManager.ActiveConfiguration.Name
        if hasattr(self, "pattern"):
            features = result["parametric"]["features"]
            features.append(dict(name=self.pattern.Name, kind="CirPattern", index=len(features),
                                 rolled_back=False, suppressed=False))
        if hasattr(self, "bore"):
            features = result["parametric"]["features"]
            raw = getattr(self, "bore_frame_kind", self.bore.GetTypeName2)
            features.append(dict(name="Bore", kind=raw, index=len(features),
                                 rolled_back=False, suppressed=False))
        if hasattr(self, "bore_finish"):
            features.append(dict(name=self.bore_finish.Name, kind=self.bore_finish.GetTypeName2, index=len(features),
                                 rolled_back=False, suppressed=False))
        return result

    def edit_owned(self):
        with open_modes_host_scope(True):
            return self.run_edit()

    def prepare_pattern(self, *, wall_radius=None):
        self.plan["expected_downstream_pattern"] = dict(
            feature_name="Pattern", feature_index=7, total_instances=4,
            seed_wall_points_mm=[[1.5, 15, 0]], seed_opening_point_mm=[2.2, 15, 0],
            wall_tolerance_mm=.01, minimum_opening_clearance_mm=.3,
        )
        faces = self.scope_body.faces
        axis = faces[0]
        axis._oleobj_ = object()
        self.cut._oleobj_ = object()
        axis.GetSurface = Obj(IsCylinder=True, CylinderParams=[0, .01, 0, 0, 1, 0, .005])
        axis.GetClosestPointOn = lambda *point: (.005, .015, 0., 0., 0.)
        # Use a single seed wall and three repeated walls. Nearest-point
        # coordinates belong to individual native face doubles.
        directions = [(1, 0), (0, -1), (-1, 0), (0, 1)]
        if wall_radius is None:
            wall_radius = lambda: .0015
        for i, (x, z) in enumerate(directions):
            face = faces[1] if i == 0 else self.native_object(f"pattern-wall-{i}", GetBody=lambda: self.scope_body)
            if i:
                faces.append(face)
            face._oleobj_ = object()
            face.GetSurface = Obj(IsCylinder=False)
            face.GetClosestPointOn = lambda _, y, __, x=x, z=z: (wall_radius()*x, y, wall_radius()*z, 0., 0.)
            if i == 0:
                self.cut.GetFaces = [face]
        self.pattern_data = Obj(**dict(_settings(False, 360, 4), EqualSpacing=True, GeometryPattern=True),
                                Axis=axis, PatternFeatureArray=[self.cut], GetPatternFeatureCount=1,
                                GetPatternFaceCount=0, GetPatternBodyCount=0, GetSkippedItemCount=0,
                                AccessSelections=Mock(side_effect=self.access),
                                ReleaseSelectionAccess=Mock(spec=lambda: None, side_effect=self.release))
        self.pattern = self.native_object("Pattern", Name="Pattern", GetTypeName2="CirPattern",
                                          IsFrozen=False, GetDefinition=self.pattern_data)
        by_name = self.doc.FeatureByName
        self.doc.FeatureByName = lambda name: self.pattern if name == self.pattern.Name else by_name(name)
        self.start_patch("windows_loft_downstream._null_dispatch", return_value=None)

    def test_downstream_pattern_plan_and_clients(self):
        self.prepare_pattern()
        result = self.edit_owned()
        self.assertTrue(result["ok"], result.get("error"))
        self.cut.ModifyDefinition.assert_called_once()
        self.assertEqual(self.doc.ForceRebuild3.call_count, 2)
        self.assertEqual(self.pattern_data.ReleaseSelectionAccess.call_count, 4)
        proof = result["loft_edit"]["downstream_pattern_checks"]
        self.assertEqual([(p["phase"], p["configuration"]) for p in proof], [
            ("peer-before", "Peer"), ("primary-before", "Default"),
            ("peer-after", "Peer"), ("primary-restored", "Default"),
        ])
        self.assertEqual([len(row["instances"]) for row in proof], [4]*4)
        self.assertEqual(proof[-1]["stamp_after"], result["document"]["update_stamp"])

        command = ["document", "edit-loft", "--document", self.ctx["document_id"], "--if-update-stamp", "12",
                   "--lease", self.ctx["lease_id"], "--plan", json.dumps(self.plan)]
        self.assertEqual(_typed_operation(build_parser().parse_args(command)),
                         (OP, self.plan, False, *self.ctx.values()))
        reply = dict(api_version="swcli/v1", success=True, request_id="id", duration_ms=1, result=result)
        with patch("swcli.sdk.client.call_daemon", return_value=reply):
            Client(session_id="writer").execute(OP, self.plan, **self.ctx, request_id="id").require_result()
        with patch("swcli.mcp.call_daemon", return_value=reply):
            request = dict(operation=OP, parameters=self.plan, request_id="id", **self.ctx)
            self.assertTrue(DaemonBridge(session_id="writer").call("execute", request)["success"])
        # A geometrically consistent witness with a false requested position
        # is rejected even if the receipt still claims success.
        bad = deepcopy(reply)
        wall = bad["result"]["loft_edit"]["downstream_pattern_checks"][0]["instances"][0]["walls"][0]
        wall["expected_mm"][1] += 1
        wall["nearest_mm"][1] += 1
        with patch("swcli.sdk.client.call_daemon", return_value=bad), self.assertRaises(ProtocolError):
            Client(session_id="writer").execute(OP, self.plan, **self.ctx, request_id="id")
        bad = deepcopy(result)
        bad["loft_edit"]["downstream_pattern_checks"].pop()
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, bad)

    def test_downstream_after_profile_replacement(self):
        self.prepare_pattern()
        self.plan.update(intent="replace-profiles", replacement=["P3", "P5"])
        result = self.edit_owned()
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["loft_edit"]["after"]["profiles"], ["P3", "P5"])
        self.assertEqual(len(result["loft_edit"]["downstream_pattern_checks"]), 4)
        self.cut.ModifyDefinition.assert_called_once()

    def prepare_changed_profile(self, *, rebuild_peer=True):
        changed = set()

        def configuration():
            return self.doc.ConfigurationManager.ActiveConfiguration.Name

        def rebuild(top):
            if rebuild_peer or configuration() == "Default":
                changed.add(configuration())
            return True

        self.prepare_pattern(wall_radius=lambda: .0017 if configuration() in changed else .0015)
        self.doc.ForceRebuild3.side_effect = rebuild
        self.plan.update(intent="replace-profiles", replacement=["P3", "P5"])
        self.plan["expected_downstream_pattern"].update(after_seed_wall_points_mm=[[1.7, 15, 0]],
                                                       after_seed_opening_point_mm=[2.3, 15, 0])

    def test_downstream_replacement_proves_new_walls_in_each_configuration(self):
        self.prepare_changed_profile()
        result = self.edit_owned()
        self.assertTrue(result["ok"], result.get("error"))
        rows = result["loft_edit"]["downstream_pattern_checks"]
        self.assertEqual([row["instances"][0]["walls"][0]["expected_mm"][0] for row in rows], [1.5, 1.5, 1.7, 1.7])
        self.assertEqual([row["instances"][0]["opening_expected_mm"][0] for row in rows], [2.2, 2.2, 2.3, 2.3])
        for row in rows[:2]:
            for instance in row["instances"]:
                self.assertAlmostEqual(instance["after_wall_distances_mm"][0], .2)
        self.cut.ModifyDefinition.assert_called_once()

        reply = dict(api_version="swcli/v1", success=True, request_id="id", duration_ms=1, result=result)
        with patch("swcli.sdk.client.call_daemon", return_value=reply):
            Client(session_id="writer").document.edit_loft(**self.plan, **self.ctx, request_id="id").require_result()
        with patch("swcli.mcp.call_daemon", return_value=reply):
            request = dict(operation=OP, parameters=self.plan, request_id="id", **self.ctx)
            self.assertTrue(DaemonBridge(session_id="writer").call("execute", request)["success"])
        for phase, fields in ((0, dict(after_wall_distances_mm=[0.])),
                              (2, dict(opening_expected_mm=[2.2, 15, 0]))):
            bad = deepcopy(reply)
            bad["result"]["loft_edit"]["downstream_pattern_checks"][phase]["instances"][0].update(fields)
            with patch("swcli.sdk.client.call_daemon", return_value=bad), self.assertRaises(ProtocolError):
                Client(session_id="writer").execute(OP, self.plan, **self.ctx, request_id="id")

    def test_downstream_replacement_already_present_refused_before_commit(self):
        self.prepare_changed_profile()
        self.plan["expected_downstream_pattern"]["after_seed_wall_points_mm"] = [[1.5, 15.1, 0]]
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("already present before editing", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.cut.ModifyDefinition.assert_not_called()

    def test_downstream_replacement_stale_peer_walls_refused_after_commit(self):
        self.prepare_changed_profile(rebuild_peer=False)
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("instance wall", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.cut.ModifyDefinition.assert_called_once()

    def test_downstream_replacement_requires_paired_distinct_points(self):
        self.prepare_changed_profile()
        settings = self.plan["expected_downstream_pattern"]
        plans = [dict(self.plan, intent="replace-guides", replacement=["G", "K"])]
        missing = dict(settings)
        del missing["after_seed_opening_point_mm"]
        for downstream in (missing, dict(settings, after_seed_wall_points_mm=settings["seed_wall_points_mm"]),
                           dict(settings, after_seed_opening_point_mm=settings["after_seed_wall_points_mm"][0])):
            plans.append(dict(self.plan, expected_downstream_pattern=downstream))
        for plan in plans:
            with self.assertRaises(ValueError):
                validate_operation_request(OP, plan, **self.ctx)

    def test_downstream_wrong_seed_stops_before_commit(self):
        self.prepare_pattern()
        self.pattern_data.PatternFeatureArray = [self.guides[0]]
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("wrong downstream pattern seed", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.pattern_data.ReleaseSelectionAccess.assert_called_once()
        self.cut.ModifyDefinition.assert_not_called()

    def test_downstream_opening_on_axis_cannot_witness_every_instance(self):
        self.prepare_pattern()
        self.plan["expected_downstream_pattern"]["seed_opening_point_mm"] = [0, 15, 0]
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("opening witnesses overlap across instances", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.pattern_data.ReleaseSelectionAccess.assert_called_once()
        self.cut.ModifyDefinition.assert_not_called()

    def test_downstream_opening_overlap_rejected_in_received_proof(self):
        self.prepare_pattern()
        result = self.edit_owned()
        self.assertTrue(result["ok"], result.get("error"))
        self.plan["expected_downstream_pattern"]["seed_opening_point_mm"] = [0, 15, 0]
        result["loft_edit"]["plan_sha256"] = digest(self.plan)
        reply = dict(api_version="swcli/v1", success=True, request_id="id", duration_ms=1, result=result)
        with patch("swcli.sdk.client.call_daemon", return_value=reply), \
                self.assertRaisesRegex(ProtocolError, "opening witnesses overlap across instances"):
            Client(session_id="writer").document.edit_loft(**self.plan, **self.ctx, request_id="id")

    def test_downstream_wall_on_two_equally_close_faces_stops_before_commit(self):
        self.prepare_pattern()
        axis = self.pattern_data.Axis
        axis.GetClosestPointOn = lambda *point: (.0015000000001, .015, 0., 0., 0.)
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("ambiguous downstream instance wall", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.pattern_data.ReleaseSelectionAccess.assert_called_once()
        self.cut.ModifyDefinition.assert_not_called()

    def prepare_bore(self):
        feature_index = self.plan.get("expected_downstream_pattern", self.plan)["feature_index"]+1
        self.plan[CUT] = dict(feature_name="Bore", feature_index=feature_index, diameter_mm=1.2,
                              opening_centers_mm=[[0, 0, 0], [0, 30, 0]])
        body = self.scope_body
        for face in body.faces:
            if not hasattr(face, "_oleobj_"):
                face._oleobj_ = object()
        self.bore_wall = wall = self.native_object(
            "bore-wall", _oleobj_=object(), GetBody=lambda: body, GetArea=math.pi*1.2*30/1e6,
            FaceInSurfaceSense=True,
            GetSurface=Obj(IsPlane=False, IsCylinder=True, CylinderParams=[0, 0, 0, 0, 1, 0, .0006]),
        )
        wall.GetClosestPointOn = lambda x, y, z: (.0006*x/math.hypot(x, z), y, .0006*z/math.hypot(x, z), 0., 0.)
        self.bore_definition = Obj(GetEndCondition=lambda forward: 1, BothDirections=False,
                                   IsThinFeature=False, GetDraftWhileExtruding=lambda forward: False)
        self.bore = self.native_object("Bore", Name="Bore", GetTypeName2="Cut", IsFrozen=False,
                                       GetFaceCount=1, GetFaces=[wall], GetDefinition=self.bore_definition)
        wall.GetFeature = self.bore
        wall.GetEdges = []
        self.bore_caps = []
        for end, (level, sign) in enumerate(((0., -1), (.03, 1))):
            cap = self.native_object(
                f"bore-cap-{end}", _oleobj_=object(), GetBody=lambda: body,
                GetArea=.00005, FaceInSurfaceSense=False, Normal=[0, sign, 0],
                GetSurface=Obj(IsPlane=True, IsCylinder=False, PlaneParams=[0, sign, 0, 0, level, 0]),
                GetClosestPointOn=lambda x, y, z, level=level: (x, level, z, 0., 0.),
            )
            endpoint = (.0006, level, 0.)
            rim = self.native_object(
                f"bore-rim-{end}", _oleobj_=object(), GetBody=lambda: body, GetTwoAdjacentFaces2=[cap, wall],
                GetCurve=Obj(IsLine=False, IsCircle=True, CircleParams=[0, level, 0, 0, 1, 0, .0006]),
                GetCurveParams3=Obj(CurveType=3002, Sense=True, StartPoint=endpoint, EndPoint=endpoint,
                                    UMinValue=0., UMaxValue=math.tau),
            )
            cap.GetLoopCount = 1
            cap.GetLoops = [Obj(IsOuter=False, GetEdgeCount=1, GetEdges=[rim])]
            wall.GetEdges.append(rim)
            self.bore_caps.append(cap)
        wall.GetEdgeCount = 2
        body.faces.extend([wall, *self.bore_caps])
        lookup = self.doc.FeatureByName
        self.doc.FeatureByName = lambda name: self.bore if name == "Bore" else lookup(name)

    def prepare_mouth(self, kind, opening_index, size):
        plan = self.plan[CUT]
        plan["mouth"] = dict(feature_name="Mouth", feature_index=plan["feature_index"]+1,
                             kind=kind, opening_index=opening_index, size_mm=size)
        body = self.scope_body
        wall = self.bore_wall
        cap = self.bore_caps[opening_index]
        outer = wall.GetEdges[opening_index]
        sign = 2*opening_index-1
        level = .03*opening_index
        inner_level = level-sign*size/1000
        lip = (0., 1., 0.)
        shape = Obj(IsPlane=False, IsCylinder=False, IsCone=kind == "chamfer", IsTorus=kind == "fillet")
        if kind == "chamfer":
            shape.ConeParams2 = [0, inner_level, 0, *lip, .0006, math.pi/4, 0, 0, 0]
            area = math.pi*(1.2+size)*size*math.sqrt(2)
        else:
            shape.TorusParams = [0, inner_level, 0, *lip, (.6+size)/1000, size/1000]
            area = math.tau*size*((.6+size)*math.pi/2-size)
        face = self.native_object("mouth-face", _oleobj_=object(), GetBody=lambda: body, GetArea=area/1e6,
                                  FaceInSurfaceSense=True, GetSurface=shape,
                                  GetClosestPointOn=lambda *args: ((.6+size)/1000, level, 0., 0., 0.))
        self.bore_finish = self.native_object("Mouth", Name="Mouth", GetTypeName2=kind.capitalize(),
                                              IsFrozen=False, GetFaces=[face], GetFaceCount=1)
        face.GetFeature = self.bore_finish
        inner_point = (.0006, inner_level, 0.)
        inner = self.native_object(
            "mouth-inner", _oleobj_=object(), GetBody=lambda: body, GetTwoAdjacentFaces2=[wall, face],
            GetCurve=Obj(IsLine=False, IsCircle=True, CircleParams=[0, inner_level, 0, *lip, .0006]),
            GetCurveParams3=Obj(CurveType=3002, Sense=True, StartPoint=inner_point, EndPoint=inner_point,
                                UMinValue=0., UMaxValue=math.tau),
        )
        outer.GetTwoAdjacentFaces2 = [cap, face]
        outer_radius = (.6+size)/1000
        outer.GetCurve.CircleParams[-1] = outer_radius
        outer.GetCurveParams3.StartPoint = outer.GetCurveParams3.EndPoint = (outer_radius, level, 0.)
        face.GetEdges, face.GetEdgeCount = [outer, inner], 2
        wall.GetEdges[opening_index] = inner
        wall.GetArea = math.pi*1.2*(30-size)/1e6
        body.faces.append(face)
        lookup = self.doc.FeatureByName
        self.doc.FeatureByName = lambda name: self.bore_finish if name == "Mouth" else lookup(name)
        return face, inner

    def test_downstream_chamfer_and_pattern_survive_profile_replacements(self):
        self.prepare_changed_profile()
        self.prepare_two_replacements()
        self.prepare_bore()
        self.prepare_mouth("chamfer", 1, .2)
        result = self.edit_owned()
        self.assertTrue(result["ok"], result.get("error"))
        for row in result["loft_edit"][CHECKS]:
            mouth = row["mouth"]
            self.assertEqual((mouth["raw_type"], mouth["native_type"]), ("Chamfer", "Chamfer"))
            self.assertAlmostEqual(mouth["inner_center_mm"][1], 29.8)
            self.assertEqual(mouth["outer_center_mm"], [0, 30, 0])
            self.assertAlmostEqual(mouth["outer_radius_mm"], .8)
            self.assertAlmostEqual(row["wall_area_mm2"], math.pi*1.2*29.8)
        self.assertEqual(len(result["loft_edit"]["downstream_pattern_checks"]), 4)
        reply = dict(api_version="swcli/v1", success=True, request_id="id", duration_ms=1, result=result)
        with patch("swcli.sdk.client.call_daemon", return_value=reply):
            Client(session_id="writer").execute(OP, self.plan, **self.ctx, request_id="id").require_result()
        request = dict(operation=OP, parameters=self.plan, request_id="id", **self.ctx)
        with patch("swcli.mcp.call_daemon", return_value=reply):
            self.assertTrue(DaemonBridge(session_id="writer").call("execute", request)["success"])
        command = ["document", "edit-loft", "--document", self.ctx["document_id"], "--if-update-stamp", "12",
                   "--lease", self.ctx["lease_id"], "--plan", json.dumps(self.plan)]
        self.assertEqual(_typed_operation(build_parser().parse_args(command)), (OP, self.plan, False, *self.ctx.values()))

        bad = deepcopy(result)
        bad["loft_edit"][CHECKS][-1]["mouth"]["area_mm2"] *= 2
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, bad)

    def test_downstream_fillet_must_share_the_cut_rim(self):
        self.prepare_bore()
        _, inner = self.prepare_mouth("fillet", 1, .15)
        inner.GetTwoAdjacentFaces2 = [self.bore_wall, self.bore_caps[1]]
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("does not reach the specified mouth finish", result["error"]["message"])
        self.cut.ModifyDefinition.assert_not_called()

    def test_downstream_mouth_cannot_consume_entire_cylindrical_wall(self):
        self.prepare_bore()
        self.prepare_mouth("chamfer", 1, .2)
        self.plan[CUT]["mouth"]["size_mm"] = 30
        with self.assertRaisesRegex(ValueError, "invalid downstream mouth finish size"):
            validate_operation_request(OP, self.plan, **self.ctx)

    def test_pattern_and_through_cut_survive_two_profile_replacements(self):
        self.prepare_changed_profile()
        self.prepare_two_replacements()
        self.prepare_bore()
        self.bore.GetTypeName2, self.bore.GetTypeName = "ICE", "Cut"
        result = self.edit_owned()
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["parametric"]["features"][-1]["kind"], "ICE")
        evidence = result["loft_edit"]
        rows = evidence[CHECKS]
        self.assertEqual([row["phase"] for row in rows], ["peer-before", "primary-before", "peer-after", "primary-restored"])
        self.assertEqual([row["stamp"] for row in rows], [row["stamp_after"] for row in evidence["downstream_pattern_checks"]])
        for row in rows:
            self.assertEqual((row["raw_type"], row["native_type"]), ("ICE", "Cut"))
            self.assertEqual(row["opening_centers_mm"], [[0, 0, 0], [0, 30, 0]])
            self.assertAlmostEqual(row["diameter_mm"], 1.2)
            self.assertAlmostEqual(row["wall_area_mm2"], math.pi*1.2*30)
        self.cut.ModifyDefinition.assert_called_once()

        command = ["document", "edit-loft", "--document", self.ctx["document_id"], "--if-update-stamp", "12",
                   "--lease", self.ctx["lease_id"], "--plan", json.dumps(self.plan)]
        self.assertEqual(_typed_operation(build_parser().parse_args(command)), (OP, self.plan, False, *self.ctx.values()))
        reply = dict(api_version="swcli/v1", success=True, request_id="id", duration_ms=1, result=result)
        with patch("swcli.sdk.client.call_daemon", return_value=reply):
            Client(session_id="writer").execute(OP, self.plan, **self.ctx, request_id="id").require_result()
        request = dict(operation=OP, parameters=self.plan, request_id="id", **self.ctx)
        with patch("swcli.mcp.call_daemon", return_value=reply):
            self.assertTrue(DaemonBridge(session_id="writer").call("execute", request)["success"])

        moved = deepcopy(reply)
        for row in moved["result"]["loft_edit"][CHECKS]:
            for point in row["opening_centers_mm"]:
                point[0] += .2
        with patch("swcli.sdk.client.call_daemon", return_value=moved), self.assertRaises(ProtocolError):
            Client(session_id="writer").execute(OP, self.plan, **self.ctx, request_id="id")
        wrong_type = deepcopy(reply)
        wrong_type["result"]["loft_edit"][CHECKS][-1]["raw_type"] = "Cut"
        with patch("swcli.sdk.client.call_daemon", return_value=wrong_type), self.assertRaises(ProtocolError):
            Client(session_id="writer").execute(OP, self.plan, **self.ctx, request_id="id")
        broken_stamp = deepcopy(result)
        broken_stamp["loft_edit"][CHECKS][0]["stamp"] += 1
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, broken_stamp)

    def test_downstream_through_cut_without_pattern_accepts_reversed_opening_order(self):
        self.prepare_bore()
        self.plan[CUT]["opening_centers_mm"].reverse()
        result = self.edit_owned()
        self.assertTrue(result["ok"], result.get("error"))
        evidence = result["loft_edit"]
        self.assertNotIn("downstream_pattern_checks", evidence)
        self.assertEqual([(row["raw_type"], row["native_type"]) for row in evidence[CHECKS]], [("Cut", "Cut")]*4)
        self.assertEqual([row["opening_centers_mm"] for row in evidence[CHECKS]],
                         [self.plan[CUT]["opening_centers_mm"]]*4)

    def test_downstream_ice_boss_refused_before_reading_geometry(self):
        self.prepare_pattern()
        self.prepare_bore()
        self.bore.GetTypeName2, self.bore.GetTypeName = "ICE", "Boss"
        self.bore.GetFaceCount = Mock(side_effect=AssertionError("unexpected face read"))
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("frame='ICE', raw='ICE', native='Boss'", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.bore.GetFaceCount.assert_not_called()
        self.pattern_data.AccessSelections.assert_not_called()
        self.cut.ModifyDefinition.assert_not_called()

    def test_downstream_direct_raw_type_must_match_frame(self):
        self.prepare_bore()
        self.bore_frame_kind = "Cut"
        self.bore.GetTypeName2, self.bore.GetTypeName = "ICE", "Cut"
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("frame='Cut', raw='ICE', native='Cut'", result["error"]["message"])
        self.cut.ModifyDefinition.assert_not_called()

    def test_downstream_blind_cut_refused_before_commit(self):
        self.prepare_pattern()
        self.prepare_bore()
        self.bore_definition.GetEndCondition = lambda forward: 0
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("single-direction through-all downstream Cut", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.cut.ModifyDefinition.assert_not_called()

    def test_downstream_through_cut_rim_must_be_an_inner_loop(self):
        self.prepare_bore()
        self.bore_caps[1].GetLoops[0].IsOuter = True
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("rim is not a unique inner cap loop", result["error"]["message"])
        self.cut.ModifyDefinition.assert_not_called()

    def test_downstream_through_cut_wall_reference_change_after_commit(self):
        self.prepare_bore()

        def rebuild(top):
            self.objects[self.bore_wall.reference] = self.bore_caps[0]
            return True

        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.assertIn("downstream Cut or wall reference changed", result["error"]["message"])
        self.cut.ModifyDefinition.assert_called_once()

    def test_downstream_through_cut_requires_dual_config_and_distinct_feature(self):
        self.prepare_pattern()
        self.prepare_bore()
        cut = self.plan[CUT]
        single = dict(self.plan)
        del single["all_configurations"], single["expected_downstream_pattern"]
        conflict = dict(self.plan, **{CUT: dict(cut, feature_index=self.plan["expected_downstream_pattern"]["feature_index"])})
        for request in (single, conflict):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, request, **self.ctx)

    def test_missing_rebuilt_peer_instance(self):
        self.prepare_pattern()
        wall = self.scope_body.faces[-1]

        def rebuild(top):
            if self.doc.ConfigurationManager.ActiveConfiguration.Name == "Peer":
                wall.GetClosestPointOn = lambda *point: (.003, .015, .003, 0., 0.)
            return True

        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("instance wall", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.assertEqual(self.pattern_data.ReleaseSelectionAccess.call_count, 3)
        self.cut.ModifyDefinition.assert_called_once()

    def test_downstream_release_failure_preserves_uncertainty(self):
        self.prepare_pattern()
        self.pattern_data.ReleaseSelectionAccess.side_effect = RuntimeError("release failed")
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertFalse(result["loft_edit"]["configuration_restored"])
        self.assertEqual(self.doc.ShowConfiguration2.call_count, 1)
        self.cut.ModifyDefinition.assert_not_called()

    def test_downstream_contract_requires_distinct_points_and_patterns(self):
        self.prepare_pattern()
        downstream = self.plan["expected_downstream_pattern"]
        for patch_values in (dict(seed_opening_point_mm=downstream["seed_wall_points_mm"][0]),
                             dict(feature_name="Cut"), dict(feature_index=6), dict(total_instances=1)):
            with self.subTest(patch_values=patch_values), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.plan, expected_downstream_pattern=dict(
                    downstream, **patch_values)), **self.ctx)
        del self.plan["all_configurations"]
        with self.assertRaises(ValueError):
            validate_operation_request(OP, self.plan, **self.ctx)

    def test_peer_rebuilt_handles_require_original_reference(self):
        def rebuild(top):
            if self.doc.ConfigurationManager.ActiveConfiguration.Name == "Peer":
                from copy import copy
                fresh = copy(self.cut)
                prior = self.doc.FeatureByName
                self.doc.FeatureByName = lambda name: fresh if name == fresh.Name else prior(name)
                self.objects[fresh.reference] = fresh
            return True
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.edit_owned()
        self.assertTrue(result["ok"], result.get("error"))

    def test_peer_conflicting_cut_reference(self):
        def rebuild(top):
            if self.doc.ConfigurationManager.ActiveConfiguration.Name == "Peer":
                self.objects[self.cut.reference] = self.guides[0]
            return True
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("cut reference changed", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.cut.ModifyDefinition.assert_called_once()

    def test_both_configs(self):
        self.check_clients()

    def test_insert_in_both(self):
        self.prepare_resize("GK", "GHK")
        self.check_clients()

    def test_added_guide_owned_by_peer(self):
        self.prepare_resize("GK", "GHK")
        manager = self.doc.ConfigurationManager
        self.guides[1].GetOwnerFeature = lambda: self.cut if manager.ActiveConfiguration.Name == "Peer" else None
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("already consumed", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.cut.ModifyDefinition.assert_not_called()

    def test_added_guide_reference_changed_on_peer_rebuild(self):
        self.prepare_resize("GK", "GHK")

        def rebuild(top):
            if self.doc.ConfigurationManager.ActiveConfiguration.Name == "Peer":
                self.objects[self.guides[1].reference] = self.guides[0]
            return True

        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("sketch identity", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.cut.ModifyDefinition.assert_called_once()

    def test_added_guide_intersection_drift_on_peer(self):
        self.prepare_resize("GK", "GHK")
        original = self.pierce.side_effect

        def drift(app, feature, equation, sections):
            points = original(app, feature, equation, sections)
            if (feature.Name == "H" and self.cut.ModifyDefinition.called
                    and self.doc.ConfigurationManager.ActiveConfiguration.Name == "Peer"):
                points[0][0] += .01
            return points

        self.pierce.side_effect = drift
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("intersections changed", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.cut.ModifyDefinition.assert_called_once()

    def test_insert_rejects_reordered_or_lost_guides(self):
        self.prepare_resize("GK", "GHK")
        for replacement in ("KHG", "GHL"):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.plan, replacement=list(replacement)), **self.ctx)

    def test_replace_profile_in_both(self):
        self.plan.update(intent="replace-profiles", replacement=["P3", "P5"])
        self.check_clients()

    def prepare_two_replacements(self):
        extras = {name: self.native_object(name, Name=name, GetTypeName2="ProfileFeature",
                                          _oleobj_=object(), GetOwnerFeature=None) for name in ("P6", "P7")}
        self.data.Profiles = self.profiles[:]
        self.data.GetProfileCount = 3
        self.profiles.extend(extras.values())
        by_name = self.doc.FeatureByName
        self.doc.FeatureByName = lambda name: extras[name] if name in extras else by_name(name)
        self.plan.update(intent="replace-profiles", feature_index=8,
                         profiles=["P3", "P4", "P5"], replacement=["P3", "P6", "P7"])
        if "expected_downstream_pattern" in self.plan:
            self.plan["expected_downstream_pattern"]["feature_index"] = 9

    def test_multiple_profile_replacements_then_separate_guide_steps(self):
        self.prepare_resize("GK", "GHK")
        self.prepare_changed_profile()
        self.prepare_two_replacements()
        self.prepare_bore()
        self.prepare_mouth("fillet", 0, .15)
        self.cut.GetDefinition.side_effect = cycle((self.passive, self.data))
        dirty = False

        def commit(*args):
            nonlocal dirty
            dirty = True
            return self.commit(*args)

        def save(*args):
            nonlocal dirty
            self.assertTrue(dirty)
            dirty = False
            self.stamp += 1
            return True

        self.cut.ModifyDefinition.side_effect = commit
        self.doc.GetSaveFlag = lambda: dirty
        self.doc.Save3 = Mock(side_effect=save)
        result = self.edit_owned()
        self.assertTrue(result["ok"], result.get("error"))
        for row in result["loft_edit"]["configuration_checks"][1:]:
            self.assertEqual(row["profiles"], ["P3", "P6", "P7"])
            self.assertEqual(row["guides"], ["G", "K"])
        self.ctx["expected_update_stamp"] = result["document"]["update_stamp"]

        proof = self.plan["expected_downstream_pattern"]
        proof["seed_wall_points_mm"] = proof.pop("after_seed_wall_points_mm")
        proof["seed_opening_point_mm"] = proof.pop("after_seed_opening_point_mm")
        self.plan.update(intent="replace-guides", profiles=["P3", "P6", "P7"], replacement=["G", "H", "K"])
        rejected = self.edit_owned()
        self.assertFalse(rejected["attempted"], rejected.get("error"))
        self.cut.ModifyDefinition.assert_called_once()

        client = Obj(VARIANT=Variant)
        modules = {"win32com.client": client, "win32com": Obj(client=client),
                   "pythoncom": Obj(VT_BYREF=0x4000, VT_I4=3)}
        for old, new in (("GK", "GHK"), ("GHK", "GK")):
            with patch.dict(sys.modules, modules), patch.object(sys, "platform", "win32"):
                receipt = execute_operation(self.app, "document.save", {}, documents=self.registry,
                                            session_id="writer", **self.ctx)
            validate_operation_result("document.save", receipt)
            self.assertTrue(receipt["ok"], receipt.get("error"))
            self.assertFalse(receipt["document_after"]["modified"])
            self.ctx["expected_update_stamp"] = receipt["document_after"]["update_stamp"]
            self.plan.update(guides=list(old), replacement=list(new))
            result = self.edit_owned()
            self.assertTrue(result["ok"], result.get("error"))
            self.assertEqual(len(result["loft_edit"][CHECKS]), 4)
            self.assertEqual([row["mouth"]["opening_index"] for row in result["loft_edit"][CHECKS]], [0]*4)
            for row in result["loft_edit"]["configuration_checks"][1:]:
                self.assertEqual(row["profiles"], ["P3", "P6", "P7"])
                self.assertEqual(row["guides"], list(new))
            self.ctx["expected_update_stamp"] = result["document"]["update_stamp"]
        self.assertEqual(self.cut.ModifyDefinition.call_count, 3)
        self.assertEqual(self.doc.Save3.call_count, 2)

    def test_second_replacement_consumed_on_peer_identifies_sketch(self):
        self.prepare_two_replacements()
        manager = self.doc.ConfigurationManager
        self.profiles[-1].GetOwnerFeature = lambda: self.cut if manager.ActiveConfiguration.Name == "Peer" else None
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("replacement already consumed: P7", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.cut.ModifyDefinition.assert_not_called()

    def test_last_primary_preflight_rejects_drift_on_retained_section(self):
        self.prepare_two_replacements()
        changed = False
        original_rebind = configurations._rebind

        def rebind(*args):
            nonlocal changed
            pair = original_rebind(*args)
            if self.doc.ShowConfiguration2.call_count == 2:
                changed = True
            return pair

        def pierce(app, feature, eq, sections):
            drift = .01 if changed and sections == ["P3", "P6", "P7"] else 0
            return [[ord(feature.Name), 0, drift], [ord(feature.Name), 1, 0], [ord(feature.Name), 2, 0]]

        self.start_patch("windows_loft_edit._section", side_effect=lambda app, doc, feature, stamp: feature.Name)
        self.start_patch("windows_loft_configurations._rebind", side_effect=rebind)
        self.pierce.side_effect = pierce
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertIn("retained profile intersections changed", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.cut.ModifyDefinition.assert_not_called()

    def test_profile_receipt_drift(self):
        self.plan.update(intent="replace-profiles", replacement=["P3", "P5"])
        result = self.edit_owned()
        self.assertTrue(result["ok"])
        result["loft_edit"]["intersections_after_mm"][0][0][0] += .01
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, result)

    def test_reject_profile_reordering_or_count_change(self):
        for names in (["P4", "P5"], ["P3", "P4"], ["P3", "P4", "P5"]):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.plan, intent="replace-profiles", replacement=names), **self.ctx)

    def test_replacement_profile_consumed_on_peer(self):
        self.plan.update(intent="replace-profiles", replacement=["P3", "P5"])
        manager = self.doc.ConfigurationManager
        self.profiles[2].GetOwnerFeature = lambda: self.cut if manager.ActiveConfiguration.Name == "Peer" else None
        result = self.edit_owned()
        self.assertIn("already consumed", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.cut.ModifyDefinition.assert_not_called()

    def test_old_peer_profile_unresolved_after_commit(self):
        self.plan.update(intent="replace-profiles", replacement=["P3", "P5"])

        def rebuild(top):
            if self.doc.ConfigurationManager.ActiveConfiguration.Name == "Peer":
                self.objects[self.profiles[1].reference] = self.profiles[2]
            return True

        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.edit_owned()
        self.assertIn("sketch identity", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.cut.ModifyDefinition.assert_called_once()

    def test_peer_still_references_old_profile(self):
        self.plan.update(intent="replace-profiles", replacement=["P3", "P5"])

        def rebuild(top):
            if self.doc.ConfigurationManager.ActiveConfiguration.Name == "Peer":
                self.data.Profiles = self.profiles[:2]
            return True

        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.cut.ModifyDefinition.assert_called_once()

    def check_clients(self):
        validate_operation_request(OP, self.plan, **self.ctx)
        result = self.edit_owned()
        self.assertTrue(result["ok"], result.get("error"))
        self.cut.ModifyDefinition.assert_called_once()
        self.assertEqual(self.doc.ForceRebuild3.call_count, 2)
        self.assertEqual(self.data.ReleaseSelectionAccess.call_count, 4)
        proof = result["loft_edit"]
        self.assertTrue(proof["configuration_restored"])
        for field in ("profiles", "guides"):
            after = self.plan["replacement"] if self.plan["intent"] == "replace-" + field else self.plan[field]
            self.assertEqual([c[field] for c in proof["configuration_checks"]], [self.plan[field], after, after])
        command = ["document", "edit-loft", "--document", self.ctx["document_id"], "--if-update-stamp", "12",
                   "--lease", self.ctx["lease_id"], "--plan", json.dumps(self.plan)]
        self.assertEqual(_typed_operation(build_parser().parse_args(command)),
                         (OP, self.plan, False, *self.ctx.values()))
        reply = dict(api_version="swcli/v1", success=True, request_id="id", duration_ms=1, result=result)
        with patch("swcli.sdk.client.call_daemon", return_value=reply):
            client = Client(session_id="writer")
            client.document.edit_loft(**self.plan, **self.ctx, request_id="id").require_result()
            with self.assertRaises(ProtocolError):
                client.execute(OP, dict(self.plan, all_configurations=["Default", "Other"]), **self.ctx, request_id="id")
        with patch("swcli.mcp.call_daemon", return_value=reply):
            request = dict(operation=OP, parameters=self.plan, request_id="id", **self.ctx)
            self.assertTrue(DaemonBridge(session_id="writer").call("execute", request)["success"])
        for change in (dict(rebuilt=False), dict(released=False), dict(configuration="Other"),
                       dict(profiles=["P4", "P3"]), dict(guides=["H"])):
            bad = deepcopy(result)
            bad["loft_edit"]["configuration_checks"][1].update(change)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)

    def test_invalid_contract(self):
        for change in (dict(all_configurations=["Peer", "Default"]), dict(all_configurations=["Default", "default"]),
                       dict(target_reference=self.token, target_body_index=0), dict(replacement=["G", "K", "L"])):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.plan, **change), **self.ctx)

    def test_unowned(self):
        self.assertFalse(self.run_edit()["attempted"])
        self.doc.ShowConfiguration2.assert_not_called()

    def test_unplanned(self):
        self.doc.GetConfigurationCount = 3
        self.assertFalse(self.edit_owned()["attempted"])
        self.doc.ShowConfiguration2.assert_not_called()

    def test_peer_drift(self):
        self.data.FeatureScopeBodies = [self.other]
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.cut.ModifyDefinition.assert_not_called()

    def test_partial_write(self):
        self.doc.ForceRebuild3.side_effect = [True, False]
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.cut.ModifyDefinition.assert_called_once()

    def test_uncertain_return(self):
        self.doc.ShowConfiguration2.side_effect = lambda name: self.switch(name) if name == "Peer" else False
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertFalse(result["loft_edit"]["configuration_restored"])
        self.assertEqual(self.doc.ShowConfiguration2.call_count, 2)
        self.cut.ModifyDefinition.assert_not_called()

    def test_stale_primary_before_commit(self):
        def drift(name):
            if name == "Default":
                self.stamps[name] += 1
            return self.switch(name)
        self.doc.ShowConfiguration2.side_effect = drift
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertTrue(result["may_have_changed"])
        self.cut.ModifyDefinition.assert_not_called()

    def test_wrong_peer_sources_after_rebuild(self):
        def rebuild(top):
            if self.doc.ConfigurationManager.ActiveConfiguration.Name == "Peer":
                self.data.GuideCurves = self.guides
            return True
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertTrue(result["loft_edit"]["configuration_restored"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.cut.ModifyDefinition.assert_called_once()

    def test_preserve_single_configuration_default(self):
        del self.plan["all_configurations"]
        self.assertFalse(self.edit_owned()["attempted"])
        self.doc.ShowConfiguration2.assert_not_called()

    def test_peer_release_failure_never_switches_during_uncertain_access(self):
        self.data.ReleaseSelectionAccess.side_effect = RuntimeError("release failed")
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertEqual(self.doc.ShowConfiguration2.call_count, 1)
        self.assertFalse(result["loft_edit"]["configuration_restored"])
        self.assertGreaterEqual(len(result["cleanup_errors"]), 2)
        self.cut.ModifyDefinition.assert_not_called()

    def test_abandon_restoration_after_unexpected_peer_stamp(self):
        def drift():
            self.stamp += 5
        self.data.ReleaseSelectionAccess.side_effect = drift
        self.data.FeatureScopeBodies = [self.other]
        result = self.edit_owned()
        self.assertFalse(result["ok"])
        self.assertFalse(result["loft_edit"]["configuration_restored"])
        self.assertEqual(self.doc.ShowConfiguration2.call_count, 1)
        self.assertTrue(result["cleanup_errors"])
        self.cut.ModifyDefinition.assert_not_called()
