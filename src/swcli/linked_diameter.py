"""Contract and geometric preflight for one group of equal profile circles."""

import math
import re
from itertools import combinations

from .polygon_geometry import _point_segment_distance

TOL = 1e-6
OPERATIONS = ("sketch.link-diameter",)


class ProfileReferenceStale(ValueError):
    """The selected material profile is not part of this sketch snapshot."""


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def validate_input(values):
    if "profile_id" in values:
        require(isinstance(values["profile_id"], str) and re.fullmatch(r"sp-[0-9a-f]{32}", values["profile_id"]),
                "expected a material profile reference")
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
    proof = ("before_update_stamp", "final_update_stamp", "verified_profile_count", "other_circle_count")
    if "profile_id" in result:
        require(type(result.get("before_update_stamp")) is int, "missing source profile stamp")
        if result["ok"]:
            doc = result["document"]
            require(all(type(result.get(key)) is int for key in proof)
                    and doc["active"] is True and doc["type"] == 1 and doc["modified"] is True
                    and type(doc["update_stamp"]) is int
                    and doc["update_stamp"] == result["final_update_stamp"] > result["before_update_stamp"]
                    and result["other_circle_count"] <= 16 * (result["verified_profile_count"] - 1),
                    "invalid profile verification or final document state")
    else:
        require(not any(key in result for key in proof), "profile proof without a selected region")
    if not result["ok"]:
        if result["error"]["type"] == "ProfileReferenceStale":
            require("profile_id" in result and not result["attempted"], "stale profile after mutation")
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


def preflight(rows, values, profiles=None):
    """Bind the complete circle set for the requested extent before editing."""
    if "profile_id" in values:
        selected = next((p for p in profiles or () if p["profile_id"] == values["profile_id"]), None)
        if selected is None:
            raise ProfileReferenceStale("inspect material profiles again for this sketch")
        # The material census has already proved disjoint outer loops and
        # unique ownership. No hole may cross its unchanged outer boundary.
        contours = {selected["outer_contour_id"], *selected["hole_contour_ids"]}
        rows = [row for row in rows if row["references"]["contour"] in contours]
        holes = [row["references"]["contour"] for row in rows if row["geometry"].get("complete_circle")]
        require(holes and sorted(holes) == sorted(selected["hole_contour_ids"]),
                "missing or ambiguous profile hole membership")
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


def profile_membership(indexed, profiles):
    """Compare native segment keys across stamps, ignoring list order and renewed IDs."""
    contours = {}
    for key, row in indexed.items():
        contours.setdefault(row["references"]["contour"], set()).add(key)
    return {frozenset(contours[p["outer_contour_id"]]):
            frozenset(key for hole in p["hole_contour_ids"] for key in contours[hole])
            for p in profiles}


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator

    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    require(response["request_id"] == request["request_id"], "diameter request ID mismatch")
    if "result" not in response:
        require(response["success"] is False, "missing diameter reply")
        return
    result, params = response["result"], request["parameters"]
    validate_operation_result(name, result)
    require(result["ok"] is response["success"], "diameter result status mismatch")
    # A worker failure can leave only mutation and cleanup evidence. Never
    # discard that evidence solely because the worker could not attach a doc.
    if result["ok"] or "profile_id" in result:
        require(result.get("profile_id") == params.get("profile_id")
                and all(result[key] == params[key] for key in
                        ("sketch_id", "mode", "segment_ids", "from_mm", "diameter_mm"))
                and ("profile_id" not in params or result["before_update_stamp"] == request["expected_update_stamp"])
                and ("session_id" not in result or result["session_id"] == request["session_id"])
                and ("document" not in result or result["document"]["document_id"] == request["document_id"]),
                "diameter reply does not match the requested sketch, region or driver")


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
