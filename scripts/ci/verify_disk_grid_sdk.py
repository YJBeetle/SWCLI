"""Construct a synthetic disk with four editable holes around its Z axis."""
import argparse
import math
from pathlib import Path

from swcli.sdk import Client

from verify_grid_sdk import grid_references
from verify_hub_pitch_sdk import read
from verify_hub_sdk import require, run_part_stage

CENTER = (20, 20)
RADIUS = 15
DEPTH = 6
EDIT = dict(from_x_mm=10, from_y_mm=10, from_diameter_mm=3,
            pitch_x_mm=12, pitch_y_mm=12, diameter_mm=4)


def centers(pitch):
    coords = [20-pitch/2, 20+pitch/2]
    return [(x, y) for x in coords for y in coords]


def profile(major):
    # Two complementary circular segments sharing the same 18 mm chord.
    left, right = dict(x=11, y=8), dict(x=29, y=8)
    start, end = (left, right) if major else (right, left)
    result = dict(plane="front", profile="mixed", start_mm=start, segments=[
        dict(kind="line", end_mm=end),
        dict(kind="arc", center_mm=dict(x=20, y=20), end_mm=start, direction="ccw")])
    if major:
        result["holes"] = [dict(center_mm=dict(x=x, y=y), radius_mm=1) for x, y in centers(10)]
    return result


def check_disk(metrics, faces, pitch, diameter):
    area = math.pi*(RADIUS**2-diameter**2)
    outside = math.tau*RADIUS*DEPTH
    wall = math.pi*diameter*DEPTH
    require(metrics["solid_body_count"] == 1 and
            math.isclose(metrics["volume_mm3"], area*DEPTH, rel_tol=1e-6) and
            math.isclose(metrics["surface_area_mm2"], 2*area+outside+4*wall, rel_tol=1e-6)
            and math.dist([metrics["centroid_mm"][axis] for axis in "xyz"], [*CENTER, DEPTH/2]) < 1e-5,
            "disk mass properties")
    # A seam on the common chord may split the skin. Sum each analytic support.
    ends = {0: 0., DEPTH: 0.}
    rim = 0.
    holes = dict.fromkeys(centers(pitch), 0.)
    for face in faces:
        shape, amount = face["surface_geometry"], face["area_mm2"]
        require(amount > 0, "empty face")
        if face["surface_kind"] == "plane":
            plane = shape["plane"]
            z, = [z for z in ends if abs(plane["point_mm"][2]-z) < 1e-6]
            require(abs(plane["outward_normal"][2]-(1 if z else -1)) < 1e-9, "non-axial end")
            ends[z] += amount
            continue
        require(face["surface_kind"] == "cylinder", "unexpected disk face")
        c = shape["cylinder"]
        require(abs(abs(c["axis_direction"][2])-1) < 1e-9, "tilted cylinder")
        xy = c["axis_point_mm"][:2]
        if abs(c["radius_mm"]-RADIUS) < 1e-6:
            require(math.dist(xy, CENTER) < 1e-6, "shifted outer axis")
            rim += amount
        else:
            require(abs(2*c["radius_mm"]-diameter) < 1e-6, "wrong diameter")
            point, = [p for p in holes if math.dist(p, xy) < 1e-6]
            holes[point] += amount
    require(abs(rim-outside) < 1e-4 and all(abs(v-area) < 1e-4 for v in ends.values())
            and all(abs(v-wall) < 1e-4 for v in holes.values()), "incomplete rim, end or bore wall")


def verify(client, ctx, receive, pitch=12, diameter=4, *, reader=False):
    metrics = read(ctx, receive, client.document.measure)["metrics"]
    faces = read(ctx, receive, client.entity.list, kind="face")["entities"]
    check_disk(metrics, faces, pitch, diameter)
    points = [[x, y, z] for x, y in centers(pitch) for z in (.25, DEPTH/2, DEPTH-.25)]
    hits = read(ctx, receive, client.entity.closest_points, points_mm=points)["samples"]
    require([s["input_mm"] for s in hits] == points and
            all(abs(s["distance_mm"]-diameter/2) < 1e-6 for s in hits), "hole clearance")
    report = read(ctx, receive, client.document.diagnose)
    health = report["diagnostics"]
    require(health["healthy"] and not health["truncated"] and report["needs_rebuild"] == 0
            and (not reader or not report["document"]["modified"]), "disk health")


def build(client, ctx, receive):
    def write(method, **request):
        result = receive(method(**ctx, **request))
        doc = result["document"]
        require(doc["active"] and doc["document_id"] == ctx["document_id"], "target changed")
        if result["action"] == "sketch.contour":
            proof = result["geometry_verification"]
            require(not result["editing"] and result["sketch"]["sketch_id"]
                    and proof["passed"] and proof["native_closed"] and len(proof["segments"]) == 2
                    and len(proof.get("holes", [])) == len(request.get("holes", [])), "profile not verified")
        else:
            require(doc["update_stamp"] != ctx["expected_update_stamp"], "missing new stamp")
        ctx["expected_update_stamp"] = doc["update_stamp"]
        return result

    sketch = client.sketch
    ids = []
    for major in (True, False):
        sid = write(sketch.contour, **profile(major))["sketch"]["sketch_id"]
        require(sid not in ids, "reused profile")
        ids.append(sid)
        boss = write(client.feature.extrude, sketch_id=sid, depth_mm=DEPTH, reverse=False, merge=True)
        proof = boss["geometry_verification"]
        require(boss["rebuilt"] and proof["passed"] and proof["actual_merge"]
                and proof["solid_body_count"] == 1, "disk not merged")
    verify(client, ctx, receive, 10, 2)

    def references(role, diameter):
        info = read(ctx, receive, sketch.inspect, sketch_id=ids[0], references=True)
        rows = info["segments"]
        require(info["sketch"]["sketch_id"] == ids[0] and info["sketch"]["absorbed"]
                and info["geometry_complete"] and not info["editing"] and len(rows) == 6
                and all(abs(2*r["geometry"]["radius_mm"]-diameter) < 1e-6 for r in rows
                        if r["geometry"].get("complete_circle")), "unexpected four-hole sketch")
        return grid_references(rows, (15, 25), (15, 25), role)

    linked = write(sketch.link_diameter, sketch_id=ids[0], mode="create",
                   segment_ids=references("segment", 2), from_mm=2, diameter_mm=3)
    require(linked["added_pairs"] == 3 and not linked["cleanup_errors"], "diameter links")
    pitch = write(sketch.dimension_pitch, sketch_id=ids[0], anchor_id=references("center", 3)[0],
                  pitch_x_mm=10, pitch_y_mm=10)
    require(pitch["added_alignments"] == pitch["added_dimensions"] == 4 and not pitch["cleanup_errors"],
            "pitch constraints")
    verify(client, ctx, receive, 10, 3)
    edit = write(sketch.set_grid, sketch_id=ids[0], anchor_id=references("center", 3)[0], **EDIT)
    require(edit["completed_steps"] == ["width", "center_x", "height", "center_y", "diameter"]
            and math.dist(edit["original_center_mm"], CENTER) < 1e-6 and not edit["cleanup_errors"]
            and edit["drivers"][::2] == [*pitch["drivers"], linked["native_name"]], "driver mismatch")


def run_stage(client, path, expected_digest=None, record=None):
    def check(client, ctx, receive):
        verify(client, ctx, receive, reader=expected_digest is not None)

    return run_part_stage(client, path, expected_digest, record, build, check)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("path", type=Path)
    stage = parser.add_mutually_exclusive_group(required=True)
    stage.add_argument("--create", action="store_true")
    stage.add_argument("--read-sha256")
    args = parser.parse_args()
    print(run_stage(Client(endpoint=args.endpoint), args.path, args.read_sha256))
