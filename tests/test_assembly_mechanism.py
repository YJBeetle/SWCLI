"""COM doubles exercise the actual registry, host, persistence anchors and reply validator."""
from copy import deepcopy
import unittest
from unittest import mock

from swcli import assembly_mechanism as drive, cli, mcp
from swcli.assembly_mate_contracts import CREATE, EDIT, TARGETS
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.sdk import Client
import test_assembly_distance_edit as fixture


class MechanismTests(unittest.TestCase):
    def setUp(self):
        self.base = fixture.DistanceEditTests()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.fx = self.base.fx
        self.doc = self.base.doc
        self.params = dict(self.base.values, expected_distance_mm=7.5, distance_mm=13.375)
        self.context = {k: v for k, v in self.fx.context.items() if k != "session_id"}
        self.base.feature.ModifyDefinition.side_effect = self.solve

    def solve(self, data, doc, component):
        self.assertIs(doc, self.doc)
        self.assertIsNone(component.value)
        self.assertIs(data, self.base.data)
        self.base.floating.Transform2.ArrayData[9] = data.Distance
        self.doc.GetSaveFlag = True
        self.doc.stamp_reader.return_value += 1
        return True

    def create_guide(self, axial=True, explicit=False):
        if axial:
            self.fx.mates.f.source_faces[1].GetSurface().CylinderParams = (0, 0, 0, 1, 0, 0, .003)
        def solve(draft):
            pose = deepcopy(self.base.floating.Transform2)
            guide = self.fx.create_native(draft)
            self.base.floating.Transform2 = pose
            guide.GetErrorCode2 = self.base.feature.GetErrorCode2
            return guide
        self.doc.CreateMate.side_effect = solve
        params = self.fx.values("concentric", 1)
        if explicit:
            params["alignment"] = "aligned"
        result = self.fx.call(CREATE, params)
        if not axial:
            self.assertFalse(result["mutation"]["attempted"], result)
            self.doc.CreateMate.assert_not_called()
            return
        self.assertTrue(result["ok"], result)
        self.doc.GetSaveFlag = False
        self.context["expected_update_stamp"] = self.fx.context["expected_update_stamp"] = result["update_stamp"]
        targets = self.fx.call(TARGETS, {})
        self.params.update(snapshot_id=targets["snapshot_id"], mate_id=targets["mates"][0]["mate_id"],
                           guide_mate_id=targets["mates"][1]["mate_id"])
        self.doc.EditRebuild3.reset_mock()

    def test_switch_during_guide_creation_stops_before_rebuild(self):
        self.fx.mates.f.source_faces[1].GetSurface().CylinderParams = (0, 0, 0, 1, 0, 0, .003)

        def switched(draft):
            guide = self.fx.create_native(draft)
            self.fx.app.ActiveDoc = self.fx.mates.part
            return guide

        self.doc.CreateMate.side_effect = switched
        result = self.fx.call(CREATE, self.fx.values("concentric", 1))
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["type"], "AssemblyNotActive")
        self.assertTrue(all(result["mutation"].values()))
        self.doc.CreateMate.assert_called_once()
        self.doc.EditRebuild3.assert_not_called()
        self.doc.Save3.assert_not_called()
        self.fx.app.ActivateDoc3.assert_not_called()
        self.assertIs(self.fx.app.ActiveDoc, self.fx.mates.part)

    def test_switch_during_guided_distance_modify_stops_before_rebuild(self):
        self.create_guide()

        def switched(*args):
            self.solve(*args)
            self.fx.app.ActiveDoc = self.fx.mates.part
            return True

        self.base.feature.ModifyDefinition.side_effect = switched
        result = self.fx.call(EDIT, self.params)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["type"], "AssemblyNotActive")
        self.assertTrue(all(result["mutation"].values()))
        self.assertNotIn("drive", result)
        self.base.feature.ModifyDefinition.assert_called_once()
        self.doc.EditRebuild3.assert_not_called()
        self.doc.Save3.assert_not_called()
        self.fx.app.ActivateDoc3.assert_not_called()
        self.assertIs(self.fx.app.ActiveDoc, self.fx.mates.part)

    def test_guide_lease_lost_during_create_stops_before_rebuild(self):
        self.fx.mates.f.source_faces[1].GetSurface().CylinderParams = (0, 0, 0, 1, 0, 0, .003)

        def expired(draft):
            guide = self.fx.create_native(draft)
            self.fx.documents.release_lease(self.fx.context["lease_id"], session_id="mates")
            return guide

        self.doc.CreateMate.side_effect = expired
        result = self.fx.call(CREATE, self.fx.values("concentric", 1))
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.doc.CreateMate.assert_called_once()
        self.doc.EditRebuild3.assert_not_called()
        self.doc.Save3.assert_not_called()

    def test_path_change_during_distance_modify_stops_before_rebuild(self):
        def moved(*args):
            self.solve(*args)
            self.doc.GetPathName = "changed.SLDASM"
            return True

        self.base.feature.ModifyDefinition.side_effect = moved
        result = self.fx.call(EDIT, self.params)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["type"], "AssemblyMateStale")
        self.assertTrue(all(result["mutation"].values()))
        self.doc.EditRebuild3.assert_not_called()

    def test_distance_lease_lost_during_modify_stops_before_rebuild(self):
        def expired(*args):
            self.solve(*args)
            self.fx.documents.release_lease(self.fx.context["lease_id"], session_id="mates")
            return True

        self.base.feature.ModifyDefinition.side_effect = expired
        result = self.fx.call(EDIT, self.params)
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.base.feature.ModifyDefinition.assert_called_once()
        self.doc.EditRebuild3.assert_not_called()

    def test_distance_dirty_stamp_and_pending_rebuild_are_legal(self):
        def pending(*args):
            self.solve(*args)
            self.doc.Extension.NeedsRebuild2 = 1
            return True

        def rebuild():
            self.doc.Extension.NeedsRebuild2 = 0
            return True

        self.base.feature.ModifyDefinition.side_effect = pending
        self.doc.EditRebuild3.side_effect = rebuild
        result = self.fx.call(EDIT, self.params)
        self.assertTrue(result["ok"], result)
        self.assertNotEqual(result["update_stamp"], self.context["expected_update_stamp"])
        self.doc.EditRebuild3.assert_called_once()

    def test_one_distance_solve_without_a_guide(self):
        result = self.fx.call(EDIT, self.params)
        self.assertTrue(result["ok"], result)
        self.assertNotIn("guide", result["drive"])
        self.assertAlmostEqual(result["drive"]["translation_mm"][0], 5.875)
        self.doc.Save3.assert_not_called()

    def test_guided_roundtrip_and_stale_authority(self):
        self.create_guide()
        for old, new in ((7.5, 13.375), (13.375, 7.5)):
            self.params.update(expected_distance_mm=old, distance_mm=new)
            result = self.fx.call(EDIT, self.params)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["drive"]["previous_guide"]["mate_id"], self.params["guide_mate_id"])
            self.assertAlmostEqual(result["drive"]["translation_mm"][0], new-old)
            self.doc.GetSaveFlag = False
            self.fx.context["expected_update_stamp"] = result["update_stamp"]
            stale = self.fx.call(EDIT, self.params)
            self.assertFalse(stale["mutation"]["attempted"])
            targets = self.fx.call(TARGETS, {})
            self.params.update(snapshot_id=targets["snapshot_id"], mate_id=targets["mates"][0]["mate_id"],
                               guide_mate_id=targets["mates"][1]["mate_id"])
        self.assertEqual(self.base.feature.ModifyDefinition.call_count, 2)
        self.assertEqual(self.doc.EditRebuild3.call_count, 2)
        self.doc.Save3.assert_not_called()

    def test_reversed_guide_rejected_without_consuming_distance_snapshot(self):
        self.fx.mates.f.source_faces[1].GetSurface().CylinderParams = (0, 0, 0, 1, 0, 0, .003)
        existing = self.fx.call(TARGETS, {})
        params = dict(self.fx.values("concentric", 1), alignment="anti-aligned")
        result = self.fx.call(CREATE, params)
        self.assertFalse(result["ok"])
        self.assertIn("empty MateGroup", result["error"]["message"])
        self.assertFalse(any(result["mutation"].values()))
        self.assertNotIn("concentric_reference", result)
        self.doc.CreateMateData.assert_not_called()
        self.doc.CreateMate.assert_not_called()
        self.doc.EditRebuild3.assert_not_called()
        self.assertEqual(self.fx.call(TARGETS, {}), existing)
        self.create_guide(explicit=True)
        edited = self.fx.call(EDIT, self.params)
        self.assertTrue(edited["ok"], edited)
        self.assertEqual(edited["drive"]["guide"]["alignment"], "aligned")
        self.assertNotIn("concentric_reference", edited)
        for side in ("guide", "previous_guide"):
            bad = deepcopy(edited)
            bad["drive"][side]["alignment"] = "anti-aligned"
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(EDIT, bad)
        self.doc.CreateMate.assert_called_once()
        self.base.feature.ModifyDefinition.assert_called_once()

    def test_changed_guide_draft_direction_is_rejected_before_create(self):
        from swcli.hosts import windows_assembly_mate_create as host
        original = host._stage

        def changed(*args):
            draft = original(*args)
            draft.MateAlignment = 1
            return draft

        self.fx.mates.f.source_faces[1].GetSurface().CylinderParams = (0, 0, 0, 1, 0, 0, .003)
        with mock.patch.object(host, "_stage", side_effect=changed):
            r = self.fx.call(CREATE, dict(self.fx.values("concentric", 1), alignment="aligned"))
        self.assertIn("concentric draft changed", r["error"]["message"])
        self.assertFalse(any(r["mutation"].values()))
        self.doc.CreateMate.assert_not_called()

    def test_native_guide_direction_changes_are_rejected_before_distance_setter(self):
        self.create_guide()
        self.fx.mates.features[1].GetSpecificFeature2.Alignment = 1
        for rows in self.fx.mates.returned:
            rows[1].Alignment = 1
        r = self.fx.call(EDIT, self.params)
        self.assertIn("only aligned", r["error"]["message"])
        self.assertFalse(any(r["mutation"].values()))
        self.base.data.setter.assert_not_called()
        self.base.feature.ModifyDefinition.assert_not_called()
        self.doc.Save3.assert_not_called()

    def test_guide_must_be_normal_to_distance_faces(self):
        self.create_guide(axial=False)

    def test_wrong_guide_count_lock_and_old_value_stop_before_setter(self):
        self.create_guide()
        for params in (dict(self.params, guide_mate_id="am-"+"e"*64),
                       dict(self.params, expected_distance_mm=7.7),
                       {k: v for k,v in self.params.items() if k != "guide_mate_id"}):
            self.assertFalse(self.fx.call(EDIT, params)["mutation"]["attempted"])
        self.fx.mates.features[1].GetDefinition.LockRotation = True
        self.assertFalse(self.fx.call(EDIT, self.params)["mutation"]["attempted"])
        self.base.data.setter.assert_not_called()
        self.base.feature.ModifyDefinition.assert_not_called()

    def test_unsolved_guide_preserves_first_write(self):
        self.create_guide()
        def offset(*args):
            self.solve(*args)
            self.base.floating.Transform2.ArrayData[10] += .0001
            return True
        self.base.feature.ModifyDefinition.side_effect = offset
        result = self.fx.call(EDIT, self.params)
        self.assertFalse(result["ok"])
        self.assertIn("guide axes", result["error"]["message"])
        self.assertTrue(all(result["mutation"].values()))
        self.assertNotIn("drive", result)
        self.base.feature.ModifyDefinition.assert_called_once()
        self.doc.Save3.assert_not_called()

    def test_guide_identity_must_resolve_after_solve(self):
        self.create_guide()
        def replace(*args):
            self.solve(*args)
            self.fx.mates.features[1].persist = b"feature-replacement"
            return True
        self.base.feature.ModifyDefinition.side_effect = replace
        result = self.fx.call(EDIT, self.params)
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.base.feature.ModifyDefinition.assert_called_once()

    def test_invalid_combinations(self):
        for changes in (dict(guide_mate_id=self.params["mate_id"]), dict(expected_distance_mm=.09),
                        dict(expected_distance_mm=True), dict(distance_mm=100.1), dict(distance_mm=7.500001),
                        dict(distance_mm=0), dict(fixed_face_index=1), dict(distance_mm=float("nan"))):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_operation_request(EDIT, dict(self.params, **changes), **self.context)
        with self.assertRaises(ValueError):
            validate_operation_request(EDIT, dict(self.base.values, guide_mate_id="am-"+"e"*64), **self.context)

    def test_public_transports_and_forged_receipts(self):
        self.create_guide()
        p, c = self.params, self.context
        tokens = ["assembly", "mates", "edit", p["mate_id"], "--snapshot-id", p["snapshot_id"],
                  "--expected-distance-mm", "7.5", "--distance-mm", "13.375", "--guide-mate-id", p["guide_mate_id"],
                  "--document", c["document_id"], "--if-update-stamp", str(c["expected_update_stamp"]),
                  "--lease", c["lease_id"], "--json"]
        self.assertEqual(cli._typed_operation(cli.build_parser().parse_args(tokens))[1], p)
        result = self.fx.call(EDIT, p)
        self.assertTrue(result["ok"], result)
        reply = dict(api_version="swcli/v1", request_id="drive", success=True, duration_ms=1, result=result)
        c["request_id"] = "drive"
        with mock.patch("swcli.sdk.client.call_daemon", return_value=reply) as wire:
            Client(session_id="mates").assembly.mates.edit(**p, **c)
            self.assertEqual(wire.call_args.args, (EDIT, p))
        with mock.patch.object(mcp, "call_daemon", return_value=reply) as wire:
            response = mcp.DaemonBridge(session_id="mates").call("execute", dict(operation=EDIT, parameters=p, **c))
            self.assertTrue(response["success"], response)
            self.assertEqual(wire.call_args.args, (EDIT, p))
        for change in (dict(guide_mate_id="am-"+"e"*64), dict(snapshot_id="mc-"+"0"*64),
                       dict(distance_mm=15), dict(expected_distance_mm=6)):
            with self.assertRaises(ValueError):
                drive.validate_reply(EDIT, reply, dict(c, session_id="mates", parameters=dict(p, **change)))
        for fault in (lambda d: d["guide"].update(kind="parallel"), lambda d: d.pop("guide"),
                      lambda d: d.update(translation_mm=[0,0,0]), lambda d: d.update(root_normal=[0,0,2])):
            bad = deepcopy(result)
            fault(bad["drive"])
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(EDIT, bad)
