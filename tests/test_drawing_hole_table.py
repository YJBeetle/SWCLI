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
        table = dict(rows=[["TAG", "X", "Y", "SIZE"], ["A2", "30", "20", "Ø6"],
                           ["A1", "12,0", "12", "4 mm"]])
        holes = [(-.008, -.003, 0, .002), (.01, .005, 0, .003)]
        datum = (-.02, -.015, 0)
        self.assertEqual(set(_hole_rows(table, datum, holes)), {"A1", "A2"})
        table["rows"][2][3] = "Ø6"
        with self.assertRaisesRegex(Exception, "match one selected hole"):
            _hole_rows(table, datum, holes)
