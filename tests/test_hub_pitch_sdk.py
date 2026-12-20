"""Validate public requests, synthetic geometry and first-failure behavior offline."""
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from swcli.contour_geometry import validate_public_contour
from swcli.hole_pitch import grid_plan
from swcli.linked_diameter import preflight
from swcli.sdk import Client

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_hub_pitch_sdk as case


def ref(number):
    return f"se-{number:032x}"


def segments(stamp, diameter):
    def point(pair):
        return dict(x=pair[0], y=pair[1], z=0)

    shape = validate_public_contour(**case.contour())
    rows = []
    for edge in shape.segments:
        g = dict(kind="line", start_mm=point(edge.start), end_mm=point(edge.end))
        if edge.center:
            g.update(kind="arc", complete_circle=False, radius_mm=edge.radius, center_mm=point(edge.center))
        rows.append(dict(geometry=g))
    for i, (p, _) in enumerate(shape.holes):
        rows.append(dict(geometry=dict(kind="arc", complete_circle=True, radius_mm=diameter/2,
                                       center_mm=point(p)),
                         references=dict(segment=ref(100*stamp+i), center=ref(100*stamp+10+i))))
    return rows[::-1]


def faces():
    def wall(radius, point, axis):
        return dict(surface_kind="cylinder", area_mm2=4*math.pi*radius, surface_geometry=dict(
            cylinder=dict(axis_point_mm=point, axis_direction=axis, radius_mm=radius)))
    rows = [wall(1, [x, y, 0], [0, 0, 1]) for x in (17, 13) for y in (4.5, 1.5)]
    rows += [wall(.75, [2, y, 5.5], [0, 1, 0]) for y in (-3, 5)]
    rows += [wall(r, [2, 1, 0], [0, 0, 1]) for r in (8, 3, 3, 1.5)]
    rows += [dict(surface_kind="plane", area_mm2=case.lug_area(2), surface_geometry=dict(plane=dict(
        outward_normal=[0, 0, 1], point_mm=[0, 0, z]))) for z in (0, 2, 3, 8, 10)]
    rows.append(dict(surface_kind="cone", entity_id="cone", surface_geometry=dict(cone=dict(
        axis_point_mm=[2, 1, 10], axis_direction=[0, 0, 1], radius_mm=6, half_angle_rad=math.pi/4))))
    return rows


class HubPitchTests(unittest.TestCase):
    def test_clearances_and_independent_volume(self):
        preflight(segments(2, 1.2), dict(segment_ids=[ref(200+i) for i in range(4)],
                                          from_mm=1.2, diameter_mm=1.6))
        plan = grid_plan(segments(3, 1.6), case.EDIT)
        self.assertEqual(plan[-1][2], ((13, 1.5), (13, 4.5), (17, 1.5), (17, 4.5)))
        for _, _, frame, d in plan:
            self.assertTrue(all(x-d/2 > 10 for x, _ in frame))
        self.assertAlmostEqual(case.expected_volume(1.6)-case.expected_volume(2), 2.88*math.pi)

    def test_shifted_duplicate_or_partial_walls_and_lost_hub_geometry_fail(self):
        self.assertEqual(case.check_faces(faces(), case.FINAL), "cone")
        for i in (0, 4, 8, 12, -1):
            rows = faces()
            del rows[i]
            with self.assertRaises(ValueError):
                case.check_faces(rows, case.FINAL)
        rows = faces()
        rows[11]["area_mm2"] += .0001
        with self.assertRaisesRegex(ValueError, "lug area"):
            case.check_faces(rows, case.FINAL)
        rows = faces()
        rows[0]["area_mm2"] /= 2
        with self.assertRaises(ValueError):
            case.check_faces(rows, case.FINAL)
        rows = faces()
        rows[0] = rows[1]
        with self.assertRaises(ValueError):
            case.check_faces(rows, case.FINAL)
        with self.assertRaises(ValueError):
            case.check_faces(faces(), case.INITIAL)

    def test_sdk_preparation_refreshes_references_and_propagates_stamps(self):
        client = Client()
        ctx = dict(document_id="d-aaaaaa", expected_update_stamp=0, lease_id="l-aaaaaaaaaaaa")

        def dispatch(request):
            stamp = request["expected_update_stamp"]
            op = request["operation"]
            params = request["parameters"]
            doc = dict(document_id="d-aaaaaa", active=True, update_stamp=stamp+1)
            if op == "sketch.inspect":
                self.assertNotIn("lease_id", request)
                return dict(document=dict(doc, update_stamp=stamp), sketch=dict(sketch_id="s-aaaaaa"),
                            geometry_complete=True, editing=False, segments=segments(stamp, 1.2 if stamp == 2 else 1.6))
            self.assertEqual(request["lease_id"], "l-aaaaaaaaaaaa")
            self.assertEqual(op, ["sketch.contour", "feature.extrude", "sketch.link-diameter",
                                  "sketch.dimension-pitch", "sketch.set-grid"][stamp])
            if stamp == 0:
                return dict(document=doc, sketch=dict(sketch_id="s-aaaaaa"),
                            geometry_verification=dict(native_closed=True))
            self.assertEqual(params["sketch_id"], "s-aaaaaa")
            if stamp == 1:
                return dict(document=doc, rebuilt=True, geometry_verification=dict(
                    passed=True, actual_merge=True, solid_body_count=1))
            if stamp == 2:
                self.assertEqual(params["segment_ids"], [ref(200+i) for i in range(4)])
                return dict(document=doc, added_pairs=3, cleanup_errors=[], native_name="D1")
            self.assertEqual(params["anchor_id"], ref(100*stamp+10))
            if stamp == 3:
                return dict(document=doc, added_alignments=4, added_dimensions=4,
                            cleanup_errors=[], drivers=["D4", "D5"])
            return dict(document=doc, drivers=["D4", "D2", "D5", "D3", "D1"], cleanup_errors=[],
                        completed_steps=["width", "center_x", "height", "center_y", "diameter"],
                        original_center_mm=[15, 3])

        with patch.object(client, "_dispatch", side_effect=dispatch), patch.object(case, "verify") as verify:
            case.add_lug(client, ctx, lambda result: result)
        self.assertEqual(ctx["expected_update_stamp"], 5)
        self.assertEqual([c.args[-1] for c in verify.call_args_list], [case.AS_BUILT, case.INITIAL])

    def test_contour_can_preserve_stamp_only_with_verified_holes(self):
        for drift in (0, .01):
            client = Mock()
            holes = [dict(center_mm=[x, y], radius_mm=.6) for x in (12, 18) for y in (1, 5)]
            holes[-1]["center_mm"][1] += drift
            client.sketch.contour.return_value = dict(
                document=dict(document_id="d-a", update_stamp=160, active=True),
                action="sketch.contour", editing=False, sketch=dict(sketch_id="s-a"),
                geometry_verification=dict(passed=True, native_closed=True, holes=holes, segments=[{}]*4))
            client.feature.extrude.side_effect = ValueError("reached extrude")
            ctx = dict(document_id="d-a", expected_update_stamp=160, lease_id="l-a")
            with self.assertRaisesRegex(ValueError, "unverified target" if drift else "reached extrude"):
                case.add_lug(client, ctx, lambda r: r)
            self.assertEqual(client.feature.extrude.call_count, int(not drift))

    def test_conflict_or_stale_stamp_stops_before_extrusion(self):
        for doc, stamp in (("d-a", 5), ("d-b", 6)):
            client = Mock()
            client.sketch.contour.return_value = dict(document=dict(document_id=doc, update_stamp=stamp, active=True))
            ctx = dict(document_id="d-a", expected_update_stamp=5, lease_id="l-a")
            with self.assertRaisesRegex(ValueError, "target"):
                case.add_lug(client, ctx, lambda r: r)
            client.feature.extrude.assert_not_called()
            self.assertEqual(ctx["expected_update_stamp"], 5)

    def test_writer_failure_never_saves_discards_or_retries(self):
        client = Mock()
        doc = client.document
        doc.list.return_value.require_result.return_value = dict(count=0)
        doc.create.return_value.require_result.return_value = dict(document=dict(
            active=True, type=1, document_id="d-a", update_stamp=5))
        doc.lease.acquire.return_value.require_result.return_value = dict(lease=dict(lease_id="l-a"))
        with TemporaryDirectory() as folder, patch.object(case.hub, "build"), patch.object(case.hub, "verify"):
            with patch.object(case, "add_lug", side_effect=TimeoutError) as lug, self.assertRaises(TimeoutError):
                case.run_stage(client, Path(folder)/"hub.SLDPRT")
            lug.assert_called_once()
        doc.save_as.assert_not_called()
        doc.close.assert_not_called()

    def test_final_measurements_reject_blocked_holes_or_dirty_reader(self):
        client = Mock()
        ctx = dict(document_id="d-a", expected_update_stamp=5)
        doc = dict(document_id="d-a", active=True, update_stamp=5, modified=True)
        client.document.measure.return_value = dict(document=doc, metrics=dict(
            solid_body_count=1, volume_mm3=case.expected_volume(2)))
        client.entity.list.return_value = dict(document=doc, entities=faces())
        client.document.diagnose.return_value = dict(document=doc, diagnostics=dict(healthy=True, truncated=False))

        def samples(points_mm, **kwargs):
            return dict(document=doc, samples=[dict(input_mm=p, distance_mm=distance) for p in points_mm])

        client.entity.closest_points.side_effect = samples
        with patch.object(case.hub, "verify_samples"):
            distance = 1
            case.verify(client, ctx, lambda r: r)
            with self.assertRaisesRegex(ValueError, "dirty"):
                case.verify(client, ctx, lambda r: r, reader=True)
            doc["modified"] = False
            case.verify(client, ctx, lambda r: r, reader=True)
            distance = .25
            with self.assertRaisesRegex(ValueError, "clearance"):
                case.verify(client, ctx, lambda r: r, reader=True)
