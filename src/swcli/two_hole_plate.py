"""Fixed public geometry contract for the three-loop front-plane blind boss."""
import math

from .contour_schemas import POINT, _record
from .multi_loop_geometry import validate_rectangle_with_holes


OPERATION = "feature.two-hole-plate"


def parameters():
    return dict(plane="front", lower_left_mm=dict(x=-10, y=-5), upper_right_mm=dict(x=10, y=5),
                holes=[dict(center_mm=dict(x=4, y=2), radius_mm=1),
                       dict(center_mm=dict(x=-3, y=-1), radius_mm=2)], depth_mm=10)


def validate(plane, lower_left_mm, upper_right_mm, holes, depth_mm):
    expected = validate_rectangle_with_holes(lower_left_mm, upper_right_mm, holes)
    if (type(depth_mm) not in (int, float)
            or dict(plane=plane, lower_left_mm=lower_left_mm, upper_right_mm=upper_right_mm,
                    holes=holes, depth_mm=depth_mm) != parameters()):
        raise ValueError("only the front 20 x 10 plate with holes (4,2,r1), (-3,-1,r2) and depth 10 mm is supported")
    return expected


def _fixed_point(point):
    return _record(**{key: dict(type="number", enum=[number]) for key, number in point.items()})


def properties():
    p = parameters()
    return dict(plane=dict(type="string", enum=["front"]),
                lower_left_mm=_fixed_point(p["lower_left_mm"]), upper_right_mm=_fixed_point(p["upper_right_mm"]),
                holes=dict(type="array", minItems=2, maxItems=2,
                           items=_record(center_mm=POINT, radius_mm=dict(type="number", exclusiveMinimum=0)),
                           prefixItems=[_record(center_mm=_fixed_point(h["center_mm"]),
                                                radius_mm=dict(type="number", enum=[h["radius_mm"]]))
                                        for h in p["holes"]]),
                depth_mm=dict(type="number", enum=[10]))


def verify_metrics(metrics, expected):
    def near(actual, target):
        return type(actual) in (int, float) and math.isclose(actual, target, rel_tol=0, abs_tol=1e-5)

    if (type(metrics["solid_body_count"]) is not int or metrics["solid_body_count"] != 1
            or not near(metrics["volume_mm3"], expected.area_mm2 * 10)
            or not near(metrics["surface_area_mm2"], 2 * expected.area_mm2 + 10 * expected.perimeter_mm)
            or not all(near(metrics["centroid_mm"][axis], target)
                       for axis, target in zip("xyz", (*expected.centroid_mm, 5)))):
        raise RuntimeError("two-hole plate body count, volume, area or centroid differs")
