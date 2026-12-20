"""Verify sequential re-centering, not a native symmetry constraint."""
import math
from pathlib import Path
import sys

from check_circle_relations import body_geometry
from check_hole_pitch import bindings, inspect_grid
from check_parametric_diagnostics import records, require


def sequence(events):
    steps = [(e["label"], e["target"], e["status"]) for e in events if "label" in e]
    require(steps == [("width", 9, 0), ("center_x", 35, 0), ("height", 6, 0),
                      ("center_y", 35, 0), ("diameter", 4, 0)], "unexpected writes")
    frames = [e for e in events if "names" in e]
    expected = [(34, 34, 11, 8), (34, 34, 9, 8), (35, 34, 9, 8),
                (35, 34, 9, 6), (35, 35, 9, 6), (35, 35, 9, 6)]
    require(len(frames) == len(expected) and len({e["stamp"] for e in frames}) == 6, "missing rebuild")
    for i, (frame, (x, y, w, h)) in enumerate(zip(frames, expected)):
        points = [(x, y), (x, y+h), (x+w, y), (x+w, y+h)]
        require(frame["names"] == frames[0]["names"] and len(frame["positions"]) == 4
                and all(math.dist(p, q) < 1e-6 for p, q in zip(frame["positions"], points))
                and len(frame["diameters"]) == 4
                and all(abs(d - (4 if i == 5 else 3.5)) < 1e-6 for d in frame["diameters"]),
                "unexpected frame " + str(i))
    return frames[-1]["names"]


def verify(folder):
    writer, w = records(folder, "sympitch01",
        "73b88d327a97522a5e5d4e4e488d8741230e86818fd6feaf9c7aac22a9f7369a", 0)
    reader, r = records(folder, "symread01", "80fe8106b68cd815b7b8794dfd52a6d7935b8055b67e7e2cb21fbdb124d3d347", 0)
    source = "0dafad58e8d60ff2cfbf4aa0bb95a0c05043654d9a33d15c806af6c444a40500"
    saved = "13f80aeb94e7c244ebf217d8e58b9ec01693f7ebc442b96bf8efd836b4b48a95"
    require(writer != reader and dict(closed=saved, source=source) in w
            and dict(closed=saved, source=saved) in r and all({"business": True} in events
            and events[-1] == {"complete": True} for events in (w, r)), "file or process mismatch")
    drivers = sequence(w)
    body_geometry(w, 2, 4000 - 285 * math.pi, xs=(35, 44), ys=(35, 41))
    save, = [e["saved"] for e in w if "saved" in e]
    require(save["api_saved"] and not save["document_after"]["modified"]
            and save["save_errors"] == save["save_warnings"] == 0, "save failed")
    mode, = [e["opened"]["open_mode"] for e in r if "opened" in e]
    require(mode["actual_read_only"] and not mode["view_only"] and mode["actual"] == "resolved"
            and dict(stamp=293, final=293, dirty=False) in r, "reader state changed")
    params = inspect_grid(r, 9, 6, anchor=(35, 35), diameter=4)
    bindings(r, params, 9, 6, anchor=(35, 35))
    require({p["kind"]: p["native_name"] for p in params} == drivers, "dimension names changed")
    print("Verified re-centering after each axis, diameter change and independent reopen.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
