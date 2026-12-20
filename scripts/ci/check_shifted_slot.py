"""Replay equal-volume slot displacement and bidirectional per-face checks."""
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


def verify(folder):
    _, events = records(folder, "shiftpair01",
        "bf6be7cc4ee254e9f353e752fc493f934cf411841d02358ffe2b484c76113eb6", 0)
    original = "c562da6734bdf7c1d61224a31a406dd1af888d09fe1edc9bab46308e128cc1c1"
    slot = "a87a0eae949e5b67a560ba563849a941930e5ae8d810d9f7e6ae145e3354d2f7"
    require(dict(closed=original, source=original, control_closed=slot, control_source=slot) in events
            and dict(stamp=269, final=269, other=269, other_final=269, dirty=True) in events
            and {"business": True} in events and events[-1] == {"complete": True}, "exit or state")
    control, = (e["control_listing"] for e in events if "control_listing" in e)
    sketch, cut, work, report, before, after, diff = (e["response"] for e in events if "response" in e)
    for r in (control, sketch, cut, work, report, before, after, diff):
        validate_operation_result(r["action"], r)
        require(r["ok"], "operation failed")
    require(cut["rebuilt"] and cut["diagnostics"]["healthy"], "unhealthy cut")
    for listing, measurement, ids, offset in ((control, before, report["face_ids"], 0),
                                               (work, after, report["other_face_ids"], .1)):
        require(listing["document"]["document_id"] == measurement["document"]["document_id"]
                and listing["face_count"] == 10 and abs(measurement["metrics"]["volume_mm3"] - 168) < 1e-6,
                "wrong measured part")
        planes = {f["entity_id"]: f["surface_geometry"]["plane"] for f in listing["entities"]}
        for token, axis, value in zip(ids, (0, 0, 2), (-1 + offset, 1 + offset, 1)):
            require(abs(planes[token]["point_mm"][axis] - value) < 1e-6, "wrong protected plane")
    require(abs(diff["added_mm3"] - .6) < 1e-6 and abs(diff["removed_mm3"] - .6) < 1e-6
            and abs(diff["net_mm3"]) < 1e-6, "volume cancellation missing")
    require(report["pair_by_index"] and report["report_pairs"] and report["tolerance_mm"] == .005
            and report["status"] == "exceeded" and len(report["pairs"]) == 3, "unexpected scope")
    for pair, distance in zip(report["pairs"], (.1, .1, 0.)):
        require(pair["status"] == ("exceeded" if distance else "within"), "wrong pair verdict")
        for direction in ("forward", "reverse"):
            stats = pair[direction]
            require(stats["sample_count"] == 3 and abs(stats["max_mm"] - distance) < 1e-6
                    and abs(stats["rms_mm"] - distance) < 1e-6, "wrong shift")
    print("Verified 18 samples on an equal-volume slot shift, both walls moved and floor samples unchanged.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
