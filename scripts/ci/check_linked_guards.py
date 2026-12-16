"""Replay visibility changes and paired preflight on existing private fixtures."""
from math import dist
from pathlib import Path
import sys

from check_linked_motion import anchored_bounds
from check_linked_reopen import unique, verify_edges
from check_width_series import PART, digest, read, read_run, require
from swcli.hosts.drawing_visibility import DrawingVisibilityChanged, visible_edge_indices


def changed(expected, proof, names):
    try:
        visible_edge_indices(expected, proof, names)
    except DrawingVisibilityChanged:
        return
    raise ValueError("stale visible edge set accepted")


def check_visibility(directory):
    _, files = read_run(directory / "projectvisibility01.zip", "project")
    groups = read(files, "edge-map")
    reduced, restored = (read(files, name) for name in ("reduced", "restored"))
    expected = [(g["name"], e["owner"]) for g in groups for e in g["edges"]]
    names = [item["name"] for item in read(files, "baseline-instances")["models"]]
    hidden = reduced["hidden"]
    require(hidden == restored["hidden"] and hidden in names and reduced["state"] == 0
            and restored["state"] == 1, "component visibility")
    rows = reduced["proof"]
    require(len(rows) == 3, "partial observations")
    changed(expected, rows, names)
    survivors = []
    for i, (row, (name, owner)) in enumerate(zip(rows, expected)):
        require(row["name"] == name and row["owner"] == owner and "error" not in row
                and row["groups"] == rows[0]["groups"] and sorted(row["components"]) == sorted(names)
                and row["components"][unique(row["component"], 2)] == owner, "owner changed")
        unique([row["reverse"]], 1)
        if owner == hidden:
            require(row["visible"] == [[0, 0]] and all(type(x) is int for x in row["visible"][0]),
                    "hidden edge still visible or unknown")
        else:
            survivors.append(i)
    i, = survivors
    require(visible_edge_indices([expected[i]], [rows[i]], names) == (0,), "remaining edge")
    changed([expected[i]], [restored["proof"][i]], names)
    verify_edges(groups, restored["proof"], names)


def check_parameters(directory):
    baseline = [161, False, [-6.000000000000002, 5.000000000000001, -3.0, 5.0]]
    refusal = dict(type="InvalidArgument",
                   message="height: a bound width/height needs a positive, resolvable value_mm")
    events, files = read_run(directory / "linkedguard01.zip", "linkedguard",
                             expected_errors={2: dict(start=baseline, after=baseline, error=refusal)})
    require(digest(files[PART]) == "5901d089be9d5248335072366b144816fb9cb8832a104310134dbc2031924073",
            "unexpected part")
    bad, good = (read(files, key, "dimension.discover-rectangle") for key in ("bad", "good"))
    start = events[2]["start"]
    require(start == events[2]["after"] and start[1] is False and not bad["ok"]
            and bad["error"]["type"] == "InvalidArgument" and "height" in bad["error"]["message"]
            and "preflight" not in bad and bad["document"] == good["document"]
            and bad["sketch_id"] == good["sketch_id"] and start[0] == good["document"]["update_stamp"]
            and bad["observation"]["unchanged"] and set(bad["dimensions"]) == {"width", "height"}
            and all("dimension_id" not in d for d in bad["dimensions"].values()), "partial plan")
    require(good["ok"] and good["preflight"] == dict(target_width_mm=12, target_height_mm=9,
                                                     solver_verified=False), "pair not checked")
    stamp = start[0]
    for role, anchor, w, h in (("width", "right", 12, 8), ("height", "bottom", 12, 9)):
        edit = read(files, role, "dimension.set")
        require(edit["ok"] and edit[role + "_anchor"] == anchor
                and edit["sketch_id"] == good["sketch_id"] and edit["session_id"] == good["session_id"]
                and edit["document"]["document_id"] == good["document"]["document_id"]
                and edit["dimension"]["dimension_id"] == good["dimensions"][role]["dimension_id"]
                and edit["before"]["observation"]["before"]["update_stamp"] == stamp
                and edit["value_mm"] == good["preflight"]["target_" + role + "_mm"]
                and dist(edit["geometry_verification"]["actual"]["bounds_mm"],
                         anchored_bounds(w, h, "right", "bottom")) < 1e-6, "wrong edit or stale stamp")
        stamp = edit["document"]["update_stamp"]


if __name__ == "__main__":
    check_visibility(Path(sys.argv[1]))
    check_parameters(Path(sys.argv[1]))
    print("visibility 3/1/3 and rectangle preflight verified")
