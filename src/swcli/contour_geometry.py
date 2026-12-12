"""Analytic preflight for one ordered, mixed line/arc loop in sketch-local mm."""

from dataclasses import dataclass
import math
from typing import Optional, Tuple

from .polygon_geometry import MAX_VERTICES, TOLERANCE_MM, _point_segment_distance


Point = Tuple[float, float]
_GAP = 2 * TOLERANCE_MM


def _point(raw):
    if not isinstance(raw, dict) or set(raw) != {"x", "y"}:
        raise ValueError("a contour point requires exactly x and y")
    coordinates = []
    for key in ("x", "y"):
        value = raw[key]
        if type(value) not in (float, int) or not -1e6 <= value <= 1e6:
            raise ValueError("contour coordinates must be finite numbers within +/- 1e6 mm")
        coordinates.append(float(value))
    return tuple(coordinates)


def _sub(a, b):
    return a[0] - b[0], a[1] - b[1]


def _along(origin, vector, scale):
    return origin[0] + scale * vector[0], origin[1] + scale * vector[1]


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _unit(vector):
    norm = math.hypot(*vector)
    return vector[0] / norm, vector[1] / norm


def _angle(start, end, direction):
    return math.atan2(direction * _cross(start, end), _dot(start, end)) % math.tau


@dataclass(frozen=True)
class Segment:
    start: Point
    end: Point
    center: Optional[Point] = None
    sweep: float = 0.0  # signed radians

    @property
    def radius(self):
        return math.dist(self.center, self.start) if self.center is not None else 0.0

    @property
    def length(self):
        return abs(self.sweep) * self.radius if self.center is not None else math.dist(self.start, self.end)

    def tangent(self, p):
        if self.center is None:
            return _unit(_sub(self.end, self.start))
        x, y = _unit(_sub(p, self.center))
        return (-y, x) if self.sweep > 0 else (y, -x)

    def contains_angle(self, p):
        angle = _angle(_sub(self.start, self.center), _sub(p, self.center),
                       1 if self.sweep > 0 else -1)
        return angle <= abs(self.sweep) or min(math.dist(p, q) for q in (self.start, self.end)) <= _GAP

    def distance(self, p):
        if self.center is None:
            return _point_segment_distance(p, self.start, self.end)
        if self.contains_angle(p):
            return abs(math.dist(self.center, p) - self.radius)
        return min(math.dist(p, q) for q in (self.start, self.end))


@dataclass(frozen=True)
class ContourGeometry:
    segments: Tuple[Segment, ...]
    signed_area_mm2: float
    perimeter_mm: float


def _segment(start, raw):
    if not isinstance(raw, dict) or raw.get("kind") not in ("line", "arc"):
        raise ValueError("each contour segment must be a line or arc")
    arc = raw["kind"] == "arc"
    keys = {"kind", "end_mm"}
    if arc:
        keys.update(("center_mm", "direction"))
    if set(raw) != keys:
        raise ValueError("unexpected or missing contour segment fields")
    end = _point(raw["end_mm"])
    if math.dist(start, end) <= _GAP:
        raise ValueError("zero, short or full-circle segment")
    if not arc:
        return Segment(start, end)
    center = _point(raw["center_mm"])
    radius = math.dist(center, start)
    if radius <= _GAP or abs(math.dist(center, end) - radius) > TOLERANCE_MM / 10:
        raise ValueError("arc endpoints must share a nonzero radius")
    if raw["direction"] not in ("cw", "ccw"):
        raise ValueError("arc direction must be cw or ccw")
    direction = 1 if raw["direction"] == "ccw" else -1
    angle = _angle(_sub(start, center), _sub(end, center), direction)
    if 2 * radius * math.sin(angle / 4) ** 2 <= _GAP:
        raise ValueError("arc is indistinguishable from its chord")
    return Segment(start, end, center, direction * angle)


def _line_arc(line, arc, shared):
    """Supporting line/circle intersections, or closest approach at tangency."""
    unit = _unit(_sub(line.end, line.start))
    projection = _dot(_sub(arc.center, line.start), unit)
    foot = _along(line.start, unit, projection)
    if shared:
        # Reflect the known intersection through the perpendicular foot.
        # This avoids subtracting two near-equal squared radii at a fillet.
        q = next(iter(shared))
        p = _along(foot, _sub(foot, q), 1)
        if (math.dist(p, q) > _GAP and line.distance(p) <= _GAP
                and arc.contains_angle(p)):
            yield p
        return
    distance = math.dist(arc.center, foot)
    if distance > arc.radius + _GAP:
        return
    half = math.sqrt(max(0, (arc.radius - distance) * (arc.radius + distance)))
    for offset in {-half, half}:
        p = _along(foot, unit, offset)
        if -_GAP <= projection + offset <= line.length + _GAP and arc.contains_angle(p):
            yield p


def _arc_arc(a, b, shared):
    """Circle intersections plus radial extrema for separated or nested arcs."""
    d = math.dist(a.center, b.center)
    if d <= _GAP:
        if abs(a.radius - b.radius) <= 2 * _GAP:
            raise ValueError("coincident arc supports are ambiguous")
        return
    u = _unit(_sub(b.center, a.center))
    if shared:
        q = next(iter(shared))
        foot = _along(a.center, u, _dot(_sub(q, a.center), u))
        p = _along(foot, _sub(foot, q), 1)
        if math.dist(p, q) > _GAP and a.contains_angle(p) and b.contains_angle(p):
            yield p
        return
    r, s = a.radius, b.radius
    if d >= r + s or d <= abs(r - s):
        for sign in (-1, 1):
            p = _along(a.center, u, sign * r)
            if a.contains_angle(p) and b.distance(p) <= _GAP:
                yield p
        return
    x = ((r - s) * (r + s) / d + d) / 2
    foot = _along(a.center, u, x)
    half = math.sqrt(max(0, (r - x) * (r + x)))
    for sign in (-1, 1):
        p = _along(foot, (-u[1], u[0]), sign * half)
        if a.contains_angle(p) and b.contains_angle(p):
            yield p


def _check_pair(a, b):
    # Only adjacent segments can share a vertex after the distinct-start check.
    shared = {a.start, a.end} & {b.start, b.end}
    for edge, other in ((a, b), (b, a)):
        for p in (edge.start, edge.end):
            if p not in shared and other.distance(p) <= _GAP:
                raise ValueError("endpoint touches or approaches another segment")
    if a.center is None and b.center is None:
        u, v = _sub(a.end, a.start), _sub(b.end, b.start)
        if shared:
            if abs(_cross(u, v)) <= _GAP * max(a.length, b.length):
                raise ValueError("collinear or ambiguous line corner")
        elif (_cross(u, _sub(b.start, a.start)) * _cross(u, _sub(b.end, a.start)) < 0
              and _cross(v, _sub(a.start, b.start)) * _cross(v, _sub(a.end, b.start)) < 0):
            raise ValueError("lines cross")
        return
    for q in shared:
        first, second = (a, b) if a.end == q else (b, a)
        if _dot(first.tangent(q), second.tangent(q)) < -1 + 1e-12:
            raise ValueError("contour reverses at a tangent cusp")
    if len(shared) == 2:
        # The line closing a single arc already meets the circle at both ends.
        return
    if a.center is not None and b.center is not None:
        contacts = _arc_arc(a, b, shared)
    else:
        contacts = _line_arc(a, b, shared) if a.center is None else _line_arc(b, a, shared)
    for p in contacts:
        if not any(math.dist(p, q) <= _GAP for q in shared):
            raise ValueError("curves cross, touch or are tolerance-ambiguous")


def validate_contour(start_mm, segments):
    """Require explicit final closure. Never infer gaps, sort or tessellate."""
    if not isinstance(segments, (list, tuple)) or not 2 <= len(segments) <= MAX_VERTICES:
        raise ValueError("a contour requires 2 to 64 ordered segments")
    start = _point(start_mm)
    edges = []
    for raw in segments:
        edge = _segment(start, raw)
        if any(math.dist(start, previous.start) <= _GAP for previous in edges):
            raise ValueError("contour vertices are repeated or indistinguishable")
        edges.append(edge)
        start = edge.end
    origin = edges[0].start
    if start != origin:
        raise ValueError("last segment must end at start_mm")
    if {edge.center is None for edge in edges} != {True, False}:
        raise ValueError("a mixed contour requires both lines and arcs")
    for i, edge in enumerate(edges):
        for other in edges[i + 1:]:
            _check_pair(edge, other)

    # Shoelace on chords, plus each signed circular segment (sector - triangle).
    area = math.fsum(
        _cross(_sub(e.start, origin), _sub(e.end, origin))
        + e.radius ** 2 * (e.sweep - math.sin(e.sweep)) for e in edges
    ) / 2
    perimeter = math.fsum(e.length for e in edges)
    if abs(area) <= TOLERANCE_MM * perimeter:
        raise ValueError("contour area is zero or tolerance-ambiguous")
    return ContourGeometry(tuple(edges), area, perimeter)
