"""Recompute solved group membership before trusting a new sketch handle."""

import math
import re

from .revolve_geometry import calibrated_revolve_plane
from .sketch_loops import match_sketch_loops, validate_sketch_loops

OPERATIONS = ("sketch.loops",)


def validate_success(result):
    dimensions = result["dimensions"]
    expected = validate_sketch_loops(dimensions["loops"])
    proof = result["geometry_verification"]
    matches = match_sketch_loops(proof["segments"], proof["holes"], expected)
    if (len(matches) != len(proof["loops"])
            or not math.isclose(expected.area_mm2, dimensions["area_mm2"], rel_tol=0, abs_tol=1e-9)
            or not math.isclose(expected.perimeter_mm, dimensions["perimeter_mm"], rel_tol=0, abs_tol=1e-9)):
        raise ValueError("inconsistent loop count, area or perimeter")
    for match, group in zip(matches, proof["loops"]):
        for field in ("segment_indices", "hole_indices"):
            indices = group[field]
            if (any(type(i) is not int for i in indices)
                    or tuple(indices) != getattr(match, field)):
                raise ValueError("loop members differ from the solved geometry")
    sketch = result["sketch"]
    doc = result["document"]
    plane = result["plane"]
    if plane in ("face", "reference"):
        from .sketch_frame import axes_for
        axes_for(result["model_to_sketch_transform"])
        if (not result.get("support_verified") or
                not result.get("support_id", "").startswith("e-" if plane == "face" else "f-")):
            raise ValueError("missing exact sketch support")
    elif ("support_id" in result or "support_verified" in result
          or calibrated_revolve_plane(result["model_to_sketch_transform"]) != plane):
        raise ValueError("wrong standard plane or unexpected support")
    if (not sketch["name"].strip() or not re.fullmatch(r"s-[a-z0-9]{6}", sketch["sketch_id"])
            or type(sketch["constraint_status"]) is not int or sketch["constraint_status"] not in (2, 3)
            or result.get("warnings") or type(doc["type"]) is not int or doc["type"] != 1
            or type(doc["update_stamp"]) is not int or doc["update_stamp"] < 0):
        raise ValueError("expected a solvable part sketch on the requested standard plane")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator

    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("sketch creation request ID mismatch")
    if "result" not in response:
        return
    result = response["result"]
    validate_operation_result(name, result)
    if result["ok"] is not response["success"] or result.get("session_id") != request["session_id"]:
        raise ValueError("sketch creation status or session mismatch")
    doc = result.get("document")
    if doc is not None and doc["document_id"] != request["document_id"]:
        raise ValueError("sketch creation document mismatch")
    params = request["parameters"]
    if ("plane" in result and result["plane"] != params["plane"]
            or result.get("support_id") != params.get("support_id")
            or "dimensions" in result and result["dimensions"]["loops"] != params["loops"]):
        raise ValueError("echoed plane or sketch loops differ from the request")
    if result["ok"] and (not doc["active"] or not doc["modified"]
                         or doc["update_stamp"] < request["expected_update_stamp"]):
        raise ValueError("invalid document state after sketch creation")
