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
    total, offset = sum(counts), result["offset"]
    end = min(offset + result["page_size"], total)
    if (total != result["total_face_count"] or end - offset != result["visited_count"]
            or (end < total) != result["has_more"] or (end < total) != ("next_cursor" in result)):
        raise ValueError("inconsistent traversal extent or continuation")
    rows, kind = result["faces"], result["surface_kind"]
    previous = offset - 1
    for row in rows:
        b, i = row["body_index"], row["face_index"]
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
