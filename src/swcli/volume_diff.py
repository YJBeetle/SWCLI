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
ROTATION = {
    "rotation_axis": {**XYZ, "items": {"type": "number", "minimum": -1, "maximum": 1}},
    "pivot_mm": PARAMETERS["translation_mm"],
    "angle_deg": {"type": "number", "minimum": -360, "maximum": 360},
}


def validate_rotation(params):
    keys = ROTATION.keys() & params.keys()
    if keys and (keys != ROTATION.keys() or abs(math.hypot(*params["rotation_axis"]) - 1.) > 1e-10):
        raise ValueError("supply a unit rotation axis, pivot in mm and angle in degrees together")


def transform_point(params, point):
    """Right-handed rotation about a part-model pivot, then translation."""
    delta = params["translation_mm"]
    if "rotation_axis" not in params:
        return [x+d for x, d in zip(point, delta)]
    axis, pivot = params["rotation_axis"], params["pivot_mm"]
    angle = math.radians(params["angle_deg"])
    c, s = math.cos(angle), math.sin(angle)
    norm = math.hypot(*axis)
    u = [x/norm for x in axis]
    v = [x-p for x, p in zip(point, pivot)]
    dot = sum(a*b for a, b in zip(u, v))
    cross = (u[1]*v[2] - u[2]*v[1], u[2]*v[0] - u[0]*v[2], u[0]*v[1] - u[1]*v[0])
    return [pivot[i] + c*v[i] + s*cross[i]
            + (1-c)*dot*u[i] + delta[i] for i in range(3)]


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


def totals(left, right, pieces, *, excesses=None):
    for row in (*left, *right, *pieces):
        if not all(math.isfinite(v) for v in (*row["centroid_mm"], row["volume_mm3"])) or row["volume_mm3"] <= 0:
            raise ValueError("invalid solid properties")
    exceeded = False
    sides = (("source", left, "body_index", "other_body_index"),
             ("other", right, "other_body_index", "body_index"))
    for side, bodies, key, counterpart_key in sides:
        if any(not 0 <= p[key] < len(bodies) for p in pieces):
            raise ValueError("intersection outside body list")
        for i, body in enumerate(bodies):
            contributions = [piece for piece in pieces if piece[key] == i]
            overlap = math.fsum(piece["volume_mm3"] for piece in contributions)
            limit = body["volume_mm3"] * (1 + 1e-9)
            if overlap > limit:
                exceeded = True
                if excesses is not None:
                    by_counterpart = {}
                    for piece in contributions:
                        by_counterpart.setdefault(piece[counterpart_key], []).append(piece["volume_mm3"])
                    counterpart_contributions = [
                        dict(body_index=index, piece_count=len(volumes), overlap_mm3=math.fsum(volumes))
                        for index, volumes in sorted(by_counterpart.items())
                    ]
                    excesses.append(dict(side=side, body_index=i, copy_mm3=body["volume_mm3"], limit_mm3=limit,
                                         overlap_mm3=overlap, excess_mm3=overlap-body["volume_mm3"],
                                         piece_count=len(contributions),
                                         counterpart_contributions=counterpart_contributions))
    if exceeded:
        raise ValueError("intersection larger than its source solid")
    a, b, shared = (math.fsum(row["volume_mm3"] for row in group) for group in (left, right, pieces))
    return dict(intersection_mm3=shared, added_mm3=max(0., b-shared),
                removed_mm3=max(0., a-shared), net_mm3=b-a)


def validate_result(result):
    validate_rotation(result)
    if result["document"]["document_id"] == result["other_document_id"]:
        raise ValueError("expected distinct documents")
    expected = totals(result["bodies"], result["translated_bodies"], result["intersections"])
    if any(not math.isclose(result[k], v, rel_tol=1e-12) for k, v in expected.items()):
        raise ValueError("inconsistent solid-volume differences")
