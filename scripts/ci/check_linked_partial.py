"""Replay two equal-count cylinder projections and both second-step locks."""
import math
from pathlib import Path
import sys

from check_linked_motion import anchored_bounds
from check_linked_reopen import unique
from check_width_series import PART, digest, read, read_run, require
from swcli.hosts.drawing_visibility import DrawingVisibilityChanged, visible_edge_indices


def arcs(frame):
    """Decode only the two planar circle/arc records observed on this fixture."""
    data = frame["poly"]
    require(frame["lines"] == 2 and all(type(x) in (int, float) and math.isfinite(x)
                                        for x in data), "polyline payload")
    result = []
    for _ in range(2):
        require(len(data) >= 21 and data[:2] == [1, 12] and data[11:13] == [0, 0]
                and abs(data[13]) == 1, "expected planar circular arc")
        count = int(data[20])
        end = 21 + count * 3
        require(3 <= count == data[20] and end <= len(data), "point count")
        center, start, finish = data[2:5], data[5:8], data[8:11]
        points = [data[i:i+3] for i in range(21, end, 3)]
        require(math.dist(start, points[0]) < 1e-9 and math.dist(finish, points[-1]) < 1e-9
                and all(abs(math.dist(p, center) - .004) < 1e-9 and abs(p[2]-center[2]) < 1e-9
                        for p in points), "circle geometry")
        result.append((center, start, finish, points))
        data = data[end:]
    require(not data, "extra projections")
    return sorted(result, key=lambda arc: arc[0][2])


def projection(frame, overlap):
    rear, front = arcs(frame)
    spacing = .006 if overlap else .022
    delta = [a-b for a, b in zip(front[0], rear[0])]
    require(math.dist(delta, [spacing, 0, .030]) < 1e-9
            and math.dist(front[1], front[2]) < 1e-9, "front circle or separation")
    if overlap:
        # Both clipped ends must intersect both 4 mm circles in projection.
        half = math.sqrt(.004**2 - (.006 / 2)**2)
        ends = sorted(rear[1:3], key=lambda p: p[1])
        for point, dy in zip(ends, (-half, half)):
            require(math.dist(point[:2], [rear[0][0]+.003, rear[0][1]+dy]) < 1e-9,
                    "wrong arc intersection")
        require(all(math.dist(p[:2], front[0][:2]) >= .004-1e-9 for p in rear[3]),
                "back arc enters occluder")
    else:
        require(math.dist(rear[1], rear[2]) < 1e-9, "rear circle clipped")
    return [p for arc in (rear, front) for p in arc[:3]]


def check_drawing(directory):
    _, files = read_run(directory / "projectocclusion01.zip", "project")
    names = [x["name"] for x in read(files, "baseline-instances")["models"]]
    groups = read(files, "edge-map")
    expected = [(g["name"], edge["owner"]) for g in groups for edge in g["edges"]]
    require(len(set(names)) == 2 and sorted(n for _, n in expected) == sorted(names),
            "two original edges")
    baseline = projection(read(files, "apart-pose"), False)
    clipped = projection(read(files, "partial-pose"), True)
    for label, reference in (("flipped", clipped), ("restored", baseline)):
        current = projection(read(files, label+"-pose"), label == "flipped")
        require(all(math.dist(a, b) < 1e-9 for a, b in zip(reference, current)), "projection drift")
    for label in ("partial", "restored"):
        visible_edge_indices(expected, read(files, label)["proof"], names)
    rows = read(files, "flipped")["proof"]
    free = read(files, "flipped-pose")["free"]
    require(type(free) is int and free in (0, 1), "moving component")
    for label, sign, z in (("partial", 1, .025), ("flipped", -1, .035)):
        frame = read(files, label+"-pose")
        require(frame["free"] == free and math.dist(frame["matrices"][free],
                [1, 0, 0, 0, sign, 0, 0, 0, sign, .006, 0, z, 1, 0, 0, 0]) < 1e-9,
                "wrong moving end")
    require(len(rows) == 2, "incomplete flip")
    for row, (name, owner) in zip(rows, expected):
        require(row["name"] == name and row["owner"] == owner and row["components"] == names
                and row["groups"] == rows[0]["groups"] and "error" not in row
                and names[unique(row["component"], 2)] == owner, "flip ownership")
        unique([row["reverse"]], 1)
    i, = [j for j, (_, owner) in enumerate(expected) if owner == names[free]]
    other = rows[1-i]
    require(other["groups"][unique(other["visible"], 2)] == other["name"], "rear edge changed")
    require(rows[i]["visible"] == [[0, 0], [0, 0]]
            and len(rows[i]["groups"]) == 2, "missing same-count replacement")
    try:
        visible_edge_indices(expected, rows, names)
    except DrawingVisibilityChanged:
        return
    raise ValueError("old end edge reused after flip")


def check_calls(calls, role, pid, written):
    require(len(calls) >= 2 and calls[0]["phase"] == "begin" and calls[-1]["phase"] == "end"
            and calls[0]["call"] == calls[-1]["call"] == "dimension.set"
            and all(x["request_id"] == role and x["worker_pid"] == pid
                    and x["operation"] == "dimension.set" for x in calls), "unbound trace")
    for name in ("Dimension.SetSystemValue3", "EditRebuild3"):
        subset = [x for x in calls if x["call"] == name]
        require([x["phase"] for x in subset] == (["begin", "end"] if written else [])
                and (not written or subset[0]["sequence"] == subset[1]["sequence"]), name)


def check_lock(directory, case, first, second):
    events, files = read_run(directory / ("linkedguard"+case+"01.zip"), "linkedguard")
    require(digest(files[PART]) == "5901d089be9d5248335072366b144816fb9cb8832a104310134dbc2031924073",
            "unexpected input")
    plan = read(files, "good", "dimension.discover-rectangle")
    applied, refused = (read(files, role, "dimension.set") for role in (first, second))
    current = read(files, "inspect", "dimension.inspect")
    require(plan["ok"] and plan["preflight"] == dict(target_width_mm=12, target_height_mm=9,
                                                     solver_verified=False), "plan")
    for role, receipt in ((first, applied), (second, refused), (second, current)):
        require(receipt["document"]["document_id"] == plan["document"]["document_id"]
                and receipt["sketch_id"] == plan["sketch_id"]
                and receipt["dimension"]["dimension_id"] == plan["dimensions"][role]["dimension_id"]
                and receipt["session_id"] == plan["session_id"], "different target")
    for role, result in ((first, applied), (second, refused)):
        require(result["value_mm"] == plan["preflight"]["target_" + role + "_mm"],
                "unplanned target")
    require(applied["ok"] and applied["before"]["observation"]["before"]["update_stamp"]
            == plan["document"]["update_stamp"] and events[2]["role"] == first
            and events[4]["role"] == second and events[3]["lock"] == 1
            and events[2]["after"] == events[3]["locked"] == events[4]["after"], "lock timing")
    stamp = applied["document"]["update_stamp"]
    require(stamp == events[3]["locked"][0] == refused["document"]["update_stamp"]
            == current["document"]["update_stamp"] and not refused["ok"]
            and refused["error"]["type"] == "DimensionNotDriving"
            and not refused.get("modification_may_have_happened")
            and not plan["dimensions"][second]["read_only"]
            and refused["before"]["dimension"]["read_only"] and current["ok"]
            and current["dimension"]["read_only"], "second write not blocked")
    size = (12, 8) if first == "width" else (11, 9)
    bounds = anchored_bounds(*size, "right", "bottom")
    for actual in (applied["geometry_verification"]["actual"], refused["before"]["geometry_verification"],
                   current["geometry_verification"]):
        require(math.dist(actual["bounds_mm"], bounds) < 1e-6, "partial geometry")
    for role in (first, second):
        check_calls(read(files, role+"-calls"), role, events[0]["pid"], role == first)


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    check_drawing(folder)
    check_lock(folder, "lock", "width", "height")
    check_lock(folder, "reverse", "height", "width")
    print("Verified partial occlusion, equal-count edge replacement and both edit orders.")
