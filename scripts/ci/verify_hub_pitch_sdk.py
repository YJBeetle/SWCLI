"""Build or read a single synthetic hub with an integral four-hole mounting lug."""
import argparse
import math
from pathlib import Path

from swcli.sdk import Client

import verify_hub_sdk as hub
from verify_grid_sdk import grid_references
from verify_hub_sdk import require

AS_BUILT = ((12, 18), (1, 5), 1.2)
INITIAL = ((12, 18), (1, 5), 1.6)
FINAL = ((13, 17), (1.5, 4.5), 2)
EDIT = dict(from_x_mm=6, from_y_mm=4, from_diameter_mm=1.6,
            pitch_x_mm=4, pitch_y_mm=3, diameter_mm=2)


def contour():
    return dict(plane="front", profile="mixed", start_mm=dict(x=8, y=-5), segments=[
        dict(kind="line", end_mm=dict(x=26, y=-5)),
        dict(kind="arc", center_mm=dict(x=26, y=1), direction="ccw", end_mm=dict(x=26, y=7)),
        dict(kind="line", end_mm=dict(x=8, y=7)),
        dict(kind="line", end_mm=dict(x=8, y=-5)),
    ], holes=[dict(center_mm=dict(x=x, y=y), radius_mm=.6)
              for x in INITIAL[0] for y in INITIAL[1]])


def lug_area(diameter):
    # The lug overlaps the hub by a circular segment at distance 6 from its axis.
    overlap = 64*math.acos(6/8) - 6*math.sqrt(64-36)
    return 18*12 + 18*math.pi - overlap - math.pi*diameter**2


def expected_volume(diameter):
    return 1718.64160613 + 2*lug_area(diameter)


def check_faces(faces, grid):
    xs, ys, diameter = grid
    remaining = [(x, y) for x in xs for y in ys]
    bores = []
    for row in faces:
        if row["surface_kind"] != "cylinder":
            continue
        c = row["surface_geometry"]["cylinder"]
        x, y, z = c["axis_point_mm"]
        r = c["radius_mm"]
        axis = c["axis_direction"]
        if abs(r-diameter/2) < 1e-6:
            match, = [p for p in remaining if math.dist([x, y], p) < 1e-6]
            remaining.remove(match)
            require(abs(abs(axis[2])-1) < 1e-9 and abs(row["area_mm2"]-2*math.pi*diameter) < 1e-4,
                    "wrong mounting hole direction or wall area")
        elif r < 4:
            cross = abs(r-.75) < 1e-6
            offset = math.dist([x, z], [2, 5.5]) if cross else math.dist([x, y], [2, 1])
            require(offset < 1e-6 and abs(abs(axis[1 if cross else 2])-1) < 1e-9, "hub bore moved")
            bores.append(r)
    require(not remaining and math.dist(sorted(bores), [.75, .75, 1.5, 3, 3]) < 1e-6,
            "incomplete hub or lug")
    horizontal = sorted(f["surface_geometry"]["plane"]["point_mm"][2] for f in faces
                        if f["surface_kind"] == "plane"
                        and abs(f["surface_geometry"]["plane"]["outward_normal"][2]) > .999999)
    require(math.dist(horizontal, [0, 2, 3, 8, 10]) < 1e-6, "lug or shoulder depth changed")
    top, = [f for f in faces if f["surface_kind"] == "plane"
            and f["surface_geometry"]["plane"]["outward_normal"][2] > .999999
            and abs(f["surface_geometry"]["plane"]["point_mm"][2]-2) < 1e-6]
    require(abs(top["area_mm2"]-lug_area(diameter)) < 1e-5, "wrong exposed lug area")
    face, = [f for f in faces if f["surface_kind"] == "cone"]
    cone = face["surface_geometry"]["cone"]
    require(math.dist(cone["axis_point_mm"], [2, 1, 10]) < 1e-6
            and math.dist(cone["axis_direction"], [0, 0, 1]) < 1e-9
            and abs(cone["half_angle_rad"]-math.pi/4) < 1e-9
            and abs(cone["radius_mm"]-6) < 1e-6, "chamfer changed")
    return face["entity_id"]


def read(ctx, receive, method, **params):
    result = receive(method(document_id=ctx["document_id"],
                            expected_update_stamp=ctx["expected_update_stamp"], **params))
    doc = result["document"]
    require(doc["active"] and doc["document_id"] == ctx["document_id"]
            and doc["update_stamp"] == ctx["expected_update_stamp"], "read changed target")
    return result


def verify(client, ctx, receive, grid=FINAL, *, reader=False):
    metrics = read(ctx, receive, client.document.measure)["metrics"]
    require(metrics["solid_body_count"] == 1
            and math.isclose(metrics["volume_mm3"], expected_volume(grid[2]), rel_tol=1e-6), "wrong merged volume")
    faces = read(ctx, receive, client.entity.list, kind="face")["entities"]
    cone_id = check_faces(faces, grid)
    hub.verify_samples(client, lambda method, **params: read(ctx, receive, method, **params), cone_id)
    xs, ys, diameter = grid
    points = [[x, y, z] for x in xs for y in ys for z in (.25, 1, 1.75)]
    hits = read(ctx, receive, client.entity.closest_points, points_mm=points)["samples"]
    require([s["input_mm"] for s in hits] == points and
            all(abs(s["distance_mm"]-diameter/2) < 1e-6 for s in hits), "mounting hole clearance")
    report = read(ctx, receive, client.document.diagnose)
    require(not reader or not report["document"]["modified"], "reader became dirty")
    health = report["diagnostics"]
    require(health["healthy"] and not health["truncated"], "incomplete or unhealthy model")


def add_lug(client, ctx, receive):
    def write(method, *, contour_step=False, **params):
        result = receive(method(**params, **ctx))
        doc = result["document"]
        require(doc["active"] and doc["document_id"] == ctx["document_id"], "wrong target")
        if doc["update_stamp"] == ctx["expected_update_stamp"]:
            # Exiting the new sketch can leave the stamp unchanged on an existing solid.
            proof = result.get("geometry_verification", {})
            require(contour_step and result.get("action") == "sketch.contour"
                    and result.get("editing") is False and result.get("sketch", {}).get("sketch_id")
                    and proof.get("passed") and proof.get("native_closed")
                    and len(proof["segments"]) == 4 and len(proof["holes"]) == 4
                    and all(math.dist(actual["center_mm"], [wanted["center_mm"]["x"], wanted["center_mm"]["y"]]) < 1e-6
                            and abs(actual["radius_mm"]-wanted["radius_mm"]) < 1e-6
                            for actual, wanted in zip(sorted(proof["holes"], key=lambda h: h["center_mm"]),
                                                      params["holes"])), "unverified target at unchanged stamp")
        ctx["expected_update_stamp"] = doc["update_stamp"]
        return result

    def references(role, diameter):
        info = read(ctx, receive, client.sketch.inspect, sketch_id=sid, references=True)
        rows = info["segments"]
        require(info["sketch"]["sketch_id"] == sid and info["geometry_complete"]
                and not info["editing"] and len(rows) == 8 and all(
                    abs(2*r["geometry"]["radius_mm"]-diameter) < 1e-6
                    for r in rows if r["geometry"].get("complete_circle")), "unexpected lug sketch")
        return grid_references(rows, INITIAL[0], INITIAL[1], role)

    sketch = client.sketch
    profile = write(sketch.contour, contour_step=True, **contour())
    require(profile["geometry_verification"]["native_closed"], "open lug")
    sid = profile["sketch"]["sketch_id"]
    boss = write(client.feature.extrude, sketch_id=sid, depth_mm=2, reverse=False, merge=True)
    proof = boss["geometry_verification"]
    require(boss["rebuilt"] and proof["passed"] and proof["actual_merge"]
            and proof["solid_body_count"] == 1, "unmerged lug")
    verify(client, ctx, receive, AS_BUILT)
    linked = write(sketch.link_diameter, sketch_id=sid, mode="create",
                   segment_ids=references("segment", 1.2), from_mm=1.2, diameter_mm=1.6)
    require(linked["added_pairs"] == 3 and not linked["cleanup_errors"], "incomplete equal radii")
    pitch = write(sketch.dimension_pitch, sketch_id=sid, anchor_id=references("center", 1.6)[0],
                  pitch_x_mm=6, pitch_y_mm=4)
    require(pitch["added_alignments"] == pitch["added_dimensions"] == 4 and not pitch["cleanup_errors"],
            "incomplete pitch drivers")
    verify(client, ctx, receive, INITIAL)
    moved = write(sketch.set_grid, sketch_id=sid, anchor_id=references("center", 1.6)[0], **EDIT)
    require(moved["completed_steps"] == ["width", "center_x", "height", "center_y", "diameter"]
            and not moved["cleanup_errors"] and math.dist(moved["original_center_mm"], [15, 3]) < 1e-6
            and moved["drivers"][::2] == [*pitch["drivers"], linked["native_name"]], "grid drivers changed")


def build(client, ctx, receive):
    hub.build(client, ctx, receive)
    hub.verify(client, {k: v for k, v in ctx.items() if k != "lease_id"}, receive)
    add_lug(client, ctx, receive)


def run_stage(client, path, expected_digest=None, record=None):
    def check_stage(client, ctx, receive):
        verify(client, ctx, receive, reader=expected_digest is not None)

    return hub.run_part_stage(client, path, expected_digest, record, build, check_stage)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("path", type=Path)
    stage = parser.add_mutually_exclusive_group(required=True)
    stage.add_argument("--create", action="store_true")
    stage.add_argument("--read-sha256")
    args = parser.parse_args()
    print(run_stage(Client(endpoint=args.endpoint), args.path, args.read_sha256))
