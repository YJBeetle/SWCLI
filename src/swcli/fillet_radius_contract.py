"""F17 candidate contract; portable checks are not native acceptance evidence."""
import base64
import math

OPERATION = "feature.set-fillet-radius"
SOURCE_RADIUS_MM = 2.0
TARGET_RADII_MM = (1.5, 2.5, 3.0)
SMALL_RADIUS_MIN_MM = 0.1
SMALL_RADIUS_MAX_MM = 0.3
GEOMETRY_TOLERANCE_MM = 1e-5
DESCRIPTION = (
    "Edit a single-edge circular fillet or a reopened pair of distinct vertical edges in one fillet to 0.1–0.3 mm inclusive, 1.5, 2.5 or 3 mm. "
    "The radius change must exceed 0.00002 mm. "
    "After successful edit and explicit save, pass expected_radius_mm equal to the last verified target. "
    "Reopening requires references, reopen_sha256 and expected_radius_mm. Requires the current session/lease, exact native identities, a clean active "
    "40 x 30 x 10 mm part and complete geometry checks. Native Windows 33.5.0 only; "
    "Windows acceptance pending. No retry, save, target repair or general radius editing."
)
MUTATION_KEYS = ("selection_access_attempted", "setter_attempted", "commit_attempted",
                 "committed", "may_have_changed")


def volume(radius, *, paired=False):
    return 12000 - (2 if paired else 1) * (1 - math.pi / 4) * radius * radius * 10


def area(radius, *, paired=False):
    if paired:
        return 2 * area(radius) - 3800
    return 2 * (1200 - (1 - math.pi / 4) * radius * radius) + 10 * (140 - 2 * radius + math.pi * radius / 2)


def number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def radius_schema(*, source=False):
    discrete = [SOURCE_RADIUS_MM, *TARGET_RADII_MM] if source else list(TARGET_RADII_MM)
    return {"type": "number", "anyOf": [
        {"type": "number", "enum": discrete},
        {"type": "number", "minimum": SMALL_RADIUS_MIN_MM, "maximum": SMALL_RADIUS_MAX_MM,
         # Some Python schema validators accept NaN under both inclusive bounds.
         "not": {"exclusiveMinimum": SMALL_RADIUS_MAX_MM}},
    ]}


def supported_radius(value, *, source=False):
    return number(value) and (
        SMALL_RADIUS_MIN_MM <= value <= SMALL_RADIUS_MAX_MM
        or value in TARGET_RADII_MM or (source and value == SOURCE_RADIUS_MM)
    )


def distinct_radii(source, target):
    # The two observed cylinder-radius tolerance intervals must not overlap.
    # Account for rounding both decimal inputs at the exact separation limit.
    rounding = max(math.ulp(source), math.ulp(target))
    return abs(target - source) > 2 * GEOMETRY_TOLERANCE_MM + rounding


def close(value, expected, tolerance=GEOMETRY_TOLERANCE_MM):
    return number(value) and abs(value - expected) <= tolerance


def vector(value, expected, tolerance=1e-5):
    return isinstance(value, (list, tuple)) and len(value) == len(expected) and all(
        close(a, b, tolerance) for a, b in zip(value, expected))


BOX_CORNERS = ((-1, -1), (1, -1), (1, 1), (-1, 1))


def vertical_corner(row):
    if row["curve_kind"] == "line":
        data = row["parameter_data"]
        points = sorted((data["start_point_mm"], data["end_point_mm"]), key=lambda p: p[2])
        for x, y in BOX_CORNERS:
            if all(vector(point, [20*x, 15*y, z]) for point, z in zip(points, (0, 10))):
                return x, y
    return None


def expected_edges(radius, *, paired=False, first_corner=(1, 1), second_corner=(-1, -1)):
    """Analytic prism boundary, not a topology identity selector."""
    for corner in (first_corner, second_corner):
        if not (type(corner) is tuple and len(corner) == 2
                and all(type(sign) is int and sign in (-1, 1) for sign in corner)):
            raise ValueError("invalid fillet corner")
    if first_corner == second_corner or (not paired and (first_corner != (1, 1) or second_corner != (-1, -1))):
        raise ValueError("invalid fillet corner layout")
    rounds = {first_corner: "round"}
    if paired:
        rounds[second_corner] = "round-"

    # Walk the cap counterclockwise from y-. Each side starts at its own
    # tangent point and, if rounded at the far end, is followed by an arc.
    points, sides = [], []
    corners = BOX_CORNERS
    for i, side in enumerate(("y-", "x+", "y+", "x-")):
        start, end = corners[i], corners[(i+1) % 4]
        dx, dy = (radius, 0) if side.startswith("y") else (0, radius)
        sx, sy = start
        points.append((sx*(20-dx), sy*(15-dy)) if start in rounds else (sx*20, sy*15))
        sides.append(side)
        if end in rounds:
            ex, ey = end
            points.append((ex*(20-dx), ey*(15-dy)))
            sides.append(rounds[end])
    rows = []
    for z, cap in ((0, "z-"), (10, "z+")):
        for i, side in enumerate(sides):
            rows.append((f"{side}@{z}", [(*points[i], z), (*points[(i+1) % len(sides)], z)],
                         {side, cap}, "circle" if side.startswith("round") else "line"))
    for i, point in enumerate(points):
        rows.append((f"vertical-{i}", [(*point, 0), (*point, 10)],
                     {sides[(i-1) % len(sides)], sides[i]}, "line"))
    return rows


def _object(fields, required=None):
    return {"type": "object", "additionalProperties": False, "properties": fields,
            "required": list(fields if required is None else required)}


ROLES = ("fillet", "edge", "support_x", "support_y")
REFERENCES = _object({key: {"type": "string", "minLength": 4, "maxLength": 87384} for key in ROLES})


SECOND_ROLES = ("second_edge", "second_support_x", "second_support_y")
EDIT_REFERENCES = _object({**REFERENCES["properties"], **{
    key: REFERENCES["properties"]["edge"] for key in SECOND_ROLES}}, required=ROLES)
EDIT_REFERENCES["dependentRequired"] = {
    key: [k for k in SECOND_ROLES if k != key] for key in SECOND_ROLES}


def support_signs(first, second):
    """Relative signs only. The host verifies each absolute corner and support."""
    corner = tuple(1 if a == b else -1 for a, b in zip(first, second))
    if corner not in ((-1, -1), (-1, 1), (1, -1)):
        raise ValueError("invalid shared fillet supports")
    return corner


def reference_signs(refs):
    corner = support_signs([refs[k] for k in ROLES[2:]], [refs[k] for k in SECOND_ROLES[1:]])
    if len(set(refs.values())) != len(refs) - corner.count(1):
        raise ValueError("unexpected duplicate fillet references")
    return corner


def decode_references(values):
    if type(values) is not dict or set(values) not in (set(ROLES), set(ROLES + SECOND_ROLES)):
        raise ValueError("expected the original fillet, edge and both support references")
    decoded = {}
    for role, value in values.items():
        if type(value) is not str or not 4 <= len(value) <= 87384:
            raise ValueError("invalid fillet reference length")
        raw = base64.b64decode(value, validate=True)
        if not 0 < len(raw) <= 65536 or base64.b64encode(raw).decode("ascii") != value:
            raise ValueError("noncanonical fillet reference")
        decoded[role] = raw
    if "second_edge" in decoded:
        reference_signs(decoded)
    return decoded


DEFINITION_SCHEMA = _object({
    "radius_mm": {"type": "number"}, "type": {"type": "integer", "const": 0},
    "profile": {"const": "circular"}, "edge_count": {"type": "integer", "enum": [1, 2]},
    **{key: {"const": False} for key in ("asymmetric", "multiple_radius", "constant_width",
        "curvature_continuous", "partial_edge", "tangent_propagation")},
})
GEOMETRY_SCHEMA = _object({
    "radius_mm": {"type": "number"}, "volume_mm3": {"type": "number"}, "area_mm2": {"type": "number"},
    **{key: {"type": "integer", "enum": value} for key, value in
       (("face_count", [7, 8]), ("edge_count", [15, 18]), ("vertex_count", [10, 12]), ("tangent_sample_count", [6, 12]))},
    **{key: {"const": True} for key in ("complete", "adjacency_verified", "tangency_verified")},
})
OBSERVATION_SCHEMA = _object({"definition": DEFINITION_SCHEMA, "geometry": GEOMETRY_SCHEMA})
RESULT_FIELDS = {
    "feature_id": {"type": "string", "pattern": "^f-[a-z0-9]{6}$"},
    "radius_mm": radius_schema(),
    "expected_radius_mm": radius_schema(source=True),
    "native_acceptance": {"const": False},
    "mutation": _object({key: {"type": "boolean"} for key in MUTATION_KEYS}),
    "ticket_consumed": {"type": "boolean"},
    "rollback_restored": {"type": ["boolean", "null"]},
    "cleanup_errors": {"type": "array", "items": _object({"stage": {"type": "string"}, "error": {"type": "string"}})},
    "before": OBSERVATION_SCHEMA, "after": OBSERVATION_SCHEMA,
}
SUCCESS_REQUIRED = ("document", "feature_id", "radius_mm", "native_acceptance", "mutation",
                    "ticket_consumed", "rollback_restored", "cleanup_errors", "before", "after")


def refine_result_schema(schema):
    schema["required"].extend(SUCCESS_REQUIRED[1:8])
    schema["then"]["properties"] = {
        "mutation": {"properties": {key: {"const": True} for key in MUTATION_KEYS}},
        "ticket_consumed": {"const": True}, "rollback_restored": {"const": True},
        "cleanup_errors": {"maxItems": 0},
    }


def validate_result(result):
    m = result["mutation"]
    if m["committed"] and not m["commit_attempted"]:
        raise ValueError("fillet commit cannot precede commit attempt")
    if m["commit_attempted"] and not m["setter_attempted"]:
        raise ValueError("fillet commit cannot precede radius setter")
    if m["setter_attempted"] and not (m["selection_access_attempted"] and m["may_have_changed"] and result["ticket_consumed"]):
        raise ValueError("fillet possible write requires consumed authority and mutation evidence")
    if result["cleanup_errors"] and not m["may_have_changed"]:
        raise ValueError("fillet cleanup failure cannot claim no possible change")
    if result["ok"]:
        source = result.get("expected_radius_mm", SOURCE_RADIUS_MM)
        if not distinct_radii(source, result["radius_mm"]):
            raise ValueError("fillet radius change must exceed 0.00002 mm")
        paired = result["before"]["definition"]["edge_count"] == 2
        counts = (8, 18, 12, 12) if paired else (7, 15, 10, 6)
        for key, radius in (("before", source), ("after", result["radius_mm"])):
            observation = result[key]
            geometry = observation["geometry"]
            if (observation["definition"]["edge_count"] != (2 if paired else 1)
                    or tuple(geometry[k] for k in ("face_count", "edge_count", "vertex_count",
                                                   "tangent_sample_count")) != counts):
                raise ValueError("fillet topology differs from the selected edges")
            if not (close(observation["definition"]["radius_mm"], radius, 1e-9)
                    and close(geometry["radius_mm"], radius, 1e-9)
                    and close(geometry["volume_mm3"], volume(radius, paired=paired))
                    and close(geometry["area_mm2"], area(radius, paired=paired))):
                raise ValueError("fillet result differs from the fixed analytic fixture")
