"""Bind an opt-in material outline to all native members of one sketch snapshot."""

import hashlib
import json
import math
from typing import Any, Sequence, TYPE_CHECKING

if TYPE_CHECKING:
    from .sketch_material_profiles import MaterialProfile

from .polygon_geometry import TOLERANCE_MM

OPERATIONS = ("sketch.inspect",)


def _xy(point):
    if not abs(point["z"]) <= TOLERANCE_MM:
        raise ValueError("observed point is outside the sketch plane")
    return [point["x"], point["y"]]


def _measurement(row):
    geometry = row["geometry"]
    kind = row["type_code"]
    if (type(kind) is not int or kind not in (0, 1) or row["construction"] is not False
            or geometry["kind"] != ("line", "arc")[kind]):
        raise ValueError("expected nonconstruction lines or arcs")
    ids = row["references"]
    member = dict(contour_id=ids["contour"], segment_id=ids["segment"])
    if kind:
        member.update(center_mm=_xy(geometry["center_mm"]), radius_mm=geometry["radius_mm"])
        if geometry["complete_circle"]:
            if ("start_mm" in geometry or "end_mm" in geometry
                    or "rotation" in row or "length_mm" in row):
                raise ValueError("unexpected trim on a full circle")
            return member
        member["rotation"] = row["rotation"]
    elif "rotation" in row:
        raise ValueError("line has an arc direction")
    member.update(kind=kind, length_mm=row["length_mm"], start_mm=_xy(geometry["start_mm"]),
                  end_mm=_xy(geometry["end_mm"]))
    return member


def _digest(value):
    raw = json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def profile_index(rows: Sequence[dict[str, Any]], transform: Sequence[float],
                  scope: Sequence[object]) -> dict[str, "MaterialProfile"]:
    """Build from a single enumeration. Never infer a contour ID from its location."""
    from .sketch_material_profiles import material_profiles

    if (not 1 <= len(rows) <= 256 or len(transform) != 16
            or not all(math.isfinite(x) for x in transform)):
        raise ValueError("invalid profile size or transform")
    members = sorted((_measurement(row) for row in rows), key=lambda item: item["segment_id"])
    profiles = material_profiles([m for m in members if "kind" in m],
                                 [m for m in members if "kind" not in m])
    # Include arc sense and length, which ordinary read-only segment references
    # do not capture. Bind the complete sketch, including unselected contours.
    snapshot = _digest([scope, transform, members])
    return {"sp-" + _digest([snapshot, profile.outer_contour_id, profile.hole_contour_ids]): profile
            for profile in profiles}


def describe_profiles(index):
    return [dict(profile_id=key, outer_contour_id=p.outer_contour_id,
                 hole_contour_ids=list(p.hole_contour_ids),
                 net_area_mm2=abs(p.geometry.signed_area_mm2),
                 perimeter_mm=p.geometry.perimeter_mm)
            for key, p in index.items()]


def validate_profiles(result):
    doc, sketch = result["document"], result["sketch"]
    if (type(doc["type"]) is not int or doc["type"] != 1
            or type(doc["update_stamp"]) is not int or doc["update_stamp"] < 0
            or type(sketch["constraint_status"]) is not int or sketch["constraint_status"] not in (2, 3)
            or result.get("warnings")):
        raise ValueError("invalid material profile context")
    scope = (result["session_id"], doc["document_id"], sketch["sketch_id"], doc["update_stamp"])
    index = profile_index(result["segments"], result["model_to_sketch_transform"], scope)
    entries = result["material_profiles"]
    if len(index) != len(entries):
        raise ValueError("profile count mismatch")
    for expected, actual in zip(describe_profiles(index), entries):
        if any(expected[k] != actual[k] for k in ("profile_id", "outer_contour_id", "hole_contour_ids")):
            raise ValueError("profile membership mismatch")
        if any(not math.isclose(expected[k], actual[k], rel_tol=1e-12, abs_tol=1e-9)
               for k in ("net_area_mm2", "perimeter_mm")):
            raise ValueError("profile geometry mismatch")


def validate_reply(name, response, request):
    params = request["parameters"]
    requested = params.get("material_profiles") is True
    result = response.get("result")
    from jsonschema import Draft202012Validator

    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("profile inspection request ID mismatch")
    free = params.get("segment_references") is True
    if free or isinstance(result, dict) and "segment_references" in result:
        if result is None and not response["success"]:
            return
        validate_operation_result(name, result)
        if (not free or result["ok"] is not response["success"]
                or result["ok"] != ("segment_references" in result)
                or result.get("session_id") != request["session_id"]):
            raise ValueError("segment inspection session or status mismatch")
        if not result["ok"]:
            return
    elif not requested and not (isinstance(result, dict) and "material_profiles" in result):
        if response["success"]:
            validate_operation_result(name, response["result"])
        return
    if result is None:
        return
    if not free:
        validate_operation_result(name, result)
    if result["ok"] is not response["success"] or result.get("session_id") != request["session_id"]:
        raise ValueError("profile inspection session or status mismatch")
    if not result["ok"]:
        if "material_profiles" in result:
            raise ValueError("failed inspection cannot publish material profiles")
        return
    doc = result["document"]
    if ((not free and (not requested or "material_profiles" not in result))
            or result["sketch"]["sketch_id"] != params["sketch_id"]
            or result.get("matched_element_id") != params.get("element_id")
            or ("circle_relations" in result) != params.get("circle_relations", False)
            or result["segment_count"] > params.get("max_segments", 1000)):
        raise ValueError("profile inspection does not match the request")
    target, stamp = request.get("document_id"), request.get("expected_update_stamp")
    if ((target == "active" and doc.get("active") is not True)
            or (target not in (None, "active") and doc["document_id"] != target)
            or (stamp is not None and doc["update_stamp"] != stamp)):
        raise ValueError("profile document or update stamp mismatch")


def profile_at_point(result: dict[str, Any], point: tuple[float, float]) -> dict[str, Any]:
    """Select a whole region from a validated material_profiles receipt."""
    from .contour_geometry import _inside

    doc = result["document"]
    sketch = result["sketch"]["sketch_id"]
    scope = (result["session_id"], doc["document_id"], sketch, doc["update_stamp"])
    index = profile_index(result["segments"], result["model_to_sketch_transform"], scope)
    matches = []
    for row in result["material_profiles"]:
        geometry = index[row["profile_id"]].geometry
        gap = 2 * TOLERANCE_MM
        if any(edge.distance(point) <= gap for edge in geometry.segments):
            raise ValueError("point too close to a profile boundary")
        if _inside(geometry.segments, point) and all(
                math.dist(point, center) > radius + gap for center, radius in geometry.holes):
            matches.append(row)
    if len(matches) != 1:
        raise ValueError("point must lie strictly inside exactly one material profile")
    return matches[0]


def diameter_group(result: dict[str, Any], row: dict[str, Any], diameter: float) -> tuple[list[str], str, str]:
    """Bind the single existing driver to every hole, with its circle first."""
    from .linked_diameter import verify_graph

    relations = result.get("circle_relations", [])
    drivers = [r for r in relations if r["kind"] == "diameter"]
    if len(drivers) != 1:
        raise ValueError("expected one existing circle diameter driver")
    driver = drivers[0]
    ids = [s["references"]["segment"] for s in result["segments"]
           if s["references"]["contour"] in row["hole_contour_ids"]]
    if driver["segment"] not in ids:
        raise ValueError("diameter driver is outside the chosen profile")
    ids.remove(driver["segment"])
    ids = [driver["segment"], *sorted(ids)]
    name = verify_graph(relations, ids, diameter, driver["configuration"])
    return ids, name, driver["configuration"]


def check_profile_change(before: dict[str, Any], after: dict[str, Any],
                         selected: dict[str, Any], diameter: float) -> None:
    """Compare boundaries and holes without relying on transient IDs or enumeration order."""
    if (before["model_to_sketch_transform"] != after["model_to_sketch_transform"]
            or before["sketch"]["name"] != after["sketch"]["name"]
            or len(before["segments"]) != len(after["segments"])
            or len(before["material_profiles"]) != len(after["material_profiles"])):
        raise ValueError("sketch frame or membership changed")
    remaining = list(after["segments"])
    for original in before["segments"]:
        shape = original["geometry"]
        if shape.get("complete_circle"):
            target = original["references"]["contour"] in selected["hole_contour_ids"]
            size = diameter if target else shape["radius_mm"] * 2
            matches = [s for s in remaining if s["geometry"].get("complete_circle")
                       and math.dist(_xy(shape["center_mm"]), _xy(s["geometry"]["center_mm"])) <= TOLERANCE_MM
                       and abs(s["geometry"]["radius_mm"] * 2 - size) <= TOLERANCE_MM]
        else:
            matches = [s for s in remaining if s["geometry"] == shape
                       and s.get("rotation") == original.get("rotation")
                       and s["length_mm"] == original["length_mm"]]
        if len(matches) != 1:
            raise ValueError("unverified boundary or hole after diameter change")
        remaining.remove(matches[0])


def check_diameter_selection(result: dict[str, Any], values: dict[str, Any], point: tuple[float, float]) -> None:
    from .linked_diameter import preflight

    centers = preflight(result["segments"], values, result["material_profiles"])
    if any(math.dist(center, point) <= values["diameter_mm"] / 2 + 2 * TOLERANCE_MM for center in centers):
        raise ValueError("edited hole would cover the material point")
