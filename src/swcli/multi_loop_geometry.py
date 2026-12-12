"""Offline geometry checks for one rectangular boundary and circular voids."""

from dataclasses import dataclass
import math
from typing import Tuple

from .contour_geometry import Point, _point
from .polygon_geometry import PolygonGeometry, TOLERANCE_MM, validate_polygon


MAX_HOLES = 64
_GAP = 2 * TOLERANCE_MM


@dataclass(frozen=True)
class CircularHole:
    center_mm: Point
    radius_mm: float


@dataclass(frozen=True)
class RectangleWithHoles:
    outer: PolygonGeometry
    holes: Tuple[CircularHole, ...]
    area_mm2: float
    perimeter_mm: float
    centroid_mm: Point


def _clear(distance, rounding_margin, *radii):
    # Distances may round up and the sum of radii may round down, including
    # when decimal inputs describe a gap of exactly two tolerances.
    limit = math.fsum((*radii, _GAP))
    return distance - limit > rounding_margin


def validate_rectangle_with_holes(lower_left_mm, upper_right_mm, holes) -> RectangleWithHoles:
    """Check an axis-aligned frame and 1–64 disjoint interior disks in local mm."""
    left, bottom = _point(lower_left_mm)
    right, top = _point(upper_right_mm)
    if not (left < right and bottom < top):
        raise ValueError("rectangle requires ordered lower-left and upper-right corners")
    outer = validate_polygon([
        lower_left_mm, {"x": right, "y": bottom},
        upper_right_mm, {"x": left, "y": top},
    ])
    if not isinstance(holes, (list, tuple)) or not 1 <= len(holes) <= MAX_HOLES:
        raise ValueError(f"expected 1 to {MAX_HOLES} circular holes")
    # Account for input rounding even when nearby coordinates share a large offset.
    rounding_margin = 4 * max(math.ulp(v) for v in (left, bottom, right, top))
    circles: list[CircularHole] = []
    for index, raw in enumerate(holes):
        if not isinstance(raw, dict) or set(raw) != {"center_mm", "radius_mm"}:
            raise ValueError(f"hole {index} requires exactly center_mm and radius_mm")
        x, y = center = _point(raw["center_mm"])
        radius = raw["radius_mm"]
        if type(radius) not in (int, float) or not _GAP < radius <= 1e6:
            raise ValueError(f"hole {index} radius must be finite and within (2e-6, 1e6] mm")
        wall_distance = min(x - left, right - x, y - bottom, top - y)
        if not _clear(wall_distance, rounding_margin, radius):
            raise ValueError(f"hole {index} must lie strictly inside the rectangle with clearance")
        for other_index, other in enumerate(circles):
            if not _clear(math.dist(center, other.center_mm), rounding_margin, radius, other.radius_mm):
                raise ValueError(f"holes {other_index} and {index} overlap, touch or lack clearance")
        circles.append(CircularHole(center, float(radius)))

    removed = [math.pi * h.radius_mm ** 2 for h in circles]
    area = outer.signed_area_mm2 - math.fsum(removed)
    perimeter = outer.perimeter_mm + math.tau * math.fsum(h.radius_mm for h in circles)
    if area <= TOLERANCE_MM * perimeter:
        raise ValueError("remaining area is tolerance-ambiguous")

    # Take moments about the frame center to avoid cancellation after translation.
    def centroid_axis(axis):
        origin = outer.centroid_mm[axis]
        moment = math.fsum(a * (h.center_mm[axis] - origin) for a, h in zip(removed, circles))
        return origin - moment / area

    return RectangleWithHoles(outer, tuple(circles), area, perimeter,
                              (centroid_axis(0), centroid_axis(1)))
