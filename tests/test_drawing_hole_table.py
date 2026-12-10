from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli.drawing_table_instances import HOLE_INSERT
from swcli.hosts import windows_drawing_table_instances as public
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

    def test_english_rows_require_exact_header_token_and_plate_geometry(self):
        table = dict(rows=[["TAG", "X LOC", "Y LOC", "SIZE"],
                           ["A1", "0.47", "0.47", "<MOD-DIAM>0.16 THRU"],
                           ["B1", "1.18", "0.79", "<MOD-DIAM>0.24 THRU"]],
                     location_use_document_precision=True, location_precision=2)
        profile = dict(values={"linear.unit": {"value": "inch"}, "linear.precision": {"value": 2}},
                       native_units=dict(length_unit=3, round_to_fraction=0, significant_digits=2))
        datum = (-.02, -.015, .008)
        holes = [(-.008, -.003, .008, .002), (.01, .005, .008, .003)]
        self.assertEqual(_hole_rows(table, datum, holes, profile, language="english"),
                         {"A1": (12, 12, 4), "B1": (30, 20, 6)})
        with self.assertRaisesRegex(RuntimeError, "calibrated hole table header"):
            _hole_rows(table, datum, holes, profile, language="chinese-simplified")
        with self.assertRaisesRegex(RuntimeError, "unsupported hole table language"):
            _hole_rows(table, datum, holes, profile, language="german")
        table["rows"][2][-1] = "<MOD-DIAM>0.24 贯穿"
        with self.assertRaisesRegex(RuntimeError, "unexpected diameter cell"):
            _hole_rows(table, datum, holes, profile, language="english")


    def test_public_insert_refuses_unknown_language_and_untrusted_english_template(self):
        with TemporaryDirectory() as directory:
            install = Path(directory)
            template = install / "lang" / "english" / public.HOLE_TEMPLATE
            template.parent.mkdir(parents=True)
            template.write_bytes(b"untrusted template")
            app = SimpleNamespace(GetCurrentLanguage="german", GetExecutablePath=str(install / "SLDWORKS.exe"))
            document, source, check_target = Mock(), Mock(), Mock()
            inputs = dict(app=app, document=document, source=source, sheet="Sheet1",
                          parent_view="Drawing View1", configuration="Default", check_target=check_target)
            with patch.object(public, "require_table_runtime"), patch.object(public.hole, "insert_plate_hole_table") as insert:
                result = public.hole_table_windows(HOLE_INSERT, **inputs)
                self.assertIn("verified English or Simplified Chinese", result["error"]["message"])
                self.assertFalse(result["mutation"]["attempted"])
                self.assertEqual(source.mock_calls, [])
                app.GetCurrentLanguage = "english"
                with patch.object(public, "_hole_context", return_value=({}, {}, {}, "english")), patch.object(
                        public, "_hole_features", return_value=[]):
                    result = public.hole_table_windows(HOLE_INSERT, **inputs)
                self.assertIn("installed english drawing-table template differs", result["error"]["message"])
                self.assertFalse(result["mutation"]["attempted"])
                check_target.assert_not_called()
                insert.assert_not_called()
