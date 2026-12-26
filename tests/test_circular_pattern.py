import math
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from swcli.hosts import windows_circular_patterns as native


def hole(x, y):
    return dict(surface_kind="cylinder", area_mm2=16 * math.pi, surface_geometry=dict(
        cylinder=dict(axis_point_mm=(x, y, 0), axis_direction=(0, 0, 1), radius_mm=2)))


class CircularPatternGeometryTests(unittest.TestCase):
    def test_exact_seed_and_two_instances(self):
        seed = (-19, -12)
        first = (-30 + (11 * math.sqrt(3) - 3) / 2, -15 + (11 + 3 * math.sqrt(3)) / 2)
        second = (-30 + (11 - 3 * math.sqrt(3)) / 2, -15 + (11 * math.sqrt(3) + 3) / 2)
        self.assertEqual(native.verify_fixture_geometry([hole(*seed)], 18000 - 16 * math.pi, 1), [seed])
        self.assertEqual(
            native.verify_fixture_geometry([hole(*first), hole(*seed), hole(*second)], 18000 - 48 * math.pi, 3),
            [second, first, seed],
        )
        opposite = (-30 + (11 * math.sqrt(3) + 3) / 2, -15 + (3 * math.sqrt(3) - 11) / 2)
        for centers in ([seed, first, first], [seed, first], [seed, first, opposite], [seed, first, second, seed]):
            with self.subTest(centers=centers), self.assertRaisesRegex(RuntimeError, "centers or volume"):
                native.verify_fixture_geometry([hole(*center) for center in centers], 18000 - 48 * math.pi, 3)


    def test_private_45_degree_fixture_has_exactly_one_new_hole(self):
        seed = (-19, -12)
        instance = (-30 + 4 * math.sqrt(2), -15 + 7 * math.sqrt(2))
        volume = 18000 - 32 * math.pi
        observed = native.verify_fixture_geometry([hole(*seed), hole(*instance)], volume, 2, pitch_deg=45)
        self.assertEqual(observed, [instance, seed])
        for wrong in (seed, (-30 + (11 * math.sqrt(3) - 3) / 2, -15 + (11 + 3 * math.sqrt(3)) / 2)):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(RuntimeError, "centers or volume"):
                native.verify_fixture_geometry([hole(*seed), hole(*wrong)], volume, 2, pitch_deg=45)

    def test_axis_requires_native_identity_and_persistent_reference(self):
        lines = sorted(native._BOX_LINES)
        rows = [
            dict(curve_kind="line",
                 parameter_data=dict(start_point_mm=start, end_point_mm=end,
                                     curve_and_edge_same_direction=True),
                 curve_geometry=dict(line=dict(direction=(0, 0, 1))))
            for start, end in lines
        ]
        body = object()
        handles = [SimpleNamespace(edge=object(), body=body, reference=index)
                   for index in range(len(rows))]
        axis_index = lines.index(native.AXIS_EDGE_MM)
        axis = handles[axis_index]
        other = handles[(axis_index + 1) % len(handles)]
        with patch.object(native, "_same", side_effect=lambda app, a, b: a is b), \
                patch.object(native, "capture_verified_reference", return_value=axis.reference) as capture:
            self.assertTrue(native.verify_fixture_axis(None, None, axis, rows, handles))
            rows[axis_index]["parameter_data"]["curve_and_edge_same_direction"] = False
            self.assertFalse(native.verify_fixture_axis(None, None, axis, rows, handles))
            with self.assertRaisesRegex(RuntimeError, "exact calibrated vertical edge"):
                native.verify_fixture_axis(None, None, other, rows, handles)
            capture.return_value = other.reference
            with self.assertRaisesRegex(RuntimeError, "exact calibrated vertical edge"):
                native.verify_fixture_axis(None, None, axis, rows, handles)


class CircularPatternContractTests(unittest.TestCase):
    def test_typed_cli_sdk_and_mcp_preserve_required_context(self):
        from unittest.mock import Mock

        from swcli.cli import _typed_operation, build_parser
        from swcli.mcp import DaemonBridge
        from swcli.operation_schemas import validate_operation_request
        from swcli.sdk._generated import FeatureOperations

        operation = "feature.circular-pattern"
        parameters = dict(feature_id="f-ab12cd", entity_id="e-ab12cd", pitch_deg=30, total_instances=3)
        context = dict(document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-ab12cd34ef56")
        args = build_parser().parse_args([
            "feature", "circular-pattern", "f-ab12cd", "e-ab12cd", "--pitch-deg", "30",
            "--total-instances", "3", "--document", "d-ab12cd", "--if-update-stamp", "12",
            "--lease", "l-ab12cd34ef56", "--json",
        ])
        self.assertEqual(_typed_operation(args), (operation, parameters, True, *context.values()))
        validate_operation_request(operation, parameters, **context)
        alternate = dict(parameters, pitch_deg=45, total_instances=2)
        validate_operation_request(operation, alternate, **context)
        from jsonschema import Draft202012Validator
        from swcli.operation_schemas import OPERATION_SCHEMAS
        schema = Draft202012Validator(OPERATION_SCHEMAS[operation])
        schema.validate(parameters)
        schema.validate(alternate)
        for invalid in (dict(pitch_deg=29), dict(total_instances=4), dict(entity_id="f-ab12cd"),
                        dict(pitch_deg=45), dict(total_instances=2), dict(pitch_deg=37, total_instances=2)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.assertFalse(schema.is_valid(dict(parameters, **invalid)))
                validate_operation_request(operation, dict(parameters, **invalid), **context)
        for field in context:
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_operation_request(operation, parameters, **dict(context, **{field: None}))

        client = Mock()
        FeatureOperations(client).circular_pattern(**parameters, **context)
        client._execute.assert_called_once_with(operation, parameters, request_id=None, **context)

        with patch("swcli.mcp.call_daemon", return_value={"success": True}) as call:
            DaemonBridge(session_id="circular-test").call("execute", dict(
                operation=operation, parameters=parameters, **context))
        self.assertEqual(call.call_args.args, (operation, parameters))
        for field, value in context.items():
            self.assertEqual(call.call_args.kwargs[field], value)

    def test_success_requires_distinct_feature_and_exact_center_multiset(self):
        from swcli.result_schemas import OperationResultInvalid, validate_operation_result

        operation = "feature.circular-pattern"
        centers = [[-27.0980762113533, -3.97372055837117], [-21.9737205583712, -6.90192378864668], [-19, -12]]
        result = dict(ok=True, action=operation, pitch_deg=30, total_instances=3,
                      feature_id="f-ab12cd", entity_id="e-ab12cd",
                      feature=dict(feature_id="f-c12345", name="Pattern1", type="CirPattern"),
                      mutation=dict(attempted=True, creation_returned=True, may_have_changed=True),
                      verification=dict(passed=True, seed_matches=True, axis_matches=True, pitch_deg=30,
                                        total_instances=3, hole_centers_xy_mm=centers),
                      rebuilt=True, diagnostics=dict(healthy=True, truncated=False, issue_count=0, issues=[],
                                                      scanned_feature_count=5, limit=200),
                      before_volume_mm3=18000 - 16 * math.pi, after_volume_mm3=18000 - 48 * math.pi,
                      cleanup_errors=[])
        validate_operation_result(operation, result)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(operation, dict(result, feature_id="f-c12345"))
        with self.assertRaises(OperationResultInvalid):
            duplicate = dict(result["verification"], hole_centers_xy_mm=[centers[0], centers[0], centers[2]])
            validate_operation_result(operation, dict(result, verification=duplicate))

        alternate = dict(result, pitch_deg=45, total_instances=2, after_volume_mm3=18000 - 32 * math.pi,
                         verification=dict(result["verification"], pitch_deg=45, total_instances=2,
                                           hole_centers_xy_mm=[[-24.3431457505076, -5.10050506338834], [-19, -12]]))
        validate_operation_result(operation, alternate)
        for patch_fields in (dict(total_instances=3), dict(pitch_deg=30), dict(verification=result["verification"]),
                             dict(after_volume_mm3=result["after_volume_mm3"])):
            with self.subTest(patch_fields=patch_fields), self.assertRaises(OperationResultInvalid):
                validate_operation_result(operation, dict(alternate, **patch_fields))

    def test_mixed_pair_is_rejected_before_any_native_access(self):
        with patch("swcli.hosts.windows_feature_inspection._state") as state:
            for pitch_deg, count in ((30, 2), (45, 3), (37, 2)):
                result, feature = native.create_circular_pattern(
                    app=object(), document=object(), binding=object(), seed=object(),
                    pitch_deg=pitch_deg, total_instances=count,
                )
                self.assertFalse(result["ok"])
                self.assertIsNone(feature)
                self.assertEqual(result["mutation"], dict(attempted=False, creation_returned=False,
                                                          may_have_changed=False))
        state.assert_not_called()

    def test_partial_native_mutation_retains_exact_feature_and_first_error(self):
        doc = SimpleNamespace(SelectionManager=SimpleNamespace(GetSelectedObjectCount2=lambda mark: 0))
        feature = SimpleNamespace(Name="Pattern1", GetTypeName2="CirPattern")
        state = dict(configuration="Default", update_stamp=12)

        def fail_after_insert(app, document, seed, feature_id, record, *, binding, created, **fixture):
            record.update(create_attempted=True, creation_returned=True, selection_owned=True,
                          cleanup_errors=[dict(stage="ReleaseSelectionAccess", error="cleanup")])
            created.append(feature)
            raise RuntimeError("first native error")

        with patch("swcli.hosts.windows_feature_inspection._state", return_value=(state, None, doc)), \
                patch.object(native, "_same", side_effect=lambda app, a, b: a is b), \
                patch.object(native, "create_fixture_pattern", side_effect=fail_after_insert):
            result, actual = native.create_circular_pattern(app=object(), document=doc, binding=object(), seed=object())
        self.assertIs(actual, feature)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["message"], "first native error")
        self.assertEqual(result["mutation"], dict(attempted=True, creation_returned=True, may_have_changed=True))
        self.assertEqual(result["cleanup_errors"], [dict(stage="ReleaseSelectionAccess", error="cleanup")])


class CircularPatternSelectionTests(unittest.TestCase):
    def test_switch_during_definition_blocks_create(self):
        NS = SimpleNamespace
        selected = []
        edge = NS(Select4=lambda append, data: selected.append(edge) is None)
        seed = NS(GetTypeName2="Cut", GetNextFeature=None,
                  GetDefinition=NS(GetEndCondition=lambda _: 0, BothDirections=False, GetDepth=lambda _: .004),
                  Select2=lambda append, mark: selected.append(seed) is None)
        manager = NS(CreateSelectData=NS(), GetSelectedObjectMark=lambda i: [1, 4][i - 1],
                     GetSelectedObjectCount2=lambda m: len(selected) if m == -1 else int(bool(selected)),
                     GetSelectedObject6=lambda i, m: edge if m == 1 else seed)
        doc = NS(GetType=1, GetConfigurationCount=1, GetUpdateStamp=12, GetSaveFlag=False,
                 IsOpenedReadOnly=False, IsOpenedViewOnly=False, SketchManager=NS(ActiveSketch=None),
                 ConfigurationManager=NS(ActiveConfiguration=NS(Name="Default")), SelectionManager=manager,
                 FirstFeature=seed, ClearSelection2=lambda _: selected.clear())
        app = NS(ActiveDoc=doc, IsSame=lambda a, b: int(a is b))
        other = object()

        def switch(_):
            app.ActiveDoc = other
            return NS()

        doc.FeatureManager = NS(CreateDefinition=switch, CreateFeature=Mock())
        with patch("swcli.hosts.windows_fillets._supported_chamfer_host", return_value=True), \
             patch("swcli.hosts.windows_feature_depth._running_command", return_value={"ui_active": False}), \
             patch.object(native, "observe_fixture_holes", return_value={"volume_mm3": 5}), \
             patch.object(native, "_fixture_axis_binding", return_value=(NS(edge=edge), True)):
            r, _ = native.create_circular_pattern(app=app, document=doc, binding=NS(edge=edge), seed=seed)
        doc.FeatureManager.CreateFeature.assert_not_called()
        self.assertFalse(r["mutation"]["attempted"])
        self.assertIn("ownership changed", r["error"]["message"])
        self.assertEqual(selected, [edge, seed])
        self.assertEqual(r["cleanup_errors"][0]["stage"], "ClearSelection2")
