"""Replay a single reference round trip across an unsaved loft guide edit."""
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from check_sample_comparison import check_direction
from swcli.result_schemas import validate_operation_result


def verify(folder):
    _, events = records(folder, "facemap01",
        "052043a536b413ff15feb07e5e1c98385fb72250cf3107196f745dfd8226a897", 0)
    digest = "2cf089d092cbcfb68aa6362f49ade83df4dc5ebe11a158d8496656d0a72766b6"
    require(dict(closed=digest, control_closed=digest, source=digest) in events
            and {"business": True} in events and events[-1] == {"complete": True}, "incomplete run")
    control, = [e["control"] for e in events if "control" in e]
    listing, = [e["control_listing"] for e in events if "control_listing" in e]
    mode = control["open_mode"]
    require(mode["actual"] == "resolved" and mode["actual_read_only"] and not mode["view_only"]
            and not listing["document"]["modified"], "unexpected control")
    first, capture, before, resolve, after = [e["response"] for e in events if "response" in e]
    edit, = [e["raw"] for e in events if "raw" in e]
    stale, = [e["stale"] for e in events if "stale" in e]
    for result in (listing, first, capture, before, edit, resolve, stale, after):
        validate_operation_result(result["action"], result)
        require(result["ok"] == (result is not stale), "unexpected outcome")
        if result is not listing:
            changed = result is edit or result is resolve or result is stale or result is after
            doc = result["document"]
            require(doc["document_id"] == first["document"]["document_id"]
                    and doc["update_stamp"] == (249 if changed else 225)
                    and doc["modified"] == changed, "document changed unexpectedly")
    require(edit["completed"] == ["bulge", "ForceRebuild3"] and not edit["cleanup_errors"]
            and edit["diagnostics"]["healthy"] and edit["needs_rebuild"] == 0, "rebuild failed")
    require(stale["error"]["type"] == "EntityReferenceStale" and "samples" not in stale,
            "old face IDs were reused")
    for result in (capture, resolve):
        require(result["face_count"] == 23 and result["edge_count"] == 42
                and result["captured_update_stamp"] == 225, "wrong topology")
    old, new = (item["face_map"]["face_ids"] for item in (capture, resolve))
    require(set(old).isdisjoint(new) and resolve["topology_verified"]
            and capture["face_map"]["target_index"] == resolve["face_map"]["target_index"],
            "failed to refresh references")
    slots = [old.index(f["entity_id"]) for f in first["entities"] if f["surface_kind"] == "unclassified"]
    other = [f["entity_id"] for f in listing["entities"] if f["surface_kind"] == "unclassified"]
    require(len(slots) == len(other) == 20, "unexpected loft region")
    for result, ids, radius, forward, reverse, status in (
            (before, old, 3.2, 0, 0, "within"), (after, new, 2.95, .15, .25, "exceeded")):
        region = [ids[i] for i in slots]
        require(result["face_ids"] == region and result["other_face_ids"] == other
                and result["other_document_id"] == listing["document"]["document_id"]
                and result["other_update_stamp"] == 225 and result["status"] == status
                and result["tolerance_mm"] == .005 and result["match_limit_mm"] == 1, "wrong comparison")
        check_direction(result["forward"], region, other, radius, forward, status)
        check_direction(result["reverse"], other, region, 3.2, reverse, status)
    for direction, field in (("forward", "source_face_id"), ("reverse", "target_face_id")):
        require([old.index(r[field]) for r in before[direction]["samples"]]
                == [new.index(r[field]) for r in after[direction]["samples"]], "instance swapped")
    print("Verified 20 relocated loft faces, stale handle refusal and bidirectional deviations.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
