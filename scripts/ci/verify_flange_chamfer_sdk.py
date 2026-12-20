"""Chamfer the saved driven flange through public SDK calls only."""
import math
from pathlib import Path
import shutil

from verify_flanged_hub_sdk import check_faces, verify
from verify_hub_pitch_sdk import read
from verify_hub_sdk import digest, require

SOURCE = "40109621ce062f722e427cc04b6d79865b4fa7d615b6bffbf535614a9e95afcd"


def upper_rim(rows):
    matches = []
    for row in rows:
        if row["curve_kind"] != "circle":
            continue
        c = row["curve_geometry"]["circle"]
        if abs(c["radius_mm"]-15) < 1e-6 and math.dist(c["center_mm"], [20, 20, 6]) < 1e-6:
            p = row["parameter_data"]
            require(abs(abs(c["axis_direction"][2])-1) < 1e-9
                    and abs(p["u_max_native"]-p["u_min_native"]-math.tau) < 1e-9
                    and math.dist(p["start_point_mm"], p["end_point_mm"]) < 1e-6, "partial or tilted rim")
            matches.append(row["entity_id"])
    require(len(matches) == 1, "missing or ambiguous upper rim")
    return matches[0]


def run_stage(client, source, path, record, *, expected_digest=None):
    def ok(reply):
        record(sdk=reply.raw)
        return reply.require_result()

    reading = expected_digest is not None
    key = expected_digest if reading else SOURCE
    doc = client.document
    require(ok(doc.list())["count"] == 0 and digest(source) == key, "wrong session or source")
    with source.open("rb") as src, path.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    require(digest(path) == key, "copy mismatch")
    opened = ok(doc.open(path=str(path), mode="resolved", read_only=reading))
    d, mode = opened["document"], opened["open_mode"]
    require(mode["actual_read_only"] is reading and mode["actual"] == "resolved" and not mode["view_only"]
            and Path(d["path"]) == path and d["active"] and not d["modified"], "open state")
    ctx = dict(document_id=d["document_id"], expected_update_stamp=d["update_stamp"])
    write = {}
    if not reading:
        verify(client, ctx, ok, 10, 3, clean=True)
        edge = upper_rim(read(ctx, ok, client.entity.list, kind="edge")["entities"])
        write["lease_id"] = ok(doc.lease.acquire(document_id=d["document_id"], ttl_seconds=240))["lease"]["lease_id"]
        result = ok(client.feature.chamfer(entity_id=edge, distance_mm=2, **ctx, **write))
        require(result["verification"]["target"] == "flanged-hub-outer-rim" and result["entity_id"] == edge
                and result["rebuilt"] and not result["cleanup_errors"], "wrong chamfer")
        ctx["expected_update_stamp"] = result["document"]["update_stamp"]
    faces = read(ctx, ok, client.entity.list, kind="face")["entities"]
    cone, = [f for f in faces if f["surface_kind"] == "cone"]
    check_faces([f for f in faces if f is not cone], 10, 3, chamfered=True)
    require(abs(cone["area_mm2"]-56*math.sqrt(2)*math.pi) < 1e-4, "wrong bevel area")
    metrics = read(ctx, ok, doc.measure)["metrics"]
    require(metrics["solid_body_count"] == 1 and abs(metrics["volume_mm3"]-4157.027332) < .02, "wrong volume")
    health = read(ctx, ok, doc.diagnose)
    require(health["diagnostics"]["healthy"] and not health["diagnostics"]["truncated"]
            and health["needs_rebuild"] == 0 and health["document"]["modified"] is not reading, "bad health")
    if not reading:
        saved = ok(doc.save(**ctx, **write))
        after = saved["document_after"]
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not after["modified"] and Path(after["path"]) == path, "save failed")
        ctx["expected_update_stamp"] = after["update_stamp"]
    saved_key = digest(path)
    require(ok(doc.close(**ctx, **write))["closed"] and ok(doc.list())["count"] == 0, "close failed")
    require(digest(source) == key and digest(path) == saved_key and (key == saved_key) is reading, "disk mismatch")
    return saved_key
