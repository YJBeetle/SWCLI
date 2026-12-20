"""Reverse the saved hub lug pitch on a fresh copy or verify it on a second host."""
import argparse
import math
from pathlib import Path
import shutil

from swcli.sdk import Client

import verify_hub_pitch_sdk as lug
from verify_grid_sdk import grid_references
from verify_hub_sdk import digest, require

SOURCE = "6e1c34b79fc99734f76866dbc445c317eda5d297f893e3d1135274eb28bb4f6c"
REVERSE = dict(from_x_mm=4, from_y_mm=3, from_diameter_mm=2,
               pitch_x_mm=6, pitch_y_mm=4, diameter_mm=1.6)
STEPS = ["diameter", "width", "center_x", "height", "center_y"]


def discover(client, ctx, receive):
    catalog = lug.read(ctx, receive, client.sketch.list)
    sketches = catalog["sketches"]
    require(catalog["count"] == len(sketches) == len({s["sketch_id"] for s in sketches}),
            "incomplete or duplicate sketch entries")
    candidates = []
    for sketch in sketches:
        sid = sketch["sketch_id"]
        info = lug.read(ctx, receive, client.sketch.inspect, sketch_id=sid)
        require(info["sketch"]["sketch_id"] == sid and not info["editing"]
                and info["geometry_complete"], "unverified sketch")
        if len(info["segments"]) == 8:
            require(sketch["absorbed"] and info["sketch"]["absorbed"], "unabsorbed lug")
            candidates.append(sid)
    require(len(candidates) == 1, "expected one eight-segment lug sketch")
    return candidates[0]


def anchor(client, ctx, receive, sid, grid):
    info = lug.read(ctx, receive, client.sketch.inspect, sketch_id=sid, references=True)
    rows = info["segments"]
    xs, ys, diameter = grid
    require(info["sketch"]["sketch_id"] == sid and info["sketch"]["absorbed"]
            and not info["editing"] and info["geometry_complete"] and len(rows) == 8
            and all(abs(2*r["geometry"]["radius_mm"]-diameter) < 1e-6 for r in rows
                    if r["geometry"].get("complete_circle")), "wrong lug profile or diameter")
    return grid_references(rows, xs, ys, "center")[0]


def verify(client, ctx, receive, grid, *, clean):
    volumes = []

    def observe(reply):
        result = receive(reply)
        if result["action"] == "document.measure":
            volumes.append(result["metrics"]["volume_mm3"])
        elif result["action"] == "document.diagnose":
            require(result["needs_rebuild"] == 0, "pending rebuild")
        return result

    lug.verify(client, ctx, observe, grid, reader=clean)
    volume, = volumes
    return volume


def reverse(client, ctx, receive, sid, lease):
    old = anchor(client, ctx, receive, sid, lug.FINAL)
    result = receive(client.sketch.set_grid(sketch_id=sid, anchor_id=old, lease_id=lease, **ctx, **REVERSE))
    doc = result["document"]
    require(doc["active"] and doc["document_id"] == ctx["document_id"] and doc["modified"]
            and doc["update_stamp"] != ctx["expected_update_stamp"] and result["sketch_id"] == sid
            and result["anchor_id"] == old and result["attempted_steps"] == result["completed_steps"] == STEPS
            and not result["cleanup_errors"] and len(set(result["drivers"])) == 5
            and math.dist(result["original_center_mm"], [15, 3]) < 1e-6, "unverified pitch reversal")
    ctx["expected_update_stamp"] = doc["update_stamp"]
    require(anchor(client, ctx, receive, sid, lug.INITIAL) != old, "stale anchor after rebuild")


def run_stage(client, path, expected_digest, record, *, source=None):
    """Writer creates path exclusively from source. Reader opens path read-only."""
    reader = source is None
    doc = client.document

    def receive(reply):
        record(sdk=reply.raw)
        return reply.require_result()

    require(path.is_absolute() and path.suffix.lower() == ".sldprt", "absolute part path required")
    require(receive(doc.list())["count"] == 0, "exclusive empty host required")
    if not reader:
        require(source.is_absolute() and expected_digest == SOURCE == digest(source), "wrong original")
        with source.open("rb") as src, path.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    require(digest(path) == expected_digest and (not reader or expected_digest != SOURCE), "input mismatch")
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
        anchor(client, ctx, receive, sid, lug.INITIAL)
        verify(client, ctx, receive, lug.INITIAL, clean=True)
    else:
        before = verify(client, ctx, receive, lug.FINAL, clean=True)
        require(digest(source) == digest(path) == SOURCE, "input changed before edit")
        reverse(client, ctx, receive, sid, write["lease_id"])
        after = verify(client, ctx, receive, lug.INITIAL, clean=False)
        gain = 2*math.pi*(2**2-1.6**2)
        require(abs(after-before-gain) < 1e-5, "unexpected volume gain")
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
