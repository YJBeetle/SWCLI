"""Exercise SDK request preparation and analytic disk checks without a CAD host."""
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from swcli.contour_geometry import validate_public_contour
from swcli.hole_pitch import grid_plan
from swcli.linked_diameter import preflight
from swcli.sdk import Client

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_disk_grid_sdk as disk


def ref(i):
    return f"se-{i:032x}"


def rows(stamp, diameter):
    profile = validate_public_contour(**disk.profile(True))
    result = [dict(geometry=dict(kind="line", start_mm=dict(x=11, y=8, z=0),
                                 end_mm=dict(x=29, y=8, z=0))),
              dict(geometry=dict(kind="arc", complete_circle=False,
                                 center_mm=dict(x=20, y=20, z=0), radius_mm=15))]
    for i, ((x, y), _) in enumerate(profile.holes):
        result.append(dict(geometry=dict(kind="arc", complete_circle=True, radius_mm=diameter/2,
                                         center_mm=dict(x=x, y=y, z=0)),
                           references=dict(segment=ref(stamp*10+i), center=ref(stamp*10+i+4))))
    return result[::-1]


def observations():
    end = 209*math.pi
    metrics = dict(solid_body_count=1, volume_mm3=end*6, surface_area_mm2=2*end+276*math.pi,
                   centroid_mm=dict(x=20, y=20, z=3))

    def cylinder(x, y, r, area):
        return dict(surface_kind="cylinder", area_mm2=area, surface_geometry=dict(
            cylinder=dict(axis_point_mm=[x, y, 0], radius_mm=r, axis_direction=[0, 0, 1])))

    faces = [cylinder(x, y, 2, math.pi*24) for x in (14, 26) for y in (26, 14)]
    faces += [cylinder(20, 20, 15, math.pi*area) for area in (150, 30)]
    faces += [dict(surface_kind="plane", area_mm2=end, surface_geometry=dict(
        plane=dict(point_mm=[20, 20, z], outward_normal=[0, 0, sign]))) for z, sign in ((0, -1), (6, 1))]
    return metrics, faces


class DiskGridTests(unittest.TestCase):
    def test_complementary_arcs_and_quadrature(self):
        major, minor = [validate_public_contour(**disk.profile(side)) for side in (True, False)]
        self.assertEqual(major.segments[0].start, minor.segments[0].end)
        self.assertEqual(major.segments[0].end, minor.segments[0].start)
        self.assertAlmostEqual(major.segments[1].sweep+minor.segments[1].sweep, math.tau)
        self.assertAlmostEqual(major.signed_area_mm2+minor.signed_area_mm2, 221*math.pi)
        for pitch in (10, 12):
            angles = sorted(math.degrees(math.atan2(y-20, x-20)) for x, y in disk.centers(pitch))
            self.assertEqual(angles, [-135, -45, 45, 135])

    def test_public_geometric_preflights(self):
        preflight(rows(1, 2), dict(segment_ids=[ref(10+i) for i in range(4)], from_mm=2, diameter_mm=3))
        plan = grid_plan(rows(2, 3), disk.EDIT)
        self.assertEqual(list(plan[-1][2]), disk.centers(12))
        for _, _, frame, diameter in plan:
            self.assertTrue(all(y-diameter/2 > 8 and math.dist((x, y), (20, 20))+diameter/2 < 15
                                for x, y in frame))

    def test_split_rim_and_rejection_of_missing_or_wrong_geometry(self):
        disk.check_disk(*observations(), 12, 4)
        for index in (1, 4, 7):
            metrics, faces = observations()
            del faces[index]
            with self.assertRaises(ValueError):
                disk.check_disk(metrics, faces, 12, 4)
        for index in (0, 5):
            metrics, faces = observations()
            faces[index]["surface_geometry"]["cylinder"]["axis_point_mm"][0] += .5
            with self.assertRaises(ValueError):
                disk.check_disk(metrics, faces, 12, 4)

    def test_foreign_body_or_mass_drift(self):
        for key, value in (("solid_body_count", 2), ("volume_mm3", 4000),
                           ("centroid_mm", dict(x=20, y=21, z=3))):
            metrics, faces = observations()
            metrics[key] = value
            with self.assertRaisesRegex(ValueError, "mass"):
                disk.check_disk(metrics, faces, 12, 4)

    def test_blocked_hole_rejected(self):
        metrics, faces = observations()
        client = Client()

        def dispatch(request):
            doc = dict(active=True, document_id="d-aaaaaa", update_stamp=20)
            if request["operation"] == "document.measure":
                return dict(document=doc, metrics=metrics)
            if request["operation"] == "entity.list":
                return dict(document=doc, entities=faces)
            points = request["parameters"]["points_mm"]
            return dict(document=doc, samples=[dict(input_mm=p, distance_mm=2 if i else 0)
                                               for i, p in enumerate(points)])

        with patch.object(client, "_dispatch", side_effect=dispatch), self.assertRaisesRegex(ValueError, "clearance"):
            disk.verify(client, dict(document_id="d-aaaaaa", expected_update_stamp=20), lambda r: r)

    def simulate(self, *, merge=True):
        client = Client()
        ctx = dict(document_id="d-aaaaaa", lease_id="l-aaaaaaaaaaaa", expected_update_stamp=0)
        self.calls = []

        def dispatch(request):
            op, params = request["operation"], request["parameters"]
            stamp = request["expected_update_stamp"]
            self.calls.append(op)
            doc = dict(document_id="d-aaaaaa", active=True, update_stamp=stamp+1)
            data = dict(document=doc, action=op)
            if op == "sketch.inspect":
                self.assertNotIn("lease_id", request)
                self.assertEqual(params["sketch_id"], "s-aaaaaa")
                doc["update_stamp"] = stamp
                return dict(data, sketch=dict(sketch_id="s-aaaaaa", absorbed=True), editing=False,
                            geometry_complete=True, segments=rows(stamp, 2 if stamp == 3 else 3))
            self.assertEqual(request["lease_id"], ctx["lease_id"])
            if op == "sketch.contour":
                self.assertEqual(params, disk.profile(stamp == 0))
                if stamp:
                    doc["update_stamp"] = stamp
                return dict(data, sketch=dict(sketch_id="s-aaaaaa" if not stamp else "s-bbbbbb"),
                            editing=False, geometry_verification=dict(
                                passed=True, native_closed=True, segments=params["segments"], holes=params.get("holes", [])))
            if op == "feature.extrude":
                self.assertEqual(params["sketch_id"], "s-aaaaaa" if stamp == 1 else "s-bbbbbb")
                return dict(data, rebuilt=True, geometry_verification=dict(
                    passed=True, actual_merge=True, solid_body_count=1 if merge or stamp == 1 else 2))
            self.assertEqual(params["sketch_id"], "s-aaaaaa")
            if op == "sketch.link-diameter":
                self.assertEqual(params["segment_ids"], [ref(30+i) for i in range(4)])
                return dict(data, cleanup_errors=[], native_name="D1", added_pairs=3)
            if op == "sketch.dimension-pitch":
                self.assertEqual(params["anchor_id"], ref(44))
                return dict(data, added_dimensions=4, added_alignments=4, cleanup_errors=[], drivers=["D4", "D5"])
            self.assertEqual(op, "sketch.set-grid")
            self.assertEqual(params["anchor_id"], ref(54))
            return dict(data, completed_steps=["width", "center_x", "height", "center_y", "diameter"],
                        drivers=["D4", "D2", "D5", "D3", "D1"], cleanup_errors=[], original_center_mm=[20, 20])

        with patch.object(client, "_dispatch", side_effect=dispatch), patch.object(disk, "verify") as verify:
            disk.build(client, ctx, lambda r: r)
        self.assertEqual([c.args[-2:] for c in verify.call_args_list], [(10, 2), (10, 3)])

    def test_sdk_refreshes_ids_after_merge_and_each_edit(self):
        self.simulate()
        self.assertEqual(self.calls.count("sketch.set-grid"), 1)

    def test_unmerged_cap_stops_before_grid_drivers(self):
        with self.assertRaisesRegex(ValueError, "merged"):
            self.simulate(merge=False)
        self.assertNotIn("sketch.link-diameter", self.calls)
