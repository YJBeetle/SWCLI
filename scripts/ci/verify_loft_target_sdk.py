"""Verify a single BlendCut in two separated solids on a fresh read-only copy.

Use an exclusive empty supervised daemon. Stop on the first unexpected result.
The caller owns process cleanup. No rebuild, edit, retry, discard or save.
"""
import argparse
import json
import math
from pathlib import Path
import shutil

from swcli.parametric_edits import LOFT_SCOPE
from swcli.result_schemas import validate_operation_result
from swcli.sdk import Client

from verify_hub_sdk import digest, require


def roles(structure, bodies, target_x_mm, other_x_mm):
    """Select the fixture's two sides independently of both native array orders."""
    centers = (target_x_mm, other_x_mm)
    require(all(math.isfinite(v) for v in centers) and centers[0] != centers[1], "distinct X centers required")
    middle = math.fsum(v * .5 for v in centers)

    def side(lo, hi):
        require(math.isfinite(lo) and math.isfinite(hi) and lo <= hi
                and (hi < middle or lo > middle), "ambiguous body X range")
        return int((hi < middle) != (centers[0] < middle))

    items = structure["bodies"]["items"]
    require(structure["bodies"]["count"] == len(items) == len(bodies) == 2, "expected two bodies")
    counts = {}
    for item in items:
        box = item["approximate_bounding_box"]
        require(item["type"]["code"] == 0 and box and box["unit"] == "meter"
                and box["coordinate_system"] == "model", "missing solid bounds")
        lo, hi = (1000 * box[key]["x"] for key in ("minimum", "maximum"))
        role = side(lo, hi)
        require(role not in counts and lo <= centers[role] <= hi, "unexpected solid layout")
        counts[role] = (item["face_count"], item["edge_count"])
    result = {}
    for index, body in enumerate(bodies):
        # Include the full underlying circle span. Endpoints of a closed circle
        # alone cannot establish its side. No exact trimmed extrema are claimed.
        xs = []
        for edge in body["edges"]:
            params = edge["parameter_data"]
            xs.extend(params[key][0] for key in ("start_point_mm", "end_point_mm"))
            if edge["curve_kind"] == "circle":
                circle = edge["curve_geometry"]["circle"]
                radius = circle["radius_mm"] * math.hypot(*circle["axis_direction"][1:])
                xs.extend([circle["center_mm"][0] - radius, circle["center_mm"][0] + radius])
        require(xs and all(math.isfinite(x) for x in xs), "missing native edge observations")
        role = side(min(xs), max(xs))
        require(role not in result and counts[role] == (len(body["faces"]), len(body["edges"])),
                "snapshot does not identify the two separated solids")
        result[role] = index
    return result[0], result[1]


def run_stage(client, source, path, expected_digest, record, *, target_x_mm=0., other_x_mm=30.):
    doc = client.document
    seen = set()

    def receive(reply, *, refusal=False):
        record(sdk=reply.raw)
        require(not reply.replayed and reply.request_id not in seen, "replayed or duplicate SDK response")
        seen.add(reply.request_id)
        if refusal:
            require(not reply.ok and reply.result is not None, "wrong body was not explicitly refused")
            validate_operation_result(LOFT_SCOPE, reply.result)
            return reply.result
        return reply.require_result()

    source, path = Path(source), Path(path)
    require(source.is_absolute() and source.is_file() and not source.is_symlink()
            and source.suffix.lower() == ".sldprt" and digest(source) == expected_digest, "wrong source")
    require(path.is_absolute() and path.suffix.lower() == ".sldprt", "absolute SLDPRT copy required")
    require(receive(doc.list())["count"] == 0, "exclusive empty host required")
    with source.open("rb") as src, path.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    require(digest(path) == expected_digest, "copy digest mismatch")
    opened = receive(doc.open(path=str(path), mode="resolved", read_only=True))
    desc, mode = opened["document"], opened["open_mode"]
    require(mode["actual"] == "resolved" and mode["actual_read_only"] is True and not mode["view_only"],
            "expected a resolved read-only part")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])

    def binding(result):
        d = result["document"]
        require(d["document_id"] == ctx["document_id"] and d["active"] and d["type"] == 1
                and d["update_stamp"] == ctx["expected_update_stamp"] and not d["modified"]
                and Path(d["path"]) == path, "document state or identity changed")
        return result

    binding(opened)
    lease = receive(doc.lease.acquire(document_id=ctx["document_id"], ttl_seconds=240))["lease"]
    require(lease["document_id"] == ctx["document_id"], "foreign lease")
    initial = binding(receive(doc.diagnose(parametric=True, **ctx)))
    frame = initial["parametric"]
    require(frame["scope"] == "tree_end" and frame["update_stamp"] == ctx["expected_update_stamp"]
            and initial["diagnostics"]["healthy"] and not initial["diagnostics"]["truncated"],
            "incomplete or unhealthy fixture")
    cut, = [row for row in frame["features"] if row["kind"] == "BlendCut"]
    require(not cut["rolled_back"] and not cut["suppressed"], "inactive loft")
    plan = dict(configuration=frame["configuration"], feature_name=cut["name"], feature_index=cut["index"],
                lease_id=lease["lease_id"])
    structure = binding(receive(doc.inspect(detail="structure", **ctx)))["structure"]
    for wrong in (True, False):
        snapshot = binding(receive(client.entity.reference_snapshot(**ctx)))
        before = ctx["expected_update_stamp"]
        require(snapshot["captured_update_stamp"] == before and snapshot["observation"]["unchanged"],
                "stale or unstable snapshot")
        target, other = roles(structure, snapshot["bodies"], target_x_mm, other_x_mm)
        if wrong:
            original = snapshot["reference"]
            original_target = target
        index = other if wrong else target
        record(target_body_index=target, requested_body_index=index, expected_update_stamp=before)
        result = receive(doc.verify_loft_scope(**ctx, **plan, target_reference=snapshot["reference"],
                                               target_body_index=index), refusal=wrong)
        proof = result["loft_scope"]
        require(result["ok"] is not wrong and result["attempted"] and result["may_have_changed"]
                and result["completed"] == ["AccessSelections", "ReleaseSelectionAccess"]
                and not result["cleanup_errors"] and proof["released"] and proof["explicit"]
                and not proof["auto_select"] and proof["body_count"] == 1 and proof["solid_count"] == 2
                and proof["target_body_index"] == index and proof["identity_verified"] is not wrong
                and proof["matches_rollback_body"] is not wrong and proof["matches_tree_end_body"] is not wrong
                and proof["feature_index"] == cut["index"] and proof["feature_name"] == cut["name"],
                "unexpected scope or cleanup result")
        final = proof["stamp_after"]
        require(proof["stamp_before"] == before < final and before <= proof["stamp_during"] <= final,
                "unverified access stamps")
        ctx["expected_update_stamp"] = final
        binding(result)
        require(result["parametric"] == dict(frame, update_stamp=final)
                and proof["diagnostics_before"] == result["diagnostics"] == initial["diagnostics"]
                and proof["needs_rebuild_before"] == result["needs_rebuild"] == initial["needs_rebuild"],
                "feature or model state changed")
        if wrong:
            require(result["error"]["message"] == "loft scope body differs", "unexpected refusal")
            try:
                doc.verify_loft_scope(**ctx, **plan, target_reference=original, target_body_index=target)
            except ValueError as exc:
                require(str(exc) == "stale loft target snapshot", "unexpected stale snapshot failure")
                record(client_rejection=str(exc))
            else:
                raise ValueError("old snapshot reached transport")
    comparison = binding(receive(client.entity.reference_compare(reference=original, **ctx)))
    target, _ = roles(structure, comparison["bodies"], target_x_mm, other_x_mm)
    require(comparison["observation"]["unchanged"] and comparison["native_status"] == 0
            and comparison["correspondence"][original_target]["body"] == target, "target changed after release")
    require(receive(doc.close(**ctx, lease_id=lease["lease_id"]))["closed"]
            and receive(doc.list())["count"] == 0, "close failed")
    require(digest(source) == digest(path) == expected_digest, "source or copy changed")
    return expected_digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--target-x-mm", type=float, default=0.)
    parser.add_argument("--other-x-mm", type=float, default=30.)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    verified = run_stage(Client(endpoint=args.endpoint), args.source, args.path, args.sha256,
                         lambda **event: print(json.dumps(event), flush=True),
                         target_x_mm=args.target_x_mm, other_x_mm=args.other_x_mm)
    print(json.dumps({"sha256": verified}))
