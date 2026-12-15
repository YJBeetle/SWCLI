"""Offline controls for the R13 read-only contour and region witness."""
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch


path = Path(__file__).resolve().parents[1] / "scripts/ci/gate_support/revcut_topology.py"
spec = importlib.util.spec_from_file_location("revcut_topology", path)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def obj(**values):
    return NS(_oleobj_=True, **values)


def make_edge(a, b):
    return obj(GetCurve=obj(IsLine=True, IsCircle=False, LineParams=(0, 0, 0, 1, 0, 0)),
               GetCurveParams3=obj(CurveType=3001, Sense=True, StartPoint=[v / 1000 for v in a],
                                   EndPoint=[v / 1000 for v in b], UMinValue=0., UMaxValue=.01))


class RevCutTopology(unittest.TestCase):
    def setUp(self):
        self.app = obj(IsSame=lambda a, b: int(a is b))
        self.sketch = obj()
        self.lines = [obj(GetSketch=self.sketch, GetType=0, ConstructionGeometry=i >= 4) for i in range(7)]
        self.contour = obj(IsClosed=True, GetSketchSegments=list(reversed(self.lines[:4])))
        edges = [make_edge(gate.CORNERS[(i + 1) % 4], p) for i, p in enumerate(gate.CORNERS)]
        self.loop = obj(IsOuter=True, GetNext=None, GetEdges=edges)
        self.region = obj(Sketch=self.sketch, GetFirstLoop=self.loop)
        self.sketch.GetSketchSegments = self.lines
        self.sketch.GetSketchContours = [self.contour]
        self.sketch.GetSketchRegions = [self.region]
        self.raw = {}

    def observe(self):
        gate.topology(self.app, self.sketch, self.raw)

    def test_permuted_members_reversed_edges(self):
        self.observe()
        self.assertTrue(self.raw["topology_verified"])
        self.assertEqual(self.raw["membership"][0][3], [1, 1])
        self.assertEqual(len(self.raw["edges"]), 4)

    def test_no_closed_region(self):
        self.sketch.GetSketchRegions = None
        with self.assertRaisesRegex(RuntimeError, "array"):
            self.observe()
        self.assertIsNone(self.raw["regions"]["count"])

    def test_open_or_unknown_contour(self):
        for state in (False, 1, None):
            self.contour.IsClosed = state
            with self.assertRaisesRegex(RuntimeError, "closed"):
                self.observe()
            self.assertIs(self.raw["closed"], state)

    def test_multiple_contours_or_regions(self):
        for collection in (self.sketch.GetSketchContours, self.sketch.GetSketchRegions):
            collection.append(collection[0])
            with self.assertRaisesRegex(RuntimeError, "one native"):
                self.observe()
            collection.pop()

    def test_axis_substitution_or_duplicate_fails(self):
        for member in (self.lines[0], self.lines[6]):
            self.contour.GetSketchSegments[0] = member
            with self.assertRaisesRegex(RuntimeError, "original profile"):
                self.observe()

    def test_foreign_member_and_unsupported_identity(self):
        self.contour.GetSketchSegments[0] = obj()
        with self.assertRaisesRegex(RuntimeError, "unique native"):
            self.observe()
        for bad in (2, True):
            self.app.IsSame = lambda a, b: bad
            with self.assertRaisesRegex(RuntimeError, "IsSame"):
                self.observe()

    def test_wrong_sketch_or_inner_loop_fails(self):
        self.region.Sketch = obj()
        with self.assertRaisesRegex(RuntimeError, "outer loop"):
            self.observe()
        self.region.Sketch = self.sketch
        self.loop.GetNext = self.loop
        with self.assertRaisesRegex(RuntimeError, "outer loop"):
            self.observe()

    def test_wrong_or_duplicated_region_side(self):
        self.loop.GetEdges[0].GetCurveParams3.StartPoint[0] += .001
        with self.assertRaisesRegex(RuntimeError, "endpoints"):
            self.observe()
        self.loop.GetEdges[0] = self.loop.GetEdges[1]
        with self.assertRaisesRegex(RuntimeError, "fixed rectangle"):
            self.observe()

    def test_run_readonly_closes_even_on_open_contour_and_preserves_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "stock.SLDPRT"
            source.write_bytes(b"synthetic model")
            root = Path(tmp) / "out"
            root.mkdir()
            doc = obj(GetPathName=str(root / "copy.SLDPRT"), GetTitle="copy", IsOpenedReadOnly=True,
                      SelectionManager=obj(GetSelectedObjectCount2=lambda mark: 0))
            self.app.GetProcessID = 99
            self.app.GetDocumentCount = 1
            self.app.CloseDoc = Mock(side_effect=RuntimeError("close error"))
            self.contour.IsClosed = False
            receipt = dict(ok=True, api_errors=0, api_warnings=0, open_mode=dict(
                actual="resolved", actual_read_only=True, view_only=False))
            with patch.object(gate.stock, "STOCK_SHA256", gate.stock.sha(source)), \
                    patch.object(gate.stock, "admit", return_value={}), \
                    patch.object(gate.stock, "open_windows_document_with_handle", return_value=(receipt, doc)) as opening, \
                    patch.object(gate.stock, "check_document", return_value=obj(GetSpecificFeature2=self.sketch)), \
                    patch.object(gate, "_state", return_value=({"modified": False}, None, doc)), \
                    patch.object(gate.stock, "_probe_revcut_windows_with_handle") as cut, \
                    patch.object(gate.stock, "save_as3") as save:
                with self.assertRaisesRegex(RuntimeError, "closed"):
                    gate.run(self.app, root, source=source)
                opening.assert_called_once_with(doc.GetPathName, app=self.app, read_only=True, mode="resolved")
                cut.assert_not_called()
                save.assert_not_called()
            self.app.CloseDoc.assert_called_once_with("copy")
            result = json.loads((root / "fixture-report.json").read_bytes())
            self.assertFalse(result["native_acceptance"])
            self.assertFalse(result["success"])
            self.assertIn("closed", result["first_error"]["message"])
            self.assertEqual(result["cleanup_errors"], ["close error"])
