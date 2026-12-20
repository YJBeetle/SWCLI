"""Public SDK envelope preparation and offline geometry checks for the three-plane hub."""
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from swcli.sdk import Client

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_hub_orthogonal_sdk as scene


def cylinder(radius, point, direction):
    return dict(surface_kind="cylinder", area_mm2=math.tau*radius*10, surface_geometry=dict(
        face_normal_opposes_surface=radius < 8,
        cylinder=dict(radius_mm=radius, axis_point_mm=point, axis_direction=direction)))


def faces():
    result = [cylinder(.6, [x, y, 0], [0, 0, 1]) for x in (-1, 5) for y in (-2, 4)]
    result += [cylinder(.75, [x, 1, 5.5], [1, 0, 0]) for x in (-1, 5)]
    result += [cylinder(.75, [2, y, 5.5], [0, 1, 0]) for y in (-2, 4)]
    result += [cylinder(r, [2, 1, 0], [0, 0, 1]) for r in (8, 3, 3, 1.5)]
    result += [dict(surface_kind="plane", surface_geometry=dict(plane=dict(
        point_mm=[2, 1, z], outward_normal=[0, 0, 1 if z >= 8 else -1]))) for z in (0, 3, 8, 10)]
    result.append(dict(surface_kind="cone", entity_id="e-cone01", surface_geometry=dict(cone=dict(
        axis_point_mm=[2, 1, 10], axis_direction=[0, 0, 1], radius_mm=6, half_angle_rad=math.pi/4))))
    return result


class OrthogonalTests(unittest.TestCase):
    def test_integral_and_mount_clearances(self):
        self.assertAlmostEqual(scene.radial_loss(32), scene.radial_loss(512), places=9)
        self.assertAlmostEqual(scene.expected_volume(False), 1695.525124, places=5)
        self.assertAlmostEqual(scene.expected_volume(True), 1650.286190, places=5)
        for x, y in scene.MOUNTS:
            radius = math.dist([x, y], [2, 1])
            self.assertGreater(radius-scene.MOUNT_RADIUS, 3)
            self.assertLess(radius+scene.MOUNT_RADIUS, 6)
            self.assertGreater(min(abs(x-2), abs(y-1)), .75+scene.MOUNT_RADIUS)

    def test_single_split_wall_and_both_stages(self):
        self.assertEqual(scene.verify_faces(faces(), True), "e-cone01")
        self.assertEqual(scene.verify_faces(faces()[4:], False), "e-cone01")
        split = faces()
        split.append(cylinder(.75, [0, 1, 5.5], [1, 0, 0]))
        self.assertEqual(scene.verify_faces(split, True), "e-cone01")

    def test_missing_or_shifted_geometry(self):
        for index in (0, 4, 6, 10, 13, -1):
            rows = faces()
            del rows[index]
            with self.assertRaises(ValueError):
                scene.verify_faces(rows, True)
        rows = faces()
        rows[4]["surface_geometry"]["cylinder"]["axis_point_mm"][2] += .2
        with self.assertRaisesRegex(ValueError, "cross bore"):
            scene.verify_faces(rows, True)
        rows = faces()
        rows[0]["area_mm2"] *= .9
        with self.assertRaisesRegex(ValueError, "short"):
            scene.verify_faces(rows, True)

    def simulate(self, *, wrong_frame=False, loss=3.6*math.pi):
        self.calls = []
        client = Client()
        ctx = dict(document_id="d-aaaaaa", lease_id="l-aaaaaaaaaaaa", expected_update_stamp=0)

        def dispatch(request):
            op, params = request["operation"], request["parameters"]
            self.calls.append(request)
            self.assertEqual(request["lease_id"], "l-aaaaaaaaaaaa")
            self.assertEqual(request["expected_update_stamp"], len(self.calls)-1)
            doc = dict(document_id="d-aaaaaa", active=True, update_stamp=len(self.calls))
            sid = f"s-{(len(self.calls)+1)//2:06d}"
            if op == "sketch.circle":
                right = params["plane"] == "right"
                frame = [0, 0, 1, 0, 1, 0, -1, 0, 0] if right else [1, 0, 0, 0, 1, 0, 0, 0, 1]
                return dict(document=doc, plane=params["plane"], editing=False, sketch=dict(sketch_id=sid),
                            model_to_sketch_transform=frame+[.01 if wrong_frame else 0, 0, 0, 1, 0, 0, 0],
                            geometry_verification=dict(passed=True, complete_circle=True,
                                actual_radius_mm=params["radius_mm"], actual_center_mm=dict(
                                    x=params["center_x_mm"], y=params["center_y_mm"], z=0)))
            self.assertEqual(op, "feature.cut-extrude")
            self.assertEqual(params["sketch_id"], sid)
            return dict(document=doc, sketch_id=sid, end_condition=params["end_condition"], rebuilt=True,
                        diagnostics=dict(healthy=True, truncated=False), geometry_verification=dict(
                            passed=True, actual_reverse=params["reverse"], both_directions=False,
                            volume_removed_mm3=loss))

        with patch.object(client, "_dispatch", side_effect=dispatch), patch.object(scene.hub, "build"), \
                patch.object(scene.hub, "verify"), patch.object(scene, "verify") as check:
            scene.build(client, ctx, lambda r: r)
        self.assertEqual(check.call_args.kwargs["mounted"], False)

    def test_public_requests_use_right_then_front(self):
        self.simulate()
        self.assertEqual([c["parameters"]["plane"] for c in self.calls[::2]], ["right"]*2+["front"]*4)
        self.assertEqual([c["parameters"]["reverse"] for c in self.calls[1::2]], [False, True]+[False]*4)

    def test_frame_mismatch_stops_before_cut(self):
        with self.assertRaisesRegex(ValueError, "frame"):
            self.simulate(wrong_frame=True)
        self.assertEqual(len(self.calls), 1)

    def test_wrong_volume_stops_after_first_mount(self):
        with self.assertRaisesRegex(ValueError, "mounting hole loss"):
            self.simulate(loss=10)
        self.assertEqual(len(self.calls), 6)

    def test_all_clearances_and_reader_guards(self):
        client = Client()
        blocked = dirty = False

        def dispatch(request):
            doc = dict(document_id="d-aaaaaa", active=True, update_stamp=4, modified=dirty)
            op = request["operation"]
            if op == "document.measure":
                return dict(document=doc, metrics=dict(solid_body_count=1, volume_mm3=1650.28619))
            if op == "entity.list":
                return dict(document=doc, entities=faces())
            if op == "document.diagnose":
                return dict(document=doc, diagnostics=dict(healthy=True, truncated=False), needs_rebuild=0)
            points = request["parameters"]["points_mm"]
            cone = "face_ids" in request["parameters"]
            distances = [0]*12 if cone else [.75]*4+[0]*4+[.6]*12
            if len(points) == 20 and blocked:
                distances[-1] = 0
            return dict(document=doc, candidates=[dict(face_id="e-cone01")],
                        samples=[dict(input_mm=p, distance_mm=d) for p, d in zip(points, distances)])

        ctx = dict(document_id="d-aaaaaa", expected_update_stamp=4)
        with patch.object(client, "_dispatch", side_effect=dispatch):
            scene.verify(client, ctx, lambda r: r, reader=True)
            blocked = True
            with self.assertRaisesRegex(ValueError, "clearance"):
                scene.verify(client, ctx, lambda r: r, reader=True)
            dirty = True
            with self.assertRaisesRegex(ValueError, "changed state"):
                scene.verify(client, ctx, lambda r: r, reader=True)
