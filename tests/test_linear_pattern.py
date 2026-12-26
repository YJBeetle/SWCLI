import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli.cli import _typed_operation, build_parser
from swcli.hosts import windows_linear_patterns as native
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result

CONTEXT = dict(document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-ab12cd34ef56")
PARAMETERS = dict(feature_id="f-ab12cd", entity_id="e-ab12cd", pitch_mm=10, total_instances=3)


class LinearPatternTests(unittest.TestCase):
    def test_fixed_typed_cli_and_request(self):
        args = build_parser().parse_args(["feature", "linear-pattern", "f-ab12cd", "e-ab12cd",
            "--pitch-mm", "10", "--total-instances", "3", "--document", "d-ab12cd",
            "--if-update-stamp", "12", "--lease", "l-ab12cd34ef56", "--json"])
        self.assertEqual(_typed_operation(args), ("feature.linear-pattern", PARAMETERS, True,
                                                 "d-ab12cd", 12, "l-ab12cd34ef56"))
        validate_operation_request("feature.linear-pattern", PARAMETERS, **CONTEXT)
        for extra in ({"pitch_mm": 9}, {"total_instances": 4}, {"total_instances": True},
                      {"feature_id": "e-ab12cd"}, {"entity_id": "f-ab12cd"}, {"direction2": "e-ab12cd"}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                validate_operation_request("feature.linear-pattern", dict(PARAMETERS, **extra), **CONTEXT)
        for field in CONTEXT:
            with self.assertRaises(ValueError):
                validate_operation_request("feature.linear-pattern", PARAMETERS, **dict(CONTEXT, **{field: None}))

    def test_success_requires_exact_identity_and_geometry(self):
        result = dict(PARAMETERS, ok=True, action="feature.linear-pattern",
            mutation=dict(attempted=True, creation_returned=True, may_have_changed=True),
            feature=dict(feature_id="f-c12345", name="Pattern1", type="LPattern"),
            verification=dict(passed=True, seed_matches=True, direction_matches=True,
                              pitch_mm=10, total_instances=3, hole_centers_x_mm=[0, 10, 20]),
            rebuilt=True, diagnostics=dict(healthy=True, truncated=False, issue_count=0, issues=[],
                                          scanned_feature_count=5, limit=200),
            before_volume_mm3=18000 - 16*math.pi, after_volume_mm3=18000 - 48*math.pi, cleanup_errors=[])
        for pitch in (6, 8, 10, 12):
            expected = dict(result, pitch_mm=pitch, verification=dict(
                result["verification"], pitch_mm=pitch, hole_centers_x_mm=[0, pitch, 2*pitch]))
            validate_operation_result("feature.linear-pattern", expected)
            other = 18 - pitch
            for delta in (dict(pitch_mm=other), dict(hole_centers_x_mm=[0, other, 2*other]),
                          dict(hole_centers_x_mm=[0, -pitch, -2*pitch]),
                          dict(hole_centers_x_mm=[0, pitch, pitch])):
                with self.subTest(pitch=pitch,delta=delta), self.assertRaises(OperationResultInvalid):
                    validate_operation_result("feature.linear-pattern",
                        dict(expected, verification=dict(expected["verification"], **delta)))
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("feature.linear-pattern", dict(result, after_volume_mm3=18000))
        for key, value in (("hole_centers_x_mm", [0, 10, 10]), ("seed_matches", False), ("direction_matches", False)):
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result("feature.linear-pattern",
                    dict(result, verification=dict(result["verification"], **{key: value})))

    def test_wrong_seed_stops_before_native_insertion(self):
        doc = NS(GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
                 GetConfigurationCount=1, SelectionManager=NS(GetSelectedObjectCount2=lambda mark: 0),
                 FeatureManager=NS(CreateFeature=Mock()))
        seed = NS(GetTypeName2="Extrusion")
        state = dict(editing=False, configuration="Default", update_stamp=12)
        with patch.multiple(native, _supported_chamfer_host=lambda app: True,
                            _state=lambda *a: (state, None, doc),
                            _same=lambda app, a, b: a is b,
                            _running_command=lambda app: dict(ui_active=False)):
            result, feature = native.create_linear_pattern(app=object(), document=doc,
                                                           binding=object(), seed=seed)
        self.assertIn("sole blind Cut", result["error"]["message"])
        self.assertEqual(result["mutation"], dict(attempted=False, creation_returned=False, may_have_changed=False))
        self.assertIsNone(feature)
        doc.FeatureManager.CreateFeature.assert_not_called()

    def test_wrong_direction_stops_before_selection(self):
        def row(line):
            return dict(curve_kind="line", parameter_data=dict(start_point_mm=line[0], end_point_mm=line[1]))
        seed = NS(GetTypeName2="ICE", GetTypeName="Cut", GetNextFeature=None,
                  GetDefinition=NS(GetEndCondition=lambda forward: 0, BothDirections=False,
                                   GetDepth=lambda forward: .004))
        wrong = next(line for line in native._BOX_LINES if line != native._DIRECTION)
        bindings = [NS(edge=NS(Select4=Mock()), body=object(), reference=b"edge")
                    for _ in native._BOX_LINES]
        binding = bindings[0]
        lines = [wrong, *sorted(native._BOX_LINES - {wrong})]
        doc = NS(GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False, FirstFeature=seed,
                 GetConfigurationCount=1, SelectionManager=NS(GetSelectedObjectCount2=lambda mark: 0))
        before = dict(editing=False, configuration="Default", update_stamp=12)
        with patch.multiple(native, _supported_chamfer_host=lambda app: True,
                            _state=lambda *a: (before, None, doc),
                            _same=lambda app, a, b: a is b,
                            _running_command=lambda app: dict(ui_active=False),
                            observe_part_edges_with_handles=lambda *a: (dict(ok=True, edges=list(map(row, lines))), bindings)):
            result, feature = native.create_linear_pattern(app=object(), document=doc, binding=binding, seed=seed)
        self.assertIn("exact calibrated box edge", result["error"]["message"])
        self.assertFalse(result["mutation"]["may_have_changed"])
        self.assertIsNone(feature)
        binding.edge.Select4.assert_not_called()

    def test_native_geometry_rejects_duplicate_or_shifted_holes(self):
        def face(x, y=0):
            return dict(surface_kind="cylinder", area_mm2=16*math.pi, surface_geometry=dict(
                cylinder=dict(axis_point_mm=(x,y,0), axis_direction=(0,0,1), radius_mm=2)))
        volume = 18000 - 48*math.pi
        self.assertEqual(native._geometry([face(20),face(0),face(10)], volume, [0,10,20]), [0,10,20])
        for bad in ([face(0),face(10),face(10)], [face(0),face(10),face(20,1)]):
            with self.assertRaises(RuntimeError):
                native._geometry(bad, volume, [0,10,20])

    def test_replaced_axis_stops_before_second_selection_without_clearing(self):
        selected = []
        foreign = object()
        edge = NS(Select4=lambda *_: selected.append(foreign) is None)
        binding = NS(edge=edge, body=object(), reference=b"axis")
        row = dict(curve_geometry=dict(line=dict(direction=[1, 0, 0])),
                   parameter_data=dict(curve_and_edge_same_direction=True))
        seed = NS(GetTypeName2="Cut", GetNextFeature=None, Select2=Mock(),
                  GetDefinition=NS(GetEndCondition=lambda _: 0, BothDirections=False, GetDepth=lambda _: .004))
        manager = NS(CreateSelectData=NS(), GetSelectedObjectCount2=lambda _: len(selected),
                     GetSelectedObjectMark=lambda _: 1, GetSelectedObject6=lambda *_: selected[0])
        doc = NS(GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False, FirstFeature=seed,
                 GetConfigurationCount=1, SelectionManager=manager, Extension=object(),
                 FeatureManager=NS(CreateFeature=Mock()), ClearSelection2=Mock())
        app = NS(ActiveDoc=doc, IsSame=lambda a, b: int(a is b))
        state = dict(editing=False, configuration="Default", update_stamp=12)
        with patch.multiple(native, _supported_chamfer_host=lambda _: True,
                            _state=lambda *_: (state, None, doc), _running_command=lambda _: dict(ui_active=False),
                            observe_part_edges_with_handles=lambda *_: (dict(ok=True, edges=[row]), [binding]),
                            _BOX_LINES={native._DIRECTION}, _chamfer_line=lambda _: native._DIRECTION,
                            capture_verified_reference=lambda *_: binding.reference,
                            observe_part_faces_with_handles=lambda *_: (dict(ok=True, body_count=1, faces=[]), []),
                            _geometry=lambda *_: [], _volume=lambda *_: 1):
            result, _ = native.create_linear_pattern(app=app, document=doc, binding=binding, seed=seed)
        self.assertIn("ownership changed", result["error"]["message"])
        self.assertEqual(result["cleanup_errors"][0]["stage"], "ClearSelection2")
        self.assertEqual(selected, [foreign])
        seed.Select2.assert_not_called()
        doc.ClearSelection2.assert_not_called()
        doc.FeatureManager.CreateFeature.assert_not_called()
