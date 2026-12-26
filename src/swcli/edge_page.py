"""Page native edge measurements; traversal positions never grant edit authority."""

import math
from re import fullmatch

from .entity_contracts import _EDGE, _OBSERVATION, _object, validate_entity_semantics
from .multibody_reference_contracts import MAX_BODIES, _array, _descriptor
from .surface_page import DEFAULT_SIZE, PAGE_LIMIT, TOTAL_LIMIT

OP = "entity.edge-page"
OPERATIONS = (OP,)
DESCRIPTION = (
    "Measure trimmed edge lengths and both adjacent face areas, 1-64 edges/page (default 32), "
    "1-4 solids, no sheets, at most 16384 edges. Optional live face_id restricts traversal to "
    "one face boundary. Optional positive thresholds report zero-based page offsets at or below "
    "each limit. Areas are approximate and may repeat across edges. Continue with cursor alone "
    "in the same session, part and stamp. No edit handles."
)
CURSOR = {"type": "string", "pattern": "^edpg-[0-9a-f]{32}$", "minLength": 37, "maxLength": 37}
_POSITIVE = {"type": "number", "exclusiveMinimum": 0}
_SIZE = {"type": "integer", "minimum": 1, "maximum": PAGE_LIMIT}
_FACE_ID = {"type": "string", "pattern": "^e-[a-z0-9]{6}$", "maxLength": 8}
OPTIONS = {"face_id": _FACE_ID, "short_edge_mm": _POSITIVE, "small_face_mm2": _POSITIVE}
PARAMETERS = {"page_size": _SIZE, "cursor": CURSOR, **OPTIONS}
_INDEX = {"type": "integer", "minimum": 0, "maximum": TOTAL_LIMIT - 1}
_COUNT = {"type": "integer", "minimum": 1, "maximum": TOTAL_LIMIT}
_OFFSETS = _array({**_INDEX, "maximum": PAGE_LIMIT - 1}, 0, PAGE_LIMIT)
_ROW = _object({
    "body_index": {**_INDEX, "maximum": MAX_BODIES - 1}, "edge_index": _INDEX,
    "edge": _descriptor(_EDGE), "length_mm": _POSITIVE,
    "adjacent_areas_mm2": _array(_POSITIVE, 2, 2),
})
FIELDS = {
    "scope": {"enum": ["solids", "face-boundary"]},
    "edge_counts": _array(_COUNT, 1, MAX_BODIES), "total_edge_count": _COUNT,
    "offset": _INDEX, "page_size": _SIZE, "visited_count": _SIZE, "has_more": {"type": "boolean"},
    "area_accuracy": {"const": "approximate"}, "edges": _array(_ROW, 1, PAGE_LIMIT),
    "observation": _OBSERVATION,
}
EXTRA = {**OPTIONS, "cursor": CURSOR, "next_cursor": CURSOR, "face_area_mm2": _POSITIVE,
         "short_edge_offsets": _OFFSETS, "small_face_offsets": _OFFSETS}


def _check(ok, message):
    if not ok:
        raise ValueError("edge page " + message)


def validate_request(params, document_id, stamp):
    _check(type(document_id) is str and fullmatch(r"d-[a-z0-9]{6}", document_id), "requires explicit document ID")
    _check(type(stamp) is int and stamp >= 0, "requires update stamp")
    for key in ("cursor", "face_id"):
        if key in params:
            _check(fullmatch(PARAMETERS[key]["pattern"], params[key]), "invalid " + key)


def threshold_hits(rows, options):
    """Each hit identifies an edge, even if both its sides are small."""
    hits = {}
    if "short_edge_mm" in options:
        hits["short_edge_offsets"] = [i for i, r in enumerate(rows) if r["length_mm"] <= options["short_edge_mm"]]
    if "small_face_mm2" in options:
        hits["small_face_offsets"] = [i for i, r in enumerate(rows)
                                      if min(r["adjacent_areas_mm2"]) <= options["small_face_mm2"]]
    return hits


def validate_length(edge, length):
    data, kind = edge["parameter_data"], edge["curve_kind"]
    chord = math.dist(data["start_point_mm"], data["end_point_mm"])
    _check(math.isfinite(length) and length > 0 and length + 1e-6 >= chord, "invalid trimmed length")
    span = data["u_max_native"] - data["u_min_native"]
    if kind == "line":
        _check(abs(length - chord) <= 1e-6 and abs(length - span * 1000) <= 1e-6,
               "line length differs from endpoints or trim")
    if kind == "circle":
        radius = edge["curve_geometry"]["circle"]["radius_mm"]
        _check(abs(length - radius * span) <= 1e-6, "arc length differs from trim")


def validate(result):
    if not result["ok"]:
        _check(not ((set(FIELDS) - {"observation"} | set(EXTRA)) & result.keys()), "partial read on failure")
        return
    counts, rows = result["edge_counts"], result["edges"]
    offset, size, total = result["offset"], result["page_size"], result["total_edge_count"]
    _check(all(type(i) is int for i in (*counts, offset, size, total, result["visited_count"])), "invalid counts")
    _check(sum(counts) == total and offset % size == 0
           and min(size, total - offset) == result["visited_count"] == len(rows)
           and (offset + len(rows) < total) == result["has_more"] == ("next_cursor" in result)
           and (offset > 0) == ("cursor" in result)
           and ("cursor" not in result or result["cursor"] != result.get("next_cursor")), "inconsistent extent")
    local = result["scope"] == "face-boundary"
    _check(local == ("face_id" in result) == ("face_area_mm2" in result)
           and (not local or len(counts) == 1), "inconsistent local scope")
    for position, row in enumerate(rows, offset):
        b, i = row["body_index"], row["edge_index"]
        _check(type(b) is int and type(i) is int and b < len(counts) and i < counts[b]
               and sum(counts[:b]) + i == position, "missing or repeated position")
        validate_length(row["edge"], row["length_mm"])
        _check(all(math.isfinite(a) for a in row["adjacent_areas_mm2"]), "invalid adjacent area")
        if local:
            _check(any(math.isclose(result["face_area_mm2"], a, rel_tol=1e-10, abs_tol=1e-12)
                       for a in row["adjacent_areas_mm2"]), "target face area differs")
    hits = threshold_hits(rows, result)
    for key in ("short_edge_offsets", "small_face_offsets"):
        _check(result.get(key) == hits.get(key) and all(type(i) is int for i in result.get(key, ())),
               "invalid threshold offsets")
    _check(not result["observation"]["before"]["editing"], "during sketch edit")
    validate_entity_semantics("entity.list", dict(ok=True, document=result["document"],
        scope="single-solid-part-edges", observation=result["observation"],
        entities=[row["edge"] for row in rows], edge_count=len(rows)))


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    _check(response["request_id"] == request["request_id"], "request ID mismatch")
    if "result" not in response:
        _check(not response["success"], "missing result")
        return
    result = response["result"]
    validate_operation_result(name, result)
    _check(result["ok"] is response["success"] and result.get("session_id") == request["session_id"],
           "session or status mismatch")
    if "document" in result:
        _check(result["document"]["document_id"] == request["document_id"], "document mismatch")
    if result["ok"]:
        params = request["parameters"]
        _check(result["document"]["update_stamp"] == request["expected_update_stamp"], "stamp mismatch")
        _check(result.get("cursor") == params.get("cursor"), "cursor mismatch")
        for key in (*OPTIONS, "page_size"):
            if "cursor" not in params or key in params:
                default = DEFAULT_SIZE if key == "page_size" else None
                _check(result.get(key) == params.get(key, default), key + " mismatch")
