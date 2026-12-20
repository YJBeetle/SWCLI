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
    holes: Tuple[Tuple[Point, float], ...] = ()


def _three_point_arc(start, through, end):
    # Solve in a translated frame. The oriented triangle selects the branch
    # through the middle point, including arcs longer than a semicircle.
    u, v = _sub(through, start), _sub(end, start)
    cross = _cross(u, v)
    longest = max(math.dist(start, through), math.dist(start, end), math.dist(through, end))
    if abs(cross) <= _GAP * longest:
        raise ValueError("three-point arc is collinear or indistinguishable")
    uu, vv = _dot(u, u), _dot(v, v)
    center = (start[0] + (uu*v[1] - vv*u[1]) / (2*cross),
              start[1] + (vv*u[0] - uu*v[0]) / (2*cross))
    edge = _segment(start, dict(kind="arc", center_mm=dict(zip("xy", center)),
                                end_mm=dict(zip("xy", end)), direction="ccw" if cross > 0 else "cw"))
    if edge.distance(through) > TOLERANCE_MM / 10:
        raise ValueError("three-point arc does not pass through middle point")
    return edge


def _segment(start, raw):
    if isinstance(raw, dict) and raw.get("kind") == "arc3":
        if set(raw) != {"kind", "through_mm", "end_mm"}:
            raise ValueError("arc3 requires only through_mm and end_mm")
        return _three_point_arc(start, _point(raw["through_mm"]), _point(raw["end_mm"]))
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


def _inside(edges, point):
    """Count analytic ray crossings. Rotate away from vertices and tangencies."""
    for i in range(2 * len(edges) + 1):
        angle = i * math.pi / (2 * len(edges) + 1)
        ray = math.cos(angle), math.sin(angle)
        hits = 0
        for edge in edges:
            a, b = _sub(edge.start, point), _sub(edge.end, point)
            y0, y1 = _cross(ray, a), _cross(ray, b)
            if min(abs(y0), abs(y1)) <= _GAP:
                break
            if edge.center is None:
                if y0 * y1 < 0 and _cross(a, b) / (y1 - y0) > 0:
                    hits += 1
                continue
            c = _sub(edge.center, point)
            height, radius = abs(_cross(ray, c)), edge.radius
            if abs(height - radius) <= _GAP:
                break
            if height < radius:
                mid = _dot(ray, c)
                delta = math.sqrt((radius - height) * (radius + height))
                for t in (mid - delta, mid + delta):
                    if t > 0 and edge.contains_angle(_along(point, ray, t)):
                        hits += 1
        else:
            return hits % 2 == 1
    raise ValueError("ambiguous circle containment")


def _with_holes(geometry, holes):
    if not isinstance(holes, list) or not 1 <= len(holes) <= 16:
        raise ValueError("expected 1-16 circular holes")
    circles = []
    for item in holes:
        if not isinstance(item, dict) or set(item) != {"center_mm", "radius_mm"}:
            raise ValueError("invalid circle fields")
        point, radius = _point(item["center_mm"]), item["radius_mm"]
        if type(radius) not in (float, int) or not _GAP < radius <= 1e6:
            raise ValueError("invalid hole radius")
        if (any(edge.distance(point) <= radius + _GAP for edge in geometry.segments)
                or not _inside(geometry.segments, point)):
            raise ValueError("hole must be strictly inside outer contour")
        if any(math.dist(point, q) <= radius + r + _GAP for q, r in circles):
            raise ValueError("holes must be disjoint")
        circles.append((point, float(radius)))
    area = abs(geometry.signed_area_mm2) - math.fsum(math.pi * r * r for _, r in circles)
    perimeter = geometry.perimeter_mm + math.fsum(math.tau * r for _, r in circles)
    if area <= TOLERANCE_MM * perimeter:
        raise ValueError("ambiguous net area")
    return ContourGeometry(geometry.segments, math.copysign(area, geometry.signed_area_mm2),
                           perimeter, tuple(circles))


def match_holes(rows, expected):
    if len(rows) != len(expected.holes):
        raise ValueError("wrong circle count")
    ordered = []
    for point, radius in expected.holes:
        matches = [row for row in rows if math.dist(row["center_mm"], point) <= TOLERANCE_MM
                   and abs(row["radius_mm"] - radius) <= TOLERANCE_MM]
        if len(matches) != 1:
            raise ValueError("unexpected or duplicate circle")
        ordered.append(matches[0])
    return ordered


def validate_public_contour(plane: object, start_mm: object, segments: object, *,
                            profile=None, holes=None) -> ContourGeometry:
    """Legacy requests remain capsule-only. Mixed loops opt in explicitly."""
    geometry = validate_contour(start_mm, segments)
    if profile is not None:
        if profile != "mixed" or plane not in ("front", "top", "right"):
            raise ValueError("mixed contours require a standard plane")
        for edge in geometry.segments:
            if edge.center is not None and any(abs(x) + edge.radius > 1e6 for x in edge.center):
                raise ValueError("mixed arc envelope outside working domain")
        return geometry if holes is None else _with_holes(geometry, holes)
    if holes is not None:
        raise ValueError("holes require profile=mixed")
    if plane != "front" or len(geometry.segments) != 4 or any(s["kind"] == "arc3" for s in segments):
        raise ValueError("sketch.contour requires a four-segment front-plane capsule")
    bottom, right, top, left = geometry.segments
    if (bottom.center is not None or top.center is not None
            or right.center is None or left.center is None
            or right.sweep <= 0 or left.sweep <= 0):
        raise ValueError("expected line, ccw semicircle, line, ccw semicircle")
    x0, y0 = bottom.start
    x1, y1 = top.start
    mid = (y0 + y1) / 2
    if (x1 <= x0 or y1 <= y0 or bottom.end != (x1, y0) or top.end != (x0, y1)
            or right.center[0] != x1 or left.center[0] != x0
            or abs(right.center[1] - mid) > TOLERANCE_MM / 20
            or abs(left.center[1] - mid) > TOLERANCE_MM / 20):
        raise ValueError("expected a horizontal capsule beginning at its lower left tangent point")
    return geometry


def match_contour_segments(rows, expected):
    """Match undirected lines and oriented arcs to the unique requested cycle."""
    found = {}
    edges = expected.segments
    if len(rows) != len(edges):
        raise ValueError("wrong segment count")
    for row in rows:
        kind, start, end = row["kind"], row["start_mm"], row["end_mm"]
        matches = []
        for index, edge in enumerate(edges):
            if kind != int(edge.center is not None) or abs(row["length_mm"] - edge.length) > TOLERANCE_MM:
                continue
            for sign, (first, last) in ((1, (start, end)), (-1, (end, start))):
                if (math.dist(first, edge.start) > TOLERANCE_MM
                        or math.dist(last, edge.end) > TOLERANCE_MM):
                    continue
                if kind and (math.dist(row["center_mm"], edge.center) > TOLERANCE_MM
                             or abs(row["radius_mm"] - edge.radius) > TOLERANCE_MM
                             or sign * row["rotation"] * edge.sweep <= 0):
                    continue
                matches.append((index, first, last))
        if len(matches) != 1 or matches[0][0] in found:
            raise ValueError("unexpected or duplicate segment")
        index, first, last = matches[0]
        found[index] = first, last, row
    for i in range(len(edges)):
        if math.dist(found[i][1], found[(i + 1) % len(edges)][0]) > TOLERANCE_MM:
            raise ValueError("solved endpoints disagree")
    return [found[i][2] for i in range(len(edges))]
