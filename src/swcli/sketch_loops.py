"""Analytic sketch-local geometry for disjoint line/arc boundaries and round holes.

This module handles ordered requests and unordered measured geometry in mm.
The host owns the support plane, native closure, contour membership and handles.
No operation, inference of missing geometry or permission to write is implied.
"""

from dataclasses import dataclass
import math
from typing import Tuple

from .contour_geometry import (
    ContourGeometry, Segment, _along, _angle, _check_pair, _dot, _inside, _point,
    _sub, _unit, _with_holes, match_contour_segments, match_holes, validate_contour,
)
from .polygon_geometry import MAX_VERTICES, TOLERANCE_MM, validate_polygon


MAX_LOOPS = 16
MAX_SEGMENTS = 256  # sketch.inspect can issue references for at most this many primitives.
_LIMIT = 1e6
_GAP = 2 * TOLERANCE_MM


@dataclass(frozen=True)
class SketchLoops:
    """Outer cycles and their holes in input order, preserving each winding."""

    loops: Tuple[ContourGeometry, ...]

    @property
    def segment_count(self) -> int:
        """Total native segment count, including full circles."""
        return sum(len(loop.segments) + len(loop.holes) for loop in self.loops)

    @property
    def area_mm2(self) -> float:
        return math.fsum(abs(loop.signed_area_mm2) for loop in self.loops)

    @property
    def perimeter_mm(self) -> float:
        return math.fsum(loop.perimeter_mm for loop in self.loops)


@dataclass(frozen=True)
class LoopMatch:
    """Zero-based source indices into separate segment and circle observations."""

    segment_indices: Tuple[int, ...]
    hole_indices: Tuple[int, ...]


def _loop(raw):
    if not isinstance(raw, dict) or set(raw) not in (
            {"start_mm", "segments"}, {"start_mm", "segments", "holes"}):
        raise ValueError("expected start_mm, segments and optional holes")
    start, segments = raw["start_mm"], raw["segments"]
    if not isinstance(segments, (tuple, list)) or not 2 <= len(segments) <= MAX_VERTICES:
        raise ValueError(f"expected 2 to {MAX_VERTICES} ordered segments")
    if all(isinstance(s, dict) and s.get("kind") == "line" for s in segments):
        if any(set(s) != {"kind", "end_mm"} for s in segments):
            raise ValueError("unexpected or missing line fields")
        vertices = [start] + [s["end_mm"] for s in segments]
        points = [_point(v) for v in vertices]
        if points[0] != points[-1]:
            raise ValueError("last segment must end at start_mm")
        polygon = validate_polygon(vertices[:-1])
        edges = tuple(Segment(a, b) for a, b in zip(points, points[1:]))
        shape = ContourGeometry(edges, polygon.signed_area_mm2, polygon.perimeter_mm)
    else:
        shape = validate_contour(start, segments)
        for edge in shape.segments:
            if edge.center is not None and any(abs(x) + edge.radius > _LIMIT for x in edge.center):
                raise ValueError("arc envelope outside working domain")
    return _with_holes(shape, raw["holes"]) if "holes" in raw else shape


def _bounds(edges):
    # Include entire supporting circles, even for major arcs. A separated
    # bounding box can prove clearance, overlapping boxes cannot prove contact.
    bounds = []
    for axis in (0, 1):
        values = [p[axis] for e in edges for p in (e.start, e.end)]
        for e in edges:
            if e.center is not None:
                values.extend((e.center[axis] - e.radius, e.center[axis] + e.radius))
        bounds.append((min(values), max(values)))
    return tuple(bounds)


def _clearance(bounds):
    # A decimal gap of exactly two tolerances can round up after translation.
    scale = max(abs(v) for interval in bounds for v in interval)
    return _GAP + 16 * math.ulp(max(1.0, scale))


def _near(a, b, gap):
    """Check all candidates for a positive minimum between two bounded curves."""
    if any(other.distance(p) <= gap for edge, other in ((a, b), (b, a))
           for p in (edge.start, edge.end)):
        return True
    if a.center is None:
        a, b = b, a
    if a.center is None:
        return False
    if b.center is None:
        # Interior normal to a line through the arc center.
        unit = _unit(_sub(b.end, b.start))
        t = _dot(_sub(a.center, b.start), unit)
        return 0 <= t <= b.length and a.distance(_along(b.start, unit, t)) <= gap
    if a.center == b.center:
        # For concentric arcs a minimum is also attained at an endpoint.
        return False
    unit = _unit(_sub(b.center, a.center))
    for sign in (-1, 1):
        p = _along(a.center, unit, sign * a.radius)
        if a.contains_angle(p) and b.distance(p) <= gap:
            return True
    return False


def _check_clearance(edges, holes, gap):
    for i, edge in enumerate(edges):
        if math.dist(edge.start, edge.end) <= gap:
            raise ValueError("indistinguishable segment endpoints")
        for j in range(i + 2, len(edges)):
            if i == 0 and j == len(edges) - 1:
                continue
            if _near(edge, edges[j], gap):
                raise ValueError("nonadjacent segments lack clearance")
    for i, (center, radius) in enumerate(holes):
        if radius <= gap or any(e.distance(center) - radius <= gap for e in edges):
            raise ValueError(f"hole {i} lacks boundary clearance")
        for point, r in holes[:i]:
            if math.dist(center, point) - (radius + r) <= gap:
                raise ValueError(f"hole {i} lacks clearance from another hole")


def _check_separation(cycles):
    bounds = [_bounds(edges) for edges, _ in cycles]
    for i, (edges, holes) in enumerate(cycles):
        try:
            _check_clearance(edges, holes, _clearance(bounds[i]))
        except ValueError as exc:
            raise ValueError(f"loop {i}: {exc}") from exc
        for j in range(i):
            other = cycles[j][0]
            gap = _clearance(bounds[i] + bounds[j])
            if any(lo - hi2 > gap or lo2 - hi > gap
                   for (lo, hi), (lo2, hi2) in zip(bounds[i], bounds[j])):
                continue
            try:
                for a in edges:
                    for b in other:
                        # Across outer loops even an exactly shared endpoint is
                        # invalid. _check_pair alone permits adjacent vertices.
                        if _near(a, b, gap):
                            raise ValueError("boundaries touch or lack clearance")
                        _check_pair(a, b)
                # Once crossings have been excluded, one witness in each
                # direction suffices. Ignore holes to reject islands in holes.
                if _inside(edges, other[0].start) or _inside(other, edges[0].start):
                    raise ValueError("nested outer loops")
            except ValueError as exc:
                raise ValueError(f"loops {j} and {i}: {exc}") from exc


def validate_sketch_loops(loops: object) -> SketchLoops:
    """Require 1–16 explicitly closed outer loops, each with 0–16 round holes.

    A loop has start_mm and segments (line, arc or arc3). Omit holes when
    empty. Pure polygons use 3–64 lines. Mixed loops use 2–64 segments with
    at least one line and one arc. Count full circles toward the 256-segment
    sketch limit. Coincident arc supports remain ambiguous.
    No sorting, snapping, automatic closure, hole reassignment or nesting.
    """
    if not isinstance(loops, (list, tuple)) or not 1 <= len(loops) <= MAX_LOOPS:
        raise ValueError(f"expected 1 to {MAX_LOOPS} ordered loops")
    shapes = []
    for i, raw in enumerate(loops):
        try:
            shapes.append(_loop(raw))
        except ValueError as exc:
            raise ValueError(f"loop {i}: {exc}") from exc
    result = SketchLoops(tuple(shapes))
    if result.segment_count > MAX_SEGMENTS:
        raise ValueError(f"expected at most {MAX_SEGMENTS} sketch segments including holes")
    _check_separation([(shape.segments, shape.holes) for shape in shapes])
    return result


def _xy(point):
    if (not isinstance(point, (tuple, list)) or len(point) != 2
            or any(type(x) not in (int, float) or not abs(x) <= _LIMIT + TOLERANCE_MM for x in point)):
        raise ValueError("invalid observed coordinates")
    return tuple(point)


def _length(value):
    if type(value) not in (int, float) or not 0 < value <= math.tau * _LIMIT + TOLERANCE_MM:
        raise ValueError("invalid observed length or radius")
    return value


def _circle(row):
    if not isinstance(row, dict) or set(row) != {"center_mm", "radius_mm"}:
        raise ValueError("invalid observed circle")
    return _xy(row["center_mm"]), _length(row["radius_mm"])


def _edge(row):
    kind = row.get("kind") if isinstance(row, dict) else None
    fields = {"kind", "start_mm", "end_mm", "length_mm"}
    if kind == 1:
        fields.update(("center_mm", "radius_mm", "rotation"))
    if type(kind) is not int or kind not in (0, 1) or set(row) != fields:
        raise ValueError("invalid observed segment")
    start, end = _xy(row["start_mm"]), _xy(row["end_mm"])
    if not kind:
        edge = Segment(start, end)
    else:
        sign = row["rotation"]
        if type(sign) is not int or sign not in (-1, 1):
            raise ValueError("invalid observed arc rotation")
        center, radius = _xy(row["center_mm"]), _length(row["radius_mm"])
        if any(abs(math.dist(p, center) - radius) > TOLERANCE_MM for p in (start, end)):
            raise ValueError("observed arc endpoints disagree with radius")
        angle = _angle(_sub(start, center), _sub(end, center), sign)
        edge = Segment(start, end, center, sign * angle)
    if abs(edge.length - _length(row["length_mm"])) > TOLERANCE_MM:
        raise ValueError("observed length disagrees with endpoints")
    return edge


def _group(rows, anchors, parse):
    if not isinstance(rows, (tuple, list)) or len(rows) != sum(map(len, anchors)):
        raise ValueError("wrong observation count")
    grouped = [[] for _ in anchors]
    measured = []
    for index, row in enumerate(rows):
        item = parse(row)
        point = item.start if isinstance(item, Segment) else item[0]
        # Both ends of any requested segment are vertices, including reversed
        # observations. Two candidates are ambiguous even within one loop.
        owners = [i for i, points in enumerate(anchors) for p in points
                  if math.dist(point, p) <= TOLERANCE_MM]
        if len(owners) != 1:
            raise ValueError(f"observation {index} has no unique owner")
        grouped[owners[0]].append(dict(row, index=index))
        measured.append(item)
    return grouped, measured


def match_sketch_loops(rows, circles, expected: SketchLoops) -> Tuple[LoopMatch, ...]:
    """Map unordered segment and circle rows to the exact requested cycles.

    Use the raw mm observations of sketch.contour (lines 0, partial arcs 1,
    circles separate). Returns indices in request order without changing rows.
    Native IsClosed and each contour's actual constituent handles still require
    separate host verification before selecting any contour.
    """
    loops = expected.loops
    groups, measured = _group(rows, [[s.start for s in g.segments] for g in loops], _edge)
    holes, disks = _group(circles, [[p for p, _ in g.holes] for g in loops], _circle)
    matches, cycles = [], []
    for i, loop in enumerate(loops):
        try:
            segments = tuple(r["index"] for r in match_contour_segments(groups[i], loop))
            circles_i = tuple(r["index"] for r in match_holes(holes[i], loop))
            edges = [measured[k] for k in segments]
            # Matching each requested join does not exclude a second mate
            # within tolerance after solving. Count the point itself once.
            points = [p for e in edges for p in (e.start, e.end)]
            if any(sum(math.dist(p, q) <= TOLERANCE_MM for q in points) != 2 for p in points):
                raise ValueError("solved endpoints do not pair uniquely")
        except ValueError as exc:
            raise ValueError(f"loop {i}: {exc}") from exc
        cycles.append((edges, [disks[k] for k in circles_i]))
        matches.append(LoopMatch(segments, circles_i))
    _check_separation(cycles)
    return tuple(matches)
