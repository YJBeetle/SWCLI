"""Analytic previews of isolated, positive-Z blind bosses. No host or transport."""

from decimal import Context, Decimal, localcontext
import math

from ._plan_geometry import _dimension, checked_mixed_section
from .contour_geometry import validate_public_contour
from .polygon_geometry import TOLERANCE_MM, validate_polygon
from .two_hole_plate import validate as validate_plate


def _extrusion(area, perimeter, centroid, depth):
    return {
        "section_area_mm2": area,
        "volume_mm3": area * depth,
        "surface_area_mm2": 2 * area + perimeter * depth,
        "centroid_mm": {"x": centroid[0], "y": centroid[1], "z": depth / 2},
    }


def rectangle_boss(*, plane, width_mm, height_mm, depth_mm):
    """Estimate a centered sketch.rectangle followed by a default feature.extrude."""
    if plane != "front":
        raise ValueError("expected the front plane")
    for dimension in (width_mm, height_mm, depth_mm):
        if type(dimension) not in (int, float) or not 2 * TOLERANCE_MM < dimension <= 1e6:
            raise ValueError("rectangle boss dimensions must be finite and within (2e-6, 1e6] mm")
    x, y = width_mm / 2, height_mm / 2
    section = validate_polygon([
        {"x": -x, "y": -y}, {"x": x, "y": -y},
        {"x": x, "y": y}, {"x": -x, "y": y},
    ])
    return _extrusion(section.signed_area_mm2, section.perimeter_mm, section.centroid_mm, depth_mm)


def polygon_boss(*, plane, vertices_mm, depth_mm):
    """Estimate a single front-plane loop extruded along +Z in either winding."""
    if plane != "front":
        raise ValueError("expected the front plane")
    if type(depth_mm) not in (int, float) or not 2 * TOLERANCE_MM < depth_mm <= 1e6:
        raise ValueError("polygon boss depth must be finite and within (2e-6, 1e6] mm")
    section = validate_polygon(vertices_mm)
    # Winding signs the planar area only. The centroid already uses signed moments.
    return _extrusion(abs(section.signed_area_mm2), section.perimeter_mm, section.centroid_mm, depth_mm)


def _clearances(section):
    # Use the validator's decimal interpretation of JSON numbers. Subtracting
    # binary floats can report a valid 1 mm web as 0.9999999999999998 mm.
    def number(value):
        return Decimal(str(value))

    with localcontext(Context(prec=50)):
        left, bottom = map(number, section.outer.vertices_mm[0])
        right, top = map(number, section.outer.vertices_mm[2])
        edges = []
        for hole in section.holes:
            x, y = map(number, hole.center_mm)
            r = number(hole.radius_mm)
            edges.append({
                "left": float(x - left - r), "right": float(right - x - r),
                "bottom": float(y - bottom - r), "top": float(top - y - r),
            })
        first, second = section.holes
        distance = sum((number(a) - number(b)) ** 2 for a, b in
                       zip(first.center_mm, second.center_mm)).sqrt()
        return {
            "hole_center_distance_mm": float(distance),
            "hole_wall_gap_mm": float(distance - number(first.radius_mm) - number(second.radius_mm)),
            "hole_edge_clearances_mm": edges,
        }


def capsule_boss(*, plane, start_mm, segments, depth_mm):
    """Estimate the nominal symmetric capsule, including an off-origin center."""
    if type(depth_mm) not in (int, float) or not 2 * TOLERANCE_MM < depth_mm <= 1e6:
        raise ValueError("capsule boss depth must be finite and within (2e-6, 1e6] mm")
    section = validate_public_contour(plane, start_mm, segments)
    bottom, _, top, _ = section.segments
    center = tuple((a + b) / 2 for a, b in zip(bottom.start, top.start))
    return _extrusion(abs(section.signed_area_mm2), section.perimeter_mm, center, depth_mm)


def _mixed_centroid(section):
    # Use the same signed chord triangles and circular segments as
    # validate_contour. Local moments avoid subtracting large world offsets.
    x0, y0 = section.segments[0].start
    mx, my, scales = [], [], []
    for edge in section.segments:
        ax, ay = edge.start[0] - x0, edge.start[1] - y0
        bx, by = edge.end[0] - x0, edge.end[1] - y0
        triangle = (ax * by - ay * bx) / 2
        mx.append(triangle * (ax + bx) / 3)
        my.append(triangle * (ay + by) / 3)
        scales.extend((abs(ax * by), abs(ay * bx)))
        if edge.center is None:
            continue
        # The signed first moment of a circular segment about its center
        # points along the mid-angle, including for sweeps larger than pi.
        cx, cy = edge.center
        angle, radius = edge.sweep, edge.radius
        area = radius**2 * (angle - math.sin(angle)) / 2
        mid = math.atan2(edge.start[1] - cy, edge.start[0] - cx) + angle / 2
        moment = 2 * (radius * math.sin(angle / 2))**3 / 3
        mx.extend((area * (cx - x0), moment * math.cos(mid)))
        my.extend((area * (cy - y0), moment * math.sin(mid)))
        scales.append(radius**2 * abs(angle))
    net = section.signed_area_mm2
    for (x, y), radius in section.holes:
        removed = math.copysign(math.pi * radius * radius, net)
        mx.append(-removed * (x - x0))
        my.append(-removed * (y - y0))
        scales.append(abs(removed))

    # Guard against cancellation, e.g. a shallow segment with a remote
    # center or a very thin web. Test resolution before the net-area divide.
    span = max(math.dist((x0, y0), e.start) + 2 * e.radius for e in section.segments)
    if 8 * math.ulp(math.fsum(scales)) * span > TOLERANCE_MM * abs(net):
        raise ValueError("mixed contour moments cannot resolve the observation tolerance")
    return x0 + math.fsum(mx) / net, y0 + math.fsum(my) / net


_OMITTED = object()


def mixed_boss(*, plane, profile, start_mm, segments, depth_mm, holes=_OMITTED):
    """Estimate one front mixed loop with optional circular through holes."""
    depth = _dimension(depth_mm, "depth_mm")
    if holes is None:
        raise ValueError("omit holes for a mixed contour without openings")
    section = checked_mixed_section(plane, profile, start_mm, segments, None if holes is _OMITTED else holes)
    return _extrusion(abs(section.signed_area_mm2), section.perimeter_mm, _mixed_centroid(section), depth)


def two_hole_plate(*, plane, lower_left_mm, upper_right_mm, holes, depth_mm):
    """Estimate feature.two-hole-plate, preserving the validated request's hole order."""
    section = validate_plate(plane, lower_left_mm, upper_right_mm, holes, depth_mm)
    return {
        **_extrusion(section.area_mm2, section.perimeter_mm, section.centroid_mm, depth_mm),
        **_clearances(section),
    }
