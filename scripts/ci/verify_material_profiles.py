"""Inspect the saved two-outline part through SDK, CLI and MCP in one read-only session."""

import math
from pathlib import Path

from verify_hub_sdk import digest, require
from verify_loops_sdk import references
from verify_loops_transports import call_client


def verify_groups(info, sketch):
    refs = references(info, sketch)
    profiles = info["material_profiles"]
    by_outer = {p["outer_contour_id"]: p for p in profiles}
    require(len(profiles) == len(by_outer) == 2 and len({p["profile_id"] for p in profiles}) == 2,
            "expected two distinct material profiles")
    plate, rectangle = (by_outer[refs[i]["contour"]] for i in (0, 4))
    require(plate["hole_contour_ids"] == sorted(r["contour"] for r in refs[8:])
            and rectangle["hole_contour_ids"] == [], "wrong hole ownership")
    for p, area, perimeter in ((plate, 600 + 37 * math.pi, 80 + 20 * math.pi), (rectangle, 216, 60)):
        require(abs(p["net_area_mm2"] - area) < 1e-7 and abs(p["perimeter_mm"] - perimeter) < 1e-7,
                "wrong profile area or boundary length")
    return plate, rectangle


def run_stage(client, path, expected_sha, record):
    """Caller supplies an exclusive client, an isolated copy and a durable record sink."""
    path = Path(path)
    doc = client.document

    def receive(response):
        record(sdk=response.raw)
        require(not response.replayed, "unexpected replay")
        return response.require_result()

    require(digest(path) == expected_sha and receive(doc.list())["count"] == 0,
            "wrong part or nonempty host")
    opened = receive(doc.open(path=str(path), mode="resolved", read_only=True, configuration=""))
    desc, mode = opened["document"], opened["open_mode"]
    require(mode["actual_read_only"] is True and mode["actual"] == "resolved" and not mode["view_only"]
            and desc["active"] and desc["type"] == 1 and not desc["modified"]
            and Path(desc["path"]) == path, "unexpected open mode")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])
    try:
        found = receive(client.sketch.list(**ctx))
        sketch, = found["sketches"]
        require(found["count"] == 1 and not sketch["absorbed"], "expected one unconsumed sketch")
        params = dict(sketch_id=sketch["sketch_id"], material_profiles=True, max_segments=256)
        sdk = receive(client.sketch.inspect(**params, **ctx))
        require(sdk["document"] == desc and sdk["session_id"] == client.session_id, "SDK state changed")
        expected = verify_groups(sdk, sketch)
        argv = ["sketch", "inspect", sketch["sketch_id"], "--material-profiles", "--max-segments", "256",
                "--document", ctx["document_id"], "--if-update-stamp", str(ctx["expected_update_stamp"]), "--json"]
        for transport in ("cli", "mcp"):
            reply = call_client(client, transport, "sketch.inspect", params, ctx, argv, record)
            require(reply["document"] == desc and verify_groups(reply, sketch) == expected
                    and references(reply, sketch) == references(sdk, sketch), "profile or document changed")
        record(read_profiles=expected, stamp=desc["update_stamp"], sha256=expected_sha)
    finally:
        require(receive(doc.close(**ctx))["closed"] and receive(doc.list())["count"] == 0,
                "read-only part did not close")
        require(digest(path) == expected_sha, "saved copy changed")
    return expected
