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
    rotated = read(folder, "volrot01", "d496d62b060b6ab728cb798c3b7a89531e56ad38a5bbd59335d62808d9e34115")
    diagonal = read(folder, "diagonal01", "aa0d4bdec042d1cc5d0b36f39578898bcc586f73d15024c3f6107df1a9a63559")
    for group in (rotated, diagonal):
        for name in names[:2]:
            require(dict(title=name, stamp=299, final=299, dirty=False) in group
                    and dict(title=name, closed=PLATE, source=PLATE) in group, "rotated source changed")
    cases = [
        ([0, 0, 1], 90, [0, 0, 0], [0, 0, 0], 108, [0, 0, 1.5]),
        ([0, 0, 1], 90, [1, 2, 0], [1, 0, 0], 72, [3, 0, 1.5]),
        ([1, 0, 0], 90, [0, 0, 0], [0, 0, 0], 90, [0, -1.5, 1.5]),
        ([0, 1, 0], -90, [0, 0, 0], [0, 0, 0], 54, [-1.5, 0, 1.5]),
        ([1, 0, 0], -90, [0, 0, 0], [0, 0, 0], 90, [0, 1.5, 1.5]),
        ([1/math.sqrt(3)]*3, 120, [0, 0, 0], [0, 0, 0], 54, [1.5, 0, 1.5]),
        ([1/math.sqrt(3)]*3, -120, [0, 0, 0], [0, 0, 0], 54, [0, 1.5, 1.5]),
    ]
    results = [e["response"] for e in rotated + diagonal if "response" in e]
    require(len(results) == len(cases), "missing rotations")
    for r, (axis, angle, pivot, delta, volume, center) in zip(results, cases):
        validate_operation_result("entity.volume-diff", r)
        piece, = r["intersections"]
        require(r["ok"] and r["rotation_axis"] == axis and r["angle_deg"] == angle
                and r["pivot_mm"] == pivot and r["translation_mm"] == delta
                and abs(r["intersection_mm3"] - volume) < 1e-6
                and math.dist(piece["centroid_mm"], center) < 1e-6, "incorrect rotated intersection")
    negative = read(folder, "voloverlap01", "7a287095864aeaa864a11a99ce32bcec1efc66962c4366011932315675ac5a6a")
    before, = [e["before"] for e in negative if "before" in e]
    require(before["dirty"] and before["stamp"] == 301 and len(before["boxes"]) == 3
            and before["boxes"][:2] == [[-.005, -.003, 0, .005, .003, .003],
                                        [-.005, -.003, .001, .005, .003, .004]]
            and [e["after"] for e in negative if "after" in e] == [before, before],
            "overlapping fixture was not preserved")
    refusals = [e["response"] for e in negative if "response" in e]
    require(len(refusals) == 2, "both operand orders required")
    for r, title in zip(refusals, ["reference.SLDPRT", "overlap.SLDPRT"]):
        validate_operation_result("entity.volume-diff", r)
        require(not r["ok"] and r["document"]["title"] == title
                and r["error"]["message"] == "overlapping bodies within a part would double count volume"
                and dict(title=title, closed=PLATE, source=PLATE) in negative, "unsafe overlap result")
    loft = read(folder, "loftmass01", "0fd529be81b18de4171c94ffd898a4fe03b39cd103b48b27492dab8ab155a545")
    source = "2cf089d092cbcfb68aa6362f49ade83df4dc5ebe11a158d8496656d0a72766b6"
    require(dict(stamp=225, final=225, dirty=False) in loft and dict(closed=source, source=source) in loft,
            "loft source changed")
    original, = [e["original"] for e in loft if "original" in e]
    copies, = [e for e in loft if "first" in e]
    observation, = [e for e in loft if "parts" in e]
    for body in (copies["first"], copies["second"], observation["after"]):
        require(abs(body["volume_mm3"] - original["volume_mm3"]) < 1e-8
                and math.dist(body["centroid_mm"], original["centroid_mm"]) < 1e-8, "copy mismatch")
    piece, = observation["parts"]
    excess = piece["volume_mm3"] - original["volume_mm3"]
    require(abs(excess - 0.08558585) < 1e-8 and abs(excess - observation["excess"]) < 1e-9,
            "unexpected loft intersection control")
    from swcli.volume_diff import totals
    try:
        totals([copies["first"]], [copies["second"]], [dict(piece, body_index=0, other_body_index=0)])
    except ValueError as exc:
        require(str(exc) == "intersection larger than its source solid", "wrong refusal")
    else:
        raise ValueError("accepted an oversized loft intersection")
    print("Verified 4 box controls, 6 volume comparisons, 7 rotations, 2 overlap refusals and loft control.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
