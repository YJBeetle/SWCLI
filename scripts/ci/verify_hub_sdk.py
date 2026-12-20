"""Build or reopen a synthetic hub via an exclusive local SWCLI daemon.

Run the two stages against separate empty hosts. On failure leave the exact
state for the supervising process. Never retry a mutation or silently discard.
"""
import argparse
import hashlib
import math
from pathlib import Path

from swcli.sdk import Client


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def end_face(rows, z, direction):
    face, = [f for f in rows if f["surface_kind"] == "plane"
             and abs(f["surface_geometry"]["plane"]["point_mm"][2]-z) < 1e-6
             and f["surface_geometry"]["plane"]["outward_normal"][2]*direction > .999999]
    return face["entity_id"]


def outer_rim(rows):
    def matches(row):
        if row["curve_kind"] != "circle":
            return False
        c = row["curve_geometry"]["circle"]
        return math.dist(c["center_mm"], [2, 1, 10]) < 1e-6 and abs(c["radius_mm"]-8) < 1e-6
    edge, = [e for e in rows if matches(e)]
    return edge["entity_id"]


def build(client, context, receive):
    def write(method, **params):
        result = receive(method(**params, **context))
        desc = result["document"]
        require(desc["document_id"] == context["document_id"] and desc["active"], "target changed")
        context["expected_update_stamp"] = desc["update_stamp"]
        return result

    def entities(kind):
        return receive(client.entity.list(kind=kind, document_id=context["document_id"],
                       expected_update_stamp=context["expected_update_stamp"]))["entities"]

    def circle(radius, plane="front", y=1):
        return write(client.sketch.circle, plane=plane, radius_mm=radius,
                     center_x_mm=2, center_y_mm=y)["sketch"]["sketch_id"]

    def cut(sketch, **options):
        result = write(client.feature.cut_extrude, sketch_id=sketch, **options)
        require(result["rebuilt"] and result["diagnostics"]["healthy"], "unhealthy cut")

    write(client.feature.extrude, sketch_id=circle(8), depth_mm=10, reverse=False, merge=True)
    cut(circle(1.5), end_condition="through-all")
    for z, sign, depth in ((10, 1, 2), (0, -1, 3)):
        face = end_face(entities("face"), z, sign)
        profile = write(client.sketch.circle_on_face, entity_id=face,
                        center_mm=[2, 1, z], radius_mm=3)
        require(profile["support_verified"], "unverified counterbore support")
        cut(profile["sketch_id"], depth_mm=depth, reverse=True)
    for reverse in (False, True):
        cut(circle(.75, "top", -5.5), end_condition="through-all", reverse=reverse)
    result = write(client.feature.chamfer, entity_id=outer_rim(entities("edge")), distance_mm=2)
    require(result["verification"].get("target") == "cross-drilled-hub-outer-rim", "wrong chamfer")


def verify(client, context, receive):
    def read(method, **params):
        result = receive(method(**params, **context))
        doc = result["document"]
        require(doc["document_id"] == context["document_id"] and doc["active"]
                and doc["update_stamp"] == context["expected_update_stamp"], "read changed target")
        return result

    metrics = read(client.document.measure)["metrics"]
    require(metrics["solid_body_count"] == 1 and abs(metrics["volume_mm3"]-1718.64160613) < 1e-5,
            "unexpected hub volume")
    rows = read(client.entity.list, kind="face")["entities"]
    planes = sorted(f["surface_geometry"]["plane"]["point_mm"][2]
                    for f in rows if f["surface_kind"] == "plane")
    cylinders = [f["surface_geometry"]["cylinder"] for f in rows if f["surface_kind"] == "cylinder"]
    require(len(rows) == 11 and math.dist(planes, [0, 3, 8, 10]) < 1e-6 and
            math.dist(sorted(c["radius_mm"] for c in cylinders), [.75, .75, 1.5, 3, 3, 8]) < 1e-6,
            "hole shoulders or radii changed")
    for c in cylinders:
        x, y, z = c["axis_point_mm"]
        transverse = c["radius_mm"] < 1
        offset = math.dist([x, z], [2, 5.5]) if transverse else math.dist([x, y], [2, 1])
        require(offset < 1e-6 and abs(abs(c["axis_direction"][1 if transverse else 2])-1) < 1e-9,
                "hole axis changed")
    cone, = [f for f in rows if f["surface_kind"] == "cone"]
    g = cone["surface_geometry"]["cone"]
    require(math.dist(g["axis_point_mm"], [2, 1, 10]) < 1e-6 and
            math.dist(g["axis_direction"], [0, 0, 1]) < 1e-9 and
            abs(g["half_angle_rad"]-math.pi/4) < 1e-9 and abs(g["radius_mm"]-6) < 1e-6, "wrong cone")
    verify_samples(client, read, cone["entity_id"])


def verify_samples(client, read, cone_id):
    points = [[2+r*x, 1+r*y, 16-r] for r in (6.25, 7, 7.75)
              for x, y in ((1, 0), (0, 1), (-1, 0), (0, -1))]
    samples = read(client.entity.closest_points, points_mm=points, face_ids=[cone_id])
    require([c["face_id"] for c in samples["candidates"]] == [cone_id]
            and len(samples["samples"]) == 12 and
            all(s["distance_mm"] < 1e-6 for s in samples["samples"]), "chamfer samples")
    points = [[x, y, 5.5] for x in (2, 2.75) for y in (-5, -2, 4, 7)]
    cross = read(client.entity.closest_points, points_mm=points)["samples"]
    require(math.dist([s["distance_mm"] for s in cross], [.75]*4+[0]*4) < 1e-6, "cross bore")


def run_stage(client, path, expected_digest=None, record=None):
    return run_part_stage(client, path, expected_digest, record, build, verify)


def run_part_stage(client, path, expected_digest, record, build_part, verify_part):
    def receive(response):
        if record:
            record(sdk=response.raw)
        return response.require_result()

    doc = client.document
    require(path.is_absolute() and path.suffix.lower() == ".sldprt", "absolute SLDPRT path required")
    require(receive(doc.list())["count"] == 0, "host must be empty")
    if expected_digest is None:
        require(path.parent.is_dir() and not path.exists(), "new output required")
        desc = receive(doc.create(type="part"))["document"]
    else:
        require(digest(path) == expected_digest, "input digest changed")
        opened = receive(doc.open(path=str(path), read_only=True, mode="resolved", configuration=""))
        mode = opened["open_mode"]
        desc = opened["document"]
        require(mode["actual_read_only"] and not mode["view_only"] and mode["actual"] == "resolved"
                and not desc["modified"] and Path(desc["path"]) == path, "unexpected open mode")
    require(desc["active"] and desc["type"] == 1, "expected active part")
    context = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])
    if expected_digest is None:
        lease = receive(doc.lease.acquire(document_id=desc["document_id"], ttl_seconds=240))
        context["lease_id"] = lease["lease"]["lease_id"]
        build_part(client, context, receive)
    verify_part(client, {k: v for k, v in context.items() if k != "lease_id"}, receive)
    if expected_digest is None:
        require(not path.exists(), "output appeared during build")
        saved = receive(doc.save_as(output=str(path), **context))
        desc = saved["document"]
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and desc["document_id"] == context["document_id"] and not desc["modified"]
                and Path(desc["path"]) == path, "save verification failed")
        context["expected_update_stamp"] = desc["update_stamp"]
        expected_digest = digest(path)
    require(receive(doc.close(**context))["closed"], "not closed")
    require(receive(doc.list())["count"] == 0 and digest(path) == expected_digest, "final state differs")
    return expected_digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("path", type=Path)
    stage = parser.add_mutually_exclusive_group(required=True)
    stage.add_argument("--create", action="store_true")
    stage.add_argument("--read-sha256")
    args = parser.parse_args()
    print(run_stage(Client(endpoint=args.endpoint), args.path, args.read_sha256))
