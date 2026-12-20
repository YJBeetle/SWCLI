"""Replay temporary box and four-hole plate measurements without starting CAD."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result

PLATE = "651082adff8877540f6927f251d431b651dcc2406fdf6135ceb6f4193365d19d"
MOVED = "02a3ec9e50362513cf2692255a5026ce6b23ce29ffb15039bd89022c36fa4946"


def read(folder, name, digest):
    _, events = records(folder, name, digest, 0)
    require({"business": True} in events and events[-1] == {"complete": True}, "incomplete run")
    for event in events:
        if "opened" in event:
            mode = event["opened"]["open_mode"]
            require(mode["actual_read_only"] and mode["actual"] == "resolved"
                    and not mode["view_only"], "unexpected open mode")
    return events


def verify(folder):
    box = read(folder, "tempsolid01", "155c2bd617b58058e0ec9c155b5ce3dd45e4c3f2e87b46fbc7d2d0792a724ff7")
    require(dict(closed=PLATE, source=PLATE) in box
            and dict(stamp=299, final=299, dirty=False) in box, "box fixture changed")
    for z, expected in ((0, 180), (1, 120), (3, 0), (4, 0)):
        hit, = [e for e in box if e.get("z") == z and "hit" in e]
        mass, = [e for e in box if e.get("z") == z and "parts" in e]
        require(hit["hit"] is bool(expected) and mass["temp"] == [True]*int(bool(expected)),
                "wrong interference response")
        if expected:
            part, = mass["parts"]
            require(math.dist(part, [0, 0, (3+z)/2, expected]) < 1e-7, "box intersection")
        else:
            require(not mass["parts"], "unexpected box intersection")

    events = read(folder, "volumes01", "576153789863b92de9a2e81bae9fb8dffcc95856e4139d7cbd2514138721e29f")
    names = ["fixed.SLDPRT", "control.SLDPRT", "moved.SLDPRT"]
    require([e["opened"]["document"]["title"] for e in events if "opened" in e] == names, "open set")
    for title, stamp, digest in zip(names, (299, 299, 271), (PLATE, PLATE, MOVED)):
        require(dict(title=title, stamp=stamp, final=stamp, dirty=False) in events
                and dict(title=title, closed=digest, source=digest) in events, "fixture changed")

    # Disk area minus the shared circular lens, radius 2 mm, center separation d.
    def crescent(d):
        return 4*math.pi - 8*math.acos(d/4) + d/2*math.sqrt(16-d*d)

    shifted = 2*10*(crescent(math.sqrt(2)) + crescent(math.sqrt(5)))
    area = 400 - (12.5 + 16)*math.pi
    total = area*10 + 180
    rows = [e["response"] for e in events if "response" in e]
    require(len(rows) == 6, "missing comparisons")
    ids = {}
    for r, (a, b, z) in zip(rows, [(0, 1, dz) for dz in (0, 1, 10, 11)] + [(0, 2, 0), (2, 0, 0)]):
        validate_operation_result("entity.volume-diff", r)
        doc = r["document"]
        require(r["ok"] and doc["title"] == names[a] and not doc["modified"]
                and doc["update_stamp"] == (271 if a == 2 else 299)
                and r["other_update_stamp"] == (271 if b == 2 else 299)
                and r["translation_mm"] == [0, 0, z], "incorrect frame")
        for index, token in ((a, doc["document_id"]), (b, r["other_document_id"])):
            require(ids.setdefault(index, token) == token, "changed binding")
        overlap = total-shifted if 2 in (a, b) else area*max(10-z, 0) + 60*max(3-z, 0)
        require(abs(r["net_mm3"]) < 1e-6 and abs(r["intersection_mm3"]-overlap) < 1e-5
                and all(abs(r[k]-(total-overlap)) < 1e-5 for k in ("added_mm3", "removed_mm3")),
                "incorrect material difference")
        pieces = r["intersections"]
        require(len(pieces) == (2 if z < 3 else 0), "incorrect intersection count")
        if pieces:
            small = min(pieces, key=lambda p: p["volume_mm3"])
            require(math.dist(small["centroid_mm"], [0, 0, (3+z)/2]) < 1e-7
                    and abs(small["volume_mm3"]-60*(3-z)) < 1e-7, "box partition mismatch")
    require(len(set(ids.values())) == 3, "duplicate document")
    print("Verified 4 box controls and 6 part comparisons including volume-neutral hole moves.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
