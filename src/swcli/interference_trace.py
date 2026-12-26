"""Read-only source witnesses for detached interference faces."""
import math

from .entity_contracts import _object
from .scan_preflight import MAX_FACES

TOL_MM = 1e-7
MAX_PROJECTIONS = 65536
_TEXT = {"type": "string", "minLength": 1}
_DIGEST = {"type": "string", "pattern": "^[0-9a-f]{64}$", "maxLength": 64}
_UNAVAILABLE = ("inactive_configuration", "assembly_modified_body", "off_surface", "ambiguous",
                "area_mismatch", "no_owner", "projection_limit")
_UNKNOWN = ("projection", "source_face", "source_feature")
TRACE = _object({
    "component": _TEXT, "configuration": _TEXT, "source_configuration": _TEXT,
    "component_reference_sha256": _DIGEST, "source_update_stamp": {"type": "integer", "minimum": 0},
    "status": {"type": "string", "enum": ["source_witness", "untraceable", "unknown"]},
    "reason": {"type": "string", "enum": ["unique_point_and_area", *_UNAVAILABLE, *_UNKNOWN]},
})
_VERIFIED = {
    "face_index": {"type": "integer", "minimum": 0, "maximum": MAX_FACES-1},
    "face_reference_sha256": _DIGEST, "feature_reference_sha256": _DIGEST,
    "feature_name": _TEXT, "feature_type": _TEXT, "underlying_type": _TEXT,
    "source_point_mm": {"type": "array", "minItems": 3, "maxItems": 3, "items": {"type": "number"}},
    "distance_mm": {"type": "number", "minimum": 0, "maximum": TOL_MM},
    "source_area_mm2": {"type": "number", "exclusiveMinimum": 0},
}
TRACE["properties"].update(_VERIFIED, error=_object({"type": _TEXT, "message": {"type": "string"}}))


def area_matches(a, b):
    return math.isfinite(a) and a > 0 and math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-6)


def validate_trace(result, index, face):
    if ("source_trace" in face) != result.get("trace_interference_faces", False):
        raise ValueError("missing or unexpected source trace")
    if "source_trace" not in face:
        return
    entry = face["source_trace"]
    placement = result["placements"][index]
    if (entry["component"] != placement["name"] or entry["configuration"] != placement["configuration"]
            or entry["component_reference_sha256"] != placement["reference_sha256"]
            or entry["source_update_stamp"] != result[("part_update_stamp", "moving_part_update_stamp")[index]]):
        raise ValueError("interference trace bound to another component or stamp")
    status, reason = entry["status"], entry["reason"]
    inactive = entry["source_configuration"] != entry["configuration"]
    modified = result.get("instance_body_info", [1, 1])[index] == 0
    if (inactive and "instance_configurations" not in result
            or inactive != (reason == "inactive_configuration")
            or (modified and not inactive) != (reason == "assembly_modified_body")):
        raise ValueError("trace does not respect component configuration or body scope")
    fields = entry.keys() & _VERIFIED.keys()
    if status == "source_witness":
        if (fields != _VERIFIED.keys() or reason != "unique_point_and_area" or "error" in entry
                or not area_matches(entry["source_area_mm2"], face["area_mm2"])
                or not math.isclose(math.dist(entry["source_point_mm"], face["part_point_mm"]),
                                    entry["distance_mm"], rel_tol=0., abs_tol=1e-12)):
            raise ValueError("invalid source face witness")
    elif (fields or (status == "unknown") != ("error" in entry)
          or reason not in (_UNKNOWN if status == "unknown" else _UNAVAILABLE)):
        raise ValueError("unsupported source attribution")
