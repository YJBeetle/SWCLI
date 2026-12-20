"""Numeric limits shared by offline batch preflight and mixed boss previews."""

from fractions import Fraction
import math

from .contour_geometry import validate_public_contour
from .multi_loop_geometry import _clear
from .polygon_geometry import TOLERANCE_MM

MAX_MM = 1e6


def _millimetres(value: object, label: str) -> float:
    if type(value) not in (int, float):
        raise ValueError(f"{label} must be numeric (not bool or text)")
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError(f"{label} is outside the numeric range") from exc
    if not math.isfinite(number) or number != value:
        raise ValueError(f"{label} cannot be represented without numeric loss")
    if abs(number) > MAX_MM:
        raise ValueError(f"{label} must be within +/- 1e6 mm working domain")
    native = number / 1000
    if number and not native:
        raise ValueError(f"{label}: nonzero millimetres underflow in metres")
    if math.ulp(native) * 1000 > TOLERANCE_MM:
        raise ValueError(f"{label}: native units cannot resolve the observation tolerance")
    return number


def _dimension(value: object, label: str) -> float:
    number = _millimetres(value, label)
    if number <= 2 * TOLERANCE_MM:
        raise ValueError(f"{label} must be within (2e-6, 1e6] mm")
    return number


def _point(point, label):
    for axis in ("x", "y"):
        _millimetres(point[axis], f"{label}.{axis}")


def _exact(point):
    return tuple(Fraction(str(value)) for value in point)


def _check_circle(center, points, profile):
    # Use both endpoints. A radius close to the limit may round down in
    # hypot(), even when the endpoint radii agree to the sketch tolerance.
    room = int(MAX_MM) - max(map(abs, center))
    if room < 0 or any(sum((x - c) ** 2 for x, c in zip(p, center)) > room ** 2 for p in points):
        raise ValueError(f"{profile} arc envelope exceeds +/- 1e6 mm working domain")


def check_arc_envelope(edge, profile, through=None):
    """Bound the entire supporting circle, independent of the chosen sweep."""
    if edge.center is None:
        return
    start, end = _exact(edge.start), _exact(edge.end)
    _check_circle(_exact(edge.center), (start, end), profile)
    if through is not None:
        # An arc3 center is derived, so it too may have rounded toward the
        # domain. Bound the exact circumcircle of the three JSON points.
        x, y = start
        tx, ty = _exact((through["x"], through["y"]))
        a, b, c, d = tx - x, ty - y, end[0] - x, end[1] - y
        determinant = 2 * (a * d - b * c)
        if not determinant:
            raise ValueError("collinear three-point arc")
        u, v = a*a + b*b, c*c + d*d
        center = (x + (u * d - v * b) / determinant, y + (v * a - u * c) / determinant)
        _check_circle(center, (start,), profile)
        if math.dist(center, edge.center) > TOLERANCE_MM / 10:
            raise ValueError("three-point arc center is numerically ambiguous")


def _mixed_clearances(section):
    # The contour check handles topology. At large offsets the subtraction of
    # two rounded coordinates can also turn an exact two-tolerance contact into
    # an apparently valid gap. Keep a rounding margin as for rectangular webs.
    scale = max(max(map(abs, e.start)) + e.radius for e in section.segments)
    margin = 8 * math.ulp(scale)
    for edge in section.segments:
        if not _clear(math.dist(edge.start, edge.end), margin):
            raise ValueError("indistinguishable mixed contour endpoints")
        if edge.center is not None and not _clear(2 * edge.radius * math.sin(edge.sweep / 4)**2, margin):
            raise ValueError("mixed arc indistinguishable from chord")
        for other in section.segments:
            if other.start not in (edge.start, edge.end) and not _clear(edge.distance(other.start), margin):
                raise ValueError("mixed contour vertex clearance is ambiguous")
    for index, (center, radius) in enumerate(section.holes):
        if any(not _clear(edge.distance(center), margin, radius) for edge in section.segments):
            raise ValueError("hole clearance to outer contour is ambiguous")
        if any(not _clear(math.dist(center, p), margin, radius, r) for p, r in section.holes[:index]):
            raise ValueError("hole clearance is ambiguous")


def checked_mixed_section(plane, profile, start_mm, segments, holes):
    if plane != "front" or profile != "mixed" or not isinstance(segments, list):
        raise ValueError("expected a front-plane mixed contour with ordered segments")
    section = validate_public_contour(plane, start_mm, segments, profile=profile, holes=holes)
    _point(start_mm, "start_mm")
    for index, (raw, edge) in enumerate(zip(segments, section.segments)):
        for field in ("end_mm", "center_mm", "through_mm"):
            if field in raw:
                _point(raw[field], f"segments[{index}].{field}")
        if raw["kind"] == "arc3":
            for coordinate in edge.center:
                _millimetres(coordinate, f"segments[{index}].arc center")
        check_arc_envelope(edge, profile, raw.get("through_mm"))
    for index, hole in enumerate(holes or ()):
        _point(hole["center_mm"], f"holes[{index}].center_mm")
        _dimension(hole["radius_mm"], f"holes[{index}].radius_mm")
    _mixed_clearances(section)
    return section
