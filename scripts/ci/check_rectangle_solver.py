"""Replay equal-side and fixed-corner conflicts without opening private models."""
from collections import Counter
from math import dist
from pathlib import Path
import sys

from check_width_series import PART, digest, read, read_run, require


def check_state(before, current, width, fixed_point):
    require(before["status"] == 3 and before["counts"] == [9, 0, 0, 0]
            and current["status"] == 4 and current["counts"][:2] == [10, 0]
            and current["counts"][2] > 0 and current["counts"][3] == 0, "solver status")
    require(before["equations"] == current["equations"] == 0
            and before["preferences"] == current["preferences"]
            and before["controls"] == current["controls"], "control change")
    for role, value in (("width", width), ("height", 8)):
        control = current["controls"][role]
        require(control["kind"] == role and control["driven_state"] == 2
                and control["read_only"] is False and abs(control["value"] - value) < 1e-6,
                "expected two driving dimensions")
    require(all(dist(s["bounds"], [5-width, -3, 5, 5]) < 1e-6 for s in (before, current)),
            "geometry moved")
    kind = 17 if fixed_point else 14
    require(len(before["relations"]) == 9
            and Counter(current["relations"]) == Counter([*before["relations"], kind]),
            "unexpected relation delta")
    if fixed_point:
        original, = before["fixed"]
        added = dict(types=[2], ids=[fixed_point])
        require(original != added and len(current["fixed"]) == 2
                and original in current["fixed"] and added in current["fixed"], "wrong fixed point")
    else:
        equal, = current["equal"]
        require(not before["equal"] and equal["types"] == [3, 3]
                and len(set(map(tuple, before["edges"]))) == 2
                and sorted(equal["ids"]) == sorted(current["edges"]) == sorted(before["edges"]),
                "wrong equal sides")


def check_refusal(events, files, closed, plan):
    for label, op in (("pair", "dimension.discover-rectangle"), ("second", "dimension.set")):
        result = read(files, label, op)
        require(result["ok"] is False and result["error"]["type"] == "DimensionVerificationFailed"
                and "GetConstrainedStatus=4" in result["error"]["message"]
                and not result.get("modification_may_have_happened")
                and result["document"]["document_id"] == plan["document"]["document_id"]
                and result["document"]["update_stamp"] == closed["stamp"]
                and result["sketch_id"] == plan["sketch_id"]
                and result["session_id"] == plan["session_id"], "unbound refusal")
        if label == "pair":
            require("preflight" not in result and set(result["dimensions"]) == {"width", "height"}
                    and all("dimension_id" not in d for d in result["dimensions"].values())
                    and result["observation"]["unchanged"], "partial plan")
        else:
            require(result["dimension"]["dimension_id"] == plan["dimensions"]["height"]["dimension_id"]
                    and result["before"]["constraint_status"] == 4 and result["value_mm"] == 9,
                    "wrong second edit")
        trace = read(files, label+"-trace")
        require(trace[0]["phase"] == "begin" and trace[-1]["phase"] == "end"
                and trace[0]["call"] == trace[-1]["call"] == op
                and all(x["request_id"] == label and x["worker_pid"] == events[0]["pid"]
                        and x["operation"] == op and x["call"] not in ("Dimension.SetSystemValue3", "EditRebuild3")
                        for x in trace), "unexpected write or wrong request")
    require(dict(read(files, "last"), stage="closed") == closed, "changed after refusal")


def check_duplicate(events, before, after, closed):
    original, = [e["original"] for e in events if "original" in e]
    restored, = [e["restored"] for e in events if "restored" in e]
    require(original == restored == {"10": True, "100": True}
            and before["preferences"] == [True, True, False, True]
            and [e["during"] for e in events if "during" in e] == [[False, True, False, True]],
            "unexpected dimension preferences")
    new, = [e["new"] for e in events if "new" in e]
    width = before["controls"]["width"]
    require(new["native_name"] and new["native_name"] not in
            {d["native_name"] for d in before["controls"].values()}
            and new == dict(width, native_name=new["native_name"], driven_state=1)
            and [e["closed_dimension"] for e in events if "closed_dimension" in e] == [new],
            "new dimension not independently driven")
    require(before["counts"] == [9, 0, 0, 0] and width["value"] == 11
            and before["controls"]["height"]["value"] == 8
            and all(d["driven_state"] == 2 for d in before["controls"].values()), "baseline")
    for state in (after, closed):
        require(state["status"] == before["status"] == 3 and state["counts"] == [10, 0, 1, 0]
                and Counter(state["relations"]) == Counter([*before["relations"], 1])
                and state["controls"] == before["controls"] and state["preferences"] == before["preferences"]
                and state["equations"] == before["equations"] == 0
                and dist(state["bounds"], before["bounds"]) < 1e-6, "duplicate changed profile")


def check_recovery(events, files, before, plan):
    require([e["deleted"] for e in events if "deleted" in e] == [True], "missing deletion")
    for label in ("recovered", "closed", "last"):
        state = read(files, label)
        height = 9 if label == "last" else 8
        require(state["status"] == 3 and state["counts"] == before["counts"] and not state["equal"]
                and Counter(state["relations"]) == Counter(before["relations"])
                and state["preferences"] == before["preferences"] and state["equations"] == 0
                and state["controls"] == dict(before["controls"], height=dict(before["controls"]["height"], value=height))
                and dist(state["bounds"], [-3, -3, 5, height-3]) < 1e-6, label)
    fresh = read(files, "fresh", "dimension.discover-rectangle")
    edit = read(files, "height", "dimension.set")
    require(fresh["ok"] and fresh["constraint_status"] == 3 and fresh["preflight"] == plan["preflight"]
            and edit["ok"] and edit["rebuilt"] and edit["constraint_status"] == 3
            and edit["before_value_mm"] == 8 and edit["value_mm"] == 9 and edit["height_anchor"] == "bottom"
            and edit["dimension"]["dimension_id"] == fresh["dimensions"]["height"]["dimension_id"]
            and edit["sketch_id"] == fresh["sketch_id"] == plan["sketch_id"]
            and edit["document"]["document_id"] == fresh["document"]["document_id"] == plan["document"]["document_id"],
            "unbound recovery edit")


def verify(folder, case, width, *, expected_hash="5901d089be9d5248335072366b144816fb9cb8832a104310134dbc2031924073"):
    events, files = read_run(folder / f"linkedguard{case}01.zip", "linkedguard")
    require(digest(files[PART]) == expected_hash
            and [e["returned"] for e in events if "returned" in e] == [True], "fixture")
    plan = read(files, "good", "dimension.discover-rectangle")
    require(plan["ok"] and plan["constraint_status"] == 3, "initial pair")
    if case not in ("geometric", "duplicate", "dupsave"):
        edit = read(files, "width", "dimension.set")
        require(edit["ok"] and edit["value_mm"] == width and edit["width_anchor"] == "right"
                and edit["dimension"]["dimension_id"] == plan["dimensions"]["width"]["dimension_id"],
                "first edit")
    point = None
    if case == "fixed":
        point, = [e["fix"] for e in events if "fix" in e]
    before, after = read(files, "before"), read(files, "after")
    if case in ("duplicate", "dupsave"):
        check_duplicate(events, before, after, read(files, "closed"))
        return
    check_state(before, after, width, point)
    if case in ("restore", "seriespersist"):
        check_recovery(events, files, before, plan)
    require(before["stamp"] == after["stamp"], "unexpected stamp in sketch edit")
    if case in ("solve", "fixed"):
        closed = read(files, "closed")
        check_state(before, closed, width, point)
        check_refusal(events, files, closed, plan)


if __name__ == "__main__":
    for name, size in (("geometric", 11), ("square", 8), ("solve", 8), ("fixed", 12)):
        verify(Path(sys.argv[1]), name, size)
    print("Verified four overdefined sketches, unchanged driving states and two refusal pairs.")
    if len(sys.argv) == 3:
        verify(Path(sys.argv[2]), "duplicate", 11)
        verify(Path(sys.argv[2]), "restore", 8)
        print("Verified redundant driven dimension and recovery after deleting equal sides.")
