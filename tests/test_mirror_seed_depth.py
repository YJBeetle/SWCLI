"""M15 candidate controls: model mocks are not Windows/CAD evidence."""

from copy import deepcopy
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli import mirror_seed_depth as contract
from swcli.cli import build_parser, _typed_operation
from swcli.hosts import windows_mirror_seed_depth as native
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.daemon.feature_depth_results import feature_depth_result
from test_feature_depth_operations import native_result, state, check
import test_windows_feature_depth_edits as legacy_edits

CONTEXT = dict(document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-ab12cd34ef56")
VALUES = dict(feature_id="f-ab12cd", mirror_id="f-12abcd", depth_mm=6)


def metrics(depth):
    volume = 18000 - 8 * math.pi * depth
    return dict(solid_body_count=1, volume_mm3=volume, surface_area_mm2=5400 + 8 * math.pi * depth,
                centroid_mm=dict(x=0, y=0, z=(90000 - 4 * math.pi * depth * depth) / volume))


def faces(depth):
    rows = []
    for axis in range(3):
        for sign in (-1, 1):
            point, normal = [0, 0, 0], [0, 0, 0]
            normal[axis] = sign
            point[axis] = sign * (30, 15, 0)[axis] if axis < 2 else (10 if sign > 0 else 0)
            area = (300, 600, 1800)[axis] - (8 * math.pi if axis == 2 and sign == -1 else 0)
            rows.append(dict(surface_kind="plane", area_mm2=area,
                             surface_geometry=dict(plane=dict(point_mm=point, outward_normal=normal))))
    for x in (-10, 10):
        rows.append(dict(surface_kind="cylinder", area_mm2=4 * math.pi * depth,
                         surface_geometry=dict(cylinder=dict(axis_point_mm=[x, 0, 0], axis_direction=[0, 0, 1], radius_mm=2))))
        rows.append(dict(surface_kind="plane", area_mm2=4 * math.pi,
                         surface_geometry=dict(plane=dict(point_mm=[x, 0, depth], outward_normal=[0, 0, -1]))))
    return rows


def mirror_check(depth):
    return dict(ok=True, selection_access=dict.fromkeys(("attempted", "acquired", "release_attempted", "released", "state_restored"), True),
                before=state(7, True), after=state(9, True), cleanup_errors=[],
                definition=dict(plane_type=1, plane_matches=True, seed_matches=True, seed_count=1, face_count=0, geometry_pattern=False),
                depth_mm=depth, metrics=metrics(depth), tree_preserved=True)


def successful_native(old=4, target=6):
    result = native_result()
    result.update(action=contract.OPERATION, requested_depth_mm=target, before_depth_mm=old,
                  measurement_before=metrics(old), measurement_after=metrics(target),
                  mirror_checks=dict(before=mirror_check(old), after=mirror_check(target)), observation_may_have_changed=True)
    result["feature"].update(kind="cut-extrude", type="Cut", native_type="Cut")
    result["definition_after"].update(depth_mm=target, feature_scope=True)
    result["definition_after"].pop("merge")
    return result


def wire():
    raw = successful_native()
    result = feature_depth_result(raw, VALUES["feature_id"])
    result.update(mirror_id=VALUES["mirror_id"], mirror_checks=raw["mirror_checks"], observation_may_have_changed=True,
                  document=dict(title="fixture", path="", type=1, modified=True, update_stamp=12))
    return result


class MirrorDepthContractTests(unittest.TestCase):
    def test_typed_cli_preserves_two_ids_and_required_context(self):
        args = build_parser().parse_args(["feature", "set-mirror-seed-depth", VALUES["feature_id"], "--mirror", VALUES["mirror_id"],
            "--depth-mm", "6", "--document", CONTEXT["document_id"], "--if-update-stamp", "12", "--lease", CONTEXT["lease_id"], "--json"])
        self.assertEqual(_typed_operation(args), (contract.OPERATION, VALUES, True, *CONTEXT.values()))
        validate_operation_request(contract.OPERATION, VALUES, **CONTEXT)
        for depth in (True, None, "6", 0, 4.1, 5, 7, float("nan"), float("inf")):
            with self.subTest(depth=depth), self.assertRaises(ValueError):
                validate_operation_request(contract.OPERATION, dict(VALUES, depth_mm=depth), **CONTEXT)
        for key in CONTEXT:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_operation_request(contract.OPERATION, VALUES, **dict(CONTEXT, **{key: None}))

    def test_sdk_and_mcp_preserve_parameters_and_context(self):
        from swcli.sdk._generated import FeatureOperations
        from swcli.mcp import DaemonBridge

        client = Mock()
        FeatureOperations(client).set_mirror_seed_depth(**VALUES, **CONTEXT)
        client._execute.assert_called_once_with(contract.OPERATION, VALUES, request_id=None, **CONTEXT)
        with patch("swcli.mcp.call_daemon", return_value={"success": True}) as transport:
            DaemonBridge(session_id="m15-writer").call("execute", dict(operation=contract.OPERATION, parameters=VALUES, **CONTEXT))
        self.assertEqual(transport.call_args.args, (contract.OPERATION, VALUES))
        for key, value in CONTEXT.items():
            self.assertEqual(transport.call_args.kwargs[key], value)
        def schema_boundary(operation, parameters, **options):
            validate_operation_request(operation, parameters, **CONTEXT)
            self.fail("invalid depth reached native boundary")
        with patch("swcli.mcp.call_daemon", side_effect=schema_boundary):
            rejected = DaemonBridge().call("execute", dict(operation=contract.OPERATION, parameters=dict(VALUES, depth_mm=5), **CONTEXT))
            self.assertFalse(rejected["success"])
            self.assertEqual(rejected["error"]["code"], "ValueError")

    def test_success_and_additive_contract(self):
        validate_operation_result(contract.OPERATION, wire())
        result = wire()
        result.update(ok=False, error=dict(type="RuntimeError", message="first error"))
        result["mirror_checks"]["after"]["ok"] = False
        result["mirror_checks"]["after"]["selection_access"]["released"] = False
        result["mirror_checks"]["after"]["selection_access"]["state_restored"] = False
        validate_operation_result(contract.OPERATION, result)

    def test_success_cannot_hide_missing_wrong_or_frozen_propagation(self):
        for key in ("mirror_checks", "mirror_id", "observation_may_have_changed"):
            result = wire()
            del result[key]
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(contract.OPERATION, result)
        for path, value in (
            (("mirror_id",), VALUES["feature_id"]),
            (("mirror_checks", "after", "depth_mm"), 4),
            (("mirror_checks", "after", "ok"), False),
            (("mirror_checks", "after", "definition", "geometry_pattern"), True),
            (("mirror_checks", "before", "definition", "plane_type"), True),
            (("mirror_checks", "after", "selection_access", "released"), False),
            (("mirror_checks", "after", "metrics", "volume_mm3"), metrics(4)["volume_mm3"]),
            (("measurement_after", "centroid_mm", "x"), 1),
        ):
            result = wire()
            row = result
            for key in path[:-1]:
                row = row[key]
            row[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(OperationResultInvalid):
                validate_operation_result(contract.OPERATION, result)

    def test_geometry_both_depths_and_frozen_wall_negative(self):
        for depth in (4, 6):
            contract.verify_geometry(faces(depth), metrics(depth), depth)
        for mutation in ("frozen-wall", "missing-bottom", "wrong-bottom", "wrong-center", "wrong-axis", "unknown-surface", "impostor-volume"):
            rows, mass = faces(6), metrics(6)
            if mutation == "frozen-wall": rows[6]["area_mm2"] = 16 * math.pi
            if mutation == "missing-bottom": rows.pop()
            if mutation == "wrong-bottom": rows[-1]["surface_geometry"]["plane"]["point_mm"][2] = 4
            if mutation == "wrong-center": rows[6]["surface_geometry"]["cylinder"]["axis_point_mm"][0] = -9
            if mutation == "wrong-axis": rows[6]["surface_geometry"]["cylinder"]["axis_direction"][0] = .1
            if mutation == "unknown-surface": rows[6]["surface_kind"] = "b-surface"
            if mutation == "impostor-volume": mass["volume_mm3"] = 18000 - 40 * math.pi
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                contract.verify_geometry(rows, mass, 6)


class MirrorObservationTests(unittest.TestCase):
    def setUp(self):
        self.seed, self.datum = object(), object()
        self.data = NS(AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=Mock(spec=[]),
                       GetMirrorPlaneType=1, Plane=self.datum, PatternFeatureArray=(self.seed,),
                       GetMirrorFaceCount=0, MirrorFaceArray=None, GeometryPattern=False)
        self.mirror = NS(GetDefinition=self.data, IsFrozen=False, IsRolledBack=False)
        self.doc = NS(GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False, GetConfigurationCount=1,
                      SelectionManager=NS(GetSelectedObjectCount2=Mock(return_value=0)))
        self.tree = [(self.seed, "cut", "Cut"), (self.mirror, "mirror", "MirrorPattern")]
        self.snapshot = state(12, True)
        self.options = dict(_supported_chamfer_host=lambda app: True, _null_dispatch=lambda: None,
            _state=lambda *a: (deepcopy(self.snapshot), None, self.doc), _same=lambda app, a, b: a is b,
            _identity=lambda app, a, b: a is b, _matches_datum=lambda app, a, b: a is b,
            _running_command=lambda app: dict(ui_active=False), _feature_tree=lambda doc: self.tree,
            _standard_plane=lambda *a, **k: self.datum, geometry=lambda *a: metrics(4))

    def observe(self):
        with patch.multiple(native, **self.options):
            return native.observe_mirror(app=object(), document=self.doc, seed=self.seed, mirror=self.mirror,
                depth=4, original=list(self.tree), datum=self.datum)

    def test_complete_observation_and_access_release_once(self):
        result = self.observe()
        self.assertTrue(result["ok"], result)
        self.assertTrue(all(result["selection_access"].values()))
        self.data.AccessSelections.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_false_throw_and_unknown_access_are_released_without_retry(self):
        for value in (False, 1, None, RuntimeError("first access error")):
            self.data.AccessSelections.reset_mock()
            self.data.ReleaseSelectionAccess.reset_mock()
            self.data.AccessSelections.side_effect = value if isinstance(value, Exception) else None
            self.data.AccessSelections.return_value = value
            result = self.observe()
            self.assertFalse(result["ok"], result)
            self.data.AccessSelections.assert_called_once()
            self.data.ReleaseSelectionAccess.assert_called_once()
            self.assertTrue(result["selection_access"]["attempted"])

    def test_first_error_survives_release_failure(self):
        self.data.AccessSelections.side_effect = RuntimeError("first access error")
        self.data.ReleaseSelectionAccess.side_effect = RuntimeError("release error")
        result = self.observe()
        self.assertEqual(result["error"]["message"], "first access error")
        self.assertEqual(result["cleanup_errors"][0]["error"], "release error")
        self.assertFalse(result["selection_access"]["released"])

    def test_wrong_dependencies_and_unknown_native_shapes_fail_closed(self):
        for key, value in (("GetMirrorPlaneType", True), ("GetMirrorPlaneType", 0), ("Plane", object()),
                           ("PatternFeatureArray", (object(),)), ("PatternFeatureArray", (self.seed, self.seed)),
                           ("PatternFeatureArray", None), ("GeometryPattern", True), ("GeometryPattern", 0),
                           ("GetMirrorFaceCount", True), ("GetMirrorFaceCount", 1), ("MirrorFaceArray", "")):
            old = getattr(self.data, key)
            setattr(self.data, key, value)
            with self.subTest(key=key, value=value):
                self.assertFalse(self.observe()["ok"])
            setattr(self.data, key, old)

    def test_existing_selection_readonly_or_edit_refuses_before_access(self):
        self.doc.SelectionManager.GetSelectedObjectCount2.return_value = 1
        self.assertFalse(self.observe()["ok"])
        self.data.AccessSelections.assert_not_called()
        self.doc.SelectionManager.GetSelectedObjectCount2.return_value = 0
        self.doc.IsOpenedReadOnly = True
        self.assertFalse(self.observe()["ok"])
        self.data.AccessSelections.assert_not_called()
        self.doc.IsOpenedReadOnly = False
        self.snapshot["editing"] = True
        self.assertFalse(self.observe()["ok"])
        self.data.AccessSelections.assert_not_called()

    def test_unknown_stamp_delta_refuses_after_owned_release(self):
        self.data.ReleaseSelectionAccess.side_effect = lambda: self.snapshot.update(update_stamp=99)
        result = self.observe()
        self.assertFalse(result["ok"])
        self.assertIn("update-stamp", result["cleanup_errors"][0]["error"])
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_state_drift_is_not_silently_restored_or_cleared(self):
        self.data.ReleaseSelectionAccess.side_effect = lambda: self.snapshot.update(modified=False)
        result = self.observe()
        self.assertFalse(result["ok"])
        self.assertIn("not restored", result["cleanup_errors"][0]["error"])


class MirrorNativeEditTests(unittest.TestCase):
    def setUp(self):
        self.seed, self.mirror, self.doc = object(), object(), object()
        self.guard = Mock()
        self.before = dict(ok=True, definition=dict(depth_mm=4), profile=dict(geometry=dict(
            kind="circle", radius_mm=2, center_mm=dict(x=10, y=0, z=0))))
        self.options = dict(_supported_chamfer_host=lambda app: True, _state=lambda *a: (state(12, True), None, self.doc),
            targets=Mock(return_value=([], object())), _tree_unchanged=Mock(), geometry=Mock(),
            _identity=lambda *a: True, _standard_plane=Mock(),
            prepare_profiled_extrusion_depth_edit_windows_with_definition=Mock(side_effect=lambda **kw: (self.before, object())))
        self.observe = Mock(side_effect=lambda **kw: mirror_check(kw["depth"]))
        self.writer = Mock(side_effect=self.write)

    def write(self, **kwargs):
        kwargs["before_commit"](state(14, True))
        kwargs["after_rebuild"]()
        return successful_native()

    def run_edit(self, depth=6):
        with patch.multiple(native, **self.options), patch.object(native, "observe_mirror", self.observe), patch.object(
                native, "set_extrusion_depth_windows", self.writer):
            return native.set_mirror_seed_depth(app=object(), document=self.doc, seed=self.seed, mirror=self.mirror,
                depth_mm=depth, check_target=self.guard)

    def test_seed_only_adapter_and_both_dependency_observations(self):
        result = self.run_edit()
        self.assertTrue(result["ok"], result)
        self.assertIs(self.writer.call_args.kwargs["feature"], self.seed)
        self.assertEqual([c.kwargs["depth"] for c in self.observe.call_args_list], [4, 6])
        self.assertTrue(result["observation_may_have_changed"])
        self.guard.assert_any_call(12, initial=True)
        self.guard.assert_any_call(14, initial=False)

    def test_reverse_transition_still_changes_only_original_seed(self):
        self.before["definition"]["depth_mm"] = 6
        def reverse(**kwargs):
            kwargs["before_commit"](state(14, True))
            kwargs["after_rebuild"]()
            return successful_native(6, 4)
        self.writer.side_effect = reverse
        result = self.run_edit(4)
        self.assertTrue(result["ok"], result)
        self.assertEqual([c.kwargs["depth"] for c in self.observe.call_args_list], [6, 4])
        self.assertIs(self.writer.call_args.kwargs["feature"], self.seed)

    def test_wrong_target_or_transition_is_zero_staging(self):
        for depth in (True, 5, 4, None, float("nan")):
            with self.subTest(depth=depth):
                self.assertFalse(self.run_edit(depth)["ok"])
        self.writer.assert_not_called()
        self.observe.assert_not_called()

    def test_bad_profile_prevents_mirror_rollback_and_seed_write(self):
        self.before["profile"]["geometry"]["center_mm"]["x"] = -10
        self.assertFalse(self.run_edit()["ok"])
        self.writer.assert_not_called()
        self.observe.assert_not_called()

    def test_first_mirror_failure_does_not_call_depth_adapter(self):
        failed = mirror_check(4)
        failed.update(ok=False, error=dict(type="RuntimeError", message="dependency first error"))
        self.observe.side_effect = None
        self.observe.return_value = failed
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.writer.assert_not_called()
        self.assertTrue(result["observation_may_have_changed"])
        self.assertEqual(result["mirror_checks"]["before"]["error"]["message"], "dependency first error")


class MirrorTreeTests(unittest.TestCase):
    def test_standard_part_template_strict_controls(self):
        # Actual 23 roots from document.inspect on a new SW 33.5.0 mirror.
        roots = ["FavoriteFolder", "HistoryFolder", "SelectionSetFolder", "SensorFolder",
                 "DocsFolder", "DetailCabinet", "InkMarkupFolder", "EnvFolder",
                 "SolidBodyFolder", "SurfaceBodyFolder", "CommentsFolder", "EqnFolder",
                 "MaterialFolder", "RefPlane", "RefPlane", "RefPlane", "OriginProfileFeature",
                 "ConfigTableFolder", "ProfileFeature", "Extrusion", "ProfileFeature", "ICE", "MirrorPattern"]
        kinds = list(native._TEMPLATE) + roots[-5:]
        features = [NS(Name=str(i), GetID=i, GetTypeName2=k, GetTypeName="Cut" if k == "ICE" else k,
                       GetNextFeature=None, GetFirstSubFeature=None, GetNextSubFeature=None)
                    for i, k in enumerate(kinds)]
        root_features = [features[i] for i in (*range(6), 9, 10, *range(16, 26), *range(27, 32))]
        self.assertEqual([f.GetTypeName2 for f in root_features], roots)
        for current, following in zip(root_features, root_features[1:]):
            current.GetNextFeature = following
        for parent, start, end in ((5, 6, 9), (10, 11, 16), (25, 26, 27)):
            features[parent].GetFirstSubFeature = features[start]
            for i in range(start, end-1):
                features[i].GetNextSubFeature = features[i+1]
        features[-5].GetOwnerFeature = features[-4]
        features[-3].GetOwnerFeature = features[-2]
        doc = NS(FirstFeature=features[0], Extension=NS(HasDesignTable=False), GetEquationMgr=NS(GetCount=0))
        app = NS(IsSame=lambda a,b: int(a is b))
        def run():
            with patch.object(native, "_standard_plane", return_value=object()):
                return native.targets(app, doc, features[-2], features[-1])
        self.assertEqual(len(run()[0]), len(roots))
        child = NS(GetID=35, GetNextSubFeature=None, GetFirstSubFeature=None, GetTypeName2="Unknown")
        for obj, key, invalid in ((doc.Extension, "HasDesignTable", True), (doc.GetEquationMgr, "GetCount", 1),
                                  (doc.GetEquationMgr,"GetCount",False), (features[-7],"GetFirstSubFeature",None),
                                  (features[-6], "GetNextSubFeature", child),
                                  (features[-6], "GetFirstSubFeature", child)):
            with patch.object(obj,key,invalid), self.assertRaises(ValueError):
                run()
        for i in (4, 6, 13, 26, -3):
            with patch.object(features[i], "GetTypeName2", "Unknown"), self.assertRaises(ValueError):
                run()
        with patch.object(features[-2], "GetTypeName", "Unknown"), self.assertRaises(ValueError):
            run()
        for different in (features[-6], features[1]):
            with patch.object(app, "IsSame", lambda a, b: int(a is b and a is not different)), self.assertRaises(ValueError):
                run()

    def test_exact_tree_and_wrong_object_unknown_feature_or_datum_refuse(self):
        kinds = ["RefPlane", "RefPlane", "RefPlane", "OriginProfileFeature", "Boss", "Cut", "MirrorPattern"]
        tree = [(object(), "name" + str(i), kind) for i, kind in enumerate(kinds)]
        app = NS(IsSame=lambda a, b: int(a is b))
        with patch.object(native, "_feature_tree", return_value=tree), patch.object(native, "_standard_plane", return_value=tree[2][0]):
            self.assertEqual(native.targets(app, object(), tree[-2][0], tree[-1][0]), (tree, tree[2][0]))
            with self.assertRaises(ValueError):
                native.targets(app, object(), object(), tree[-1][0])
        for extra in ("MirrorPattern", "RefPlane", "UnknownPattern", "CirPattern", "Cut"):
            with self.subTest(extra=extra), patch.object(native, "_feature_tree", return_value=tree + [(object(), "extra", extra)]):
                with self.assertRaises(ValueError):
                    native.targets(app, object(), tree[-2][0], tree[-1][0])
        with patch.object(native, "_feature_tree", return_value=tree), patch.object(native, "_standard_plane", return_value=None):
            with self.assertRaises(ValueError):
                native.targets(app, object(), tree[-2][0], tree[-1][0])

    def test_same_named_equal_type_replacement_is_not_original_identity(self):
        original = [(object(), "Mirror1", "MirrorPattern")]
        replacement = [(object(), "Mirror1", "MirrorPattern")]
        with patch.object(native, "_feature_tree", return_value=replacement), self.assertRaises(ValueError):
            native._tree_unchanged(NS(IsSame=lambda a, b: int(a is b)), object(), original)


class MirrorHookTests(legacy_edits.FeatureDepthEditTests):
    """Run the real generic adapter with new hooks, retaining all legacy tests."""
    def test_hook_failure_before_stage_is_zero_setter(self):
        hook = Mock(side_effect=RuntimeError("mirror preflight"))
        result = native.set_extrusion_depth_windows(app=self.app, document=self.document, feature=self.feature,
                                                   depth_mm=25, before_commit=hook)
        self.assertFalse(result["ok"])
        self.definition.SetDepth.assert_not_called()
        self.feature.ModifyDefinition.assert_not_called()

    def test_propagation_failure_retains_committed_seed_and_does_not_retry(self):
        hook = Mock(side_effect=RuntimeError("frozen mirror depth"))
        result = native.set_extrusion_depth_windows(app=self.app, document=self.document, feature=self.feature,
                                                   depth_mm=25, after_rebuild=hook)
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["committed"])
        self.assertTrue(result["modification_may_have_happened"])
        self.assertEqual(result["error"]["message"], "frozen mirror depth")
        self.definition.SetDepth.assert_called_once()
        self.feature.ModifyDefinition.assert_called_once()


class MirrorDaemonTests(unittest.TestCase):
    def context(self):
        import test_feature_depth_operations as legacy
        from swcli.daemon.operations import OperationContext
        from swcli.daemon.documents import DocumentRegistry
        doc = legacy.Document("M15")
        doc.GetUpdateStamp = lambda: 12
        doc.GetSaveFlag = lambda: True
        seed, mirror = legacy.Feature(1, "Cut"), legacy.Feature(2, "MirrorPattern")
        doc.features = seed
        app = NS(ActiveDoc=doc, GetDocuments=lambda: (doc,), IsSame=lambda a, b: int(a is b))
        registry = DocumentRegistry(app)
        entry = registry.register(doc)
        seed_id = registry.register_feature(entry, seed)
        mirror_id = registry.register_feature(entry, mirror)
        lease = registry.acquire_lease(entry, session_id="writer", ttl_seconds=60)["lease_id"]
        context = OperationContext(app=app, operation=contract.OPERATION, documents=registry, entry=entry,
            session_id="writer", document_id=entry.document_id, lease_id=lease, expected_update_stamp=12)
        return context, dict(VALUES, feature_id=seed_id, mirror_id=mirror_id)

    def dispatch(self, context, values):
        from swcli.daemon.operations import execute_operation
        return execute_operation(context.app, contract.OPERATION, values, documents=context.documents,
            document_id=context.document_id, session_id=context.session_id, lease_id=context.lease_id,
            expected_update_stamp=context.expected_update_stamp)

    def test_dispatch_projects_contract_and_retires_after_observation(self):
        from swcli.daemon import operations
        context, values = self.context()
        context.entry.entities = NS(retire_scope=Mock())
        with patch("swcli.daemon.mirror_seed_depth.set_mirror_seed_depth", return_value=successful_native()) as adapter:
            result = self.dispatch(context, values)
        self.assertEqual(result["mirror_id"], values["mirror_id"])
        self.assertIn("mirror_checks", result)
        self.assertIs(adapter.call_args.kwargs["seed"], context.entry.features[values["feature_id"]])
        self.assertIs(adapter.call_args.kwargs["mirror"], context.entry.features[values["mirror_id"]])
        context.entry.entities.retire_scope.assert_called_once()

    def test_guard_rechecks_bindings_stamp_and_exact_lease(self):
        from swcli.daemon import operations
        context, values = self.context()
        with patch("swcli.daemon.mirror_seed_depth.set_mirror_seed_depth", return_value=successful_native()) as adapter:
            self.dispatch(context, values)
        guard = adapter.call_args.kwargs["check_target"]
        guard(12, initial=True)
        with self.assertRaises(operations.DocumentUpdateConflict):
            guard(11, initial=True)
        context.entry.features[values["mirror_id"]] = object()
        with self.assertRaises(operations.DocumentUpdateConflict):
            guard(12, initial=False)

    def test_unknown_mirror_and_stale_stamp_refuse_before_adapter(self):
        from swcli.daemon import operations
        for mutation in ("mirror", "stamp", "lease"):
            context, values = self.context()
            if mutation == "mirror": values["mirror_id"] = "f-000000"
            if mutation == "stamp": context.expected_update_stamp = 11
            if mutation == "lease": context.session_id = "not-the-owner"
            with self.subTest(mutation=mutation), patch("swcli.daemon.mirror_seed_depth.set_mirror_seed_depth") as adapter:
                with self.assertRaises(Exception):
                    self.dispatch(context, values)
                adapter.assert_not_called()

    def test_uncertain_observation_without_setter_retires_entities(self):
        from swcli.daemon import operations
        context, values = self.context()
        context.entry.entities = NS(retire_scope=Mock())
        result = dict(ok=False, action=contract.OPERATION, mutation=dict.fromkeys(
            ("staging_attempted", "configuration_scope_applied", "commit_attempted", "committed"), False),
            observation_may_have_changed=True, mirror_checks=dict(before=mirror_check(4)),
            error=dict(type="RuntimeError", message="first error"))
        with patch("swcli.daemon.mirror_seed_depth.set_mirror_seed_depth", return_value=result):
            refused = self.dispatch(context, values)
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error"]["message"], "first error")
        context.entry.entities.retire_scope.assert_called_once()


if __name__ == "__main__":
    unittest.main()
