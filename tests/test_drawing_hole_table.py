from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli.hosts.windows_drawing_hole_tables import _hole_rows, _selection_plan


class DrawingHoleTableTests(unittest.TestCase):
    def test_selection_uses_exact_geometry_and_marks(self):
        datum = (-.02, -.015, 0)
        x_end, y_end = (.02, -.015, 0), (-.02, .015, 0)
        tx, ty = .066825, .084
        origin, x_vertex, y_vertex = (SimpleNamespace(GetPoint=(x + tx, y + ty, z))
                                      for x, y, z in (datum, x_end, y_end))
        view_record = dict(scale=[2, 1], transform=[0] * 9 + [tx, ty, -.008, 2])
        axes = [SimpleNamespace(GetStartVertex=v, GetEndVertex=origin,
                                GetCurve=SimpleNamespace(IsCircle=False)) for v in (x_vertex, y_vertex)]
        hole = (.01, .005, 0, .003)
        edge = SimpleNamespace(GetStartVertex=None, GetEndVertex=None,
                               GetCurve=SimpleNamespace(IsCircle=True, CircleParams=(*hole[:3], 0, 0, 1, hole[3])))
        model = object()
        component = SimpleNamespace(GetModelDoc2=model)
        app = SimpleNamespace(IsSame=lambda left, right: int(left is right))
        view = SimpleNamespace(ReferencedDocument=model, GetVisibleComponents=[component],
                               GetVisibleEntities2=Mock(
            side_effect=lambda _, kind: [origin, x_vertex, y_vertex] if kind == 2 else [edge, *axes]))
        with patch("swcli.hosts.windows_drawing_hole_tables._dispatch", side_effect=lambda item: item):
            self.assertEqual(_selection_plan(app, view, view_record, datum, x_end, y_end, [hole]),
                             [(1, origin), (4, axes[0]), (8, axes[1]), (2, edge)])
            self.assertEqual([call.args for call in view.GetVisibleEntities2.call_args_list],
                             [(component, 2), (component, 1)])
            component.GetModelDoc2 = object()
            with self.assertRaisesRegex(RuntimeError, "does not reference"):
                _selection_plan(app, view, view_record, datum, x_end, y_end, [hole])
            self.assertEqual(view.GetVisibleEntities2.call_count, 2)

    def test_rows_bind_by_coordinates_and_diameter_with_distinct_tags(self):
        table = dict(rows=[["<FONT size=3.5>标签", "<FONT size=3.5>X 位置",
                            "<FONT size=3.5>Y 位置", "<FONT size=3.5>大小"],
                           ["B1", "1.18", "0.79", "<MOD-DIAM>0.24 贯穿"],
                           ["A1", "0.47", "0.47", "<MOD-DIAM>0.16 贯穿"]],
                     location_use_document_precision=False, location_precision=2)
        profile = dict(values={"linear.unit": {"value": "inch"}, "linear.precision": {"value": 2}},
                       native_units=dict(length_unit=3, round_to_fraction=0, significant_digits=2))
        holes = [(-.008, -.003, 0, .002), (.01, .005, 0, .003)]
        datum = (-.02, -.015, 0)
        self.assertEqual(set(_hole_rows(table, datum, holes, profile)), {"A1", "B1"})
        table["location_precision"] = 3
        with self.assertRaisesRegex(RuntimeError, "location precision"):
            _hole_rows(table, datum, holes, profile)
        table["location_precision"] = 2
        table["rows"][2][3] = "<MOD-DIAM>0.17 贯穿"
        with self.assertRaisesRegex(RuntimeError, "match one selected hole"):
            _hole_rows(table, datum, holes, profile)
