"""Offline trial orchestration and world-coordinate geometry evidence tests."""

import math
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_profile_planes as case

from swcli.revolve_geometry import STANDARD_REVOLVE_FRAMES


def reply(result):
    return SimpleNamespace(raw={"result": result}, replayed=False, require_result=lambda: result)


def model(transport):
    top = transport == "cli"
    d = 4 if top else 3.25
    area, perimeter = (96 - 4*math.pi, 40 + 4*math.pi) if top else (18*math.pi, 12 + 6*math.pi)
    rows = []

    def plane(axis, sign, position, size):
        point, normal = [0, 0, 0], [0, 0, 0]
        point[axis], normal[axis] = position, sign
        rows.append(dict(surface_kind="plane", area_mm2=size, surface_geometry=dict(
            available=True, coordinate_system="part-model", plane=dict(point_mm=point, outward_normal=normal))))

    if top:
        plane(1, -1, 0, area)
        plane(1, 1, d, area)
        plane(0, -1, 0, 8*d)
        plane(0, 1, 12, 8*d)
        plane(2, 1, 0, 12*d)
        plane(2, -1, -8, 12*d)
        axis, point, radius, angle = (0, 1, 0), (4, 2, -4), 2, math.tau
        centroid = ((576 - 16*math.pi)/area, 2, -4)
    else:
        plane(0, 1, 0, area)
        plane(0, -1, -d, area)
        plane(2, 1, 0, 12*d)
        axis, point, radius, angle = (-1, 0, 0), (-1, 0, 0), 6, math.pi
        centroid = (-d/2, 0, -8/math.pi)
    rows.append(dict(surface_kind="cylinder", area_mm2=radius*angle*d, surface_geometry=dict(
        available=True, coordinate_system="part-model", cylinder=dict(
            axis_direction=axis, axis_point_mm=point, radius_mm=radius))))
    faces = dict(face_count=len(rows), body_count=1, entities=rows)
    metrics = dict(solid_body_count=1, volume_mm3=area*d, surface_area_mm2=2*area+perimeter*d,
                   centroid_mm=dict(zip("xyz", centroid)))
    return metrics, faces


class ProfilePlanesTests(unittest.TestCase):
    def client(self, transport):
        trial = case.TRIALS[transport]
        plane = trial["plane"]
        client = Mock(session_id="fixture-session")
        start = dict(document_id="d-123456", active=True, type=1, path="", modified=False, update_stamp=140)
        sketch_state = dict(start, modified=True, update_stamp=141)
        solid_state = dict(sketch_state, update_stamp=142)
        fixture, sizes, total_area = case.sample(transport)
        sketch = dict(sketch_id="s-123456", absorbed=False)
        client.document.list.return_value = reply(dict(count=0))
        client.document.create.return_value = reply(dict(document=start))
        client.document.lease.acquire.return_value = reply(dict(lease=dict(document_id=start["document_id"],
                    session_id=client.session_id, lease_id="lease", expires_in_seconds=240)))
        client.sketch.loops.return_value = reply(dict(document=sketch_state, sketch=sketch,
                    session_id=client.session_id, plane=plane, editing=False,
                    dimensions=dict(loops=fixture["loops"], area_mm2=total_area),
                    geometry_verification=dict(passed=True, native_closed=True)))
        rows = [dict(construction=False, references=dict(contour=f"contour-{size}"))
                for size in sizes for _ in range(size)]
        profile = dict(profile_id="selected", outer_contour_id=f"contour-{trial['members']}",
                       hole_contour_ids=["contour-1"] if trial["holes"] else [],
                       net_area_mm2=trial["area"], perimeter_mm=trial["perimeter"])
        other = dict(profile_id="other", outer_contour_id="contour-3", hole_contour_ids=[])
        client.sketch.inspect.return_value = reply(dict(document=sketch_state, sketch=sketch,
                    session_id=client.session_id, geometry_complete=True, editing=False, segments=rows,
                    segment_count=len(rows), profile_segment_count=len(rows),
                    model_to_sketch_transform=STANDARD_REVOLVE_FRAMES[plane], material_profiles=[other, profile]))
        metrics, faces = model(transport)
        client.document.measure.return_value = reply(dict(document=solid_state, metrics=metrics))
        client.entity.list.return_value = reply(dict(document=solid_state, **faces))
        client.document.close.return_value = reply(dict(closed=True, discard=True, document=solid_state))
        result = dict(ok=True, action="feature.extrude-profile", plane=plane, document=solid_state,
                      profile=profile, sketch_id=sketch["sketch_id"], depth_mm=trial["depth_mm"],
                      reverse=trial["reverse"], rebuilt=True, feature=dict(name="boss", type="ICE", feature_id="f-id"),
                      mutation=dict.fromkeys(case._MUTATION, True),
                      geometry_verification=dict(passed=True, solid_body_count=1, face_count=faces["face_count"],
                                                 hole_count=trial["holes"], volume_mm3=metrics["volume_mm3"],
                                                 area_mm2=metrics["surface_area_mm2"]))
        return client, result

    def test_select_once_and_discard_verified_top_and_right(self):
        for transport in ("cli", "mcp"):
            with self.subTest(transport=transport):
                client, result = self.client(transport)
                with patch.object(case, "call_client", return_value=result) as create:
                    receipt = case.run_stage(client, transport, None)
                create.assert_called_once()
                c, client_transport, operation, params, context, argv, _ = create.call_args.args
                self.assertIs(c, client)
                self.assertEqual(client_transport, transport)
                self.assertEqual(operation, "feature.extrude-profile")
                self.assertEqual(params["profile_id"], "selected")
                self.assertEqual(context, dict(document_id="d-123456", expected_update_stamp=141, lease_id="lease"))
                self.assertEqual("--reverse" in argv, transport == "mcp")
                self.assertEqual(receipt["geometry"]["face_count"], 7 if transport == "cli" else 4)
                client.feature.extrude_profile.assert_not_called()
                client.document.save.assert_not_called()
                client.document.close.assert_called_once_with(
                    discard=True, document_id="d-123456", expected_update_stamp=142, lease_id="lease")

    def test_wrong_world_plane_or_centroid_fails(self):
        metrics, faces = model("cli")
        faces["entities"][1]["surface_geometry"]["plane"]["point_mm"][1] = -4
        with self.assertRaisesRegex(ValueError, "plane offset"):
            case.check_geometry(case.TRIALS["cli"], metrics, faces)
        metrics, faces = model("mcp")
        metrics["centroid_mm"]["z"] *= -1
        with self.assertRaisesRegex(ValueError, "mass properties"):
            case.check_geometry(case.TRIALS["mcp"], metrics, faces)

    def test_transport_or_receipt_failure_never_retries_or_discards(self):
        for failure in (True, False):
            with self.subTest(transport_error=failure):
                client, result = self.client("cli")
                result["plane"] = "front"
                options = dict(side_effect=ValueError("transport failed")) if failure else dict(return_value=result)
                with patch.object(case, "call_client", **options) as transport, self.assertRaises(ValueError):
                    case.run_stage(client, "cli", None)
                transport.assert_called_once()
                client.feature.extrude_profile.assert_not_called()
                client.document.save.assert_not_called()
                client.document.close.assert_not_called()
