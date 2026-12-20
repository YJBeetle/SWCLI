"""Edit a driven flange grid after building a coaxial boss with two cross bores."""
import argparse
import math
from pathlib import Path

from swcli.sdk import Client

import verify_disk_grid_sdk as disk
import verify_hub_sdk as hub
from verify_grid_sdk import grid_references
from verify_hub_pitch_sdk import read
from verify_hub_sdk import require

REVERSE = dict(from_x_mm=12, from_y_mm=12, from_diameter_mm=4,
               pitch_x_mm=10, pitch_y_mm=10, diameter_mm=3)
STEPS = ["diameter", "width", "center_x", "height", "center_y"]


def radial_loss(n=512):
    # Integrate strips of the transverse Ø1.5 bore across the R4/R1.5 annulus.
    step = math.pi/(2*n)
    strips = []
    for i in range(n):
        theta = (i+.5)*step
        t = .75*math.sin(theta)
        strips.append(8*(.75*math.cos(theta))**2*(math.sqrt(16-t*t)-math.sqrt(2.25-t*t)))
    return step*math.fsum(strips)


def expected_volume(diameter):
    section = (225-diameter**2)*6 + 16*10 - 9*5 - 2.25*11
    return section*math.pi - 2*radial_loss()


def check_faces(rows, pitch, diameter, *, chamfered=False):
    areas = {0: 225-9-diameter**2, 3: 9-2.25, 6: 225-16-diameter**2, 14: 9-2.25, 16: 16-9}
    if chamfered:
        areas[6] -= 15**2 - 13**2
    rim_height = 4 if chamfered else 6
    planes = dict.fromkeys(areas, 0.)
    mounts = dict.fromkeys(disk.centers(pitch), 0.)
    coaxial = [1.5, 3, 3, 4]
    cross = [0, 0]
    rim = 0.
    for row in rows:
        shape, area = row["surface_geometry"], row["area_mm2"]
        require(area > 0, "empty face")
        if row["surface_kind"] == "plane":
            plane = shape["plane"]
            z, = [z for z in planes if abs(plane["point_mm"][2]-z) < 1e-6]
            normal = -1 if z in (0, 3) else 1
            require(abs(plane["outward_normal"][2]-normal) < 1e-9, "wrong shoulder normal")
            planes[z] += area
            continue
        require(row["surface_kind"] == "cylinder", "unexpected hub face")
        c = shape["cylinder"]
        x, y, z = c["axis_point_mm"]
        r, axis = c["radius_mm"], c["axis_direction"]
        if abs(r-.75) < 1e-6:
            i, = [i for i in (0, 1) if abs(abs(axis[i])-1) < 1e-9]
            require(abs((y if i == 0 else x)-20) < 1e-6 and abs(z-11) < 1e-6
                    and shape["face_normal_opposes_surface"], "wrong cross bore")
            cross[i] += 1
            continue
        require(abs(abs(axis[2])-1) < 1e-9, "tilted bore")
        if math.dist([x, y], disk.CENTER) < 1e-6:
            require(shape["face_normal_opposes_surface"] == (r < 4-1e-6), "hub sense")
            if abs(r-15) < 1e-6:
                rim += area
            else:
                value = next((v for v in coaxial if abs(r-v) < 1e-6), None)
                require(value is not None, "hub radius")
                coaxial.remove(value)
        else:
            point, = [p for p in mounts if math.dist(p, [x, y]) < 1e-6]
            require(abs(2*r-diameter) < 1e-6 and shape["face_normal_opposes_surface"], "mount diameter")
            mounts[point] += area
    require(not coaxial and cross == [2, 2] and abs(rim-30*rim_height*math.pi) < 1e-4, "missing hub wall")
    require(all(abs(a-areas[z]*math.pi) < 1e-4 for z, a in planes.items()), "end or shoulder area")
    require(all(abs(a-6*math.pi*diameter) < 1e-4 for a in mounts.values()), "short mounting bore")


def verify(client, ctx, receive, pitch, diameter, *, clean=False):
    metrics = read(ctx, receive, client.document.measure)["metrics"]
    volume = metrics["volume_mm3"]
    require(metrics["solid_body_count"] == 1 and abs(volume-expected_volume(diameter)) < .02, "hub volume")
    check_faces(read(ctx, receive, client.entity.list, kind="face")["entities"], pitch, diameter)
    points = [[x, y, z] for x, y in disk.centers(pitch) for z in (.25, 3, 5.75)]
    distances = [diameter/2]*len(points)
    for t in (17.25, 22.75):
        points.extend([[t, 20, 11], [t, 20.75, 11], [20, t, 11], [20.75, t, 11]])
        distances.extend([.75, 0, .75, 0])
    samples = read(ctx, receive, client.entity.closest_points, points_mm=points)["samples"]
    require([s["input_mm"] for s in samples] == points and
            math.dist([s["distance_mm"] for s in samples], distances) < 1e-6, "bore clearance")
    diag = read(ctx, receive, client.document.diagnose)
    require(diag["diagnostics"]["healthy"] and not diag["diagnostics"]["truncated"]
            and diag["needs_rebuild"] == 0 and (not clean or not diag["document"]["modified"]), "hub health")
    return volume


def add_boss(client, ctx, receive):
    def write(method, **params):
        result = receive(method(**ctx, **params))
        doc = result["document"]
        require(doc["document_id"] == ctx["document_id"] and doc["active"], "wrong hub target")
        ctx["expected_update_stamp"] = doc["update_stamp"]
        return result

    def circle(radius, plane="front"):
        x, y = {"front": (20, 20), "right": (-11, 20), "top": (20, -11)}[plane]
        result = write(client.sketch.circle, plane=plane, center_x_mm=x, center_y_mm=y, radius_mm=radius)
        frame = result["model_to_sketch_transform"]
        # A radial bore must pass through (20,20,11), even though its sketch plane is remote.
        target = [20, 20, 0 if plane == "front" else 11]
        mapped = [sum(target[i]*frame[3*i+j] for i in range(3))*frame[12]+1000*frame[9+j]
                  for j in range(3)]
        require(result["geometry_verification"]["passed"] and not result["editing"]
                and math.dist(mapped, [x, y, 0 if plane == "front" else 20]) < 1e-6, "wrong sketch frame")
        return result["sketch"]["sketch_id"]

    def cut(sid, **options):
        result = write(client.feature.cut_extrude, sketch_id=sid, **options)
        require(result["rebuilt"] and result["geometry_verification"]["passed"]
                and result["diagnostics"]["healthy"] and not result["diagnostics"]["truncated"], "cut failed")

    boss = write(client.feature.extrude, sketch_id=circle(4), depth_mm=16, reverse=False, merge=True)
    proof = boss["geometry_verification"]
    require(boss["rebuilt"] and proof["passed"] and proof["actual_merge"]
            and proof["solid_body_count"] == 1, "unmerged boss")
    cut(circle(1.5), end_condition="through-all")
    cut(circle(3), depth_mm=3, reverse=False)
    face = hub.end_face(read(ctx, receive, client.entity.list, kind="face")["entities"], 16, 1)
    top = write(client.sketch.circle_on_face, entity_id=face, center_mm=[20, 20, 16], radius_mm=3)
    require(top["support_verified"], "top counterbore support")
    cut(top["sketch_id"], depth_mm=2, reverse=True)
    for plane in ("top", "right"):
        cut(circle(.75, plane), end_condition="through-all", reverse=False)


def build(client, ctx, receive):
    edits = []

    def capture(reply):
        result = receive(reply)
        if result["action"] == "sketch.set-grid":
            edits.append(result)
        return result

    disk.build(client, ctx, capture)
    disk.verify(client, ctx, receive)
    original, = edits
    add_boss(client, ctx, receive)
    before = verify(client, ctx, receive, 12, 4)
    sid = original["sketch_id"]
    info = read(ctx, receive, client.sketch.inspect, sketch_id=sid, references=True)
    rows = info["segments"]
    require(info["sketch"]["sketch_id"] == sid and info["sketch"]["absorbed"] and not info["editing"]
            and info["geometry_complete"] and len(rows) == 6, "unexpected flange sketch")
    anchor = grid_references(rows, (14, 26), (14, 26), "center")[0]
    result = receive(client.sketch.set_grid(sketch_id=sid, anchor_id=anchor, **ctx, **REVERSE))
    doc = result["document"]
    require(doc["active"] and doc["document_id"] == ctx["document_id"]
            and doc["update_stamp"] != ctx["expected_update_stamp"] and result["sketch_id"] == sid
            and result["anchor_id"] == anchor and result["drivers"] == original["drivers"]
            and result["configuration"] == original["configuration"] and not result["cleanup_errors"]
            and result["completed_steps"] == STEPS and math.dist(result["original_center_mm"], disk.CENTER) < 1e-6,
            "flange edit binding or progress")
    ctx["expected_update_stamp"] = doc["update_stamp"]
    return before


def run_stage(client, path, expected_digest=None, record=None):
    baseline = []

    def writer(client, ctx, receive):
        baseline.append(build(client, ctx, receive))

    def check(client, ctx, receive):
        after = verify(client, ctx, receive, 10, 3, clean=expected_digest is not None)
        if expected_digest is None:
            before, = baseline
            require(abs(after-before-42*math.pi) < 1e-4, "wrong flange volume gain")

    return hub.run_part_stage(client, path, expected_digest, record, writer, check)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("path", type=Path)
    stage = parser.add_mutually_exclusive_group(required=True)
    stage.add_argument("--create", action="store_true")
    stage.add_argument("--read-sha256")
    args = parser.parse_args()
    print(run_stage(Client(endpoint=args.endpoint), args.path, args.read_sha256))
