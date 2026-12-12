"""Predict a rigid component pose offline. Rotate in the root frame, then translate."""
import argparse
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from swcli import assembly_pose
from swcli.cli import _strict_json


MAX_BYTES = 1024 * 1024
TOL = 1e-10
SAMPLES = [[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]]


def vector(values, field, size=3):
    if (type(values) is not list or len(values) != size or
            any(type(x) not in (int, float) or not math.isfinite(x) or
                (type(x) is int and int(float(x)) != x) for x in values)):
        raise ValueError(f"{field} must contain {size} finite numbers")
    return [float(x) for x in values]


def cross(a, b):
    x, y, z = a
    u, v, w = b
    return [y*w - z*v, z*u - x*w, x*v - y*u]


def dot(a, b):
    return math.fsum(x*y for x, y in zip(a, b))


def rigid(values):
    t = vector(values, "Transform2", 16)
    if t[12:] != [1, 0, 0, 0]:
        raise ValueError("Transform2 requires unit scale and three zero reserved entries")
    rows = [t[i:i+3] for i in (0, 3, 6)]
    if (any(not math.isclose(dot(a, b), float(i == j), rel_tol=0, abs_tol=TOL)
            for i, a in enumerate(rows) for j, b in enumerate(rows))
            or not math.isclose(dot(cross(*rows[:2]), rows[2]), 1, rel_tol=0, abs_tol=TOL)):
        raise ValueError("expected an orthonormal right-handed basis")
    return rows, vector([v * 1000 for v in t[9:12]], "root origin in mm")


def rotation(spec):
    if type(spec) is not dict or set(spec) != {"axis_root", "angle_deg", "pivot_root_mm"}:
        raise ValueError("rotation requires axis_root, angle_deg and pivot_root_mm")
    axis = vector(spec["axis_root"], "axis_root")
    pivot = vector(spec["pivot_root_mm"], "pivot_root_mm")
    angle, = vector([spec["angle_deg"]], "angle_deg", 1)
    scale = max(map(abs, axis))
    if not scale:
        raise ValueError("rotation axis cannot be zero")
    scaled = [x/scale for x in axis]
    norm = math.hypot(*scaled)
    unit = [x/norm for x in scaled]
    degrees = math.remainder(angle, 360)
    radians = math.radians(degrees)
    if degrees and not radians:
        raise ValueError("angle underflows in radians")
    sine = 0. if abs(degrees) == 180 else math.sin(radians)
    one_minus_cosine = 1. if abs(degrees) == 90 else 2 * math.sin(radians/2)**2

    def rotate(v, center=(0., 0., 0.)):
        # Rodrigues in root coordinates. Apply only the displacement to v so
        # a distant pivot does not erase small coordinates on the rotation axis.
        if not degrees:
            return v
        normal = cross(unit, [x-p for x, p in zip(v, center)])
        tangent = cross(unit, normal)
        return [math.fsum([x, sine*y, one_minus_cosine*z]) for x, y, z in zip(v, normal, tangent)]

    return pivot, rotate


def samples(points, rows, origin):
    return [vector([math.fsum([offset, dot(point, column)])
                    for offset, column in zip(origin, zip(*rows))], "predicted point") for point in points]


def check_token(token):
    try:
        value = Decimal(token)
    except InvalidOperation as exc:
        raise ValueError("invalid JSON decimal") from exc
    if value and not float(value):
        raise ValueError("nonzero JSON value underflows")


def plan_pose(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError("pose input exceeds 1 MiB")
    text = raw.decode("utf-8-sig")
    params = _strict_json(text)
    json.loads(text, parse_float=check_token)
    allowed = {"current_transform", "root_translation_mm", "rotation", "local_points_mm"}
    if (type(params) is not dict or "current_transform" not in params or set(params) - allowed
            or not ({"rotation", "root_translation_mm"} & set(params))):
        raise ValueError("supply current_transform, rotation and/or root_translation_mm, optional local_points_mm")
    rows, origin = rigid(params["current_transform"])
    delta = vector(params.get("root_translation_mm", [0, 0, 0]), "root_translation_mm")
    points = params.get("local_points_mm", SAMPLES)
    if type(points) is not list or not points:
        raise ValueError("local_points_mm requires a nonempty array of points")
    points = [vector(p, "local point") for p in points]
    new_rows, turned = rows, origin
    if "rotation" in params:
        pivot, rotate = rotation(params["rotation"])
        new_rows = [rotate(row) for row in rows]
        turned = rotate(origin, pivot)
    moved = vector([x+d for x, d in zip(turned, delta)], "translated origin")
    if any((d and x == y) or (y and not y/1000) for x, y, d in zip(turned, moved, delta)):
        raise ValueError("translation is unrepresentable in Transform2")
    expected = [x for row in new_rows for x in row] + [x/1000 for x in moved] + [1, 0, 0, 0]
    final_rows, final_origin = rigid(expected)
    return {
        "offline": True, "executed": False, "measured": False, "write_authorized": False,
        "order": ["rotate_about_root_axis_at_pivot", "translate_in_root"],
        "expected_transform": expected,
        "local_points_mm": points,
        "current_root_points_mm": samples(points, rows, origin),
        "expected_root_points_mm": samples(points, final_rows, final_origin),
        "public_boundary": {
            "scope": assembly_pose.SCOPE, "operations": list(assembly_pose.OPERATIONS),
            "accepts_custom_transform": False, "root_translation_mm": [5, -2, 1],
            "root_z_deg_about_instance_origin": 90,
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parameters", nargs="?", default="-", help="UTF-8 JSON file or - for stdin")
    args = parser.parse_args(argv)
    try:
        if args.parameters == "-":
            raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        else:
            with open(args.parameters, "rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
        result = json.dumps(plan_pose(raw), allow_nan=False)
    except (OSError, ValueError, OverflowError, RecursionError) as exc:
        print(f"Cannot plan component pose: {exc}", file=sys.stderr)
        return 2
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
