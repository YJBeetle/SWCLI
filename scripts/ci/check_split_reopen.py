"""Replay saved split-face references across two independent CAD processes."""
import hashlib
import json
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


def responses(events):
    require(events[-1] == {"complete": True} and {"business": True} in events, "incomplete trace")
    refusal, = [e["refusal"] for e in events if "refusal" in e]
    validate_operation_result("entity.reference-resolve", refusal)
    require(not refusal["ok"] and "face_map" not in refusal
            and refusal["error"]["type"] == "PersistentReferenceTopologyChanged", "old face reused")
    results = [e["response"] for e in events if "response" in e]
    for result in results:
        validate_operation_result(result["action"], result)
        require(result["ok"], "operation failed")
    return results


def verify(folder):
    writer, writes = records(folder, "slotwrite01",
        "543dccd224bcc43e9006f4b72b5ed46d9b00d715a4682e2d08c704eddf4085df", 0)
    reader, reads = records(folder, "slotread01",
        "cb29f9bcffac5206b1c62e88939e955dcfaab3cd7c1bb3326fef5eccaf98ea70", 0)
    require(writer != reader, "reader reused writer")
    before, old, _, cut, after, saved, post, *captures = responses(writes)
    listing, first, second, floor, pair, missing = responses(reads)
    require(before["face_count"] == 6 and after["face_count"] == post["face_count"] == listing["face_count"] == 10
            and cut["rebuilt"] and cut["diagnostics"]["healthy"], "unexpected slot topology")
    require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
            and not saved["document_after"]["modified"], "unclean save")
    opened, = [e["opened"] for e in reads if "opened" in e]
    mode = opened["open_mode"]
    require(opened["path"] == saved["document_after"]["path"] and mode["actual"] == "resolved"
            and mode["actual_read_only"] and not mode["view_only"], "wrong read-only scope")
    source = "c562da6734bdf7c1d61224a31a406dd1af888d09fe1edc9bab46308e128cc1c1"
    digest = "a87a0eae949e5b67a560ba563849a941930e5ae8d810d9f7e6ae145e3354d2f7"
    manifest = dict(old=old["reference"], new=[r["reference"] for r in captures], sha=digest)
    token_hash = hashlib.sha256(json.dumps(manifest).encode()).hexdigest()
    closed = dict(closed=digest, source=source, control_closed=source)
    require(closed in writes and closed in reads and dict(saved_sha=digest, tokens_sha=token_hash) in writes
            and dict(input_sha=digest, tokens_sha=token_hash) in reads, "file or token mismatch")
    resolved = [first, second, floor]
    ids = [r["entity"]["entity_id"] for r in resolved]
    require(len(set(ids)) == len(captures) == 3 and pair["other_face_ids"] == ids[:2]
            and missing["other_face_ids"] == ids, "wrong comparison targets")
    for capture, result, area, depth in zip(captures, resolved, (24, 24, 12), (0, 0, 1)):
        face = result["entity"]
        require(capture["face_map"]["target_index"] == result["face_map"]["target_index"]
                and abs(face["area_mm2"] - area) < 1e-6
                and abs(face["surface_geometry"]["plane"]["point_mm"][2] - depth) < 1e-6,
                "unexpected reopened face")
    require(pair["status"] == "within" and pair["coverage"]["forward"][0]["status"] == "one-to-many"
            and missing["status"] == "unknown" and missing["coverage"]["reverse"][-1]["status"] == "unmatched"
            and missing["reverse"]["samples"][-1]["distance_mm"] == 1, "lost split or floor")
    require(dict(stamp=269, final=269, dirty=False, other=265, other_final=265) in reads, "read changed state")
    print("Verified stale rejection, three saved faces and split coverage after independent reopen.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
