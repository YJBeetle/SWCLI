"""Verify nominal plate geometry and refuse inconsistent offline plans."""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
import math
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from unittest import TestCase, mock
from xml.etree import ElementTree as ET

from swcli.two_hole_plate import parameters


DEV = Path(__file__).resolve().parents[1] / "scripts/dev"
SCRIPT = DEV / "preview-plate.py"
module = runpy.run_path(str(SCRIPT))
plan_plate = module["planner"]["plan_plate"]
NS = "{http://www.w3.org/2000/svg}"


def plate(x, y, a, b, r):
    return dict(plane="front", lower_left_mm=dict(x=-x, y=-y), upper_right_mm=dict(x=x, y=y),
                holes=[dict(center_mm=dict(x=u, y=v), radius_mm=r) for u, v in (a, b)], depth_mm=50)


class PreviewPlate(TestCase):
    def command(self, data):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        with ExitStack() as stack:
            for target in ("socket.socket", "subprocess.Popen", "swcli.cli.call_daemon",
                           "swcli.sdk.client.Client.__init__", "swcli.sdk.client.call_daemon"):
                stack.enter_context(mock.patch(target, side_effect=AssertionError(target)))
            stack.enter_context(mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(data))))
            out = stack.enter_context(redirect_stdout(io.StringIO()))
            err = stack.enter_context(redirect_stderr(io.StringIO()))
            rc = module["main"](["-"])
        return rc, out.getvalue(), err.getvalue()

    def rendered(self, params):
        status, output, error = self.command(params)
        self.assertEqual((status, error), (0, ""))
        svg = ET.fromstring(output)
        for element in svg.iter():
            self.assertIn(element.tag[len(NS):], {"svg", "metadata", "title", "text", "line",
                                                  "rect", "g", "circle", "path"})
            self.assertFalse(any(k.endswith("href") or "url(" in v for k, v in element.attrib.items()))
        self.assertIn("NOT EXECUTED", output)
        metadata = json.loads(svg.findtext(NS + "metadata"))
        self.assertIs(metadata["offline"], True)
        self.assertIs(metadata["executed"], False)
        self.assertIs(metadata["measured"], False)
        self.assertNotIn("cli_args", metadata)
        return {e.get("id"): e for e in svg.iter() if e.get("id")}, metadata["estimate"], list(svg.itertext())

    def test_scad_and_complete_plan_cli_identical(self):
        def run(name, data, *args):
            return subprocess.run([sys.executable, "-I", "-B", str(DEV / name), *args],
                                  input=data, capture_output=True, check=True).stdout

        raw = run("scad-plate.py", (DEV / "scad-plate.scad").read_bytes(), "--unit", "mm")
        plan = run("plan-plate.py", raw)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.json"
            path.write_bytes(plan)
            self.assertEqual(run(SCRIPT.name, raw), run(SCRIPT.name, b"", str(path)))
            self.assertEqual(path.read_bytes(), plan)
        _, estimate, labels = self.rendered(plan)
        self.assertEqual(estimate["hole_wall_gap_mm"], 18)
        self.assertEqual(estimate["hole_center_distance_mm"], 24)
        self.assertIn("40 mm", labels)
        self.assertIn("20 mm", labels)
        self.assertIn("18", labels)

    def test_default_plate_centered_y_up_and_true_gap(self):
        elems, estimate, labels = self.rendered(parameters())
        self.assertEqual(estimate["hole_edge_clearances_mm"], [
            dict(left=13, right=5, bottom=6, top=2), dict(left=5, right=11, bottom=2, top=4)])
        self.assertIn("20 mm", labels)
        self.assertIn("10 mm", labels)
        scale = float(elems["plate"].get("width")) / 20
        self.assertEqual(float(elems["plate"].get("height")), 10 * scale)
        for key, x, y, radius in (("H1", 4, 2, 1), ("H2", -3, -1, 2)):
            self.assertEqual([float(elems[key].get(k)) / scale for k in ("cx", "cy", "r")], [x, -y, radius])
        x, y, u, v = [float(elems["web"].get(k)) / scale for k in ("x1", "y1", "x2", "y2")]
        self.assertAlmostEqual(math.hypot(x - 4, y + 2), 1)
        self.assertAlmostEqual(math.hypot(u + 3, v - 1), 2)
        self.assertAlmostEqual(math.hypot(x - u, y - v), math.sqrt(58) - 3)

    def test_bounds_and_hole_order(self):
        for p in (plate(100, 5, (1.5, 0), (-1.5, 0), 1),
                  plate(5, 100, (0, 1.5), (0, -1.5), 1),
                  plate(51.5, 26, (25.5, 0), (-25.5, 0), 25)):
            elems, estimate, _ = self.rendered(p)
            self.assertEqual(estimate["hole_wall_gap_mm"], 1)
            self.assertEqual("detail" in elems, p["holes"][0]["radius_mm"] == 1)
            for hole, key in zip(p["holes"], ("H1", "H2")):
                scale = float(elems["H1"].get("r")) / p["holes"][0]["radius_mm"]
                self.assertAlmostEqual(float(elems[key].get("cx")), scale * hole["center_mm"]["x"])
                self.assertAlmostEqual(float(elems[key].get("cy")), -scale * hole["center_mm"]["y"])

    def test_inconsistent_envelope_is_never_trusted(self):
        plan = plan_plate(json.dumps(parameters()).encode())
        for change in (
            lambda d: d["estimate"].update(hole_wall_gap_mm=2),
            lambda d: d["estimate"]["hole_edge_clearances_mm"][0].update(top=0),
            lambda d: d["estimate"].update(volume_mm3=1),
            lambda d: d["parameters"].update(depth_mm=1),
            lambda d: d.update(operation="other"),
            lambda d: d.update(executed=0),
            lambda d: d.update(measured=True),
            lambda d: d.update(offline=False),
            lambda d: d["cli_args"].append("--discard"),
            lambda d: d.pop("estimate"),
            lambda d: d.update(other="unexpected"),
        ):
            changed = deepcopy(plan)
            change(changed)
            self.assertEqual(self.command(changed)[:2], (2, ""))

    def test_precision_limits_before_reencoding(self):
        params = plate(5, 100, (0, 1.5), (0, -1.5), 1)
        raw = json.dumps(params).encode()
        envelope = json.dumps(plan_plate(raw)).encode()
        for data in (raw, envelope):
            self.assertEqual(self.command(data)[0], 0)
            for old, new in ((b'"depth_mm": 50', b'"depth_mm": 50.000000000000000001'),
                             (b'"x": 0', b'"x": 1e-999'), (b'1.5', b'1.4999999999999999999'),
                             (b'"plane":', b'"plane": "front", "plane":')):
                self.assertEqual(self.command(data.replace(old, new, 1))[:2], (2, ""))
        for data in (b" " * module["MAX_BYTES"] + raw, b"[]", b"\\xff",
                     plate(51, 26, (25.5, 0), (-25.5, 0), 25),
                     plate(5, 100, (0, -1.5), (0, 1.5), 1),
                     plate(5, 100, (0, 1.49), (0, -1.5), 1)):
            self.assertEqual(self.command(data)[:2], (2, ""))
