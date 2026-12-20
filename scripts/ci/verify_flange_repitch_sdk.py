"""Edit one saved chamfered flange copy or read its result in a fresh SDK session."""
import argparse
import math
from pathlib import Path
import shutil

from swcli.sdk import Client

from verify_flange_sections_sdk import EPS, SHA as SOURCE, query, sections
from verify_flanged_hub_sdk import check_faces, disk
from verify_grid_sdk import grid_references
from verify_hub_pitch_sdk import read
from verify_hub_sdk import digest, require

EDIT = dict(from_x_mm=10, from_y_mm=10, from_diameter_mm=3,
            pitch_x_mm=12, pitch_y_mm=12, diameter_mm=3)
STEPS = ["width", "center_x", "height", "center_y"]
FRONT = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]


def discover(client, ctx, receive):
    catalog = read(ctx, receive, client.sketch.list)
    sketches = catalog["sketches"]
    require(catalog["count"] == len(sketches) == len({s["sketch_id"] for s in sketches}),
            "incomplete or duplicate sketch entries")
    candidates = []
    for sketch in sketches:
        sid = sketch["sketch_id"]
        info = read(ctx, receive, client.sketch.inspect, sketch_id=sid)
        require(info["sketch"]["sketch_id"] == sid and not info["editing"]
                and info["geometry_complete"], "unverified sketch")
        if len(info["segments"]) == 6:
            require(sketch["absorbed"] and info["sketch"]["absorbed"], "unabsorbed flange")
            candidates.append(sid)
    require(len(candidates) == 1, "expected one six-segment flange sketch")
    return candidates[0]


def anchor(client, ctx, receive, sid, pitch):
    info = read(ctx, receive, client.sketch.inspect, sketch_id=sid, references=True)
    rows = info["segments"]
    coords = (20-pitch/2, 20+pitch/2)
    require(info["sketch"]["sketch_id"] == sid and info["sketch"]["absorbed"]
            and not info["editing"] and info["geometry_complete"] and len(rows) == 6
            and math.dist(info["model_to_sketch_transform"], FRONT) < 1e-9
            and all(abs(2*r["geometry"]["radius_mm"]-3) < 1e-6 for r in rows
                    if r["geometry"].get("complete_circle")), "wrong flange profile or diameter")
    return grid_references(rows, coords, coords, "center")[0]


def check_geometry(rows, pitch):
    cone, = [row for row in rows if row["surface_kind"] == "cone"]
    shape = cone["surface_geometry"]
    c = shape["cone"]
    require(shape["face_normal_opposes_surface"] is False and math.dist(c["axis_point_mm"], (20, 20, 6)) < EPS
            and math.dist(c["axis_direction"], (0, 0, 1)) < EPS and abs(c["radius_mm"]-13) < EPS
            and abs(c["half_angle_rad"]-math.pi/4) < EPS
            and abs(cone["area_mm2"]-56*math.sqrt(2)*math.pi) < 1e-4, "unexpected cone")
    check_faces([row for row in rows if row is not cone], pitch, 3, chamfered=True)
    return cone["entity_id"]


def verify(client, ctx, receive, pitch, *, dirty):
    def inspect(method, **params):
        result = read(ctx, receive, method, **params)
        require(result["document"]["modified"] is dirty, "unexpected modification state")
        return result

    def fetch(**params):
        return inspect(client.entity.closest_points, **params)

    metrics = inspect(client.document.measure)["metrics"]
    require(metrics["solid_body_count"] == 1 and abs(metrics["volume_mm3"]-4157.027332) < 1e-4,
            "saved flange volume")
    cone = check_geometry(inspect(client.entity.list, kind="face")["entities"], pitch)
    bilateral, limits, removed = sections()
    query(fetch, bilateral, cone, normals=True)
    query(fetch, limits, cone)
    query(fetch, removed)
    points = [[x, y, z] for x, y in disk.centers(pitch) for z in (.25, 3, 5.75)]
    for t in (17.25, 22.75):
        points.extend([[t, 20, 11], [t, 20.75, 11], [20, t, 11], [20.75, t, 11]])
    bores = fetch(points_mm=points)
    require(bores["observation"]["unchanged"] and not bores.get("candidates")
            and [s["input_mm"] for s in bores["samples"]] == points
            and math.dist([s["distance_mm"] for s in bores["samples"]], [1.5]*12+[.75, 0]*4) < EPS,
            "bore clearance")
    diag = inspect(client.document.diagnose)
    require(diag["diagnostics"]["healthy"] and not diag["diagnostics"]["truncated"]
            and diag["needs_rebuild"] == 0, "unhealthy flange")
    return metrics["volume_mm3"]


def repitch(client, ctx, receive, sid, lease):
    old = anchor(client, ctx, receive, sid, 10)
    result = receive(client.sketch.set_grid(sketch_id=sid, anchor_id=old, lease_id=lease, **ctx, **EDIT))
    doc = result["document"]
    require(doc["active"] and doc["document_id"] == ctx["document_id"] and doc["modified"]
            and doc["update_stamp"] != ctx["expected_update_stamp"] and result["sketch_id"] == sid
            and result["anchor_id"] == old and result["attempted_steps"] == result["completed_steps"] == STEPS
            and result["may_have_changed"] and abs(result["measured_diameter_mm"]-3) < EPS
            and all(math.dist(a, b) < EPS for a, b in zip(result["centers_mm"], disk.centers(12)))
            and len(result["centers_mm"]) == 4 and not result["cleanup_errors"] and len(set(result["drivers"])) == 5
            and math.dist(result["original_center_mm"], [20, 20]) < 1e-6, "unverified pitch edit")
    ctx["expected_update_stamp"] = doc["update_stamp"]
    require(anchor(client, ctx, receive, sid, 12) != old, "stale anchor after rebuild")


def run_stage(client, path, expected_digest, record, *, source=None):
    """Writer creates path exclusively from source. Reader opens path read-only."""
    path = Path(path)
    reader = source is None
    doc = client.document

    def receive(reply):
        record(sdk=reply.raw)
        return reply.require_result()

    require(path.is_absolute() and path.suffix.lower() == ".sldprt", "absolute part path required")
    require(receive(doc.list())["count"] == 0, "exclusive empty host required")
    if not reader:
        source = Path(source)
        require(source.is_absolute() and source.is_file() and not source.is_symlink() and expected_digest == SOURCE == digest(source), "wrong original")
        with source.open("rb") as src, path.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    require(not path.is_symlink() and digest(path) == expected_digest and (not reader or expected_digest != SOURCE), "input mismatch")
    opened = receive(doc.open(path=str(path), mode="resolved", read_only=reader))
    mode, desc = opened["open_mode"], opened["document"]
    require(mode["actual"] == "resolved" and mode["actual_read_only"] is reader and not mode["view_only"]
            and desc["type"] == 1 and desc["active"] and not desc["modified"]
            and Path(desc["path"]) == path, "unexpected open state")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])
    write = {}
    if not reader:
        lease = receive(doc.lease.acquire(document_id=ctx["document_id"], ttl_seconds=240))
        write["lease_id"] = lease["lease"]["lease_id"]
    sid = discover(client, ctx, receive)
    if reader:
        anchor(client, ctx, receive, sid, 12)
        verify(client, ctx, receive, 12, dirty=False)
    else:
        before = verify(client, ctx, receive, 10, dirty=False)
        require(digest(source) == digest(path) == SOURCE, "input changed before edit")
        repitch(client, ctx, receive, sid, write["lease_id"])
        after = verify(client, ctx, receive, 12, dirty=True)
        require(abs(after-before) < 1e-4, "volume changed after moving holes")
        require(digest(source) == digest(path) == SOURCE, "input changed before save")
        saved = receive(doc.save(**ctx, **write))
        # The registry adds identity only to the pre-save descriptor.
        prior, final = saved["document"], saved["document_after"]
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and prior["document_id"] == ctx["document_id"] and prior["active"]
                and prior["update_stamp"] == ctx["expected_update_stamp"] and Path(prior["path"]) == path
                and Path(final["path"]) == path and not final["modified"], "save failed")
        ctx["expected_update_stamp"] = final["update_stamp"]
        expected_digest = digest(path)
        require(expected_digest != SOURCE and path.stat().st_size > 0, "no saved change")
    require(receive(doc.close(**ctx, **write))["closed"] and receive(doc.list())["count"] == 0, "close")
    require(digest(path) == expected_digest and (reader or digest(source) == SOURCE), "file changed")
    return expected_digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("path", type=Path)
    stage = parser.add_mutually_exclusive_group(required=True)
    stage.add_argument("--source", type=Path)
    stage.add_argument("--read-sha256")
    args = parser.parse_args()
    print(run_stage(Client(endpoint=args.endpoint), args.path, SOURCE if args.source else args.read_sha256,
                    lambda **event: None, source=args.source))
