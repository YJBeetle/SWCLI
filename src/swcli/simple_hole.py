"""H8 candidate contract. Portable checks are not native acceptance evidence."""

from __future__ import annotations

import math
import re

CREATE = "feature.simple-hole"
INSPECT = "feature.simple-hole-inspect"
VERIFY = "feature.simple-hole-verify-scope"
OPERATIONS = (CREATE, INSPECT, VERIFY)
DESCRIPTION = (
    "H8 candidate, native acceptance pending: SimpleHole2 / SketchHole only; "
    "6 mm one-direction through-all at model [7,-4,0] mm on a centered "
    "40x30x10 mm single-solid active unsaved part, Windows SOLIDWORKS 33.5.0. "
    "No Cut fallback, no retry, no multi-body support."
)
CENTER = (7.0, -4.0, 0.0)
DIAMETER = 6.0
NATIVE_ARGUMENTS = (0.006, True, False, False, 1, 0, 0.0, 0.0,
                    False, False, False, False, 0.0, 0.0, False, False,
                    False, False, False, True, False, False, False)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def close(value, target, tolerance=1e-6):
    return (type(value) in (int, float) and math.isfinite(value)
            and math.isclose(value, target, rel_tol=0, abs_tol=tolerance))


def properties():
    return {
        "entity_id": {"type": "string", "pattern": "^e-[a-z0-9]{6}$"},
        "diameter_mm": {"type": "number", "const": DIAMETER},
        "center_mm": {"type": "array", "minItems": 3, "maxItems": 3,
                      "items": {"type": "number"}, "const": list(CENTER)},
        "end_condition": {"type": "string", "const": "through-all"},
    }


def validate_values(values):
    require(set(values) == set(properties()), "expected exact H8 parameters; no depth or direction override")
    require(close(values["diameter_mm"], DIAMETER, 0), "only diameter 6 mm is supported")
    center = values["center_mm"]
    require(isinstance(center, (list, tuple)) and len(center) == 3
            and all(close(a, b, 0) for a, b in zip(center, CENTER)), "only model center [7,-4,0] mm is supported")
    require(values["end_condition"] == "through-all", "only one-direction through-all is supported")


def validate_request(operation, values, document_id, expected_update_stamp, lease_id):
    def exact(value, pattern):
        return type(value) is str and re.fullmatch(pattern, value) is not None
    require(exact(document_id, r"d-[a-z0-9]{6}"), "H8 requires an exact document ID")
    require(type(expected_update_stamp) is int and expected_update_stamp >= 0, "H8 requires a nonnegative integer stamp")
    if operation == CREATE:
        require(exact(lease_id, r"l-[a-z0-9]{12}"), "H8 requires an exact writer lease")
        validate_values(values)
        require(exact(values["entity_id"], r"e-[a-z0-9]{6}"), "H8 requires an exact face ID")
    elif operation == VERIFY:
        require(exact(lease_id, r"l-[a-z0-9]{12}") and not values, "scope verification requires a lease and no parameters")
    else:
        require(lease_id is None and set(values) <= {"feature_id"}, "inspection accepts only an optional feature ID")
        if "feature_id" in values:
            require(exact(values["feature_id"], r"f-[a-z0-9]{6}"), "invalid feature ID")


def expected_metrics(thickness, *, hole=True):
    require(type(thickness) in (int, float) and thickness in (10, 25), "unsupported plate thickness")
    removed_area = 9 * math.pi if hole else 0
    area = 1200 - removed_area
    return dict(volume_mm3=area * thickness,
                surface_area_mm2=2 * area + (140 + (6 * math.pi if hole else 0)) * thickness,
                centroid_mm=[-7 * removed_area / area, 4 * removed_area / area, thickness / 2])


def verify_metrics(metrics, thickness, *, hole=True):
    target = expected_metrics(thickness, hole=hole)
    require(type(metrics["solid_body_count"]) is int and metrics["solid_body_count"] == 1, "not a single solid")
    for key in ("volume_mm3", "surface_area_mm2"):
        require(close(metrics[key], target[key], max(1e-5, target[key] * 1e-7)), "incorrect native " + key)
    require(len(metrics["centroid_mm"]) == 3 and all(
        close(a, b, 1e-5) for a, b in zip(metrics["centroid_mm"], target["centroid_mm"])), "incorrect native centroid")


def object_schema(fields):
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


def result_fields(operation):
    number = {"type": "number"}
    boolean = {"type": "boolean"}
    vector = {"type": "array", "items": number, "minItems": 3, "maxItems": 3}
    metrics = object_schema(dict(solid_body_count={"const": 1}, volume_mm3=number,
                                 surface_area_mm2=number, centroid_mm=vector))
    fields = {
        "feature_id": {"type": "string", "pattern": "^f-[a-z0-9]{6}$"},
        "feature_type": {"const": "SketchHole"},
        "definition_interface": {"const": "ISimpleHoleFeatureData2"},
        "definition": object_schema(dict(diameter_mm=number, end_condition={"type": "integer"},
            reverse_direction=boolean, draft_while_extruding=boolean, draft_angle_rad=number,
            feature_scope=boolean, auto_select={"type": ["boolean", "null"]},
            scope_mode={"enum": ["all-bodies", "auto-all-bodies", "explicit-single-body"]},
            scope_body_count={"type": ["integer", "null"]})),
        "geometry": object_schema(dict(thickness_mm={"enum": [10, 25]},
            entry_center_mm=vector, exit_center_mm=vector, radius_mm=number,
            native_axis_direction=vector, face_count={"const": 7},
            circular_openings={"const": 2}, outer_line_count={"const": 12},
            seam_count={"enum": [0, 1]}, wall_owned_by_feature={"const": True},
            metrics=metrics)),
        "update_stamp": {"type": "integer"},
        "observation_unchanged": {"const": operation != VERIFY},
        "mutation": object_schema(dict(attempted=boolean, creation_returned=boolean, may_have_changed=boolean)),
        "cleanup_errors": {"type": "array", "items": object_schema(dict(stage={"type": "string"}, error={"type": "string"}))},
        "native_acceptance": {"const": "pending"},
        "native_evidence": {"type": "object", "additionalProperties": False, "properties": {
            "scope_access": object_schema(dict(passive_count={"const": -1}, count={"const": 1},
                stamp_before={"type": "integer"}, stamp_after={"type": "integer"},
                identity_verified={"const": True}, released={"const": True})),
            "face_query_interface": boolean, "closest_point_method_dispatch": boolean,
            "closest_point_xyz_m_uv_native": {"type": "array", "items": number, "minItems": 5, "maxItems": 5},
            "simple_hole2_arguments": {"type": "array", "items": {"type": ["number", "boolean"]}, "minItems": 23, "maxItems": 23},
            "feature_tree_types": {"type": "array", "items": {"type": "string"}, "maxItems": 500},
            "enumerated_hole_count": {"type": "integer"},
            "returned_feature_matches_tree": boolean, "definition_interface_verified": boolean,
            "definition_readback": {"type": "object", "additionalProperties": object_schema({
                "python_type": {"type": "string"}, "value": {"type": ["number", "boolean", "string", "null"]}})},
        }},
        "rebuilt": boolean,
        "selection_verified": boolean,
    }
    required = tuple(k for k in fields if k not in ("rebuilt", "selection_verified"))
    return fields, ("document", "session_id", *required)


def verify_success(operation, result):
    """Never accept self-labelled success with blind/Cut/wrong scope evidence."""
    require(result["feature_type"] == "SketchHole" and result["definition_interface"] == "ISimpleHoleFeatureData2",
            "not the dedicated native hole")
    data, geometry = result["definition"], result["geometry"]
    require(close(data["diameter_mm"], DIAMETER) and type(data["end_condition"]) is int
            and data["end_condition"] == 1 and data["draft_while_extruding"] is False
            and close(data["draft_angle_rad"], 0, 1e-9) and type(data["reverse_direction"]) is bool,
            "unsupported native simple-hole definition")
    modes = {
        "all-bodies": (False, None, None),
        "auto-all-bodies": (True, True, None),
        "explicit-single-body": (True, False, 1),
    }
    mode = modes.get(data["scope_mode"])
    require(mode is not None and data["feature_scope"] is mode[0] and data["auto_select"] is mode[1]
            and data["scope_body_count"] == mode[2]
            and (mode[2] is None or type(data["scope_body_count"]) is int), "inconsistent feature scope")
    for key, target in (("entry_center_mm", CENTER), ("exit_center_mm", (7, -4, geometry["thickness_mm"]))):
        require(len(geometry[key]) == 3 and all(close(a, b) for a, b in zip(geometry[key], target)), "incorrect opening position")
    axis = geometry["native_axis_direction"]
    require(len(axis) == 3 and close(axis[0], 0, 1e-9) and close(axis[1], 0, 1e-9)
            and close(abs(axis[2]), 1, 1e-9), "not a Z-axis cylindrical wall")
    require(close(geometry["radius_mm"], 3) and geometry["wall_owned_by_feature"] is True, "wrong hole wall")
    verify_metrics(geometry["metrics"], geometry["thickness_mm"])
    require(not result["cleanup_errors"] and not result.get("warnings")
            and result["observation_unchanged"] is (operation != VERIFY), "incomplete cleanup or changed observation")
    write = operation == CREATE
    require(result["mutation"] == dict(attempted=operation != INSPECT, creation_returned=write, may_have_changed=operation != INSPECT), "inconsistent mutation boundary")
    evidence = result["native_evidence"]
    require(evidence["definition_interface_verified"] is True and evidence["enumerated_hole_count"] == 1
            and evidence["feature_tree_types"].count("SketchHole") == 1, "missing native tree/interface evidence")
    proof = evidence.get("scope_access")
    if operation == VERIFY:
        doc = result["document"]
        require(proof is not None and doc["modified"] is False and doc["path"].lower().endswith(".sldprt")
                and evidence.get("returned_feature_matches_tree") is True
                and "simple_hole2_arguments" not in evidence and "rebuilt" not in result,
                "expected scope-only access on a clean saved part")
    if proof is not None:
        require(operation in (CREATE, VERIFY) and data["scope_mode"] == "explicit-single-body"
                and proof["identity_verified"] is True and proof["released"] is True
                and all(type(proof[k]) is int for k in ("passive_count", "count", "stamp_before", "stamp_after"))
                and proof["passive_count"] == -1 and proof["count"] == data["scope_body_count"]
                and proof["stamp_before"] != proof["stamp_after"] == result["update_stamp"]
                == result["document"]["update_stamp"], "invalid scope access evidence")
    raw = evidence["definition_readback"]
    for native, value in (("Diameter", data["diameter_mm"] / 1000), ("Type", 1),
        ("ReverseDirection", data["reverse_direction"]), ("DraftWhileExtruding", False),
        ("DraftAngle", data["draft_angle_rad"]), ("FeatureScope", data["feature_scope"])):
        entry = raw[native]
        require(entry["python_type"] == type(entry["value"]).__name__
                and type(entry["value"]) is type(value) and entry["value"] == value, "native evidence differs from definition")
    # Only explicit selection reads the body count. A success receipt must
    # match the actual getter path, including the type reported by COM.
    require(("AutoSelect" in raw) == data["feature_scope"], "inconsistent AutoSelect evidence")
    require(("GetFeatureScopeBodiesCount" in raw) == (data["auto_select"] is False),
            "inconsistent scope count evidence")
    if data["feature_scope"]:
        require(raw["AutoSelect"]["python_type"] == "bool"
                and raw["AutoSelect"]["value"] is data["auto_select"], "invalid native AutoSelect")
        if data["auto_select"] is False:
            count = raw.get("GetFeatureScopeBodiesCount")
            require(isinstance(count, dict) and count.get("python_type") == "int"
                    and type(count.get("value")) is int and count["value"] == (proof["passive_count"] if proof is not None else data["scope_body_count"]),
                    "missing or inconsistent native feature scope count")
    if write:
        require(result["rebuilt"] is True and result["selection_verified"] is True
                and geometry["thickness_mm"] == 10, "incomplete creation verification")
        require(evidence["face_query_interface"] is True and evidence["closest_point_method_dispatch"] is True
                and evidence["returned_feature_matches_tree"] is True, "missing native IFace2/feature identity")
        args = evidence["simple_hole2_arguments"]
        require(len(args) == 23 and all(type(a) is type(b) and a == b for a, b in zip(args, NATIVE_ARGUMENTS)),
                "native arguments differ from the original")
        xyzuv = evidence["closest_point_xyz_m_uv_native"]
        require(len(xyzuv) == 5 and all(close(a, b / 1000, 1e-12) for a, b in zip(xyzuv[:3], CENTER)),
                "closest XYZ/UV evidence differs")
    doc = result["document"]
    require(doc["type"] == 1 and doc["active"] is True and doc["update_stamp"] == result["update_stamp"], "changed document")
    require(result["native_acceptance"] == "pending", "candidate cannot claim native acceptance")
