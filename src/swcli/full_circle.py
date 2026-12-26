"""Single through hole on a planar-ended principal-axis cylinder. Dimensions in mm."""

import math

OP = "feature.full-circle-pattern"
OPERATIONS = (OP,)
DESCRIPTION = ("Pattern the sole axial through-all Cut on a circular disk around its outer cylindrical "
               "face. Supply the registered seed feature and outer face IDs, 2-60 total instances "
               "including the seed. Omit principal_axis for Z (XY), or choose x (YZ) or y (ZX). "
               "Equal spacing over 360 degrees, no intersecting holes.")
COUNT = {"type": "integer", "minimum": 2, "maximum": 60}
AXIS = {"type": "string", "enum": ["x", "y"]}
_PAIR = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
_DIMENSIONS = ("outer_radius_mm", "hole_radius_mm", "depth_mm")
_COMMON = {
    **{k: {"const": True} for k in ("passed", "axis_matches", "seed_matches", "equal_spacing")},
    "total_instances": COUNT,
    **{k: {"type": "number", "exclusiveMinimum": 0} for k in _DIMENSIONS},
}
_CENTERS = {"type": "array", "items": _PAIR, "minItems": 2, "maxItems": 60}
PROOF = {**_COMMON, "axis_xy_mm": _PAIR, "seed_xy_mm": _PAIR, "hole_centers_xy_mm": _CENTERS}
UV_PROOF = {
    **_COMMON, "principal_axis": AXIS, "axis_uv_mm": _PAIR, "seed_uv_mm": _PAIR,
    "hole_centers_uv_mm": _CENTERS,
}


def _check(condition, reason):
    if not condition:
        raise ValueError(reason)


def axis_of(mapping):
    """Only omission denotes the legacy Z axis on the wire."""
    if "principal_axis" not in mapping:
        return None
    axis = mapping["principal_axis"]
    _check(axis in AXIS["enum"], "invalid principal_axis")
    return axis


def coordinate_keys(principal_axis):
    if principal_axis is None:
        return "axis_xy_mm", "seed_xy_mm", "hole_centers_xy_mm"
    _check(principal_axis in AXIS["enum"], "invalid principal_axis")
    return "axis_uv_mm", "seed_uv_mm", "hole_centers_uv_mm"


def project(point, principal_axis):
    """Rotate XYZ into right-handed (u, v, axial) coordinates."""
    x, y, z = point
    if principal_axis is None:
        return x, y, z
    _check(principal_axis in AXIS["enum"], "invalid principal_axis")
    return (y, z, x) if principal_axis == "x" else (z, x, y)


def _close(a, b, tolerance=1e-5):
    return math.isfinite(a) and math.isfinite(b) and abs(a - b) <= tolerance


def _plan(proof, count):
    _check(type(count) is int and 2 <= count <= 60, "expected 2-60 total instances")
    outer, hole, depth = (proof[k] for k in _DIMENSIONS)
    axis_key, seed_key, _ = coordinate_keys(axis_of(proof))
    x, y = proof[axis_key]
    sx, sy = proof[seed_key]
    _check(all(math.isfinite(v) for v in (outer, hole, depth, x, y, sx, sy))
           and min(outer, hole, depth) > 1e-5, "invalid cylinder dimensions")
    dx, dy = sx - x, sy - y
    orbit = math.hypot(dx, dy)
    _check(orbit + hole + 1e-5 < outer, "hole touches or crosses disk boundary")
    _check(orbit * math.sin(math.pi / count) > hole + 1e-5, "holes overlap or touch")
    return [(x + dx * math.cos(t) - dy * math.sin(t), y + dx * math.sin(t) + dy * math.cos(t))
            for t in (i * math.tau / count for i in range(count))]


def _verify(proof, count, centers, volume):
    remaining = list(centers)
    for expected in _plan(proof, count)[:len(centers)]:
        matches = [i for i, point in enumerate(remaining) if math.dist(point, expected) <= 1e-5]
        _check(len(matches) == 1, "missing or ambiguous hole center")
        remaining.pop(matches[0])
    area = math.pi * (proof["outer_radius_mm"]**2 - len(centers) * proof["hole_radius_mm"]**2)
    _check(not remaining and _close(volume, area * proof["depth_mm"], 1e-4), "disk volume differs")
    return area


def inspect_disk(rows, volume_mm3, total_instances, before=None, *, principal_axis=None):
    """Verify complete face census, not a subset selected by position."""
    if before is not None:
        previous = axis_of(before)
        _check(principal_axis is None or principal_axis == previous, "disk principal_axis mismatch")
        principal_axis = previous
    axis_key, seed_key, centers_key = coordinate_keys(principal_axis)
    n = 1 if before is None else total_instances
    planes = [r for r in rows if r["surface_kind"] == "plane"]
    walls = [r for r in rows if r["surface_kind"] == "cylinder"]
    _check(len(rows) == n + 3 and len(planes) == 2 and len(walls) == n + 1,
           "one disk with axial through holes required")
    ends = sorted((r["surface_geometry"]["plane"] for r in planes),
                  key=lambda p: project(p["point_mm"], principal_axis)[2])
    for end, sign in zip(ends, (-1, 1)):
        _check(math.dist(project(end["outward_normal"], principal_axis), (0, 0, sign)) <= 1e-8,
               "expected opposite axial end faces")
    low, high = [project(end["point_mm"], principal_axis)[2] for end in ends]
    depth = high - low
    walls.sort(key=lambda r: r["surface_geometry"]["cylinder"]["radius_mm"], reverse=True)
    cylinders = [r["surface_geometry"]["cylinder"] for r in walls]
    centers = [list(project(c["axis_point_mm"], principal_axis)[:2]) for c in cylinders[1:]]
    axis = list(project(cylinders[0]["axis_point_mm"], principal_axis)[:2])
    outer, hole = [c["radius_mm"] for c in cylinders[:2]]
    for i, (row, cylinder) in enumerate(zip(walls, cylinders)):
        du, dv, dw = project(cylinder["axis_direction"], principal_axis)
        r = cylinder["radius_mm"]
        _check(math.hypot(du, dv) < 1e-8 and _close(abs(dw), 1, 1e-8)
               and (i == 0 or _close(r, hole, 1e-6))
               and _close(row["area_mm2"], math.tau * r * depth, 1e-4), "unexpected cylindrical wall")
    proof = dict(outer_radius_mm=outer, hole_radius_mm=hole, depth_mm=depth,
                 low_mm=low)
    proof[axis_key], proof[seed_key] = axis, centers[0]
    if principal_axis is not None:
        proof["principal_axis"] = principal_axis
    if before is not None:
        _check(all(_close(proof[k], before[k], 1e-6) for k in (*_DIMENSIONS, "low_mm"))
               and math.dist(axis, before[axis_key]) <= 1e-6, "disk geometry changed")
        proof = dict(before)
    area = _verify(proof, total_instances, centers, volume_mm3)
    _check(all(_close(r["area_mm2"], area, 1e-4) for r in planes), "incorrect disk end area")
    if before is None:
        return proof
    proof.pop("low_mm")
    proof[centers_key] = centers
    return dict(proof, total_instances=total_instances, passed=True, seed_matches=True,
                axis_matches=True, equal_spacing=True)


def validate_success(result):
    proof, count = result["verification"], result["total_instances"]
    principal_axis = axis_of(proof)
    _check(axis_of(result) == principal_axis, "pattern proof principal_axis mismatch")
    _, seed_key, centers_key = coordinate_keys(principal_axis)
    centers = proof[centers_key]
    _check(type(proof["total_instances"]) is int and proof["total_instances"] == count
           and len(centers) == count and result["feature_id"] != result["feature"]["feature_id"],
           "incorrect instance count or feature ID")
    _verify(proof, count, [proof[seed_key]], result["before_volume_mm3"])
    _verify(proof, count, centers, result["after_volume_mm3"])


def validate_reply(name, response, request):
    """Check the binding even when the host reports a partial write."""
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    _check(response["request_id"] == request["request_id"], "pattern request ID mismatch")
    if "result" not in response:
        _check(not response["success"], "missing pattern result")
        return
    result = response["result"]
    validate_operation_result(name, result)
    _check(result["ok"] is response["success"] and result.get("session_id") == request["session_id"],
           "pattern status or session mismatch")
    document = result["document"]
    _check(document["document_id"] == request["document_id"], "pattern document mismatch")
    for key in ("feature_id", "entity_id", "total_instances"):
        _check(result[key] == request["parameters"][key], f"pattern {key} mismatch")
    _check(axis_of(result) == axis_of(request["parameters"]), "pattern principal_axis mismatch")
    if result["ok"]:
        _check(document["update_stamp"] != request["expected_update_stamp"], "unchanged pattern stamp")
