"""Read native disk/annulus boundaries before creating a face-supported circle."""
import math

from .windows import _com_value
from .windows_entity_observation import _geometry, _identical
from .windows_three_hole_topology import edge_shape


def _members(owner, collection, count, limit):
    size = _com_value(owner, count)
    if type(size) is not int or not 1 <= size <= limit:
        raise ValueError("unsupported face-circle topology")
    items = _com_value(owner, collection)
    if not isinstance(items, (list, tuple)) or len(items) != size or any(x is None for x in items):
        raise ValueError("incomplete face-circle topology")
    return items


def circular_support(app, face):
    """Observe one full edge per loop, checking face membership and trimmed length."""
    surface = _geometry(face)
    if surface["surface_kind"] != "plane":
        raise ValueError("expected a planar support face")
    loops = _members(face, "GetLoops", "GetLoopCount", 2)
    remaining = list(_members(face, "GetEdges", "GetEdgeCount", 2))
    observed = []
    for loop in loops:
        edge, = _members(loop, "GetEdges", "GetEdgeCount", 1)
        matches = [i for i, candidate in enumerate(remaining)
                   if _identical(app, candidate, edge) and _identical(app, edge, candidate)]
        if len(matches) != 1:
            raise ValueError("loop edge does not bind a unique face edge")
        remaining.pop(matches[0])
        row = edge_shape(edge)
        if row["curve_kind"] != "circle":
            raise ValueError("expected circular boundary")
        radius = row["curve_geometry"]["circle"]["radius_mm"]
        data = row["parameter_data"]
        if (not math.isclose(data["u_max_native"] - data["u_min_native"], math.tau,
                             rel_tol=0, abs_tol=1e-9)
                or not math.isclose(row["length_mm"], math.tau*radius, rel_tol=0, abs_tol=1e-6)
                or math.dist(data["start_point_mm"], data["end_point_mm"]) > 1e-6):
            raise ValueError("expected a complete circular boundary")
        observed.append(dict(outer=_com_value(loop, "IsOuter"), edge=row, full_circle_verified=True))
    if remaining:
        raise ValueError("unaccounted face edge")
    return dict(surface=surface["surface_geometry"], loops=observed)
