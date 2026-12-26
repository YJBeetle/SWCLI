"""Read every STL facet and query its nearest point in a declared mm frame."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

Point = tuple[float, float, float]
Triangle = tuple[Point, Point, Point]
Bounds = tuple[Point, Point]
_UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}
_FACET = struct.Struct("<12fH")
_COORDINATE_LIMIT_MM = 1e9


def _point(values, scale=1.0) -> Point:
    try:
        point = tuple(float(value) * scale for value in values)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("invalid STL or query point") from error
    if len(point) != 3 or any(not math.isfinite(value) or abs(value) > _COORDINATE_LIMIT_MM for value in point):
        raise ValueError("expected three finite coordinates within ±1e9 mm")
    return point


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _advance(point, vector, parameter):
    return tuple(x + parameter * v for x, v in zip(point, vector))


def _normal(u, v):
    return (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])


def _ascii_facets(data):
    try:
        lines = iter(line.split() for line in data.decode("ascii").splitlines() if line.strip())
    except UnicodeDecodeError as error:
        raise ValueError("invalid or truncated binary STL") from error
    header = next(lines, [])
    if header[:1] != ["solid"]:
        raise ValueError("missing STL solid header")
    for line in lines:
        if line[:1] == ["endsolid"]:
            if line[1:] != header[1:] or next(lines, None) is not None:
                raise ValueError("invalid STL closing solid or trailing data")
            return
        if len(line) != 5 or line[:2] != ["facet", "normal"]:
            raise ValueError("expected STL facet normal")
        _point(line[2:])
        if next(lines, []) != ["outer", "loop"]:
            raise ValueError("expected STL outer loop")
        vertices = []
        for _ in range(3):
            vertex = next(lines, [])
            if len(vertex) != 4 or vertex[0] != "vertex":
                raise ValueError("expected STL vertex")
            vertices.append(vertex[1:])
        if next(lines, []) != ["endloop"] or next(lines, []) != ["endfacet"]:
            raise ValueError("incomplete STL facet")
        yield vertices
    raise ValueError("missing STL endsolid")


def _binary_facets(data):
    for fields in _FACET.iter_unpack(memoryview(data)[84:]):
        _point(fields[:3])
        yield fields[3:6], fields[6:9], fields[9:12]


def _closest(point, triangle, bounds):
    a, b, c = triangle
    normal = _normal(_sub(b, a), _sub(c, a))
    projection = _advance(point, normal, -_dot(_sub(point, a), normal) / _dot(normal, normal))
    edges = ((a, b), (b, c), (c, a))
    if all(_dot(_normal(_sub(end, start), _sub(projection, start)), normal) >= 0 for start, end in edges):
        return _clamp(projection, bounds)
    candidates = []
    for start, end in edges:
        vector = _sub(end, start)
        parameter = _dot(_sub(point, start), vector) / _dot(vector, vector)
        candidates.append(_clamp(_advance(start, vector, min(1.0, max(0.0, parameter))), bounds))
    return min(candidates, key=lambda candidate: math.dist(point, candidate))


@dataclass(frozen=True)
class TriangleHit:
    triangle_id: int
    point_mm: Point
    distance_mm: float
    ties: int


def _clamp(point, bounds):
    lower, upper = bounds
    return tuple(min(max(value, low), high) for value, low, high in zip(point, lower, upper))


def _query_point(values):
    if (not isinstance(values, (tuple, list)) or len(values) != 3
            or any(type(value) not in (int, float) for value in values)):
        raise ValueError("expected three numeric query coordinates in millimetres")
    return _point(values)


@dataclass(frozen=True)
class _Node:
    bounds: Bounds
    indices: tuple[int, ...] = ()
    children: tuple[_Node, ...] = ()


def _build_index(boxes, indices):
    lower = tuple(min(boxes[index][0][axis] for index in indices) for axis in range(3))
    upper = tuple(max(boxes[index][1][axis] for index in indices) for axis in range(3))
    bounds = lower, upper
    if len(indices) <= 8:
        return _Node(bounds, indices=tuple(indices))
    axis = max(range(3), key=lambda axis: upper[axis] - lower[axis])
    ordered = sorted(indices, key=lambda index: boxes[index][0][axis] + boxes[index][1][axis])
    middle = len(ordered) // 2
    return _Node(bounds, children=(_build_index(boxes, ordered[:middle]), _build_index(boxes, ordered[middle:])))


def _lower_distance(point, bounds):
    # Leave room for float rounding when pruning at an apparent equality.
    return math.nextafter(math.dist(point, _clamp(point, bounds)), -math.inf)


@dataclass(frozen=True)
class StlMesh:
    triangles_mm: tuple[Triangle, ...]
    input_unit: str

    @cached_property
    def _index(self):
        boxes = tuple((tuple(map(min, zip(*triangle))), tuple(map(max, zip(*triangle))))
                      for triangle in self.triangles_mm)
        return boxes, _build_index(boxes, range(len(boxes)))

    def closest_triangle(self, point_mm: Point) -> TriangleHit:
        """Search a bounding-volume tree and break equal-distance ties by original ID."""
        point = _query_point(point_mm)
        if not self.triangles_mm:
            raise ValueError("STL contains no triangles")
        boxes, root = self._index
        best_id, best_point, best_distance, ties = -1, point, math.inf, 0
        pending = [(_lower_distance(point, root.bounds), root)]
        while pending:
            lower_distance, node = pending.pop()
            if lower_distance > best_distance:
                continue
            if node.children:
                children = [(_lower_distance(point, child.bounds), child) for child in node.children]
                pending.extend(sorted(children, key=lambda pair: pair[0], reverse=True))
                continue
            for index in node.indices:
                candidate = _closest(point, self.triangles_mm[index], boxes[index])
                distance = math.dist(point, candidate)
                if distance < best_distance:
                    best_id, best_point, best_distance, ties = index, candidate, distance, 1
                elif distance == best_distance:
                    ties += 1
                    if index < best_id:
                        best_id, best_point = index, candidate
        return TriangleHit(best_id, best_point, best_distance, ties)

    def brep_sample(self, face_id: str, point_mm: Point, *, tolerance_mm: float, match_limit_mm: float) -> dict:
        """Build a B-rep → mesh row for summarize_mesh_sample_errors."""
        if (type(tolerance_mm) not in (int, float) or type(match_limit_mm) not in (int, float)
                or not math.isfinite(tolerance_mm) or not math.isfinite(match_limit_mm)
                or not 0 <= tolerance_mm <= match_limit_mm):
            raise ValueError("expected 0 <= tolerance_mm <= match_limit_mm")
        point = _query_point(point_mm)
        hit = self.closest_triangle(point)
        status = "outside-limit"
        if hit.ties > 1:
            status = "ambiguous"
        elif hit.distance_mm <= match_limit_mm:
            status = "exceeded" if hit.distance_mm > tolerance_mm else "within"
        return dict(source_face_id=face_id, source_mm=point, target_triangle_id=hit.triangle_id,
                    target_mm=hit.point_mm, target_ties=hit.ties, distance_mm=hit.distance_mm, status=status)


def _validate_unit(unit: str) -> None:
    if unit not in _UNITS:
        raise ValueError("STL unit must be explicitly set to mm, cm, m or in")


def read_stl(path: str | Path, *, unit: str) -> StlMesh:
    """Read one binary or ASCII STL. Reject invalid geometry instead of dropping facets."""
    _validate_unit(unit)
    return decode_stl(Path(path).read_bytes(), unit=unit)


def decode_stl(data: bytes, *, unit: str) -> StlMesh:
    """Decode the exact in-memory payload used for a file digest."""
    _validate_unit(unit)
    binary = len(data) >= 84 and (len(data) - 84) == int.from_bytes(data[80:84], "little") * _FACET.size
    facets = _binary_facets(data) if binary else _ascii_facets(data)
    triangles = []
    for index, vertices in enumerate(facets):
        a, b, c = (_point(vertex, _UNITS[unit]) for vertex in vertices)
        normal = _normal(_sub(b, a), _sub(c, a))
        if _dot(normal, normal) == 0.0:
            raise ValueError(f"STL triangle {index} is degenerate")
        triangles.append((a, b, c))
    if not triangles:
        raise ValueError("STL contains no triangles")
    return StlMesh(tuple(triangles), unit)
