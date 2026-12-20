"""Replay private diameter linkage and public read-only observations separately."""

import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result

SOURCE = "f92497aa6a533822907e73e9b715c00af1d2d8337ea5eda8623436e07416e3fa"
SAVED = "02a3ec9e50362513cf2692255a5026ce6b23ce29ffb15039bd89022c36fa4946"


def body_geometry(events, radius, volume, *, xs=(34, 46), ys=(34, 42)):
    values, = [e["values"] for e in events if "values" in e]
    surfaces, = [e["cylinders"] for e in events if "cylinders" in e]
    require(len(values) == 2 and values[0] == [6, 180] and values[1][0] == 12
            and abs(values[1][1] - volume) < 1e-4 and len(surfaces) == 5,
            "unexpected linked body volume")
    for x in xs:
        for y in ys:
            require(sum(math.dist((x, y), (p[0]*1000, p[1]*1000)) < 1e-6 and abs(abs(p[5])-1) < 1e-9
                        and abs(p[6]*1000-radius) < 1e-6 and abs(area-20*radius*math.pi) < 1e-5
                        for p, area in surfaces) == 1, "incorrect through cylinder")


def geometry(events):
    body_geometry(events, 2, 4000 - 285 * math.pi)
    dim, = [e["dimension"] for e in events if "dimension" in e]
    require(dim["value"] == 4 and dim["driven_state"] == 2 and not dim["read_only"], "lost driver")
    last = [e for e in events if "counts" in e][-1]
    require(last["counts"] == [4, 0, 0, 0] and not any(r["suppressed"] for r in last["edges"]),
            "unexpected native relations")


def verify(folder):
    writer, w = records(folder, "equalholes01",
        "50b13e2eecf4d3af7bc8f414e46eb0e0974a6ba68dd5cba557ddaf160bb8430b", 0)
    reader, r = records(folder, "equalread01",
        "642984c1607ec8b37321cf7d002163c8cb111c6622d941fa83271207295ad361", 0)
    inspector, checks = records(folder, "eqinspect01",
        "2b873e07b278765eddc6282e0fe351faa129216bddf0c8c434c515e599225be2", 0)
    require(len({writer, reader, inspector}) == 3 and all(
        {"business": True} in events and events[-1] == {"complete": True} for events in (w, r, checks)),
        "incomplete independent processes")
    require(dict(closed=SAVED, source=SOURCE) in w and dict(closed=SAVED, source=SAVED) in r,
            "wrong saved file")
    require([e["counts"] for e in w if "counts" in e] == [[n, 0, 0, 0] for n in range(5)]
            and [e["index"] for e in w if e.get("returned")] == [1, 2, 3], "wrong relation sequence")
    initial, = [e["initial"] for e in w if "initial" in e]
    save, = [e["saved"] for e in w if "saved" in e]
    require(math.isclose(initial["value"], 3) and initial["driven_state"] == 2
            and dict(pref=True) in w and dict(restored=True) in w and dict(status=0) in w
            and dict(rebuilt=True) in w and save["api_saved"] and not save["document_after"]["modified"]
            and save["save_errors"] == save["save_warnings"] == 0, "driver, prompt or save failure")
    for events in (w, r):
        geometry(events)
    for events, keys in ((r, [SAVED]), (checks, [SOURCE, SAVED])):
        modes = [e["opened"]["open_mode"] for e in events if "opened" in e]
        require(len(modes) == len(keys) and all(mode["actual_read_only"] and not mode["view_only"]
                and mode["actual"] == "resolved" for mode in modes), "not resolved read-only")
        for key in keys:
            stamp = 267 if key == SOURCE else 271
            require(dict(closed=key, source=key) in events and dict(stamp=stamp, final=stamp, dirty=False)
                    in events, "inspection changed the file")
    plain, linked = [e["raw"] for e in checks if "raw" in e]
    for result in (plain, linked):
        validate_operation_result("sketch.inspect", result)
        require(result["ok"], "public read failed")
    require(plain["circle_relations"] == [], "coincident radii inferred as equal constraints")
    relations = linked["circle_relations"]
    driver, = [e for e in relations if e["kind"] == "diameter"]
    circles = {row["references"]["segment"] for row in linked["segments"]
               if row["geometry"].get("complete_circle")}
    pairs = {frozenset((e["first"], e["second"])) for e in relations if e["kind"] == "equal_radius"}
    require(len(circles) == 4 and driver["diameter_mm"] == 4 and driver["driven_state"] == 2
            and pairs == {frozenset((driver["segment"], c)) for c in circles - {driver["segment"]}},
            "not all circles linked to the driver")
    print("Private linkage, independent reopen and public relation inspection verified.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
