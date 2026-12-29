"""Prove trimmed rectangular witness faces using native loops, in integer micrometres."""
import math

from .windows import _com_value as read
from .windows_entity_observation import (
    _identical, _integer, _sequence, observe_part_faces_with_handles,
)
from .windows_entity_references import capture_verified_reference


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _grid(value, scale):
    _require(type(value) in (int, float) and math.isfinite(value), "invalid witness or vertex coordinate")
    scaled = scale * value
    _require(math.isfinite(scaled) and abs(scaled - round(scaled)) <= 1e-6,
             "witness or trim outside micrometre grid")
    return round(scaled)


def _project(point, axis):
    return point[:axis] + point[axis + 1:]


def _vertex(edge, member, axis, coordinate):
    raw = _sequence(read(read(edge, member), "GetPoint"), member)
    _require(len(raw) == 3, "missing vertex coordinates")
    point = tuple(_grid(v, 1_000_000) for v in raw)
    _require(point[axis] == coordinate, "trim vertex off plane")
    return _project(point, axis)


def _bounds(app, extension, face, plane, area):
    axis, coordinate, _ = plane
    _require(_integer(read(face, "GetLoopCount"), "GetLoopCount") == 1, "single loop required")
    loops = _sequence(read(face, "GetLoops"), "loops")
    _require(len(loops) == 1 and read(loops[0], "IsOuter") is True, "single outer loop required")
    edges = _sequence(read(loops[0], "GetEdges"), "outer edges")
    members = _sequence(read(face, "GetEdges"), "face edges")
    _require(len(edges) == len(members) == 4, "rectangle requires four edges")
    indices = set()
    segments = []
    for edge in edges:
        hits = [i for i, member in enumerate(members) if _identical(app, edge, member)]
        _require(len(hits) == 1 and hits[0] not in indices and _identical(app, members[hits[0]], edge),
                 "loop and face edge membership differ")
        indices.add(hits[0])
        _require(read(read(edge, "GetCurve"), "IsLine") is True, "nonlinear rectangle trim")
        start = _vertex(edge, "GetStartVertex", axis, coordinate)
        end = _vertex(edge, "GetEndVertex", axis, coordinate)
        segments.append(tuple(sorted((start, end))))
        capture_verified_reference(app, extension, edge)
    _require(all(len(set(segment).intersection(segments[i - 1])) == 1
                 for i, segment in enumerate(segments)), "noncyclic trim loop")
    u, v = zip(*(p for segment in segments for p in segment))
    a, b, c, d = min(u), min(v), max(u), max(v)
    _require(a < c and b < d and set(segments) == {
        ((a, b), (a, d)), ((a, b), (c, b)), ((c, b), (c, d)), ((a, d), (c, d)),
    }, "trim does not bound an axis-aligned rectangle")
    _require(abs(area - (c - a) * (d - b) / 1e6) <= 1e-5, "face area differs from trim")
    return a, b, c, d


def observe_rectangles(app, document, witness_mm):
    """Return the unique witness faces in first-hit order, independent of native enumeration."""
    points = [tuple(_grid(v, 1000) for v in point) for point in witness_mm]
    _require(len(points) == 2 and all(len(p) == 3 for p in points) and points[0] != points[1],
             "two distinct witness points required")
    result, bindings = observe_part_faces_with_handles(app, document)
    _require(result["ok"], result.get("error", {}).get("message", "face observation failed"))
    _require(bindings and len(bindings) == len(result["faces"]) == result["face_count"]
             and result["observation"]["unchanged"], "incomplete face observation")
    body = bindings[0].body
    extension = read(document, "Extension")
    hits = [[] for _ in points]
    census = {}
    for row, binding in zip(result["faces"], bindings):
        if row["surface_kind"] != "plane":
            continue
        geometry = row["surface_geometry"]["plane"]
        normal = geometry["outward_normal"]
        axis = max(range(3), key=lambda i: abs(normal[i]))
        sign = 1 if normal[axis] > 0 else -1
        if any(abs(normal[i] - (sign if i == axis else 0)) > 1e-9 for i in range(3)):
            continue
        offset = geometry["point_mm"][axis]
        if not any(abs(p[axis] - offset * 1000) <= 1e-6 for p in points):
            continue
        plane = (axis, _grid(offset, 1000), sign)
        face = binding.face
        _require(_identical(app, body, read(face, "GetBody")), "different face owner")
        bounds = _bounds(app, extension, face, plane, row["area_mm2"])
        census[plane] = census.get(plane, 0) + 1
        a, b, c, d = bounds
        for point, matches in zip(points, hits):
            u, v = _project(point, axis)
            if point[axis] == plane[1] and a <= u <= c and b <= v <= d:
                _require(a < u < c and b < v < d, "witness lies on trim boundary")
                matches.append((plane, bounds, face))
    _require(all(len(matches) == 1 for matches in hits), "witness needs exactly one face interior")
    (plane, bounds, face), (other, second, target) = [matches[0] for matches in hits]
    _require(plane == other, "witness faces are not on one oriented plane")
    same = _identical(app, face, target)
    _require(same == _identical(app, target, face), "asymmetric witness face identity")
    _require(census[plane] == (1 if same else 2), "unwitnessed coplanar face")
    if same:
        _require(bounds == second, "inconsistent witness face bounds")
        return body, plane, [bounds], [face], [0, 0]
    _require(bounds[2] <= second[0] or second[2] <= bounds[0]
             or bounds[3] <= second[1] or second[3] <= bounds[1], "overlapping witness faces")
    return body, plane, [bounds, second], [face, target], [0, 1]
