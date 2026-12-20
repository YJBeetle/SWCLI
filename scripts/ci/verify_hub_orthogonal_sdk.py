"""Add an orthogonal cross bore and four axial mounting holes to the public SDK hub."""
import argparse
import math
from pathlib import Path

from swcli.sdk import Client

import verify_hub_sdk as hub
from verify_hub_sdk import require

MOUNTS = tuple((2+dx, 1+dy) for dx in (-3, 3) for dy in (-3, 3))
MOUNT_RADIUS = .6
MOUNT_LOSS = math.pi*MOUNT_RADIUS**2*10


def radial_loss(n=512):
    """Integrate the full Ø1.5 transverse bore through the R8/R1.5 annulus."""
    step = math.pi/(2*n)
    terms = []
    for i in range(n):
        theta = (i+.5)*step
        offset = .75*math.sin(theta)
        material = math.sqrt(64-offset**2)-math.sqrt(2.25-offset**2)
        terms.append(8*(.75*math.cos(theta))**2*material)
    return math.fsum(terms)*step


def expected_volume(mounted):
    # Axial bore through the middle 5 mm, counterbores over the remaining 5 mm.
    turned = math.pi*(640 - 5*(1.5**2+3**2) - (8*2**2-2**3/3))
    # The two radial bores intersect only in the already empty axial bore.
    return turned - 2*radial_loss() - (4*MOUNT_LOSS if mounted else 0)


def cut(client, ctx, receive, *, plane, center, radius, reverse=False):
    def write(method, **params):
        result = receive(method(**ctx, **params))
        doc = result["document"]
        require(doc["active"] and doc["document_id"] == ctx["document_id"], "target changed")
        ctx["expected_update_stamp"] = doc["update_stamp"]
        return result

    sketch = write(client.sketch.circle, plane=plane, center_x_mm=center[0],
                   center_y_mm=center[1], radius_mm=radius)
    proof = sketch["geometry_verification"]
    frame = sketch["model_to_sketch_transform"]
    # Model points transform as row vectors. Check the actual frame before cutting.
    target = (0, 1, 5.5) if plane == "right" else (*center, 0)
    local = [math.fsum(target[i]*frame[3*i+j] for i in range(3))*frame[12]+1000*frame[9+j]
             for j in range(3)]
    normal = [frame[2], frame[5], frame[8]]
    require(sketch["plane"] == plane and not sketch["editing"] and proof["passed"]
            and proof["complete_circle"] and abs(proof["actual_radius_mm"]-radius) < 1e-6
            and math.dist([proof["actual_center_mm"][k] for k in "xyz"], [*center, 0]) < 1e-6
            and math.dist(local, [*center, 0]) < 1e-6 and abs(frame[12]-1) < 1e-9
            and math.dist(normal, [1, 0, 0] if plane == "right" else [0, 0, 1]) < 1e-9,
            "wrong sketch geometry or model frame")
    sid = sketch["sketch"]["sketch_id"]
    result = write(client.feature.cut_extrude, sketch_id=sid, end_condition="through-all", reverse=reverse)
    proof = result["geometry_verification"]
    require(result["sketch_id"] == sid and result["end_condition"] == "through-all"
            and result["rebuilt"] and result["diagnostics"]["healthy"] and not result["diagnostics"]["truncated"]
            and proof["passed"] and proof["actual_reverse"] is reverse and not proof["both_directions"]
            and proof["volume_removed_mm3"] > 0, "unverified cut")
    if plane == "front":
        require(abs(proof["volume_removed_mm3"]-MOUNT_LOSS) < 1e-4, "wrong mounting hole loss")


def verify_faces(faces, mounted):
    shoulders = {0: -1, 3: -1, 8: 1, 10: 1}
    axial = [8, 3, 3, 1.5]
    transverse = [0, 0]
    mounts = list(MOUNTS) if mounted else []
    cones = []
    for face in faces:
        shape = face["surface_geometry"]
        if face["surface_kind"] == "plane":
            p = shape["plane"]
            z, = [z for z in shoulders if abs(p["point_mm"][2]-z) < 1e-6]
            require(math.dist(p["outward_normal"], [0, 0, shoulders.pop(z)]) < 1e-8, "wrong shoulder")
        elif face["surface_kind"] == "cone":
            c = shape["cone"]
            require(math.dist(c["axis_point_mm"], [2, 1, 10]) < 1e-6
                    and math.dist(c["axis_direction"], [0, 0, 1]) < 1e-9
                    and abs(c["radius_mm"]-6) < 1e-6 and abs(c["half_angle_rad"]-math.pi/4) < 1e-9,
                    "wrong chamfer")
            cones.append(face["entity_id"])
        else:
            require(face["surface_kind"] == "cylinder", "unexpected surface")
            c = shape["cylinder"]
            x, y, z = c["axis_point_mm"]
            direction, radius = c["axis_direction"], c["radius_mm"]
            require(shape["face_normal_opposes_surface"] == (radius < 8-1e-6), "wrong cylinder sense")
            if abs(radius-.75) < 1e-6:
                axis, = [i for i in (0, 1) if abs(abs(direction[i])-1) < 1e-9]
                require(abs(z-5.5) < 1e-6 and abs((y-1) if axis == 0 else (x-2)) < 1e-6,
                        "wrong cross bore")
                transverse[axis] += 1
                continue
            require(abs(abs(direction[2])-1) < 1e-9, "tilted axial cylinder")
            if abs(radius-MOUNT_RADIUS) < 1e-6:
                xy, = [pt for pt in mounts if math.dist([x, y], pt) < 1e-6]
                mounts.remove(xy)
                require(abs(face["area_mm2"]-math.tau*MOUNT_RADIUS*10) < 1e-4, "short mounting bore")
            else:
                require(math.dist([x, y], [2, 1]) < 1e-6, "shifted hub axis")
                match = next((r for r in axial if abs(radius-r) < 1e-6), None)
                require(match is not None, "wrong axial radius")
                axial.remove(match)
    # The Right sketch starts in solid stock at x=0. A seam may divide the left wall.
    require(not shoulders and not axial and not mounts and len(cones) == 1
            and transverse[0] in (2, 3) and transverse[1] == 2, "incomplete orthogonal hub")
    return cones[0]


def verify(client, ctx, receive, *, mounted=True, reader=False):
    def read(method, **params):
        result = receive(method(document_id=ctx["document_id"],
                                expected_update_stamp=ctx["expected_update_stamp"], **params))
        doc = result["document"]
        require(doc["active"] and doc["document_id"] == ctx["document_id"]
                and doc["update_stamp"] == ctx["expected_update_stamp"]
                and (not reader or not doc["modified"]), "observation changed state")
        return result

    metrics = read(client.document.measure)["metrics"]
    require(metrics["solid_body_count"] == 1
            and abs(metrics["volume_mm3"]-expected_volume(mounted)) < .02, "wrong hub volume")
    cone_id = verify_faces(read(client.entity.list, kind="face")["entities"], mounted)
    hub.verify_samples(client, read, cone_id)
    points = [[x, y, 5.5] for y in (1, 1.75) for x in (-4, -1, 5, 8)]
    distances = [.75]*4 + [0]*4
    if mounted:
        points.extend([x, y, z] for x, y in MOUNTS for z in (.2, 5, 9.8))
        distances.extend([MOUNT_RADIUS]*12)
    samples = read(client.entity.closest_points, points_mm=points)["samples"]
    require([r["input_mm"] for r in samples] == points and
            math.dist([r["distance_mm"] for r in samples], distances) < 1e-6, "bore clearance")
    report = read(client.document.diagnose)
    require(report["diagnostics"]["healthy"] and not report["diagnostics"]["truncated"]
            and report["needs_rebuild"] == 0, "incomplete feature health")


def build(client, ctx, receive):
    hub.build(client, ctx, receive)
    hub.verify(client, {k: v for k, v in ctx.items() if k != "lease_id"}, receive)
    for reverse in (False, True):
        cut(client, ctx, receive, plane="right", center=(-5.5, 1), radius=.75, reverse=reverse)
    verify(client, ctx, receive, mounted=False)
    for center in MOUNTS:
        cut(client, ctx, receive, plane="front", center=center, radius=MOUNT_RADIUS)


def run_stage(client, path, expected_digest=None, record=None):
    def check(client, ctx, receive):
        verify(client, ctx, receive, reader=expected_digest is not None)

    return hub.run_part_stage(client, path, expected_digest, record, build, check)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("path", type=Path)
    stage = parser.add_mutually_exclusive_group(required=True)
    stage.add_argument("--create", action="store_true")
    stage.add_argument("--read-sha256")
    args = parser.parse_args()
    print(run_stage(Client(endpoint=args.endpoint), args.path, args.read_sha256))
