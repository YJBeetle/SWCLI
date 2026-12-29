"""Mixed pattern probe controls without booting SOLIDWORKS."""
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts.ci import probe_mixed_pattern as probe
from swcli.radial_pattern import plan
import test_radial_pattern


class MixedProbe(unittest.TestCase):
    def setUp(self):
        t = self.host = test_radial_pattern.HostLifecycle()
        t.setUp()
        self.addCleanup(t.doCleanups)
        hole = t.add_stationary()
        t.fixed.clear()
        t.seeds.append(hole)
        hole.GetTypeName2 = "SketchHole"
        hole.Select2.side_effect = lambda append, mark: t.choose(mark, hole)
        for i, item in enumerate(t.seeds):
            item.Name = str(i)
        t.feature.Name = "mixed"
        t.p.pop("stationary_holes")
        t.p.update(axis_mm=[2, 1, 0], disk_mm=[2, 1, 0], seeds=probe.expected(1))
        t.data.GetPatternFeatureCount = 3
        t.data.PatternFeatureArray = t.seeds[::-1]
        self.path = Path("copy.SLDPRT")
        t.doc.GetPathName = str(self.path)
        t.ctx.app.Visible = False
        t.ctx.app.GetDocumentCount = 1
        self.records = []

        def observe(*args):
            facts, handles = t.observe()
            handles[2].reference = b"outer"
            facts["faces"][2]["surface_geometry"]["cylinder"]["axis_point_mm"] = [2, 1, 0]
            return facts, handles

        def guard(*args, **kwargs):
            return dict(configuration="Default", modified=t.doc.GetSaveFlag, read_only=t.doc.IsOpenedReadOnly,
                        update_stamp=t.doc.GetUpdateStamp, path=t.doc.GetPathName)

        for module, key, fn in ((probe.radial, "observe_part_faces_with_handles", observe),
                                (probe.simple, "_guard", guard), (probe, "_scope", lambda *_: None)):
            p = patch.object(module, key, fn)
            p.start()
            self.addCleanup(p.stop)

    def exercise(self, read=False):
        t = self.host
        self.attempt = dict(action="private.mixed-pattern", cleanup_errors=[], mutation={})
        return probe._experiment(t.ctx.app, t.doc, self.path, read, self.attempt,
                                 lambda **row: self.records.append(row))

    def test_mixed_creation_and_readback(self):
        t = self.host
        created = self.exercise()
        self.assertEqual(created["seed_types"], ["Cut", "Cut", "SketchHole"])
        self.assertEqual(len(created["after"]["holes"]), 21)
        self.assertEqual(len(plan(created["after"])), 21)
        t.doc.IsOpenedReadOnly = True
        t.doc.GetSaveFlag = False
        self.assertEqual(self.exercise(True), created)
        t.manager.CreateFeature.assert_called_once()
        t.doc.ForceRebuild3.assert_called_once_with(False)
        self.assertEqual(t.data.ReleaseSelectionAccess.call_count, 2)
        self.assertEqual(t.selection, [])

    def test_public_write_requires_explicit_mixed_seed(self):
        t = self.host
        t.values.pop("stationary_ids")
        t.values["seed_ids"] = [*t.values["seed_ids"], "f-000005"]
        result = t.invoke()
        self.assertFalse(result["ok"])
        self.assertFalse(any(result["mutation"].values()))
        t.manager.CreateFeature.assert_not_called()

    def test_hole_wizard_is_not_simple_hole(self):
        self.host.seeds[2].GetTypeName2 = "HoleWzd"
        with self.assertRaisesRegex(ValueError, "tree"):
            self.exercise()
        self.host.manager.CreateFeature.assert_not_called()

    def test_wrong_hole_position_before_selection(self):
        self.host.p["seeds"][2]["center_mm"][0] += 0.3
        with self.assertRaisesRegex(ValueError, "missing or ambiguous"):
            self.exercise()
        self.host.manager.CreateFeature.assert_not_called()

    def test_independent_copy_slot_check(self):
        facts = dict(self.host.p, holes=probe.expected(7))
        facts["holes"][19]["center_mm"][1] += 1
        with self.assertRaisesRegex(ValueError, "missing or ambiguous"):
            probe.check_geometry(facts, 1, True)

    def test_wrong_definition_stops_without_retry_and_releases(self):
        t = self.host
        t.data.PatternFeatureArray = [t.seeds[0], t.seeds[1], t.seeds[0]]
        with self.assertRaisesRegex(ValueError, "membership"):
            self.exercise()
        self.assertTrue(self.attempt["mutation"]["creation_returned"])
        t.manager.CreateFeature.assert_called_once()
        t.data.ReleaseSelectionAccess.assert_called_once()

    def test_unproven_hole_scope_stops_before_creation(self):
        with patch.object(probe, "_scope", side_effect=RuntimeError("missing scope")):
            with self.assertRaisesRegex(RuntimeError, "missing scope"):
                self.exercise()
        self.host.manager.CreateFeature.assert_not_called()

    def public_reader(self, *, create=False):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from swcli.radial_pattern import VERIFY

        t = self.host
        if create:
            t.values.update(simple_hole_id="f-000005")
        else:
            self.exercise()
            t.doc.IsOpenedReadOnly = True
            t.doc.GetSaveFlag = False
            t.ctx.expected_update_stamp = t.doc.GetUpdateStamp
            t.ctx.operation = VERIFY
            t.values.update(feature_id="f-000004")
        t.values.pop("stationary_ids")
        t.values["seed_ids"] = [*t.values["seed_ids"], "f-000005"]
        d = SimpleNamespace(Diameter=.006, Type=1, ReverseDirection=False, DraftWhileExtruding=False,
                            DraftAngle=0., FeatureScope=True, AutoSelect=False,
                            GetFeatureScopeBodiesCount=-1, FeatureScopeBodies=[t.body])
        t.seeds[-1].GetDefinition = d

        def access(doc, component):
            self.assertIs(doc, t.doc)
            doc.GetUpdateStamp += 1
            d.GetFeatureScopeBodiesCount = 1
            return True

        def release():
            t.doc.GetUpdateStamp += 1
            d.GetFeatureScopeBodiesCount = -1

        d.AccessSelections = Mock(side_effect=access)
        d.ReleaseSelectionAccess = Mock(spec=release, side_effect=release)
        p = patch.multiple(probe.simple, _cast_definition=lambda x: x, _null_dispatch=lambda: None,
                           single_body=lambda _: t.body)
        p.start()
        self.addCleanup(p.stop)
        return t, d

    def test_creation_checks_scope_before_and_after_one_call(self):
        t, d = self.public_reader(create=True)
        t.values["seed_ids"].reverse()
        d.Diameter = .004
        t.p["seeds"][2]["radius_mm"] = 2.
        result = t.invoke()
        self.assertTrue(result["ok"], result.get("error"))
        self.assertTrue(all(result["mutation"].values()))
        self.assertEqual(result["simple_hole_id"], "f-000005")
        self.assertEqual(result["verification"]["simple_hole"]["diameter_mm"], 4.)
        self.assertEqual(result["verification"]["seeds"][0]["radius_mm"], 2.)
        self.assertEqual(len(result["verification"]["holes"]), 21)
        self.assertEqual(d.AccessSelections.call_count, 2)
        self.assertEqual(d.ReleaseSelectionAccess.call_count, 2)
        t.manager.CreateFeature.assert_called_once()
        t.doc.ForceRebuild3.assert_called_once()
        t.ctx.entry.entities.retire_scope.assert_called_once()

    def test_explicit_role_and_clean_state_required_before_access(self):
        t, d = self.public_reader(create=True)
        with patch.dict(t.values, simple_hole_id="f-000002"):
            self.assertFalse(any(t.invoke()["mutation"].values()))
        for target, attr, value in ((t.doc, "GetSaveFlag", True), (t.doc, "IsOpenedReadOnly", True),
                                    (t.doc, "GetPathName", ""), (t.ctx.app, "Visible", True)):
            with patch.object(target, attr, value):
                result = t.invoke()
                self.assertFalse(result["ok"])
                self.assertFalse(any(result["mutation"].values()))
        d.AccessSelections.assert_not_called()
        t.manager.CreateFeature.assert_not_called()

    def test_foreign_body_in_preflight_never_creates(self):
        t, d = self.public_reader(create=True)
        d.FeatureScopeBodies = [object()]
        result = t.invoke()
        self.assertIn("scope differs", result["error"]["message"])
        self.assertEqual(result["mutation"], dict(attempted=False, creation_returned=False,
                                                 may_have_changed=True, selection_access_attempted=True))
        d.ReleaseSelectionAccess.assert_called_once()
        t.manager.CreateFeature.assert_not_called()
        t.ctx.entry.entities.retire_scope.assert_called_once()

    def test_wrong_rebound_outer_face_after_scope_stops(self):
        t, d = self.public_reader(create=True)
        with patch.object(probe.radial, "resolve_verified_reference", side_effect=[t.axis, object()]):
            result = t.invoke()
        self.assertIn("outer face", result["error"]["message"])
        d.ReleaseSelectionAccess.assert_called_once()
        t.manager.CreateFeature.assert_not_called()

    def test_stamp_drift_after_preflight_before_selection_stops(self):
        t, d = self.public_reader(create=True)
        def resolve(*_):
            if d.ReleaseSelectionAccess.called:
                t.doc.GetUpdateStamp += 1
            return t.axis
        with patch.object(probe.radial, "resolve_verified_reference", side_effect=resolve):
            result = t.invoke()
        self.assertIn("part changed", result["error"]["message"])
        t.manager.CreateFeature.assert_not_called()

    def test_scope_stamp_advance_is_not_creation_evidence(self):
        t, d = self.public_reader(create=True)
        def unchanged_stamp(data):
            new = t.create(data)
            t.doc.GetUpdateStamp -= 1
            return new
        t.manager.CreateFeature.side_effect = unchanged_stamp
        result = t.invoke()
        self.assertIn("did not advance", result["error"]["message"])
        d.ReleaseSelectionAccess.assert_called_once()
        t.data.AccessSelections.assert_not_called()
        t.manager.CreateFeature.assert_called_once()

    def test_changed_hole_direction_fails_after_creation(self):
        t, d = self.public_reader(create=True)
        def flip(data):
            d.ReverseDirection = True
            return t.create(data)
        t.manager.CreateFeature.side_effect = flip
        result = t.invoke()
        self.assertIn("definition changed", result["error"]["message"])
        self.assertEqual(d.ReleaseSelectionAccess.call_count, 2)
        t.manager.CreateFeature.assert_called_once()

    def test_failed_second_scope_does_not_repeat_creation(self):
        t, d = self.public_reader(create=True)
        def change(data):
            d.FeatureScopeBodies = [object()]
            return t.create(data)
        t.manager.CreateFeature.side_effect = change
        result = t.invoke()
        self.assertIn("scope differs", result["error"]["message"])
        self.assertTrue(all(result["mutation"].values()))
        self.assertEqual(d.ReleaseSelectionAccess.call_count, 2)
        t.manager.CreateFeature.assert_called_once()

    def test_public_read_exact_definition_and_seed(self):
        t, d = self.public_reader()
        result = t.invoke()
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["verification"]["simple_hole"],
                         dict(feature_id="f-000005", diameter_mm=6., scope_body_count=1, released=True))
        self.assertFalse(result["mutation"]["attempted"])
        self.assertTrue(result["mutation"]["selection_access_attempted"])
        self.assertFalse(result["document"]["modified"])
        self.assertEqual(result["document"]["update_stamp"], t.ctx.expected_update_stamp+2)
        d.ReleaseSelectionAccess.assert_called_once()
        t.manager.CreateFeature.assert_called_once()
        t.doc.ForceRebuild3.assert_called_once()
        t.ctx.entry.entities.retire_scope.assert_called_once()

    def test_dirty_visible_writable_or_missing_path_rejected_before_access(self):
        t, d = self.public_reader()
        for target, attr, value in ((t.doc, "GetSaveFlag", True), (t.doc, "IsOpenedReadOnly", False),
                                    (t.doc, "GetPathName", ""), (t.ctx.app, "Visible", True)):
            with patch.object(target, attr, value):
                result = t.invoke()
                self.assertFalse(result["ok"])
                self.assertFalse(any(result["mutation"].values()))
        d.AccessSelections.assert_not_called()
        t.data.AccessSelections.assert_called_once()

    def test_wrong_scope_body_releases_and_retires(self):
        t, d = self.public_reader()
        d.FeatureScopeBodies = [object()]
        result = t.invoke()
        self.assertIn("scope differs", result["error"]["message"])
        d.ReleaseSelectionAccess.assert_called_once()
        t.ctx.entry.entities.retire_scope.assert_called_once()

    def test_wrong_diameter_releases(self):
        t, d = self.public_reader()
        d.Diameter = .005
        result = t.invoke()
        self.assertIn("diameter", result["error"]["message"])
        d.ReleaseSelectionAccess.assert_called_once()

    def test_no_implicit_scope_or_second_attempt(self):
        t, d = self.public_reader()
        d.AutoSelect = True
        self.assertIn("explicit", t.invoke()["error"]["message"])
        d.AccessSelections.assert_not_called()

    def test_no_fixed_diameter_and_nonfinal_hole_seed(self):
        t, d = self.public_reader()
        d.Diameter = .004
        t.p["seeds"][2]["radius_mm"] = 2.
        t.values["seed_ids"].reverse()
        result = t.invoke()
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["verification"]["simple_hole"]["diameter_mm"], 4.)
        self.assertEqual(result["verification"]["seeds"][0]["radius_mm"], 2.)

    def test_scope_access_cannot_rebind_path(self):
        t, d = self.public_reader()
        original = d.ReleaseSelectionAccess.side_effect

        def switch():
            original()
            t.doc.GetPathName = "another.SLDPRT"

        d.ReleaseSelectionAccess.side_effect = switch
        result = t.invoke()
        self.assertIn("scope restoration", result["error"]["message"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        d.ReleaseSelectionAccess.assert_called_once()

    def test_duplicate_native_hole_is_rejected_before_selection(self):
        from copy import copy
        t, d = self.public_reader()
        t.tree.insert(-1, copy(t.seeds[-1]))
        result = t.invoke()
        self.assertIn("one genuine", result["error"]["message"])
        self.assertFalse(any(result["mutation"].values()))
        d.AccessSelections.assert_not_called()

    def test_scope_release_failure_preserved(self):
        t, d = self.public_reader()
        d.ReleaseSelectionAccess.side_effect = RuntimeError("release failed")
        result = t.invoke()
        self.assertFalse(result["ok"])
        self.assertEqual(result["cleanup_errors"], [dict(stage="scope-release", error="release failed")])
        d.ReleaseSelectionAccess.assert_called_once()


class SimpleHoleFamily(unittest.TestCase):
    def test_registered_without_activation_or_default_enumeration(self):
        from test_feature_observation_operations import Feature, FeatureObservationOperationTests
        from swcli.result_schemas import validate_operation_result

        f = FeatureObservationOperationTests()
        f.setUp()
        f.cut.next = hole = Feature(3, "SketchHole")
        hole.next = wizard = Feature(4, "HoleWzd")
        wizard.next = wrapped = Feature(5, "ICE")
        wrapped.GetTypeName = lambda: "SketchHole"
        self.assertEqual(f.call()["count"], 2)
        result = f.call(parameters=dict(simple_holes=True))
        validate_operation_result("feature.list", result)
        self.assertEqual(result["scope"], "part-simple-holes")
        item, = result["features"]
        self.assertEqual(item["kind"], "simple-hole")
        self.assertIs(f.registry.resolve_feature(f.entry, item["feature_id"]), hole)
        f.app.ActivateDoc3.assert_not_called()

    def test_wrong_scope_never_registers(self):
        from test_feature_observation_operations import FeatureObservationOperationTests
        from swcli.result_schemas import OperationResultInvalid

        f = FeatureObservationOperationTests()
        f.setUp()
        good = f.call()
        for item in good["features"]:
            del item["feature_id"]
        f.entry.features.clear()
        f.entry.feature_ids_by_native_id.clear()
        with patch("swcli.hosts.windows_feature_inspection.list_extrusion_features_windows_with_handles",
                   return_value=(good, [f.boss, f.cut])):
            with self.assertRaises(OperationResultInvalid):
                f.call(parameters=dict(simple_holes=True))
        self.assertEqual(f.entry.features, {})

    def test_family_routes(self):
        from contextlib import redirect_stdout
        import io
        from swcli import cli
        from swcli.operation_schemas import validate_operation_request
        from swcli.sdk import Client
        from swcli.mcp import DaemonBridge
        from test_full_circle_routes import CONTEXT, REQUEST_ID, stale_reply

        scope = {k: v for k, v in CONTEXT.items() if k != "lease_id"}
        params = dict(simple_holes=True, max_features=12)
        with self.assertRaises(ValueError):
            validate_operation_request("feature.list", dict(params, reference_axes=True), **scope)
        for route in ("cli", "sdk.client", "mcp"):
            with patch("swcli."+route+".call_daemon", side_effect=stale_reply) as wire:
                if route == "cli":
                    with redirect_stdout(io.StringIO()):
                        self.assertEqual(cli.main(["--request-id", REQUEST_ID, "feature", "list",
                            "--document", scope["document_id"], "--if-update-stamp", "12",
                            "--simple-holes", "--max-features", "12", "--json"]), 1)
                elif route == "mcp":
                    DaemonBridge().call("execute", dict(operation="feature.list", parameters=params,
                                                       request_id=REQUEST_ID, **scope))
                else:
                    Client().execute("feature.list", params, request_id=REQUEST_ID, **scope)
                wire.assert_called_once()
                self.assertEqual(wire.call_args.args, ("feature.list", params))

    def test_reply_binds_hole_to_seed_diameter_and_disallows_implicit_create(self):
        from swcli.radial_pattern import CREATE, VERIFY, validate_reply
        from swcli.result_schemas import OperationResultInvalid
        for op in (VERIFY, CREATE):
            request, response = test_radial_pattern.example(op)
            result = response["result"]
            proof = result["verification"]
            result["axis_id"] = proof["axis_id"] = request["parameters"]["axis_id"] = "e-000001"
            result["document"].update(modified=op == CREATE, path="model.SLDPRT")
            proof["simple_hole"] = hole = dict(feature_id="f-000002", diameter_mm=2.,
                                               scope_body_count=1, released=True)
            if op == VERIFY:
                validate_reply(op, response, request)
                hole["feature_id"] = "f-000003"
            with self.assertRaises(OperationResultInvalid):
                validate_reply(op, response, request)

    def test_create_routes_and_invalid_combinations(self):
        from contextlib import redirect_stdout
        import io
        from swcli import cli
        from swcli.operation_schemas import validate_operation_request
        from swcli.radial_pattern import CREATE, VERIFY
        from swcli.sdk import Client
        from swcli.mcp import DaemonBridge
        from test_full_circle_routes import CONTEXT, REQUEST_ID, stale_reply

        params = dict(test_radial_pattern.BASE, axis_id="e-000001", simple_hole_id="f-000002")
        for change in (dict(axis_id="f-000001"), dict(simple_hole_id="f-000008"),
                       dict(stationary_ids=["f-000007"]), dict(geometry_pattern=False),
                       dict(seed_ids=["f-000002"])):
            with self.assertRaises(ValueError):
                validate_operation_request(CREATE, dict(params, **change), **CONTEXT)
        with self.assertRaises(ValueError):
            validate_operation_request(VERIFY, dict(params, feature_id="f-000004"), **CONTEXT)
        for route in ("cli", "sdk.client", "mcp"):
            with patch("swcli."+route+".call_daemon", side_effect=stale_reply) as wire:
                if route == "cli":
                    with redirect_stdout(io.StringIO()):
                        self.assertEqual(cli.main(["--request-id", REQUEST_ID, "feature", "radial-pattern",
                            "--axis-id", "e-000001", "--seed-id", "f-000002", "--seed-id", "f-000003",
                            "--simple-hole-id", "f-000002", "--geometry-pattern", "on", "--total-instances", "7",
                            "--document", CONTEXT["document_id"], "--if-update-stamp", "12",
                            "--lease", CONTEXT["lease_id"], "--json"]), 1)
                elif route == "mcp":
                    DaemonBridge().call("execute", dict(operation=CREATE, parameters=params,
                                                       request_id=REQUEST_ID, **CONTEXT))
                else:
                    Client().execute(CREATE, params, request_id=REQUEST_ID, **CONTEXT)
                wire.assert_called_once()
                self.assertEqual(wire.call_args.args, (CREATE, params))

    def test_create_reply_binds_explicit_identity(self):
        from swcli.radial_pattern import CREATE, validate_reply
        from swcli.result_schemas import OperationResultInvalid
        request, response = test_radial_pattern.example(CREATE)
        result = response["result"]
        proof = result["verification"]
        result["axis_id"] = proof["axis_id"] = request["parameters"]["axis_id"] = "e-000001"
        result["document"].update(path="model.SLDPRT")
        result["simple_hole_id"] = request["parameters"]["simple_hole_id"] = "f-000002"
        with self.assertRaises(OperationResultInvalid):
            validate_reply(CREATE, response, request)
        proof["simple_hole"] = dict(feature_id="f-000002", diameter_mm=2., scope_body_count=1, released=True)
        validate_reply(CREATE, response, request)
        with patch.dict(proof["simple_hole"], feature_id="f-000003", diameter_mm=3.):
            with self.assertRaises(OperationResultInvalid):
                validate_reply(CREATE, response, request)
        del request["parameters"]["simple_hole_id"]
        with self.assertRaises(ValueError):
            validate_reply(CREATE, response, request)
