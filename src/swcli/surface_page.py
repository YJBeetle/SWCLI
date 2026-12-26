"""Bounded reads of native face traversal positions. No edit handles."""

from .entity_contracts import _FACE, _OBSERVATION, _object, validate_entity_semantics
from .multibody_reference_contracts import MAX_BODIES, _array, _descriptor

OP = "entity.surface-page"
PAGE_LIMIT = 64
DEFAULT_SIZE = 32
TOTAL_LIMIT = 16384
KINDS = ("all", "plane", "cylinder", "cone", "unclassified")
CURSOR = {"type": "string", "pattern": "^sfpg-[0-9a-f]{32}$", "minLength": 37, "maxLength": 37}
_SIZE = {"type": "integer", "minimum": 1, "maximum": PAGE_LIMIT}
_KIND = {"type": "string", "enum": list(KINDS)}
PARAMETERS = {"page_size": _SIZE, "surface_kind": _KIND, "cursor": CURSOR}
_COUNT = {"type": "integer", "minimum": 1, "maximum": TOTAL_LIMIT}
_INDEX = {"type": "integer", "minimum": 0, "maximum": TOTAL_LIMIT - 1}
_ROW = _object({
    "body_index": {**_INDEX, "maximum": MAX_BODIES - 1},
    "face_index": _INDEX, "face": _descriptor(_FACE),
})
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


def validate(result):
    if not result["ok"]:
        if (set(FIELDS) - {"observation"} | {"next_cursor"}) & result.keys():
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
    rows, kind = result["faces"], result["surface_kind"]
    previous = offset - 1
    for row in rows:
        b, i = row["body_index"], row["face_index"]
        if type(b) is not int or type(i) is not int:
            raise ValueError("invalid face position")
        pos = sum(counts[:b]) + i
        if b >= len(counts) or i >= counts[b] or not previous < pos < end:
            raise ValueError("invalid or repeated traversal position")
        if kind != "all" and row["face"]["surface_kind"] != kind:
            raise ValueError("unexpected surface kind in filtered page")
        previous = pos
    if kind == "all" and len(rows) != end - offset:
        raise ValueError("missing face on unfiltered page")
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
    doc = result["document"]
    if (doc["document_id"] != request["document_id"] or doc["update_stamp"] != request["expected_update_stamp"]
            or ("cursor" in params) != (result["offset"] > 0)
            or result["offset"] % result["page_size"]
            or ("cursor" in params and params["cursor"] == result.get("next_cursor"))):
        raise ValueError("surface page document, stamp or continuation mismatch")
    for key, default in (("surface_kind", "all"), ("page_size", DEFAULT_SIZE)):
        if ("cursor" not in params or key in params) and params.get(key, default) != result[key]:
            raise ValueError(f"surface page {key} mismatch")
