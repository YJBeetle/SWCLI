"""Read-only solid-volume differences in a common model frame."""
import math

from .entity_contracts import _object
from .multibody_reference_contracts import MAX_BODIES
from .sample_comparison import DOC, XYZ

OP = "entity.volume-diff"
PARAMETERS = {
    "other_document_id": DOC, "other_update_stamp": {"type": "integer", "minimum": 0},
    "translation_mm": {**XYZ, "items": {"type": "number", "minimum": -1e6, "maximum": 1e6}},
}
NONNEGATIVE = {"type": "number", "minimum": 0}
MASS = {"centroid_mm": XYZ, "volume_mm3": NONNEGATIVE}
INDEX = {"type": "integer", "minimum": 0, "maximum": MAX_BODIES - 1}
PIECE = _object({**MASS, "body_index": INDEX, "other_body_index": INDEX})
BODIES = {"type": "array", "minItems": 1, "maxItems": MAX_BODIES, "items": _object(MASS)}
FIELDS = {
    **PARAMETERS, "coordinate_system": {"const": "part-model"},
    "configuration": {"type": "string", "minLength": 1},
    "other_configuration": {"type": "string", "minLength": 1},
    "bodies": BODIES, "translated_bodies": BODIES,
    "intersections": {"type": "array", "maxItems": 256, "items": PIECE},
    "intersection_mm3": NONNEGATIVE, "added_mm3": NONNEGATIVE,
    "removed_mm3": NONNEGATIVE, "net_mm3": {"type": "number"},
}


def totals(left, right, pieces):
    for row in (*left, *right, *pieces):
        if not all(math.isfinite(v) for v in (*row["centroid_mm"], row["volume_mm3"])) or row["volume_mm3"] <= 0:
            raise ValueError("invalid solid properties")
    for bodies, key in ((left, "body_index"), (right, "other_body_index")):
        if any(not 0 <= p[key] < len(bodies) for p in pieces):
            raise ValueError("intersection outside body list")
        for i, body in enumerate(bodies):
            overlap = math.fsum(p["volume_mm3"] for p in pieces if p[key] == i)
            if overlap > body["volume_mm3"] * (1 + 1e-9):
                raise ValueError("intersection larger than its source solid")
    a, b, shared = (math.fsum(row["volume_mm3"] for row in group) for group in (left, right, pieces))
    return dict(intersection_mm3=shared, added_mm3=max(0., b-shared),
                removed_mm3=max(0., a-shared), net_mm3=b-a)


def validate_result(result):
    if result["document"]["document_id"] == result["other_document_id"]:
        raise ValueError("expected distinct documents")
    expected = totals(result["bodies"], result["translated_bodies"], result["intersections"])
    if any(not math.isclose(result[k], v, rel_tol=1e-12) for k, v in expected.items()):
        raise ValueError("inconsistent solid-volume differences")
