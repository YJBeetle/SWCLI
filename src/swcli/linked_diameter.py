"""Contract and geometric preflight for one group of equal profile circles."""

import math
import re
from itertools import combinations

from .polygon_geometry import _point_segment_distance

TOL = 1e-6


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def validate_input(values):
    ids = values["segment_ids"]
    require(isinstance(ids, list) and 2 <= len(ids) <= 16
            and all(isinstance(v, str) and re.fullmatch(r"se-[0-9a-f]{32}", v) for v in ids)
            and len(set(ids)) == len(ids), "expected 2-16 distinct circle segment IDs")
    require(values["mode"] in ("create", "set"), "expected create or set mode")
    for value in (values["from_mm"], values["diameter_mm"]):
        require(type(value) in (int, float) and 0.01 <= value <= 10000, "invalid diameter")
    require(abs(values["from_mm"] - values["diameter_mm"]) > TOL, "expected a diameter change")


def _spacing(points, diameter):
    require(all(math.dist(a, b) > diameter + 2*TOL for a, b in combinations(points, 2)),
            "circles touch or overlap")


def validate_receipt(result):
    require(result["attempted"] == result["may_have_changed"]
            and (result["attempted"] or not (result["added_pairs"] or result["setter_attempted"])),
            "inconsistent mutation flags")
    if not result["ok"]:
        return
    validate_input(result)
    count = len(result["segment_ids"])
    require(result["added_pairs"] == (count - 1 if result["mode"] == "create" else 0)
            and result["setter_attempted"] and result["rebuilt"] and not result["cleanup_errors"]
            and result["native_name"].strip() and result["configuration"].strip()
            and len(result["centers_mm"]) == len(result["diameters_mm"]) == count
            and all(abs(d - result["diameter_mm"]) <= TOL for d in result["diameters_mm"]),
            "unverified linked diameter")
    _spacing(result["centers_mm"], max(result["from_mm"], result["diameter_mm"]))


def center(geometry):
    p = geometry["center_mm"]
    return [p["x"], p["y"]]


def preflight(rows, values):
    """Bind the complete circle set and conservatively bound the swept annuli."""
    circles = {row["references"]["segment"]: row["geometry"] for row in rows
               if row["geometry"].get("complete_circle")}
    require(set(circles) == set(values["segment_ids"]), "stale or incomplete circle selection")
    require(all(abs(g["radius_mm"]*2 - values["from_mm"]) <= TOL for g in circles.values()),
            "unexpected initial diameter")
    points = [center(circles[token]) for token in values["segment_ids"]]
    diameter = max(values["from_mm"], values["diameter_mm"])
    _spacing(points, diameter)
    for row in rows:
        g = row["geometry"]
        if g.get("complete_circle"):
            continue
        for point in points:
            if g["kind"] == "line":
                a, b = g["start_mm"], g["end_mm"]
                distance = _point_segment_distance(point, (a["x"], a["y"]), (b["x"], b["y"]))
            else:
                # Even the untrimmed supporting circle must clear the hole.
                distance = abs(math.dist(point, center(g)) - g["radius_mm"])
            require(distance > diameter/2 + 2*TOL, "insufficient clearance to profile")
    return points


def verify_graph(relations, ids, diameter, configuration):
    pairs = {frozenset((r["first"], r["second"])) for r in relations if r["kind"] == "equal_radius"}
    dims = [r for r in relations if r["kind"] == "diameter"]
    require(len(relations) == len(ids) and len(dims) == 1
            and pairs == {frozenset((ids[0], other)) for other in ids[1:]},
            "expected one driver and a direct equal-radius relation to each other circle")
    dim = dims[0]
    require(dim["segment"] == ids[0] and dim["driven_state"] == 2 and not dim["read_only"]
            and dim["configuration"] == configuration and abs(dim["diameter_mm"] - diameter) <= TOL,
            "unexpected diameter driver")
    return dim["native_name"]
