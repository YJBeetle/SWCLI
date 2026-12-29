"""Bounded reads of native face traversal positions. No edit handles."""

import math

from . import surface_tessellation
from .entity_contracts import _FACE, _OBSERVATION, _object, validate_entity_semantics
from .multibody_reference_contracts import MAX_BODIES, _array, _descriptor, closest_sample_schema

OP = "entity.surface-page"
PAGE_LIMIT = 64
DEFAULT_SIZE = 32
TOTAL_LIMIT = 16384
KINDS = ("all", "plane", "cylinder", "cone", "unclassified")
CURSOR = {"type": "string", "pattern": "^sfpg-[0-9a-f]{32}$", "minLength": 37, "maxLength": 37}
_SIZE = {"type": "integer", "minimum": 1, "maximum": PAGE_LIMIT}
_KIND = {"type": "string", "enum": list(KINDS)}
POINTS = _array(_array({"type": "number", "minimum": -1e6, "maximum": 1e6}, 3, 3), 1, 32)
AREA_LIMIT = {"type": "number", "exclusiveMinimum": 0}
REGION = _object({"center_mm": POINTS["items"],
                  "radius_mm": {"type": "number", "exclusiveMinimum": 0, "maximum": 1e6}})
REGION_CHECKS = _array(_object({
    "offset": {"type": "integer", "minimum": 0, "maximum": PAGE_LIMIT - 1},
    "point_mm": _array({"type": "number"}, 3, 3),
    "distance_mm": {"type": "number", "minimum": 0},
}), 0, PAGE_LIMIT)
PARAMETERS = {"region_mm": REGION, "small_face_mm2": AREA_LIMIT, "page_size": _SIZE, "surface_kind": _KIND,
              "cursor": CURSOR, "points_mm": POINTS, "tessellation": {"type": "boolean", "const": True},
              "samples_only": {"type": "boolean", "const": True}}
MATCHED_OFFSETS = _array({"type": "integer", "minimum": 0, "maximum": PAGE_LIMIT - 1}, 0, PAGE_LIMIT)
PAGE_SAMPLES = _array(closest_sample_schema(TOTAL_LIMIT), 0, 32)
_COUNT = {"type": "integer", "minimum": 1, "maximum": TOTAL_LIMIT}
_INDEX = {"type": "integer", "minimum": 0, "maximum": TOTAL_LIMIT - 1}
_ROW = _object({
    "body_index": {**_INDEX, "maximum": MAX_BODIES - 1},
    "face_index": _INDEX, "face": _descriptor(_FACE),
})
TESSELLATION = surface_tessellation.schema(_ROW["properties"]["body_index"], _INDEX, PAGE_LIMIT)
FIELDS = {
    "body_face_counts": _array(_COUNT, 1, MAX_BODIES),
    "total_face_count": _COUNT,
    "offset": _INDEX,
    "visited_count": _SIZE,
    "page_size": _SIZE,
    "surface_kind": _KIND,
    "faces": _array(_ROW, 0, PAGE_LIMIT),
    "has_more": {"type": "boolean"},
    "observation": _OBSERVATION,
}


def _position(counts, row):
    b, i = row["body_index"], row["face_index"]
    if type(b) is not int or type(i) is not int or not 0 <= b < len(counts) or not 0 <= i < counts[b]:
        raise ValueError("invalid face position")
    return sum(counts[:b]) + i


def match_offsets(result):
    return [_position(result["body_face_counts"], row) - result["offset"] for row in result["faces"]]


def small_offsets(result):
    return [offset for offset, row in zip(match_offsets(result), result["faces"])
            if row["face"]["area_mm2"] <= result["small_face_mm2"]]


def validate(result):
    if not result["ok"]:
        if (set(FIELDS) - {"observation"} | {"next_cursor", "page_samples", "matched_offsets", "tessellation",
                                              "small_face_mm2", "small_face_offsets", "region_mm", "region_checks"}) & result.keys():
            raise ValueError("a failed surface page cannot publish rows or cursors")
        return
    counts = result["body_face_counts"]
    if any(type(x) is not int for x in (*counts, result["offset"], result["total_face_count"],
                                       result["page_size"], result["visited_count"])):
        raise ValueError("invalid surface page counts")
    total, offset = sum(counts), result["offset"]
    end = min(offset + result["page_size"], total)
    if (total != result["total_face_count"] or end - offset != result["visited_count"]
            or (end < total) != result["has_more"] or (end < total) != ("next_cursor" in result)):
        raise ValueError("inconsistent traversal extent or continuation")
    compact = "matched_offsets" in result
    if compact == ("faces" in result) or (compact and "page_samples" not in result):
        raise ValueError("invalid surface page representation")
    rows, kind = result.get("faces", []), result["surface_kind"]
    offsets = result["matched_offsets"] if compact else match_offsets(result)
    if "small_face_mm2" in result or "small_face_offsets" in result:
        if (compact or "small_face_mm2" not in result or result.get("small_face_offsets") != small_offsets(result)
                or any(type(i) is not int for i in result["small_face_offsets"])):
            raise ValueError("incorrect small face offsets")
    previous = -1
    for index in offsets:
        if type(index) is not int or not previous < index < end - offset:
            raise ValueError("invalid or repeated traversal position")
        previous = index
    if kind != "all" and any(row["face"]["surface_kind"] != kind for row in rows):
        raise ValueError("unexpected surface kind in filtered page")
    if "region_mm" in result or "region_checks" in result:
        if "region_mm" not in result or "region_checks" not in result:
            raise ValueError("incomplete surface region evidence")
        region = result["region_mm"]
        selected = []
        previous = -1
        for check in result["region_checks"]:
            i = check["offset"]
            if type(i) is not int or not previous < i < end - offset:
                raise ValueError("invalid region check position")
            previous = i
            distance = math.dist(region["center_mm"], check["point_mm"])
            if not math.isfinite(distance) or not math.isclose(distance, check["distance_mm"],
                                                               rel_tol=1e-12, abs_tol=1e-10):
                raise ValueError("inconsistent surface region distance")
            if check["distance_mm"] <= region["radius_mm"]:
                selected.append(i)
        if kind == "all" and len(result["region_checks"]) != end - offset:
            raise ValueError("missing surface region checks")
        if selected != offsets:
            raise ValueError("surface region selection differs from native checks")
    elif kind == "all" and len(offsets) != end - offset:
        raise ValueError("missing face on unfiltered page")
    if "tessellation" in result:
        if compact or "page_samples" in result:
            raise ValueError("tessellation cannot include point samples")
        surface_tessellation.validate(result["tessellation"], rows)
    if "page_samples" in result:
        samples = result["page_samples"]
        positions = {offset + i for i in offsets}
        if bool(positions) != bool(samples):
            raise ValueError("surface page candidates and samples disagree")
        for sample in samples:
            ties = sample["tied_faces"]
            if type(ties) is not int or _position(counts, sample) not in positions or ties > len(positions):
                raise ValueError("closest point outside filtered surface page")
            if not math.isclose(math.dist(sample["input_mm"], sample["point_mm"]), sample["distance_mm"],
                                rel_tol=1e-12, abs_tol=1e-10):
                raise ValueError("inconsistent surface page distance")
    if result["observation"]["before"]["editing"]:
        raise ValueError("surface page during sketch edit")
    validate_entity_semantics("entity.list", {
        "ok": True, "document": result["document"], "scope": "single-solid-part-faces",
        "observation": result["observation"], "entities": [row["face"] for row in rows],
        "face_count": len(rows),
    })


OPERATIONS = (OP,)


def validate_reply(name, response, request):
    """Bind the page to the requested part and traversal options on all clients."""
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("surface page request ID mismatch")
    if "result" not in response:
        return
    result = response["result"]
    validate_operation_result(name, result)
    if result["ok"] is not response["success"] or result.get("session_id") != request["session_id"]:
        raise ValueError("surface page status or session mismatch")
    if not result["ok"]:
        return
    params = request["parameters"]
    if result.get("region_mm") != params.get("region_mm"):
        raise ValueError("surface page region mismatch")
    if result.get("small_face_mm2") != params.get("small_face_mm2"):
        raise ValueError("surface page small_face_mm2 mismatch")
    if (params.get("tessellation") is True) != ("tessellation" in result):
        raise ValueError("surface page tessellation mode mismatch")
    if ("points_mm" in params) != ("page_samples" in result):
        raise ValueError("surface page query mode mismatch")
    if ("matched_offsets" in result) != (params.get("samples_only") is True):
        raise ValueError("surface page samples_only mismatch")
    if result.get("page_samples"):
        if [row["input_mm"] for row in result["page_samples"]] != params["points_mm"]:
            raise ValueError("surface page sample inputs differ from request")
    doc = result["document"]
    if (doc["document_id"] != request["document_id"] or doc["update_stamp"] != request["expected_update_stamp"]
            or ("cursor" in params) != (result["offset"] > 0)
            or result["offset"] % result["page_size"]
            or ("cursor" in params and params["cursor"] == result.get("next_cursor"))):
        raise ValueError("surface page document, stamp or continuation mismatch")
    for key, default in (("surface_kind", "all"), ("page_size", DEFAULT_SIZE)):
        if ("cursor" not in params or key in params) and params.get(key, default) != result[key]:
            raise ValueError(f"surface page {key} mismatch")
