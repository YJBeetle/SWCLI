"""Offline SVG semantics and guarded use of the real batch-check preflight."""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from unittest import TestCase, mock
from xml.etree import ElementTree as ET

from swcli.cli import main as cli
from swcli.sdk.batch_check import MAX_BATCH_BYTES
from test_batch_check import MODEL, PROPERTIES
from test_polygon_metrics import ELL, vertices

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/dev/preview-batch-sketch.py"
main = runpy.run_path(str(SCRIPT))["main"]
NS = "{http://www.w3.org/2000/svg}"


def capsule():
    source = (ROOT / "docs/design/batch-contour.md").read_text("utf-8")
    return json.loads(source.split("```json")[1].split("```")[0])


def polygon(points):
    return [dict(operation="sketch.polygon", parameters=dict(plane="front", vertices_mm=vertices(points))),
            *MODEL[1:]]


class PreviewBatchSketch(TestCase):
    def invoke(self, data):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        with ExitStack() as stack:
            for target in ("socket.socket", "subprocess.Popen", "swcli.cli.translate_parameter_paths",
                           "swcli.sdk.client.Client.__init__", "swcli.sdk.client.call_daemon",
                           "swcli.cli.call_daemon", "uuid.uuid4"):
                stack.enter_context(mock.patch(target, side_effect=AssertionError(target)))
            stack.enter_context(mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(data))))
            out = stack.enter_context(redirect_stdout(io.StringIO()))
            err = stack.enter_context(redirect_stderr(io.StringIO()))
            status = main([])
        return status, out.getvalue(), err.getvalue()

    def render(self, plan):
        status, out, err = self.invoke(plan)
        self.assertEqual((status, err), (0, ""))
        svg = ET.fromstring(out)
        self.assertEqual(svg.tag, NS + "svg")
        for element in svg.iter():
            self.assertIn(element.tag[len(NS):], {"svg", "title", "metadata", "g", "rect", "polygon",
                                                  "line", "text", "circle"})
            for key, value in element.attrib.items():
                self.assertFalse(key.endswith("href") or "url(" in value)
        self.assertIn("NOT EXECUTED", out)
        self.assertFalse(json.loads(svg.findtext(NS + "metadata"))["executed"])
        return svg, svg.find(".//*[@id='profile']"), list(svg.itertext())

    def test_real_batch_check_and_optional_inspect_save(self):
        inspect = dict(operation="feature.inspect", parameters={
            "feature_id": {"$ref": {"step": 2, "field": "feature.feature_id"}}})
        plan = [*MODEL[:2], inspect, *MODEL[2:]]
        svg, profile, text = self.render(plan)
        self.assertIn("40 mm", text)
        self.assertIn("30 mm", text)
        self.assertIn("10 mm", text)
        self.assertAlmostEqual(float(profile.get("width")) / float(profile.get("height")), 4/3)
        origin = svg.find(".//*[@id='origin']")
        self.assertEqual((origin.get("cx"), origin.get("cy")), ("0", "0"))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "plan.json"
            data = json.dumps(plan).encode()
            path.write_bytes(data)
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli(["batch-check", str(path), "--json"]), 0)
            self.assertEqual(json.loads(svg.findtext(NS + "metadata")), json.loads(out.getvalue()))
            output = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), str(path)],
                                    capture_output=True, check=True, text=True)
            self.assertEqual(output.stdout, self.invoke(plan)[1])
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(list(Path(temp).iterdir()), [path])

    def test_concave_polygon_y_up_and_shifted_origin(self):
        for points in (ELL, ELL[::-1]):
            svg, profile, _ = self.render(polygon(points))
            coords = [tuple(map(float, pair.split(","))) for pair in profile.get("points").split()]
            self.assertEqual(len(coords), len(points))
            origin = svg.find(".//*[@id='origin']")
            ox, oy = float(origin.get("cx")), float(origin.get("cy"))
            for (u, v), (x, y) in zip(coords, points):
                self.assertAlmostEqual((u - ox) * 15 / 440, x)
                self.assertAlmostEqual((oy - v) * 15 / 440, y)

    def test_shifted_capsule_uses_outer_extents(self):
        plan = capsule()
        p = plan[0]["parameters"]
        for segment in [p, *p["segments"]]:
            for key in ("start_mm", "end_mm", "center_mm"):
                if key in segment:
                    segment[key]["x"] += 123
                    segment[key]["y"] -= 20
        svg, profile, text = self.render(plan)
        self.assertIsNone(svg.find(".//*[@id='origin']"))
        for label in ("108", "138", "-25", "-15", "30 mm", "10 mm", "End radius   5 mm", "Outside plot"):
            self.assertIn(label, text)
        self.assertEqual(profile.get("rx"), profile.get("ry"))
        self.assertAlmostEqual(2 * float(profile.get("rx")), float(profile.get("height")))
        self.assertAlmostEqual(float(profile.get("width")) / float(profile.get("height")), 3)

    def test_thin_rectangles_keep_aspect_ratio(self):
        # Still visually thin, but inside the shared nondegenerate plan domain.
        for width, height in ((1e-5, 1e5), (1e5, 1e-5)):
            plan = deepcopy(MODEL)
            plan[0]["parameters"].update(width_mm=width, height_mm=height)
            _, profile, text = self.render(plan)
            self.assertIn("Thin span below 3 px", text)
            self.assertIn("1e-5 mm", text)
            self.assertAlmostEqual(float(profile.get("width")) / float(profile.get("height"))
                                   * (height / width), 1)

    def test_below_policy_thin_rectangles_emit_no_svg(self):
        for small in (1e-7, 2e-6):
            for width, height in ((small, 1e5), (1e5, small)):
                plan = deepcopy(MODEL)
                plan[0]["parameters"].update(width_mm=width, height_mm=height)
                status, out, err = self.invoke(plan)
                self.assertEqual((status, out), (2, ""))
                self.assertIn("within (2e-6, 1e6] mm", err)

    def test_refusal_emits_no_svg(self):
        wrong = capsule()
        wrong[0]["parameters"]["segments"][1]["direction"] = "cw"
        raw = json.dumps(MODEL).encode()
        for plan in (PROPERTIES, MODEL[:1], MODEL + MODEL[2:], wrong,
                     polygon([(0, 0), (5, 5), (5, 0), (0, 5)]),
                     b" " * MAX_BATCH_BYTES + raw, b"\\xff", raw.replace(b"40", b"NaN"),
                     raw.replace(b'"step": 1', b'"step": 2'),
                     raw.replace(b'"depth_mm": 10', b'"depth_mm": 2, "depth_mm": 10')):
            status, out, err = self.invoke(plan)
            self.assertEqual((status, out), (2, ""))
            self.assertIn("Cannot preview", err)
