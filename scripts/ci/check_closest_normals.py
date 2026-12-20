"""Replay selected loft faces and separate known-direction checks on a plate."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


def read(folder, name, archive, model, stamp):
    pid, events = records(folder, name, archive, 0)
    mode, = [e["opened"]["open_mode"] for e in events if "opened" in e]
    require(mode["actual"] == "resolved" and mode["actual_read_only"] and not mode["view_only"]
            and dict(stamp=stamp, final=stamp, dirty=False) in events
            and dict(closed=model, source=model) in events and {"business": True} in events
            and events[-1] == {"complete": True}, "unexpected document state")
    responses = [e["response"] for e in events if "response" in e]
    for result in responses:
        validate_operation_result(result["action"], result)
        require(result["ok"] and result["document"]["update_stamp"] == stamp
                and not result["document"]["modified"], "inconsistent read")
    return pid, responses


def verify(folder):
    loft_pid, responses = read(folder, "norm01",
        "2ce2e1a5bb2a385b0e318349838e886d8fc58a514349eb7e4617f32d66cef174",
        "2cf089d092cbcfb68aa6362f49ade83df4dc5ebe11a158d8496656d0a72766b6", 225)
    full, listing, selected, single, offsets = responses
    ids = [f["entity_id"] for f in listing["entities"] if f["surface_kind"] == "unclassified"]
    require(len(ids) == 20 and listing["face_count"] == 23 and "candidates" not in full, "wrong model")
    for result, expected in ((selected, ids), (single, ids[:1]), (offsets, ids[:1])):
        require([c["face_id"] for c in result["candidates"]] == expected, "wrong candidate IDs")
    for result in (full, selected):
        rows = result["samples"]
        require(len(rows) == len({r["face_index"] for r in rows}) == 20, "wrong instance count")
        for i, row in enumerate(rows):
            angle = i * math.pi / 10
            target = [3.2 * math.cos(angle), 15., 3.2 * math.sin(angle)]
            require(math.dist(row["input_mm"], target) < 1e-8 and row["distance_mm"] < .01
                    and "outward_normal" in row and row["tied_faces"] == 1, "wrong section")
    rows = single["samples"]
    require([r["input_mm"] for r in rows] == [r["input_mm"] for r in full["samples"]]
            and sum(r["distance_mm"] < .01 for r in rows) == 1
            and abs(max(r["distance_mm"] for r in rows) - 6) < 1e-6, "unexpected single-face distances")
    original = min(rows, key=lambda r: r["distance_mm"])
    positive, negative = offsets["samples"]
    for row, delta in ((positive, .01), (negative, -.01)):
        require(abs(row["normal_projection_mm"] - delta) < 1e-5
                and math.dist(row["point_mm"], original["point_mm"]) < 1e-5, "wrong projection")

    plate_pid, (plate,) = read(folder, "normgrid01",
        "2a5f9159c6f403d0ca683ad11ffc5f36fe396649a8fb6af55cced66d8877e3cd",
        "651082adff8877540f6927f251d431b651dcc2406fdf6135ceb6f4193365d19d", 299)
    rows = plate["samples"]
    require(plate_pid != loft_pid and [r["tied_faces"] for r in rows] == [1, 1, 1, 1, 1, 3, 2],
            "unexpected ties")
    for row, normal in zip(rows, [[-1, 0, 0]]*2 + [[0, 0, 1]]*2 + [[0, 0, -1]]):
        require(math.dist(row["outward_normal"], normal) < 1e-7, "wrong analytic normal")
    for row, expected in zip(rows, [1, -.25, 1, -1, 1, 2, 1]):
        require(abs(row["normal_projection_mm"] - expected) < 1e-6, "wrong signed projection")
    print("Verified loft selection, signed projections, plane/cylinder normals and boundary ties.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
