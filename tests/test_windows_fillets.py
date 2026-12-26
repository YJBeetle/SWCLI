import math
import unittest
from contextlib import ExitStack
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from swcli.hosts import windows_fillets as module
from swcli.hosts.windows_edge_observation import EdgeBinding


class FilletTests(unittest.TestCase):
    def run_case(self, *, initial_selection=0, create_error=None, access_error=None,
                 release_error=None, radius=2, unhealthy=False, unchanged=False,
                 wrong_target=False, restoration=False, missing=False,
                 readonly=False, viewonly=False, configurations=None, command=False,
                 editing=False, inactive=False, observation=False, membership=False,
                 reference=False, native_settings=None, clear_error=False, stamp=False,
                 document_type=1, marked_count=1, chamfer=False, straight=True,
                 native_width=.00254, supported=True, equal=False, on_initialize=None, on_create=None):
        edge, body = object(), object()
        binding = EdgeBinding(edge, body, b"edge")
        selection = NS(GetSelectedObjectCount2=Mock(return_value=initial_selection),
                       CreateSelectData=NS(Mark=0), GetSelectedObject6=lambda *a: edge, GetSelectedObjectMark=lambda i: selection.CreateSelectData.Mark)
        edge = NS(Select4=Mock(side_effect=lambda *a: selection.GetSelectedObjectCount2.configure_mock(return_value=marked_count) or True))
        edge.GetCurve = NS(IsLine=straight)
        binding = EdgeBinding(edge, body, b"edge")
        selection.GetSelectedObject6 = lambda *a: edge
        data = NS(Initialize=lambda value: True, DefaultRadius=.002,
                  ConicTypeForCrossSectionProfile=0, PropagateToTangentFaces=False,
                  AccessSelections=Mock(side_effect=access_error, return_value=True),
                  ReleaseSelectionAccess=Mock(side_effect=release_error),
                  Edges=[object() if wrong_target else edge])
        if chamfer:
            data.Type, data.EqualDistance, data.TangentPropagation = (2, True, False) if equal else (1, False, True)
            data.EdgeChamferAngle = math.pi / 4
            data.GetEdgeCount, data.GetFaceCount, data.LoopCount = 1, 0, 0
            data.GetEdgeChamferDistance = Mock(return_value=.002 if equal else native_width)
        release = data.ReleaseSelectionAccess
        data.ReleaseSelectionAccess = lambda: release()
        data.release_mock = release
        kind = "Chamfer" if chamfer else "Fillet"
        feature = NS(Name=kind + "1", GetTypeName2=kind, GetDefinition=data)
        def create(definition):
            if on_create:
                on_create(selection)
            if create_error:
                raise create_error
            for name, value in (native_settings or {}).items():
                setattr(data, name, value)
            return None if missing else feature
        manager = NS(CreateDefinition=Mock(return_value=data), CreateFeature=Mock(side_effect=create))
        data.Initialize = Mock(return_value=True)
        if on_initialize:
            data.Initialize.side_effect = lambda _: on_initialize(selection) or True
        manager.InsertFeatureChamfer = Mock(side_effect=lambda *args: create(None))
        names = ["Default"] if configurations is None else configurations
        document = NS(IsOpenedReadOnly=readonly, IsOpenedViewOnly=viewonly, GetType=document_type,
                      GetConfigurationNames=names, GetConfigurationCount=len(names),
                      SelectionManager=selection, Extension=object(), FeatureManager=manager,
                      EditRebuild3=True)
        def clear(*args):
            if clear_error:
                raise RuntimeError("clear failed")
            selection.GetSelectedObjectCount2.configure_mock(return_value=0)
        document.ClearSelection2 = Mock(side_effect=clear)
        app = object()
        state = dict(configuration="Default", update_stamp=1, editing=editing)
        foreground = object() if inactive else document
        edit = object() if editing else None
        final = dict(state, configuration="Other") if restoration else dict(state)
        if stamp:
            final["update_stamp"] = 2
        states = [(state, edit, foreground)] * (1 if readonly else 3 if chamfer else 2)
        states.append((final, edit, foreground))
        def row(line):
            return dict(curve_kind="line", parameter_data=dict(
                start_point_mm=line[0], end_point_mm=line[1]))
        before_edges = [row(line) for line in (module._CHAMFER_EDGE,
                        *sorted(module._CHAMFER_BOX_LINES - {module._CHAMFER_EDGE}))]
        if not straight:
            before_edges[0]["curve_kind"] = "arc"
        setback = 2 if equal else 2.54
        after_edges = [row(((x, y, 0), (x, y, 10))) for x, y in ((20 - setback, 15), (20, 15 - setback))]
        def observe(*args):
            return (dict(ok=not observation, edges=before_edges), [] if membership else [binding])
        observe_edges = Mock(side_effect=[observe(), (dict(ok=True, edges=after_edges), [])]) if chamfer else observe
        after_volume = 12000 - 5 * setback ** 2 if chamfer else 11991.
        with ExitStack() as stack:
            for name, value in {
                "_state": Mock(side_effect=states), "_same": lambda a, b, c: b is c,
                "_identical": lambda a, b, c: b is c,
                "_running_command": lambda a: dict(ui_active=command),
                "observe_part_edges_with_handles": observe_edges,
                "_supported_chamfer_host": lambda app: supported,
                "capture_verified_reference": lambda a, e, item: b"edge" if item is edge and not reference else b"wrong",
                "_volume": Mock(side_effect=[12000., 12000. if unchanged else after_volume]),
                "_diagnose_features": lambda *a: dict(healthy=not unhealthy, truncated=False),
                "_null_dispatch": lambda: None,
            }.items():
                stack.enter_context(patch.object(module, name, value))
            if chamfer:
                result, returned = module.create_edge_chamfer_windows_with_handle(
                    app=app, document=document, binding=binding, distance_mm=setback)
            else:
                result, returned = module.create_edge_fillet_windows_with_handle(
                    app=app, document=document, binding=binding, radius_mm=radius)
        return result, returned, feature, data, manager, document

    def test_chamfer_uses_exact_marked_edge_and_reads_width_and_angle(self):
        result, returned, feature, data, manager, document = self.run_case(chamfer=True)
        self.assertTrue(result["ok"], result)
        self.assertIs(returned, feature)
        self.assertEqual(document.SelectionManager.CreateSelectData.Mark, 0)
        manager.InsertFeatureChamfer.assert_called_once_with(4, 1, .00254, math.pi / 4, 0., 0., 0., 0.)
        manager.CreateFeature.assert_not_called()
        self.assertEqual([call.args for call in data.GetEdgeChamferDistance.call_args_list], [(0,)])
        self.assertEqual(result["verification"], dict(passed=True, edge_count=1, distance_mm=2.54,
            angle_deg=45., tangent_propagation=True))

    def test_equal_chamfer_uses_recorded_initialization_and_two_native_distances(self):
        result, returned, feature, data, manager, _ = self.run_case(chamfer=True, equal=True)
        self.assertTrue(result["ok"], result)
        self.assertIs(returned, feature)
        manager.CreateDefinition.assert_called_once_with(1)
        data.Initialize.assert_called_once_with(0)
        manager.InsertFeatureChamfer.assert_called_once_with(2, 2, .002, 0., .002, 0., 0., 0.)
        manager.CreateFeature.assert_not_called()
        self.assertEqual([call.args for call in data.GetEdgeChamferDistance.call_args_list], [(0,), (1,)])
        self.assertEqual(result["verification"], dict(passed=True, edge_count=1, distance_mm=2.,
            second_distance_mm=2., tangent_propagation=False))

    def test_chamfer_nonlinear_target_is_rejected_before_selection_or_mutation(self):
        result, _, _, _, manager, document = self.run_case(chamfer=True, straight=False)
        self.assertIn("straight edge", result["error"]["message"])
        self.assertFalse(result["mutation"]["may_have_changed"])
        manager.InsertFeatureChamfer.assert_not_called()
        document.ClearSelection2.assert_not_called()

    def test_chamfer_unsupported_host_never_mutates(self):
        result, _, _, _, manager, document = self.run_case(chamfer=True, supported=False)
        self.assertFalse(result["mutation"]["attempted"])
        manager.InsertFeatureChamfer.assert_not_called()
        document.ClearSelection2.assert_not_called()

    def test_chamfer_first_native_error_is_preserved(self):
        result, returned, _, _, manager, _ = self.run_case(chamfer=True,
            create_error=RuntimeError("chamfer COM error"), clear_error=True)
        self.assertIsNone(returned)
        self.assertEqual(result["error"]["message"], "chamfer COM error")
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertTrue(result["cleanup_errors"])
        manager.InsertFeatureChamfer.assert_called_once()

    def test_chamfer_readback_failure_retains_partial_feature(self):
        for params in (dict(native_width=.003), dict(wrong_target=True),
                       dict(native_settings={"TangentPropagation": False}),
                       dict(native_settings={"Type": 2}), dict(native_settings={"GetFaceCount": 1})):
            with self.subTest(params=params):
                result, returned, feature, data, *_ = self.run_case(chamfer=True, **params)
                self.assertFalse(result["ok"])
                self.assertTrue(result["mutation"]["may_have_changed"])
                self.assertIs(returned, feature)
                data.release_mock.assert_called_once()

    def test_success_retains_exact_feature(self):
        result, returned, feature, data, *_ = self.run_case()
        self.assertTrue(result["ok"], result)
        self.assertIs(returned, feature)
        self.assertTrue(result["rebuilt"])
        data.release_mock.assert_called_once()

    def test_invalid_radius_never_mutates(self):
        for radius in (False, 0, -1, float("nan"), float("inf"), 1e-320, 2e-6, 1e30):
            result, _, _, _, manager, _ = self.run_case(radius=radius)
            self.assertFalse(result["ok"])
            manager.CreateFeature.assert_not_called()

    def test_replaced_selection_during_definition_prevents_creation_and_clear(self):
        for chamfer in (False, True):
            for change in (
                lambda sel: setattr(sel, "GetSelectedObject6", lambda *a: object()),
                lambda sel: setattr(sel, "GetSelectedObjectMark", lambda i: 7),
                lambda sel: sel.GetSelectedObjectCount2.configure_mock(return_value=2),
            ):
                with self.subTest(chamfer=chamfer, change=change):
                    result, handle, _, _, manager, doc = self.run_case(
                        chamfer=chamfer, equal=chamfer, on_initialize=change)
                    self.assertFalse(result["ok"])
                    self.assertIn("marked selection", result["error"]["message"])
                    self.assertFalse(any(result["mutation"].values()))
                    self.assertIsNone(handle)
                    manager.CreateFeature.assert_not_called()
                    manager.InsertFeatureChamfer.assert_not_called()
                    doc.ClearSelection2.assert_not_called()
                    self.assertTrue(result["cleanup_errors"])

    def test_changed_selection_after_creation_preserves_handle_without_clear(self):
        def replace(selection):
            selection.GetSelectedObject6 = lambda *args: object()

        result, handle, feature, _, manager, doc = self.run_case(on_create=replace)
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.assertIs(handle, feature)
        manager.CreateFeature.assert_called_once()
        doc.ClearSelection2.assert_not_called()
        self.assertTrue(result["cleanup_errors"])

    def test_existing_selection_untouched(self):
        result, _, _, _, manager, document = self.run_case(initial_selection=1)
        self.assertFalse(result["ok"])
        manager.CreateFeature.assert_not_called()
        document.ClearSelection2.assert_not_called()

    def test_creation_exception_records_possible_mutation(self):
        result, returned, *_ = self.run_case(create_error=RuntimeError("first error"))
        self.assertIsNone(returned)
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertIn("first error", result["error"]["message"])

    def test_null_creation_is_not_success(self):
        result, returned, *_ = self.run_case(missing=True)
        self.assertFalse(result["ok"])
        self.assertIsNone(returned)

    def test_access_throw_still_releases_retains_first_error(self):
        result, returned, feature, data, *_ = self.run_case(
            access_error=RuntimeError("access failed"), release_error=RuntimeError("release failed"))
        self.assertIs(returned, feature)
        self.assertIn("access failed", result["error"]["message"])
        self.assertEqual(result["cleanup_errors"][0]["stage"], "ReleaseSelectionAccess")
        data.release_mock.assert_called_once()

    def test_wrong_target_unhealthy_or_unchanged_fail_closed(self):
        for option in ("wrong_target", "unhealthy", "unchanged", "restoration"):
            result, returned, feature, *_ = self.run_case(**{option: True})
            self.assertFalse(result["ok"], (option, result))
            self.assertIs(returned, feature)

    def test_preflight_failures_do_not_create_or_clear(self):
        for kwargs in (dict(readonly=True), dict(viewonly=True), dict(configurations=["Default", "Other"]),
                       dict(command=True), dict(editing=True), dict(inactive=True), dict(observation=True),
                       dict(membership=True), dict(reference=True), dict(document_type=3), dict(initial_selection=False)):
            result, _, _, _, manager, document = self.run_case(**kwargs)
            self.assertFalse(result["ok"], kwargs)
            manager.CreateFeature.assert_not_called()
            document.ClearSelection2.assert_not_called()

    def test_wrong_native_settings_are_not_success(self):
        for settings in ({"DefaultRadius": 0}, {"DefaultRadius": .003},
                         {"ConicTypeForCrossSectionProfile": True}, {"ConicTypeForCrossSectionProfile": 1},
                         {"PropagateToTangentFaces": True}):
            result, returned, feature, data, *_ = self.run_case(native_settings=settings)
            self.assertFalse(result["ok"], result)
            self.assertIs(returned, feature)
            data.release_mock.assert_called_once()

    def test_release_only_and_clear_failures(self):
        for kwargs in (dict(release_error=RuntimeError("release failed")), dict(clear_error=True)):
            result, returned, feature, *_ = self.run_case(**kwargs)
            self.assertFalse(result["ok"])
            self.assertIs(returned, feature)
            self.assertTrue(result["cleanup_errors"])

    def test_mark_count_bool_is_not_integer_proof(self):
        result, _, _, _, manager, _ = self.run_case(marked_count=True)
        self.assertFalse(result["ok"])
        manager.CreateFeature.assert_not_called()

    def test_actual_readback_radius_reported(self):
        actual = .002 + 5e-13
        result, *_ = self.run_case(native_settings={"DefaultRadius": actual})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["verification"]["radius_mm"], actual * 1000)

    def test_stamp_change_records_possible_mutation_on_failure(self):
        result, *_ = self.run_case(readonly=True, stamp=True)
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["may_have_changed"])

    def test_volume_overflow_fails(self):
        document = NS(GetBodies2=lambda kind, visible: [NS(GetMassProperties=lambda density: [0, 0, 0, 1e308])] if kind == 0 else [])
        with self.assertRaisesRegex(RuntimeError, "converted"):
            module._volume(document)


if __name__ == "__main__":
    unittest.main()
