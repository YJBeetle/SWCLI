"""K20 fixed four-loop candidate. Runtime checks are not native qualification."""
import math

from .contour_schemas import POINT, _record
from .multi_loop_geometry import validate_rectangle_with_holes

OPERATION = "feature.three-hole-plate"
INSPECT = "feature.three-hole-plate-inspect"
QUALIFICATION = "candidate-unqualified"
DESCRIPTION = (
    "K20 unqualified candidate: create one front-plane 40 x 30 x 10 mm blind boss "
    "from one rectangle and three complete circles at (-10,-5)/3, (6,-3)/2, (0,8)/1 mm. "
    "Requires an active blank unsaved part on native SOLIDWORKS 2025 SP5. "
    "Seven segments, four contours, region ownership and through-hole topology must read back; "
    "unknown native behavior is refused. Not a Cut, native Hole, or a depth-edit authorization."
)


def parameters():
    return dict(plane="front", lower_left_mm=dict(x=-20, y=-15), upper_right_mm=dict(x=20, y=15),
                holes=[dict(center_mm=dict(x=x, y=y), radius_mm=r)
                       for x, y, r in ((-10, -5, 3), (6, -3, 2), (0, 8, 1))], depth_mm=10)


def validate(plane, lower_left_mm, upper_right_mm, holes, depth_mm):
    if plane != "front" or type(depth_mm) not in (int, float) or depth_mm != 10:
        raise ValueError("K20 requires front plane and exactly 10 mm blind depth")
    if type(holes) is not list or len(holes) != 3:
        raise ValueError("K20 requires exactly three circular holes")
    expected = validate_rectangle_with_holes(lower_left_mm, upper_right_mm, holes)
    if (expected.outer.vertices_mm != ((-20, -15), (20, -15), (20, 15), (-20, 15))
            or sorted((*h.center_mm, h.radius_mm) for h in expected.holes)
            != sorted(((-10, -5, 3), (6, -3, 2), (0, 8, 1)))):
        raise ValueError("K20 accepts only the fixed 40 x 30 mm asymmetric three-hole profile")
    return expected


def properties():
    return dict(plane=dict(type="string", enum=["front"]),
                lower_left_mm=_record(x=dict(type="number", const=-20), y=dict(type="number", const=-15)),
                upper_right_mm=_record(x=dict(type="number", const=20), y=dict(type="number", const=15)),
                holes=dict(type="array", minItems=3, maxItems=3,
                           items=_record(center_mm=POINT, radius_mm=dict(type="number", minimum=1, maximum=3))),
                depth_mm=dict(type="number", const=10))


def near(actual, expected, tolerance=1e-5):
    return type(actual) in (int, float) and math.isfinite(actual) and math.isclose(
        actual, expected, rel_tol=0, abs_tol=tolerance)


def verify_metrics(metrics, expected):
    if (type(metrics["solid_body_count"]) is not int or metrics["solid_body_count"] != 1
            or not near(metrics["volume_mm3"], expected.area_mm2 * 10)
            or not near(metrics["surface_area_mm2"], 2 * expected.area_mm2 + 10 * expected.perimeter_mm)
            or not all(near(metrics["centroid_mm"][a], v)
                       for a, v in zip("xyz", (*expected.centroid_mm, 5)))):
        raise ValueError("K20 body count, volume, area or centroid differs")


def verify_result(result, *, writing):
    expected = validate(**result["dimensions"])
    verify_metrics(result["metrics"], expected)
    doc = result["document"]
    if (result.get("warnings") or not doc.get("document_id") or doc["type"] != 1
            or doc["update_stamp"] != result["update_stamp"] or not doc.get("active")
            or (writing and (not result["modification_may_have_happened"] or doc["path"] or not doc["modified"]))):
        raise ValueError("inconsistent K20 document or mutation")
    if not writing:
        observation = result["observation"]
        after = observation["after"]
        if (not observation["unchanged"] or observation["before"] != after
                or after["editing"] or not after["foreground_present"]
                or after["update_stamp"] != result["update_stamp"]
                or after["modified"] != doc["modified"]):
            raise ValueError("K20 inspection changed the document or returned inconsistent state")
