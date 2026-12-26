"""Request-bound checks for a one-shot feature made from selected contours."""

import math
import re

from .polygon_geometry import TOLERANCE_MM

OPERATIONS = ("feature.extrude-profile",)


def _require(check, message):
    if not check:
        raise ValueError(message)


def validate_result(result):
    mutation = result["mutation"]
    attempted = mutation["attempted"]
    returned = mutation["creation_returned"]
    selected = result["selection_verified"]
    _require(type(result["before_update_stamp"]) is int
             and attempted is mutation["may_have_changed"]
             and (not returned or attempted)
             and (not attempted or selected)
             and (not selected or result["selection_attempted"])
             and (not result.get("rebuilt") or returned)
             and ("feature" not in result or returned)
             and (attempted is (result["stage"] in ("create", "verification", "complete"))),
             "inconsistent selection or native mutation status")
    if "profile" in result:
        profile = result["profile"]
        holes = profile["hole_contour_ids"]
        _require(profile["profile_id"] == result["profile_id"]
                 and holes == sorted(set(holes)) and profile["outer_contour_id"] not in holes,
                 "profile reference or hole membership differs")
    if selected:
        _require("profile" in result and type(result["selected_contour_count"]) is int
                 and result["selected_contour_count"] == 1 + len(holes), "incomplete selection")
    cut = result.get("material") == "cut"
    changed = "material" in result
    _require(("support_distance_mm" in result) == changed and
             (not changed or 0 <= result["support_distance_mm"] < result["depth_mm"]-2*TOLERANCE_MM),
             "invalid support distance")
    if not result["ok"]:
        if result["error"]["type"] == "ProfileReferenceStale":
            _require(not attempted and not result["selection_attempted"] and result["stage"] == "preflight",
                     "a stale profile must be refused before selection")
        return
    doc, feature, diagnostics = result["document"], result["feature"], result["diagnostics"]
    _require(not result.get("warnings") and result["session_id"].strip()
             and doc["active"] is True and doc["modified"] is True and type(doc["type"]) is int
             and doc["type"] == 1 and re.fullmatch(r"d-[a-z0-9]{6}", doc["document_id"])
             and type(result["final_update_stamp"]) is int and type(doc["update_stamp"]) is int
             and doc["update_stamp"] == result["final_update_stamp"] > result["before_update_stamp"]
             and re.fullmatch(r"f-[a-z0-9]{6}", feature["feature_id"]) and feature["name"].strip()
             and feature["kind"] == ("cut-extrude" if cut else "boss-extrude")
             and feature["native_type"] in (("Cut",) if cut else ("Boss", "Extrusion", "BaseBody"))
             and feature["type"] in (feature["native_type"], "ICE")
             and diagnostics["healthy"] and not diagnostics["truncated"] and not diagnostics["issues"]
             and diagnostics["issue_count"] == 0
             and 0 < diagnostics["scanned_feature_count"] <= diagnostics["limit"],
             "unverified feature, document or diagnostic state")
    definition, proof = result["definition"], result["geometry_verification"]
    depth = result["depth_mm"]
    _require(abs(depth - definition["depth_mm"]) <= TOLERANCE_MM
             and definition["depth_mm"] == proof["actual_depth_mm"] > 0
             and result["reverse"] is proof["actual_reverse"]
             and definition["reverse_direction"] is (not result["reverse"] if cut else result["reverse"])
             and ("merge" in definition) is (not cut) and ("feature_scope" in definition) is cut
             and (not changed or definition["feature_scope" if cut else "merge"] is True)
             and not any(definition[key] for key in
                         ("both_directions", "thin", "forward_draft", "reverse_draft", "end_condition", "from_type")),
             "native extrusion definition differs")
    _require(all(type(proof[key]) is int for key in
                 ("outer_segment_count", "solid_body_count", "face_count", "hole_count"))
             and proof["hole_count"] == len(holes), "inconsistent hole count")
    net = profile["net_area_mm2"]
    if changed:
        thickness = depth-result["support_distance_mm"]
        _require(type(proof["before_face_count"]) is int and proof["face_count"] ==
                 proof["before_face_count"]+proof["outer_segment_count"]+1+2*len(holes),
                 "unexpected material change face count")
        for name, old, expected in (
                ("volume_mm3", "before_volume_mm3", (-1 if cut else 1)*net*thickness),
                ("area_mm2", "before_area_mm2", profile["perimeter_mm"]*thickness)):
            _require(math.isclose(proof[name]-proof[old], expected, rel_tol=1e-8, abs_tol=1e-5),
                     "material change differs for " + name)
        return
    _require(not any(k.startswith("before_") for k in proof) and result["plane"] != "sketch"
             and proof["face_count"] == 2 + proof["outer_segment_count"] + len(holes),
             "inconsistent cap, wall or inner loop count")
    for name, expected in (("volume_mm3", net * depth),
                           ("area_mm2", 2 * net + profile["perimeter_mm"] * depth)):
        _require(math.isclose(proof[name], expected, rel_tol=1e-8, abs_tol=1e-5),
                 "profile and solid disagree on " + name)


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator

    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    _require(response["request_id"] == request["request_id"], "profile boss request ID mismatch")
    if "result" not in response:
        _require(response["success"] is False, "missing extrusion reply")
        return
    result = response["result"]
    validate_operation_result(name, result)
    params = request["parameters"]
    _require(result["ok"] is response["success"] and result["session_id"] == request["session_id"]
             and all(result[key] == params[key] for key in ("profile_id", "sketch_id", "depth_mm"))
             and result["reverse"] is params.get("reverse", False)
             and result.get("material") == params.get("material")
             and result.get("support_distance_mm", 0) == params.get("support_distance_mm", 0)
             and result["before_update_stamp"] == request["expected_update_stamp"]
             and ("document" not in result or result["document"].get("document_id") == request["document_id"]),
             "extrusion reply does not match the requested material profile or target")
