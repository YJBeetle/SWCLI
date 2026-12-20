"""Pure geometry checks for concentric circles on circular planar faces."""

import math
import re

OP = "sketch.circle-on-face"
POINT = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}
PARAMS = {
    "entity_id": {"type": "string", "pattern": "^e-[a-z0-9]{6}$", "maxLength": 8},
    "center_mm": POINT,
    "radius_mm": {"type": "number", "exclusiveMinimum": 0},
}


def validate_request(values, document_id, stamp, lease_id):
    for value, pattern in ((document_id, r"d-[a-z0-9]{6}"), (lease_id, r"l-[a-z0-9]{12}"),
                           (values["entity_id"], r"e-[a-z0-9]{6}")):
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise ValueError("explicit document, face and lease required")
    if type(stamp) is not int or stamp < 0:
        raise ValueError("current document stamp required")
    _numbers(values["center_mm"], 3, "model center")
    radius, = _numbers([values["radius_mm"]], 1, "radius")
    if radius <= _LENGTH_TOLERANCE_MM:
        raise ValueError("radius below supported resolution")



_LENGTH_TOLERANCE_MM = 1e-6
_DIRECTION_TOLERANCE = 1e-9


def _numbers(values, count, label):
    if (not isinstance(values, (tuple, list)) or len(values) != count
            or any(type(value) not in (int, float) for value in values)):
        raise ValueError(f"invalid {label}")
    try:
        if all(math.isfinite(value) for value in values):
            return tuple(float(value) for value in values)
    except OverflowError:
        pass
    raise ValueError(f"nonfinite {label}")


def _dot(first, second):
    return sum(a * b for a, b in zip(first, second))


def _unit(values, label):
    direction = _numbers(values, 3, label)
    if abs(math.hypot(*direction) - 1.0) > _DIRECTION_TOLERANCE:
        raise ValueError(f"{label} must be a unit direction")
    return direction


def _parallel(first, second):
    return min(math.dist(first, second), math.dist(first, [-x for x in second])) <= _DIRECTION_TOLERANCE


def _frame(values, label):
    values = _numbers(values, 16, label)
    rows = (values[:3], values[3:6], values[6:9])
    a, b, c = rows
    cross = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
             a[0] * b[1] - a[1] * b[0])
    if (values[12] != 1.0 or any(values[13:])
            or any(abs(_dot(row, row) - 1.0) > _DIRECTION_TOLERANCE for row in rows)
            or abs(_dot(a, b)) > _DIRECTION_TOLERANCE
            or math.dist(cross, c) > _DIRECTION_TOLERANCE):
        raise ValueError(f"{label} must be a rigid right-handed SOLIDWORKS frame")
    return rows, values[9:12]


def _apply(frame, point):
    rows, translation_m = frame
    return tuple(_dot(point, column) + shift for column, shift in zip(zip(*rows), translation_m))


def _circle(loop, normal, plane_point, center):
    edge = loop.get("edge", {})
    geometry = edge.get("curve_geometry", {})
    if (loop.get("full_circle_verified") is not True or edge.get("kind") != "edge"
            or edge.get("curve_kind") != "circle" or geometry.get("available") is not True
            or geometry.get("coordinate_system") != "part-model"
            or geometry.get("boundary") != "untrimmed-curve"):
        raise ValueError("each face loop needs a verified complete circular edge")
    circle = geometry.get("circle", {})
    axis = _unit(circle.get("axis_direction"), "circle boundary axis")
    ring_center = _numbers(circle.get("center_mm"), 3, "circle boundary center in mm")
    radius, = _numbers([circle.get("radius_mm")], 1, "circle boundary radius in mm")
    offset = math.dist(ring_center, center)
    if (not _parallel(axis, normal) or radius <= _LENGTH_TOLERANCE_MM
            or abs(_dot(normal, [a - b for a, b in zip(ring_center, plane_point)])) > _LENGTH_TOLERANCE_MM
            or offset > _LENGTH_TOLERANCE_MM):
        raise ValueError("circular boundaries must be coplanar and concentric with the request")
    return radius, offset


def check_boundary(*, surface, loops, center_mm, radius_mm):
    """Return a sketch circle for a verified disk or concentric annulus.

    Supply the complete face loop census, each with native outer status,
    one analytic edge observation and independently proven full_circle_verified.
    An analytic circle alone may be a trimmed arc. The requested circumference
    must fit in the material band. On an annulus its center lies in the hole.
    This does not establish that a feature made from the circle will succeed.

    Surface, radius and center use part-model mm. The 16-value SOLIDWORKS
    ArrayData transforms carry translations in meters. The caller owns face
    identity, sketch support, state, and native trim verification.
    """
    if (surface.get("available") is not True or surface.get("coordinate_system") != "part-model"
            or surface.get("boundary") != "untrimmed-surface" or "plane" not in surface):
        raise ValueError("expected a verified analytic part-model plane")
    plane = surface["plane"]
    normal = _unit(plane.get("outward_normal"), "face normal")
    plane_point = _numbers(plane.get("point_mm"), 3, "face plane point in mm")
    center = _numbers(center_mm, 3, "requested model center in mm")
    radius, = _numbers([radius_mm], 1, "requested radius in mm")
    if abs(_dot(normal, [a - b for a, b in zip(center, plane_point)])) > _LENGTH_TOLERANCE_MM:
        raise ValueError("requested center is outside the support plane")
    if not isinstance(loops, (list, tuple)) or not 1 <= len(loops) <= 2:
        raise ValueError("expected one outer circle and at most one inner circle")
    radii = {}
    for loop in loops:
        outer = loop.get("outer")
        if type(outer) is not bool or outer in radii:
            raise ValueError("missing or duplicate native face loop role")
        radii[outer] = _circle(loop, normal, plane_point, center)
    if True not in radii:
        raise ValueError("expected an outer circular boundary")
    outer_radius, outer_offset = radii[True]
    inner_limit = 0.0
    if False in radii:
        inner_radius, inner_offset = radii[False]
        inner_limit = inner_radius + inner_offset
    if not inner_limit + _LENGTH_TOLERANCE_MM < radius < outer_radius - outer_offset - _LENGTH_TOLERANCE_MM:
        raise ValueError("requested circle lacks positive clearance from the face boundaries")

    return center, radius, normal


def prepare_face_circle(*, surface, loops, center_mm, radius_mm, model_to_sketch, sketch_to_model):
    """Map an admissible model circle through a verified pair of native transforms."""
    center, radius, normal = check_boundary(surface=surface, loops=loops, center_mm=center_mm, radius_mm=radius_mm)
    forward = _frame(model_to_sketch, "model-to-sketch transform")
    reverse = _frame(sketch_to_model, "sketch-to-model transform")
    center_m = tuple(value / 1000.0 for value in center)
    local_m = _apply(forward, center_m)
    length_tolerance_m = _LENGTH_TOLERANCE_MM / 1000.0
    if (not _parallel(reverse[0][2], normal)
            or not math.isfinite(local_m[2]) or abs(local_m[2]) > length_tolerance_m):
        raise ValueError("sketch XY plane differs from the face plane")

    # An affine basis proves the frame pair beyond one coincident center.
    for first, second, anchor in ((forward, reverse, center_m), (reverse, forward, local_m)):
        for offset in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)):
            point = tuple(value + step for value, step in zip(anchor, offset))
            if not math.dist(_apply(second, _apply(first, point)), point) <= length_tolerance_m:
                raise ValueError("sketch transforms do not round-trip")
    sketch_center_m = (*local_m[:2], 0.0)
    if not math.dist(_apply(reverse, sketch_center_m), center_m) <= length_tolerance_m:
        raise ValueError("projected sketch center does not round-trip")
    sketch_center_mm = tuple(value * 1000.0 for value in sketch_center_m)
    if not all(math.isfinite(value) for value in sketch_center_mm):
        raise ValueError("sketch center in mm overflowed")
    return {
        "center_sketch_mm": sketch_center_mm,
        "center_sketch_m": sketch_center_m,
        "radius_mm": radius,
        "radius_m": radius / 1000.0,
    }
