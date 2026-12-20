"""Synthetic envelope and geometry checks for the integrated flanged hub."""
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from swcli.hole_pitch import grid_plan
from swcli.sdk import Client
from test_disk_grid_sdk import rows, ref

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_flanged_hub_sdk as case


def grid_rows():
    result = rows(8, 4)
    for row in result[:4]:
        center = row["geometry"]["center_mm"]
        for k in "xy":
            center[k] = 14 if center[k] == 15 else 26
    return result


def plane(z, area):
    return dict(surface_kind="plane", entity_id="e-aaaaaa", area_mm2=area*math.pi,
                surface_geometry=dict(plane=dict(point_mm=[0, 0, z],
                                                 outward_normal=[0, 0, -1 if z in (0, 3) else 1])))


def faces():
    def wall(r, x=20, y=20, axis=2):
        return dict(surface_kind="cylinder", area_mm2=math.pi*r*12, surface_geometry=dict(
            face_normal_opposes_surface=r < 4, cylinder=dict(radius_mm=r, axis_point_mm=[x, y, 11],
                axis_direction=[int(i == axis) for i in range(3)])))

    result = [wall(1.5, x, y) for x in (15, 25) for y in (15, 25)]
    result += [wall(r) for r in (3, 3, 1.5, 4, 15)]
    result += [wall(.75, axis=axis) for axis in (0, 1) for _ in range(2)]
    result += [plane(0, 207), plane(3, 6.75), plane(6, 200), plane(14, 6.75), plane(16, 7)]
    return result


class FlangedHubTests(unittest.TestCase):
    def setUp(self):
        self.client = Client()
        self.ctx = dict(document_id="d-aaaaaa", lease_id="l-aaaaaaaaaaaa", expected_update_stamp=8)

    def test_all_intermediate_holes_clear_boss(self):
        plan = grid_plan(grid_rows(), case.REVERSE)
        self.assertEqual([step[0] for step in plan], case.STEPS)
        for _, _, points, diameter in plan:
            self.assertGreater(min(math.dist(p, (20, 20)) for p in points)-diameter/2, 4)
        self.assertAlmostEqual(case.radial_loss(32), case.radial_loss())
        self.assertAlmostEqual(case.expected_volume(3)-case.expected_volume(4), 42*math.pi)

    def test_equal_mount_and_axial_radii_do_not_alias(self):
        case.check_faces(faces(), 10, 3)
        for i in (0, 4, 6, 7, 8, 9, 12, 14, 17):
            rows = faces()
            del rows[i]
            with self.assertRaises(ValueError):
                case.check_faces(rows, 10, 3)
        moved = faces()
        moved[0]["surface_geometry"]["cylinder"]["axis_point_mm"] = [20, 20, 0]
        with self.assertRaises(ValueError):
            case.check_faces(moved, 10, 3)

    def test_end_or_cross_drift(self):
        rows = faces()
        rows[-1]["area_mm2"] += .1
        with self.assertRaisesRegex(ValueError, "area"):
            case.check_faces(rows, 10, 3)
        rows = faces()
        rows[10]["surface_geometry"]["cylinder"]["axis_point_mm"][2] += 1
        with self.assertRaisesRegex(ValueError, "cross"):
            case.check_faces(rows, 10, 3)

    def run_boss(self, wrong_plane=False):
        self.calls = []

        def dispatch(request):
            self.assertEqual(request["expected_update_stamp"], self.ctx["expected_update_stamp"])
            self.calls.append(request)
            op, params = request["operation"], request["parameters"]
            doc = dict(document_id="d-aaaaaa", active=True, update_stamp=request["expected_update_stamp"])
            if op == "entity.list":
                self.assertNotIn("lease_id", request)
                return dict(document=doc, entities=[plane(16, 13.75)])
            self.assertEqual(request["lease_id"], self.ctx["lease_id"])
            doc["update_stamp"] += 1
            if op == "sketch.circle":
                matrices = dict(front=[1, 0, 0, 0, 1, 0, 0, 0, 1],
                                top=[1, 0, 0, 0, 0, 1, 0, -1, 0],
                                right=[0, 0, 1, 0, 1, 0, -1, 0, 0])
                if wrong_plane:
                    matrices["right"] = matrices["top"]
                return dict(document=doc, sketch=dict(sketch_id="s-aaaaaa"), editing=False,
                            model_to_sketch_transform=matrices[params["plane"]]+[0, 0, 0, 1, 0, 0, 0],
                            geometry_verification=dict(passed=True))
            if op == "sketch.circle-on-face":
                self.assertEqual(params["entity_id"], "e-aaaaaa")
                self.assertEqual(params["center_mm"], [20, 20, 16])
                return dict(document=doc, support_verified=True, sketch_id="s-bbbbbb")
            return dict(document=doc, rebuilt=True, diagnostics=dict(healthy=True, truncated=False),
                        geometry_verification=dict(passed=True, actual_merge=True, solid_body_count=1))

        with patch.object(self.client, "_dispatch", side_effect=dispatch):
            case.add_boss(self.client, self.ctx, lambda r: r)

    def test_boss_and_counterbore_requests(self):
        self.run_boss()
        cuts = [r["parameters"] for r in self.calls if r["operation"] == "feature.cut-extrude"]
        self.assertEqual(len(cuts), 5)
        self.assertEqual(cuts[1], dict(sketch_id="s-aaaaaa", depth_mm=3, reverse=False))
        self.assertEqual(cuts[2], dict(sketch_id="s-bbbbbb", depth_mm=2, reverse=True))
        for i in (0, 3, 4):
            self.assertEqual(cuts[i]["end_condition"], "through-all")

    def test_wrong_right_frame_stops_before_cut(self):
        with self.assertRaisesRegex(ValueError, "frame"):
            self.run_boss(wrong_plane=True)
        self.assertEqual(self.calls[-1]["operation"], "sketch.circle")

    def edit(self, drift=False):
        drivers = list("abcde")
        old = dict(action="sketch.set-grid", sketch_id="s-aaaaaa", drivers=drivers, configuration="default")

        def dispatch(request):
            doc = dict(document_id="d-aaaaaa", active=True, update_stamp=8)
            if request["operation"] == "sketch.inspect":
                return dict(document=doc, segments=grid_rows(), editing=False, geometry_complete=True,
                            sketch=dict(sketch_id="s-aaaaaa", absorbed=True))
            self.assertEqual(request["operation"], "sketch.set-grid")
            self.assertEqual(request["parameters"]["anchor_id"], ref(84))
            doc["update_stamp"] = 9
            return dict(document=doc, drivers=drivers[::-1] if drift else drivers, configuration="default",
                        anchor_id=ref(84), sketch_id="s-aaaaaa", cleanup_errors=[], completed_steps=case.STEPS,
                        original_center_mm=[20, 20])

        with patch.object(case.disk, "build", side_effect=lambda c, ctx, receive: receive(old)), \
                patch.object(case.disk, "verify"), patch.object(case, "add_boss"), \
                patch.object(case, "verify", return_value=4205.2), \
                patch.object(self.client, "_dispatch", side_effect=dispatch):
            case.build(self.client, self.ctx, lambda r: r)

    def test_requires_original_drivers(self):
        with self.assertRaisesRegex(ValueError, "binding"):
            self.edit(drift=True)
        self.edit()
        self.assertEqual(self.ctx["expected_update_stamp"], 9)

    def test_both_cross_bores_and_mount_clearances(self):
        blocked = False

        def dispatch(request):
            doc = dict(document_id="d-aaaaaa", active=True, update_stamp=8, modified=False)
            op = request["operation"]
            if op == "document.measure":
                return dict(document=doc, metrics=dict(solid_body_count=1, volume_mm3=4337.143557))
            if op == "entity.list":
                return dict(document=doc, entities=faces())
            if op == "document.diagnose":
                return dict(document=doc, diagnostics=dict(healthy=True, truncated=False), needs_rebuild=0)
            points = request["parameters"]["points_mm"]
            self.assertEqual(len(points), 20)
            return dict(document=doc, samples=[dict(input_mm=p, distance_mm=d) for p, d in
                zip(points, [1.5]*12+[.75, 0, 0 if blocked else .75, 0]*2)])

        with patch.object(self.client, "_dispatch", side_effect=dispatch):
            case.verify(self.client, self.ctx, lambda r: r, 10, 3, clean=True)
            blocked = True
            with self.assertRaisesRegex(ValueError, "clearance"):
                case.verify(self.client, self.ctx, lambda r: r, 10, 3, clean=True)
