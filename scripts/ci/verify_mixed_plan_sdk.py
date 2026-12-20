"""Build the four-hole disk with two public SDK reference plans.

Use separate empty, supervised hosts for --create and --read-sha256. Leave the
first failure, including any possibly modified document, for the supervisor.
"""
import argparse
import json
import math
from pathlib import Path

from swcli.sdk import Client, ProtocolError, TransportError, check_batch, parse_batch_plan

import verify_disk_grid_sdk as disk
from verify_grid_sdk import grid_references
from verify_hub_pitch_sdk import read
from verify_hub_sdk import require, run_part_stage

# The chord is 12 mm off axis and has half length 9 mm. The second boss adds
# just the small segment, so measure its contribution by subtraction.
HALF_ANGLE = math.acos(12 / disk.RADIUS)
CAP_AREA = disk.RADIUS**2 * HALF_ANGLE - 12 * 9
MAJOR_AREA = math.pi * (disk.RADIUS**2 - 4) - CAP_AREA


def plan(major):
    return [dict(operation="sketch.contour", parameters=disk.profile(major)),
            dict(operation="feature.extrude", parameters=dict(
                sketch_id={"$ref": dict(step=1, field="sketch.sketch_id")}, depth_mm=disk.DEPTH))]


def checked_plans(record):
    """Reject either invalid plan before even requesting a document."""
    plans = []
    for major in (True, False):
        raw = plan(major)
        try:
            steps = parse_batch_plan(raw)
            checked = check_batch(steps)
        except ValueError as exc:
            if record:
                record(plan=raw, batch_check_error=error_info(exc))
            raise
        if record:
            record(plan=raw, batch_check=checked)
        require(checked["ok"] and checked["offline"] and not checked["executed"]
                and not checked["live_state_checked"] and checked["step_count"] == 2 and checked["steps"] == [
                    dict(step=1, operation="sketch.contour", stamp_source="initial", bindings=[]),
                    dict(step=2, operation="feature.extrude", stamp_source="previous", bindings=[
                        dict(parameter="sketch_id", step=1, field="sketch.sketch_id")])], "reference preflight")
        plans.append(steps)
    return plans


def error_info(exc):
    return dict(type=type(exc).__name__, message=str(exc),
                **{k: getattr(exc, k) for k in ("raw", "operation", "request_id", "outcome_unknown", "phase")
                   if hasattr(exc, k)})


def execute(client, ctx, steps, record):
    context = dict(session_id=client.session_id, **ctx)
    try:
        receipts = client.execute_batch(steps, **ctx)
    except Exception as exc:
        if record:
            record(batch=dict(context=context, error=error_info(exc)))
        raise
    # Log the entire returned sequence before inspecting the first step. A
    # failed final proof can have both a successful raw reply and an SDK error.
    if record:
        rows = [dict(step=i, operation=r.operation, request_id=r.request_id, status=r.status,
                     response=r.response.raw if r.response is not None else None,
                     error=error_info(r.error) if r.error is not None else None)
                for i, r in enumerate(receipts, 1)]
        record(batch=dict(context=context, steps=rows,
                          failed_step=next((r["step"] for r in rows if r["status"] != "succeeded"), None)))
    require(len(receipts) == 2 and len({r.request_id for r in receipts}) == 2, "missing or duplicate receipt")
    results = []
    for step, r in zip(steps, receipts):
        if r.error is not None:
            raise r.error
        require(r.response is not None, f"{r.operation} {r.status} without response")
        result = r.response.require_result()
        doc = result["document"]
        require(r.status == "succeeded" and not r.response.replayed and r.request_id == r.response.request_id
                and step.operation == r.operation == result["action"] and result["session_id"] == client.session_id
                and doc["document_id"] == ctx["document_id"] and doc["active"] and doc["modified"],
                "batch receipt outside the active part or session")
        results.append(result)
    contour, boss = results
    shape = contour["geometry_verification"]
    sid = contour["sketch"]["sketch_id"]
    require(sid and not contour["editing"] and shape["passed"] and shape["native_closed"]
            and len(shape["segments"]) == 2
            and len(shape.get("holes", [])) == len(steps[0].parameters.get("holes", [])), "mixed contour")
    proof = boss["geometry_verification"]
    require(boss["sketch_id"] == sid and boss["rebuilt"] and proof["passed"] and proof["actual_merge"]
            and abs(proof["actual_depth_mm"] - disk.DEPTH) < 1e-6 and proof["solid_body_count"] == 1
            and boss["document"]["update_stamp"] != contour["document"]["update_stamp"], "unverified boss")
    ctx["expected_update_stamp"] = boss["document"]["update_stamp"]
    return sid, boss["feature"]["feature_id"]


def check_major(metrics, faces):
    """Check the first solid independently, before adding the complementary arc."""
    require(metrics["solid_body_count"] == 1
            and math.isclose(metrics["volume_mm3"], MAJOR_AREA * disk.DEPTH, rel_tol=1e-6),
            "major segment mass")
    holes = dict.fromkeys(disk.centers(10), 0.)
    ends = {0: 0., disk.DEPTH: 0.}
    rim = chord = 0.
    for face in faces:
        shape, area = face["surface_geometry"], face["area_mm2"]
        require(area > 0, "empty face")
        if face["surface_kind"] == "plane":
            p = shape["plane"]
            normal, point = p["outward_normal"], p["point_mm"]
            if abs(normal[1] + 1) < 1e-9:
                require(abs(point[1] - 8) < 1e-6, "wrong chord")
                chord += area
            else:
                z, = [z for z in ends if abs(point[2] - z) < 1e-6]
                require(abs(normal[2] - (1 if z else -1)) < 1e-9, "wrong end")
                ends[z] += area
            continue
        require(face["surface_kind"] == "cylinder", "unexpected segment face")
        c = shape["cylinder"]
        require(abs(abs(c["axis_direction"][2]) - 1) < 1e-9, "tilted axis")
        xy = c["axis_point_mm"][:2]
        if abs(c["radius_mm"] - disk.RADIUS) < 1e-6:
            require(math.dist(xy, disk.CENTER) < 1e-6, "shifted rim")
            rim += area
        else:
            require(abs(c["radius_mm"] - 1) < 1e-6, "wrong hole radius")
            center, = [p for p in holes if math.dist(p, xy) < 1e-6]
            holes[center] += area
    require(abs(rim - (math.tau - 2*HALF_ANGLE) * disk.RADIUS * disk.DEPTH) < 1e-4
            and abs(chord - 18 * disk.DEPTH) < 1e-4 and all(abs(a - MAJOR_AREA) < 1e-4 for a in ends.values())
            and all(abs(a - math.tau * disk.DEPTH) < 1e-4 for a in holes.values()), "incomplete major segment")


def edit_grid(client, ctx, receive, sid):
    sketch = client.sketch

    def references(role, diameter):
        info = read(ctx, receive, sketch.inspect, sketch_id=sid, references=True)
        rows = info["segments"]
        require(info["sketch"]["sketch_id"] == sid and info["sketch"]["absorbed"]
                and info["geometry_complete"] and not info["editing"] and len(rows) == 6
                and all(abs(2*r["geometry"]["radius_mm"] - diameter) < 1e-6 for r in rows
                        if r["geometry"].get("complete_circle")), "unexpected four-hole sketch")
        return grid_references(rows, (15, 25), (15, 25), role)

    def write(method, **params):
        result = receive(method(**ctx, **params))
        doc = result["document"]
        require(doc["active"] and doc["document_id"] == ctx["document_id"] and doc["modified"], "wrong target")
        if "sketch_id" in params:
            require(result["sketch_id"] == sid and not result["cleanup_errors"]
                    and doc["update_stamp"] != ctx["expected_update_stamp"], "unverified grid edit")
        ctx["expected_update_stamp"] = doc["update_stamp"]
        return result

    linked = write(sketch.link_diameter, sketch_id=sid, mode="create",
                   segment_ids=references("segment", 2), from_mm=2, diameter_mm=3)
    require(linked["added_pairs"] == 3 and linked["rebuilt"], "diameter links")
    pitch = write(sketch.dimension_pitch, sketch_id=sid, anchor_id=references("center", 3)[0],
                  pitch_x_mm=10, pitch_y_mm=10)
    require(pitch["added_alignments"] == pitch["added_dimensions"] == 4, "pitch constraints")
    disk.verify(client, ctx, receive, 10, 3)
    edit = write(sketch.set_grid, sketch_id=sid, anchor_id=references("center", 3)[0], **disk.EDIT)
    require(edit["attempted_steps"] == edit["completed_steps"] == ["width", "center_x", "height", "center_y", "diameter"]
            and math.dist(edit["original_center_mm"], disk.CENTER) < 1e-6
            and edit["drivers"][::2] == [*pitch["drivers"], linked["native_name"]], "driver mismatch")
    result = write(client.document.rebuild, force=True, top_only=False)
    require(result["force"] and not result["top_only"] and result["rebuilt"] and result["needs_rebuild_after"] == 0
            and result["diagnostics"]["healthy"] and not result["diagnostics"]["truncated"], "disk rebuild")


def run_stage(client, path, expected_digest=None, record=None):
    """Return the digest of the saved or independently reopened part."""
    reader = expected_digest is not None
    if not reader:
        major, minor = checked_plans(record)

    def build(client, ctx, receive):
        sid, fid = execute(client, ctx, major, record)
        first = read(ctx, receive, client.document.measure)["metrics"]
        check_major(first, read(ctx, receive, client.entity.list, kind="face")["entities"])
        sid2, fid2 = execute(client, ctx, minor, record)
        require(sid2 != sid and fid2 != fid, "reused sketch or feature")
        volumes = []

        def capture(reply):
            result = receive(reply)
            if result["action"] == "document.measure":
                volumes.append(result["metrics"]["volume_mm3"])
            return result

        disk.verify(client, ctx, capture, 10, 2)
        merged, = volumes
        added = merged - first["volume_mm3"]
        if record:
            record(volumes_mm3=dict(major=first["volume_mm3"], added=added, merged=merged))
        require(math.isclose(added, CAP_AREA * disk.DEPTH, rel_tol=1e-6), "complementary segment volume")
        edit_grid(client, ctx, receive, sid)

    def check(client, ctx, receive):
        disk.verify(client, ctx, receive, reader=reader)

    try:
        return run_part_stage(client, Path(path), expected_digest, record, build, check)
    except (ProtocolError, TransportError) as exc:
        if record:
            record(sdk_error=error_info(exc))
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--record", type=Path, required=True)
    parser.add_argument("path", type=Path)
    stage = parser.add_mutually_exclusive_group(required=True)
    stage.add_argument("--create", action="store_true")
    stage.add_argument("--read-sha256")
    args = parser.parse_args()
    require(args.path.resolve() != args.record.resolve(), "log and part need different paths")
    with args.record.open("x", encoding="utf-8") as log:
        def record(**data):
            print(json.dumps(data, ensure_ascii=False), file=log, flush=True)

        print(run_stage(Client(endpoint=args.endpoint), args.path, args.read_sha256, record))
