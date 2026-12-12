"""Analytic previews of isolated, positive-Z blind bosses. No host or transport."""

from decimal import Context, Decimal, localcontext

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


def two_hole_plate(*, plane, lower_left_mm, upper_right_mm, holes, depth_mm):
    """Estimate feature.two-hole-plate, preserving the validated request's hole order."""
    section = validate_plate(plane, lower_left_mm, upper_right_mm, holes, depth_mm)
    return {
        **_extrusion(section.area_mm2, section.perimeter_mm, section.centroid_mm, depth_mm),
        **_clearances(section),
    }
