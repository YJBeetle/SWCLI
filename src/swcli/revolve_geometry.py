"""Bounded revolve intent and independent cylinder/sector geometry oracles."""

import math
from typing import Optional, Sequence

TOLERANCE_MM = 1e-6
PARTIAL_REVOLVE_ANGLES = (45, 90, 180, 270)
STANDARD_PLANE_REVOLVE_ANGLE = 120
REVOLVE_FRAME_TOLERANCE = 1e-12
FRONT_REVOLVE_FRAME = (1,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0)
PARTIAL_REVOLVE_BOUNDS_MM = (0, -5, 10, 15)
PARTIAL_REVOLVE_AXIS_DIRECTION = 1
PARTIAL_REVOLVE_ROTATION_SIGN = -1
STANDARD_REVOLVE_FRAMES = {
    "front": FRONT_REVOLVE_FRAME,
    "top": (1,0,0,0,0,1,0,-1,0,0,0,0,1,0,0,0),
    "right": (0,0,1,0,1,0,-1,0,0,0,0,0,1,0,0,0),
}
CALIBRATED_REVOLVE_FRAMES = tuple(STANDARD_REVOLVE_FRAMES.values())


# Exact 33.5.0 front-plane offset-rectangle combination.
OFFSET_RECTANGLE_BOUNDS_MM = (2, -5, 12, 15)
OFFSET_RECTANGLE_AXIS_MM = (0, -5, 0, 15)
OFFSET_RECTANGLE_POINTS_MM = ((0, -5, 0), (0, 15, 0))


OFFSET_REVOLVE_EDIT_ANGLE = 90


def offset_rectangle_expectation(angle_deg=STANDARD_PLANE_REVOLVE_ANGLE):
    """Front annular sector turning +X toward -Z for the create and edit fixtures."""
    if angle_deg not in (STANDARD_PLANE_REVOLVE_ANGLE, OFFSET_REVOLVE_EDIT_ANGLE):
        raise ValueError("the offset rectangle oracle supports only 120 and 90 degrees")
    inner, bottom, outer, top = OFFSET_RECTANGLE_BOUNDS_MM
    height = top - bottom
    theta = math.radians(angle_deg)
    annulus = outer**2 - inner**2
    radial_mean = 2 * (outer**3 - inner**3) / (3 * annulus)
    return dict(
        solid_body_count=1,
        volume_mm3=theta * annulus * height / 2,
        surface_area_mm2=theta * (annulus + (outer + inner) * height) + 2 * (outer - inner) * height,
        centroid_mm=dict(x=radial_mean * math.sin(theta) / theta, y=(bottom + top) / 2,
                         z=-radial_mean * (1 - math.cos(theta)) / theta),
    )


def offset_revolve_intent(bounds_mm, axis_mm, angle_deg):
    return (angle_deg == STANDARD_PLANE_REVOLVE_ANGLE
            and tuple(bounds_mm) == OFFSET_RECTANGLE_BOUNDS_MM
            and tuple(axis_mm) == OFFSET_RECTANGLE_AXIS_MM)


def public_revolve_intent_supported(bounds_mm, axis_mm, angle_deg):
    """Supported subset of already validated requests."""
    return angle_deg == 360 or offset_revolve_intent(bounds_mm, axis_mm, angle_deg) or (
        angle_deg in (*PARTIAL_REVOLVE_ANGLES, STANDARD_PLANE_REVOLVE_ANGLE)
        and tuple(bounds_mm) == PARTIAL_REVOLVE_BOUNDS_MM
    )


def _matches_frame(transform, frame):
    return len(transform) == len(frame) and all(
        math.isclose(actual, expected, rel_tol=0, abs_tol=REVOLVE_FRAME_TOLERANCE)
        for actual, expected in zip(transform, frame)
    )


def calibrated_revolve_plane(transform: Sequence[float]) -> Optional[str]:
    return next((plane for plane, frame in STANDARD_REVOLVE_FRAMES.items()
                 if _matches_frame(transform, frame)), None)


def calibrated_revolve_frame(transform):
    return calibrated_revolve_plane(transform) is not None


def validate_revolve_intent(expected_profile_mm, axis_mm, angle_deg):
    """Complete rectangle bounds CAS; one axis side and explicit bounded angle.

    Bounds are (min_x,min_y,max_x,max_y); axis is (x1,y1,x2,y2).
    Numeric geometry is bounded so mm tolerance remains meaningful.
    """
    for name, values in (("expected_profile_mm", expected_profile_mm), ("axis_mm", axis_mm)):
        if not isinstance(values, (list, tuple)) or len(values) != 4:
            raise ValueError(name + " requires four coordinates")
        if any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 1e6 for v in values):
            raise ValueError(name + " requires finite coordinates within +/-1e6 mm")
    if (type(angle_deg) not in (int, float) or not math.isfinite(angle_deg)
            or not 0 < angle_deg <= 360):
        raise ValueError("revolve requires explicit finite 0 < angle_deg <= 360")
    x0, y0, x1, y1 = expected_profile_mm
    if offset_revolve_intent(expected_profile_mm, axis_mm, angle_deg):
        return x1, y1 - y0, (y0 + y1) / 2
    if x0 != 0 or x1 <= 2 * TOLERANCE_MM or y1 - y0 <= 2 * TOLERANCE_MM:
        raise ValueError("revolve requires a nondegenerate rectangle to the right of sketch x=0")
    if tuple(axis_mm) != (0, y0, 0, y1):
        raise ValueError("axis_mm must explicitly identify the entire left rectangle edge")
    return x1, y1 - y0, (y0 + y1) / 2


def cylinder_expectation(bounds_mm, model_to_sketch):
    radius, height, center_y = validate_revolve_intent(bounds_mm,
        (0, bounds_mm[1], 0, bounds_mm[3]), 360)
    if (not isinstance(model_to_sketch, (list, tuple)) or len(model_to_sketch) != 16
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in model_to_sketch)):
        raise ValueError("native model-to-sketch transform is unreadable")
    # SOLIDWORKS MathTransform: rotation[0:9], translation[9:12], scale[12].
    # First slice accepts only a rigid origin-plane transform, independently
    # checks orthonormality and uses its inverse for the local cylinder center.
    t = model_to_sketch
    if not math.isclose(t[12], 1, abs_tol=1e-12, rel_tol=0):
        raise ValueError("scaled sketch frames are unsupported")
    rows = [t[i:i+3] for i in (0, 3, 6)]
    for i in range(3):
        for j in range(3):
            if not math.isclose(sum(rows[i][k]*rows[j][k] for k in range(3)),
                                float(i == j), abs_tol=1e-12, rel_tol=0):
                raise ValueError("sketch frame is not orthonormal")
    if any(abs(v) > 1e-12 for v in t[9:12]):
        raise ValueError("the first revolve slice requires an origin plane")
    # Local point (0,center_y,0) transformed by the transpose rotation.
    return dict(solid_body_count=1, volume_mm3=math.pi*radius**2*height,
                surface_area_mm2=2*math.pi*radius*(radius+height),
                centroid_mm=dict(zip("xyz", (t[3*i+1]*center_y for i in range(3)))))


def verify_cylinder_metrics(actual, expected):
    if type(actual.get("solid_body_count")) is not int or actual["solid_body_count"] != 1:
        raise ValueError("revolve must produce exactly one solid")
    for key in ("volume_mm3", "surface_area_mm2"):
        value = actual[key]
        if (type(value) not in (int, float) or not math.isfinite(value)
                or not math.isclose(value, expected[key], rel_tol=1e-8, abs_tol=1e-6)):
            raise ValueError("revolve " + key + " differs from analytic cylinder")
    for axis in "xyz":
        value = actual["centroid_mm"][axis]
        if (type(value) not in (int, float) or not math.isfinite(value)
                or not math.isclose(value, expected["centroid_mm"][axis], rel_tol=0, abs_tol=TOLERANCE_MM)):
            raise ValueError("revolve centroid differs from analytic cylinder")


def sector_expectation(bounds_mm, model_to_sketch, angle_deg, *, rotation_sign):
    """Independent partial cylinder oracle, from local +X towards signed Z.

    rotation_sign is an explicit hypothesis, never inferred from native metrics.
    A full turn has no radial cut faces and uses the existing cylinder oracle.
    """
    radius, height, center_y = validate_revolve_intent(
        bounds_mm, (0, bounds_mm[1], 0, bounds_mm[3]), angle_deg)
    if type(rotation_sign) is not int or rotation_sign not in (-1, 1):
        raise ValueError("rotation_sign must explicitly be -1 or +1")
    # Reuse the strict rigid origin-frame validation without weakening full turn.
    cylinder = cylinder_expectation(bounds_mm, model_to_sketch)
    if angle_deg == 360:
        return cylinder
    theta = math.radians(angle_deg)
    if theta == 0:
        raise ValueError("angle is below representable radian geometry")
    half = theta / 2
    # sinc avoids cancellation in 1-cos(theta) for very small angles.
    sinc = math.sin(half) / half if half else 1.0
    distance = (2 * radius / 3) * sinc
    local = (distance * math.cos(half), center_y,
             rotation_sign * distance * math.sin(half))
    volume = theta * (radius**2 * height / 2)
    if volume <= 0:
        raise ValueError("sector volume is below representable geometry")
    return dict(solid_body_count=1, volume_mm3=volume,
                surface_area_mm2=theta * radius * (radius + height) + 2 * radius * height,
                centroid_mm=dict(zip("xyz", (sum(model_to_sketch[3*i+j] * local[j]
                    for j in range(3)) for i in range(3)))))


def verify_sector_metrics(actual, expected):
    """Keep the original full-turn numerical tolerances for partial candidates."""
    try:
        verify_cylinder_metrics(actual, expected)
    except ValueError as exc:
        raise ValueError(str(exc).replace("analytic cylinder", "analytic sector")) from exc
