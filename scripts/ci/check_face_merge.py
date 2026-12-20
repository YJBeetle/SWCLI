"""Replay face coverage after suppressing the slot on a disposable copy."""
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


def verify(folder):
    _, events = records(folder, "slotmerge01",
        "1c7a404f264e50de7961f7048df74b24358408d393fdd7e31a8bc231655b1fbd", 0)
    digest = "a87a0eae949e5b67a560ba563849a941930e5ae8d810d9f7e6ae145e3354d2f7"
    require(dict(closed=digest, source=digest, control_closed=digest) in events
            and dict(stamp=270, final=270, dirty=True, other=269, other_final=269) in events
            and {"business": True} in events and events[-1] == {"complete": True}, "state or cleanup")
    require({"suppressed": True} in events and dict(rebuilt=True, state=True) in events, "slot still active")
    control, = (e["control_listing"] for e in events if "control_listing" in e)
    before, first, second, floor, after, pair, missing = (e["response"] for e in events if "response" in e)
    for result in (control, before, first, second, floor, after, pair, missing):
        validate_operation_result(result["action"], result)
        require(result["ok"], "failed observation")
    require(before["face_count"] == control["face_count"] == 10 and after["face_count"] == 6,
            "unexpected face counts")
    areas = {f["entity_id"]: f["area_mm2"] for f in before["entities"]}
    require([areas[r["entity_id"]] for r in (first, second, floor)] == [24, 24, 12], "wrong original faces")
    refusals = [e["refusal"] for e in events if "refusal" in e]
    for result in refusals:
        validate_operation_result("entity.reference-resolve", result)
        require(not result["ok"] and "face_map" not in result and result["observation"]["unchanged"],
                "unsafe old reference")
    require([r["error"]["type"] for r in refusals] == ["PersistentReferenceTopologyChanged"] * 2
            + ["PersistentReferenceNativeState"] and refusals[-1]["native_status"] == 1, "unexpected refusals")
    a, b, bottom = missing["face_ids"]
    merged, = missing["other_face_ids"]
    require(pair["face_ids"] == [a, b] and pair["other_face_ids"] == [merged]
            and pair["status"] == "within" and missing["status"] == "unknown", "wrong comparison")
    for result in (pair, missing):
        require(result["coverage"]["forward"][:2] == [
            dict(face_id=f, matched_face_ids=[merged], status="many-to-one") for f in (a, b)]
            and result["coverage"]["reverse"] == [
                dict(face_id=merged, matched_face_ids=[a, b], status="one-to-many")], "wrong merge")
    require(missing["coverage"]["forward"][-1] == dict(face_id=bottom, matched_face_ids=[], status="unmatched")
            and missing["forward"]["samples"][-1]["distance_mm"] == 1, "floor still matched")
    print("Verified reciprocal merge, unmatched floor and three refused references.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
