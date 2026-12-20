"""Check the off-axis plate through the real offline commands and fixture guards."""
from copy import deepcopy
import json
import math
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from swcli.mcp import DaemonBridge
from swcli.sdk import Client, check_batch, parse_batch_plan

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(ROOT / "scripts/ci"), *sys.path]):
    import verify_mixed_plan_cli as case


def surfaces():
    expected = case.nominal()
    depth = case.DEPTH
    faces = []
    for (axis, offset, sign), area in [
        ((0, 0, -1), 20*depth), ((1, 0, -1), 30*depth), ((1, 20, 1), 30*depth),
        ((2, 0, -1), expected["section_area_mm2"]), ((2, depth, 1), expected["section_area_mm2"]),
    ]:
        n, p = [0]*3, [0]*3
        n[axis], p[axis] = sign, offset
        faces.append(dict(surface_kind="plane", surface_geometry=dict(plane=dict(
            outward_normal=n, point_mm=p)), area_mm2=area))
    for x, y, radius, angle in ((7, 5, 2, math.tau), (22, 14, 3, math.tau), (30, 10, 10, math.pi)):
        faces.append(dict(surface_kind="cylinder", surface_geometry=dict(cylinder=dict(
            axis_direction=[0, 0, -1], axis_point_mm=[x, y, 0], radius_mm=radius)),
            area_mm2=angle*radius*depth))
    return faces


def offline(tool):
    return subprocess.run([sys.executable, "-I", "-B", str(ROOT / "scripts/dev" / tool), "-"],
                          input=json.dumps(case.plan()).encode(), check=True, capture_output=True).stdout


class MixedPlateTests(unittest.TestCase):
    def test_cli_sdk_mcp_and_preview_share_the_plan(self):
        checked = check_batch(parse_batch_plan(case.plan()))
        self.assertEqual(case.invoke(Client(endpoint="127.0.0.1:1"), None), (0, checked))
        with patch("swcli.mcp.call_daemon", side_effect=AssertionError):
            response = DaemonBridge(session_id="mixed").call("batch_check", dict(plan=case.plan()))
        self.assertEqual(response["result"], checked)
        estimate = json.loads(offline("estimate-batch.py"))
        self.assertEqual(estimate["batch_check"], checked)
        expected = case.nominal()
        for key in ("section_area_mm2", "volume_mm3", "surface_area_mm2"):
            self.assertAlmostEqual(estimate["estimate"][key], expected[key], places=8)
        for axis, value in expected["centroid_mm"].items():
            self.assertAlmostEqual(estimate["estimate"]["centroid_mm"][axis], value, places=8)
        svg = ElementTree.fromstring(offline("preview-batch-sketch.py"))
        self.assertTrue(any(e.attrib.get("fill-rule") == "evenodd" for e in svg.iter()))

    def test_wrong_hole_or_arc_rejected_offline(self):
        for change in (lambda p: p["holes"][1].update(center_mm=dict(x=7, y=5)),
                       lambda p: p["segments"][1].update(through_mm=dict(x=30, y=10)),
                       lambda p: p.update(plane="right"), lambda p: p.pop("profile"),
                       lambda p: p.update(holes=None)):
            raw = case.plan()
            change(raw[0]["parameters"])
            with self.assertRaises(ValueError):
                check_batch(parse_batch_plan(raw))

    def test_reopen_geometry_cannot_be_proved_by_volume_alone(self):
        metrics = dict(case.nominal(), solid_body_count=1)
        case.verify_geometry(metrics, surfaces()[::-1])
        for change in (lambda f: f[0]["surface_geometry"]["plane"].update(outward_normal=[1, 0, 0]),
                       lambda f: f[5]["surface_geometry"]["cylinder"].update(radius_mm=3),
                       lambda f: f[6]["surface_geometry"]["cylinder"].update(axis_point_mm=[22, 11, 0]),
                       lambda f: f[-1].update(area_mm2=0), lambda f: f.pop(),
                       lambda f: f.append(deepcopy(f[2]))):
            faces = surfaces()
            change(faces)
            with self.assertRaises(ValueError):
                case.verify_geometry(metrics, faces)

    def test_no_valid_request_after_ambiguous_stamp_refusal(self):
        client = Client()
        ctx = dict(document_id="d-abcdef", expected_update_stamp=7, lease_id="l-123456abcdef")
        for reason in ("DocumentUpdateConflict", "OtherFailure"):
            refused = dict(error=dict(type=reason), ok=False,
                           receipts=[dict(status="failed"), dict(status="not_executed")])
            docs = [dict(document=dict(modified=False)), dict(document=dict(modified=True))]
            with patch.object(case, "invoke", return_value=(1, refused)) as send, \
                    patch.object(case, "read", side_effect=docs), self.assertRaises(ValueError):
                case.build(client, ctx, None, None)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(send.call_args.args[2]["expected_update_stamp"], 6)
            self.assertEqual(ctx["expected_update_stamp"], 7)
