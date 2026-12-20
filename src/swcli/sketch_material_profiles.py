"""Rebuild material regions from complete, natively identified sketch observations."""

from collections import defaultdict
from dataclasses import dataclass
import math
import re

from .contour_geometry import ContourGeometry, _inside
from .polygon_geometry import MAX_VERTICES, TOLERANCE_MM
from .sketch_loops import MAX_LOOPS, MAX_SEGMENTS, _circle, _edge, match_sketch_loops, validate_sketch_loops


@dataclass(frozen=True)
class MaterialProfile:
    outer_contour_id: str
    hole_contour_ids: tuple[str, ...]
    geometry: ContourGeometry


def _members(observations, seen_segments):
    rows = []
    for observation in observations:
        if not isinstance(observation, dict):
            raise ValueError("expected a sketch member observation")
        contour_id = observation.get("contour_id")
        segment_id = observation.get("segment_id")
        if any(not isinstance(value, str) or not re.fullmatch(r"se-[0-9a-f]{32}", value)
               for value in (contour_id, segment_id)):
            raise ValueError("invalid native contour or segment ID")
        if segment_id in seen_segments:
            raise ValueError("duplicate native segment ID")
        seen_segments.add(segment_id)
        measured = {key: value for key, value in observation.items() if key not in ("contour_id", "segment_id")}
        rows.append((contour_id, segment_id, measured))
    return rows


def _xy(point):
    return dict(zip("xy", point))


def _ordered_loop(members):
    if not 2 <= len(members) <= MAX_VERTICES:
        raise ValueError("unsupported outer contour segment count")
    edges = tuple(_edge(row) for _, row in sorted(members))
    vertices = {(i, side): point for i, edge in enumerate(edges)
                for side, point in enumerate((edge.start, edge.end))}
    mates, canonical = {}, {}
    for key, point in vertices.items():
        nearby = [other for other, p in vertices.items()
                  if other != key and math.dist(point, p) <= TOLERANCE_MM]
        if len(nearby) != 1 or nearby[0][0] == key[0]:
            raise ValueError("contour endpoints do not pair uniquely")
        mate = nearby[0]
        mates[key] = mate
        # Preserve an observed arc endpoint when joining a line and an arc.
        canonical[key] = min((key, mate), key=lambda end: (
            edges[end[0]].center is None, vertices[end],
        ))

    origin = min(((0, 0), (0, 1)), key=lambda end: vertices[canonical[end]])
    entry = origin
    visited, segments = set(), []
    for _ in edges:
        index, side = entry
        if index in visited:
            raise ValueError("native contour contains more than one cycle")
        visited.add(index)
        exit_ = (index, 1 - side)
        end = _xy(vertices[canonical[exit_]])
        edge = edges[index]
        if edge.center is None:
            segments.append(dict(kind="line", end_mm=end))
        else:
            sweep = edge.sweep if side == 0 else -edge.sweep
            segments.append(dict(kind="arc", end_mm=end, center_mm=_xy(edge.center),
                                 direction="ccw" if sweep > 0 else "cw"))
        entry = mates[exit_]
    if entry != origin:
        raise ValueError("native contour does not close")
    return dict(start_mm=_xy(vertices[canonical[origin]]), segments=segments)


def material_profiles(rows, circles) -> tuple[MaterialProfile, ...]:
    """Return separate outer line/mixed loops with strictly contained round holes.

    The caller supplies all nonconstruction members of closed native 2D
    contours. IDs come from native membership, and geometry assigns each
    already identified circle to its containing material region. Profiles and
    their holes are ordered by contour ID. Standalone circles are unsupported.
    """
    if (not isinstance(rows, (list, tuple)) or not isinstance(circles, (list, tuple))
            or not 1 <= len(rows) + len(circles) <= MAX_SEGMENTS):
        raise ValueError("expected a bounded sketch member census")
    seen_segments = set()
    line_arcs = _members(rows, seen_segments)
    round_members = _members(circles, seen_segments)
    groups = defaultdict(list)
    for contour_id, segment_id, row in line_arcs:
        groups[contour_id].append((segment_id, row))
    hole_ids = [contour_id for contour_id, _, _ in round_members]
    if (not 1 <= len(groups) <= MAX_LOOPS or len(set(hole_ids)) != len(hole_ids)
            or set(groups).intersection(hole_ids) or seen_segments.intersection(set(groups) | set(hole_ids))):
        raise ValueError("expected distinct outer cycles and single-member circle contours")

    outer_ids = sorted(groups)
    requests = [_ordered_loop(groups[contour_id]) for contour_id in outer_ids]
    outers = validate_sketch_loops(requests).loops
    holes_by_outer = [[] for _ in outer_ids]
    for contour_id, _, row in sorted(round_members):
        center, radius = _circle(row)
        owners = [i for i, loop in enumerate(outers) if _inside(loop.segments, center)]
        if len(owners) != 1:
            raise ValueError("circle has no unique outer contour")
        owner = owners[0]
        holes_by_outer[owner].append(contour_id)
        requests[owner].setdefault("holes", []).append(dict(center_mm=_xy(center), radius_mm=radius))

    validated = validate_sketch_loops(requests)
    matches = match_sketch_loops([row for _, _, row in line_arcs],
                                [row for _, _, row in round_members], validated)
    for outer, holes, match in zip(outer_ids, holes_by_outer, matches):
        if (any(line_arcs[i][0] != outer for i in match.segment_indices)
                or [round_members[i][0] for i in match.hole_indices] != holes):
            raise ValueError("matched geometry disagrees with native contour membership")
    return tuple(MaterialProfile(outer, tuple(holes), shape)
                 for outer, holes, shape in zip(outer_ids, holes_by_outer, validated.loops))
