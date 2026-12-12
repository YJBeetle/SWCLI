"""Bounded public geometry contract for the three-loop front-plane blind boss."""
from fractions import Fraction
import math

from .contour_schemas import POINT, _record
from .multi_loop_geometry import validate_rectangle_with_holes


OPERATION = "feature.two-hole-plate"
MIN_DEPTH_MM, MAX_DEPTH_MM = 1, 50


def parameters():
    return dict(plane="front", lower_left_mm=dict(x=-10, y=-5), upper_right_mm=dict(x=10, y=5),
                holes=[dict(center_mm=dict(x=4, y=2), radius_mm=1),
                       dict(center_mm=dict(x=-3, y=-1), radius_mm=2)], depth_mm=10)


def validate(plane, lower_left_mm, upper_right_mm, holes, depth_mm):
    if plane != "front":
        raise ValueError("expected a front-plane plate")
    if type(depth_mm) not in (int, float) or not MIN_DEPTH_MM <= depth_mm <= MAX_DEPTH_MM:
        raise ValueError(f"plate depth must be between {MIN_DEPTH_MM} and {MAX_DEPTH_MM} mm")
    if not isinstance(holes, list) or len(holes) != 2:
        raise ValueError("expected exactly two circular holes")
    expected = validate_rectangle_with_holes(lower_left_mm, upper_right_mm, holes)
    left, bottom = expected.outer.vertices_mm[0]
    right, top = expected.outer.vertices_mm[2]
    if (left, bottom) != (-right, -top) or not (5 <= right <= 100 and 5 <= top <= 100):
        raise ValueError("expected an origin-centered rectangle with each side between 10 and 200 mm")
    first, second = expected.holes
    if first.center_mm <= second.center_mm:
        raise ValueError("order hole centers by descending X, then descending Y")

    # Match CreateCircleByRadius's unit conversion before any native edit.
    def center_m(hole):
        point = tuple(value / 1000 for value in hole.center_mm)
        if any(mm != 0 and m == 0 for mm, m in zip(hole.center_mm, point)):
            raise ValueError("nonzero hole center coordinate underflows in meters")
        return point

    if center_m(first) <= center_m(second):
        raise ValueError("hole center order changes when converted to meters")

    # Test the exact decimal values represented by the public JSON numbers.
    # Rounding the distance first can accept a web just under one millimetre.
    def number(v):
        return Fraction(str(v))

    for hole in expected.holes:
        if not 1 <= hole.radius_mm <= 25:
            raise ValueError("hole radius must be between 1 and 25 mm")
        if any(number(edge) - abs(number(center)) < number(hole.radius_mm) + 1
               for edge, center in zip((right, top), hole.center_mm)):
            raise ValueError("hole must clear every plate edge by at least 1 mm")
    separation2 = sum((number(a) - number(b)) ** 2 for a, b in zip(first.center_mm, second.center_mm))
    if separation2 < (number(first.radius_mm) + number(second.radius_mm) + 1) ** 2:
        raise ValueError("hole walls must be separated by at least 1 mm")
    return expected


def _corner(low, high):
    return _record(**{key: dict(type="number", minimum=low, maximum=high) for key in ("x", "y")})


def properties():
    return dict(plane=dict(type="string", enum=["front"]),
                lower_left_mm=_corner(-100, -5), upper_right_mm=_corner(5, 100),
                holes=dict(type="array", minItems=2, maxItems=2,
                           items=_record(center_mm=POINT, radius_mm=dict(type="number", minimum=1, maximum=25))),
                depth_mm=dict(type="number", minimum=MIN_DEPTH_MM, maximum=MAX_DEPTH_MM))


def verify_metrics(metrics, expected, *, depth_mm):
    def near(actual, target):
        return type(actual) in (int, float) and math.isclose(actual, target, rel_tol=0, abs_tol=1e-5)

    if (type(metrics["solid_body_count"]) is not int or metrics["solid_body_count"] != 1
            or not near(metrics["volume_mm3"], expected.area_mm2 * depth_mm)
            or not near(metrics["surface_area_mm2"], 2 * expected.area_mm2 + depth_mm * expected.perimeter_mm)
            or not all(near(metrics["centroid_mm"][axis], target)
                       for axis, target in zip("xyz", (*expected.centroid_mm, depth_mm / 2)))):
        raise RuntimeError("two-hole plate body count, volume, area or centroid differs")
