"""Replay the private anchored two-axis hole pitch experiment."""
import math
from pathlib import Path
import sys

from swcli.hole_pitch import pitch_frames

from check_circle_relations import body_geometry
from check_linked_diameter import SAVED as SOURCE
from check_parametric_diagnostics import records, require


def positions(events, expected):
    rows = [e for e in events if "positions" in e]
    require(len(rows) == len(expected), "missing pitch observation")
    for row, (dx, dy) in zip(rows, expected):
        target = [[x, y] for x in (34, 34 + dx) for y in (34, 34 + dy)]
        require(len(row["positions"]) == 4 and row["radius"] == 1.75
                and len(set(map(tuple, row["ids"]))) == 4 and row["ids"] == rows[0]["ids"]
                and all(math.dist(p, q) < 1e-6 for p, q in zip(row["positions"], target)),
                "anchor, circle identity or pitch changed unexpectedly")


def edits(events):
    rows, = [e["raw"]["segments"] for e in events if "raw" in e]
    frames = pitch_frames(rows, from_xy=(12, 8), to_xy=(10, 7))
    actual = [e["positions"] for e in events if "positions" in e][1:4]
    require(all(math.dist(p, q) < 1e-6 for frame, measured in zip(frames, actual)
                for p, q in zip(frame, measured)), "native path differs from plan")
    positions(events, [(12, 8), (12, 8), (10, 8), (10, 7), (10, 7)])
    require({"pref": True} in events and {"restored": True} in events
            and [e for e in events if "target" in e] == [dict(target=10, status=0), dict(target=7, status=0)]
            and {"rebuilt": True} in events, "prompt, setter or rebuild failed")


def inspect_grid(events, dx=10, dy=7, *, anchor=(34, 34), diameter=3.5):
    params, = [e["params"] for e in events if "params" in e]
    external, = [e["external"] for e in events if "external" in e]
    x, y = anchor
    expected = [(6, diameter), (11, x), (12, y), (11, dx), (12, dy)]
    require(len(params) == 5 and all(p["display_type"] == kind and abs(p["value"] - value) < 1e-6
            and p["configuration"] == "P0B" and p["driven_state"] == 2 and not p["read_only"]
            for p, (kind, value) in zip(params, expected)), "unexpected dimension")
    names = [p["native_name"] for p in params]
    require(len(set(names)) == 5 and sorted(external) == sorted(names[1:3]), "unexpected external link")
    graph = [e for e in events if "counts" in e][-1]
    require(graph["counts"] == [12, 0, 0, 2] and not any(e["suppressed"] for e in graph["edges"])
            and sorted(e["kind"] for e in graph["edges"]) == [1]*4 + [14]*3 + [15, 25, 25, 26, 26],
            "unexpected relations")
    ids = [e["ids"] for e in events if "ids" in e][-1]
    require(sorted(sorted(e["ends"]) for e in graph["edges"] if e["kind"] == 14)
            == sorted(sorted([ids[0], other]) for other in ids[1:]), "lost diameter linkage")
    diag, = [e["diag"]["diagnostics"] for e in events if "diag" in e]
    require(diag["healthy"] and not diag["truncated"] and not diag["issues"], "feature failure")
    volume = 4000 - (125 + 10 * diameter**2) * math.pi
    body_geometry(events, diameter / 2, volume, xs=(x, x+dx), ys=(y, y+dy))
    return params


def bindings(events, params, dx=10, dy=7, *, anchor=(34, 34)):
    ax, ay = anchor
    _, x, y, width, height = (p["native_name"] for p in params)
    origin, a, b, c, d = (0, 0), anchor, (ax, ay+dy), (ax+dx, ay), (ax+dx, ay+dy)
    expected = {(k, name, frozenset(pair)) for k, name, pair in (
        (25, None, (a, c)), (25, None, (b, d)), (26, None, (a, b)), (26, None, (c, d)),
        (1, x, (origin, a)), (1, y, (origin, a)), (1, width, (a, c)), (1, height, (a, b)))}
    keys = {}
    for event in events:
        if "refs" not in event:
            continue
        require(event["types"] == [2, 2] and len(event["refs"]) == 2, "wrong point types")
        pair = set()
        for point in event["refs"]:
            xy = tuple(round(v) for v in point["xy"])
            require(math.dist(xy, point["xy"]) < 1e-6
                    and point["parent"] == ([1, 0] if xy == origin else [0, 1]), "wrong point owner")
            key = (tuple(point["parent"]), tuple(point["id"]))
            require(keys.setdefault(xy, key) == key, "point ID changed")
            pair.add(xy)
        edge = (event["kind"], event["name"], frozenset(pair))
        require(edge in expected, "wrong or duplicate point relation")
        expected.remove(edge)
    require(not expected and len(set(keys.values())) == 5, "missing point evidence")


def verify(folder):
    _, first = records(folder, "pitch01",
        "99c6bbb901b819cfeb24551a981c27210aaf7492fb413c34ee06e6751e234ee8", 1)
    edits(first)
    require(first[-2].get("code") == 0 and "AssertionError" in first[-1]["error"]
            and [e["counts"] for e in first if "counts" in e][-1] == [12, 0, 0, 2]
            and dict(closed=SOURCE, source=SOURCE) in first and not any("saved" in e for e in first),
            "lost initial external reference refusal")
    writer, w = records(folder, "pitch02",
        "0ef2d6df7409c0c43c6de27f62fc49fc6f5f556ac675e9a1dbdd6f274131b94c", 0)
    reader, r = records(folder, "pitchread01",
        "2aaf42581bea590eff8c9b2855ef8348fa8bd5fa7b2492712072025f0233558b", 0)
    saved = "3bb222719890f47925cf300600c92bbb201327fcdab0ca0e990003c80915e4f7"
    require(writer != reader and dict(closed=saved, source=SOURCE) in w
            and dict(closed=saved, source=saved) in r and all({"business": True} in events
            and events[-1] == {"complete": True} for events in (w, r)), "file or process mismatch")
    save, = [e["saved"] for e in w if "saved" in e]
    require(save["api_saved"] and not save["document_after"]["modified"]
            and save["save_errors"] == save["save_warnings"] == 0, "save failed")
    mode, = [e["opened"]["open_mode"] for e in r if "opened" in e]
    require(mode["actual_read_only"] and not mode["view_only"] and mode["actual"] == "resolved"
            and dict(stamp=279, final=279, dirty=False) in r, "reader state changed")
    edits(w)
    positions(r, [(10, 7)])
    params = inspect_grid(r)
    require(inspect_grid(w) == params, "dimensions changed on reopen")
    bindings(r, params)
    print("Verified private two-axis pitch edits, external origin dimensions and independent reopen.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
