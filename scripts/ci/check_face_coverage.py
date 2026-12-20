"""Replay split-face observations without starting SOLIDWORKS."""
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


def verify(folder):
    _, events = records(folder, "split01", "1d3d29e4cc5ff33d509097cbdb54b7c6f20690629fba41c3634a4feaf3085674", 0)
    digest = "c562da6734bdf7c1d61224a31a406dd1af888d09fe1edc9bab46308e128cc1c1"
    require(dict(closed=digest, source=digest, control_closed=digest) in events
            and dict(stamp=269, final=269, dirty=True, other=265, other_final=265) in events
            and {"business": True} in events and events[-1] == {"complete": True}, "fixture state changed")
    original, = [e["control_listing"] for e in events if "control_listing" in e]
    refusal, = [e["refusal"] for e in events if "refusal" in e]
    validate_operation_result("entity.reference-resolve", refusal)
    require(not refusal["ok"] and "face_map" not in refusal
            and refusal["error"]["type"] == "PersistentReferenceTopologyChanged", "unsafe remapping")
    before, snapshot, sketch, cut, after, pair, missing = [e["response"] for e in events if "response" in e]
    for result in (original, before, snapshot, sketch, cut, after, pair, missing):
        validate_operation_result(result["action"], result)
        require(result["ok"], "failed operation")
    require(original["face_count"] == before["face_count"] == 6 and after["face_count"] == 10
            and cut["rebuilt"] and cut["diagnostics"]["healthy"]
            and abs(cut["measurement_before"]["volume_mm3"] - 180) < 1e-6
            and abs(cut["measurement_after"]["volume_mm3"] - 168) < 1e-6, "unexpected slot")
    areas = {f["entity_id"]: f["area_mm2"] for f in after["entities"]}
    source, = pair["face_ids"]
    targets = pair["other_face_ids"]
    require(len(targets) == 2 and all(abs(areas[t]-24) < 1e-6 for t in targets), "wrong split")
    for result in (pair, missing):
        require(result["document"]["document_id"] == original["document"]["document_id"]
                and result["other_document_id"] == after["document"]["document_id"]
                and result["other_update_stamp"] == 269 and result["match_limit_mm"] == .05
                and result["analyze_coverage"] and result["coverage"]["forward"] == [
                    dict(face_id=source, matched_face_ids=targets, status="one-to-many")]
                and result["coverage"]["reverse"][:2] == [
                    dict(face_id=t, matched_face_ids=[source], status="many-to-one") for t in targets],
                "wrong reciprocal coverage")
    require(pair["status"] == "within" and pair["forward"]["max_mm"] == pair["reverse"]["max_mm"] == 0,
            "expected coincident samples")
    floor = missing["other_face_ids"][2]
    require(missing["status"] == "unknown" and abs(areas[floor]-12) < 1e-6
            and missing["reverse"]["samples"][-1]["distance_mm"] == 1
            and missing["coverage"]["reverse"][2] == dict(face_id=floor, matched_face_ids=[], status="unmatched"),
            "floor did not remain unmatched")
    print("Verified reciprocal split, unmatched floor and refusal to reuse the old face map.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
