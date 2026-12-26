"""Verify a single displaced support plane against the complete set of planar faces."""
import math

from .windows import _com_value as read
from .windows_edge_geometry import observe_edge_geometry
from .windows_entity_observation import _geometry, _identical, _single_body, observe_part_faces_with_handles
from .windows_feature_inspection import _FeatureError

EPS = 1e-5


def require(ok, message):
    if not ok:
        raise _FeatureError("MoveFaceVerificationFailed", message)


def same(app, a, b):
    ab, ba = _identical(app, a, b), _identical(app, b, a)
    require(ab == ba, "asymmetric identity")
    return ab


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def plane(row):
    require(row["surface_kind"] == "plane" and row["surface_geometry"]["available"],
            "planar faces only")
    geom = row["surface_geometry"]["plane"]
    n = geom["outward_normal"]
    require(len(n) == 3 and abs(math.hypot(*n)-1) < 1e-8, "invalid plane normal")
    d = dot(n, geom["point_mm"])
    require(math.isfinite(d), "invalid plane location")
    return tuple(n), d


def equal(first, second):
    return math.dist(first[0], second[0]) < 1e-8 and abs(first[1]-second[1]) < EPS


def supports(app, doc, face=None):
    rows, bindings = observe_part_faces_with_handles(app, doc)
    require(rows["ok"] and 4 <= len(bindings) == rows["face_count"] <= 64, "incomplete face census")
    if face is not None:
        require(sum(same(app, binding.face, face) for binding in bindings) == 1,
                "source face is not a unique member of the live body")
    planes = []
    for row in rows["faces"]:
        current = plane(row)
        require(not any(equal(current, old) for old in planes), "ambiguous coplanar faces")
        planes.append(current)
    return planes


def source(app, doc, face, edge, mode):
    body = _single_body(doc)
    require(same(app, read(face, "GetBody"), body), "foreign face")
    target = plane(_geometry(face))
    planes = supports(app, doc, face)
    remaining = [p for p in planes if not equal(p, target)]
    require(len(remaining) == len(planes)-1, "source face is not unique")
    points = None
    if mode != "offset":
        require(same(app, read(edge, "GetBody"), body), "foreign direction")
        line = observe_edge_geometry(edge)
        require(line["curve_kind"] == "line", "linear direction edge required")
        points = tuple(tuple(line["parameter_data"][k]) for k in ("start_point_mm", "end_point_mm"))
        a, b = points
        length = math.dist(a, b)
        require(length > EPS, "degenerate direction edge")
        if mode == "translate":
            unit = [(y-x)/length for x, y in zip(a, b)]
            require(min(math.dist(unit, [s*v for v in target[0]]) for s in (-1, 1)) < 1e-8,
                    "translation requires a perpendicular direction")
        else:
            require(all(abs(dot(p, target[0])-target[1]) < EPS for p in points),
                    "axis must lie in the original plane")
    return target, points, remaining


def difference(planes, stock, mode, expected):
    """Return signed displacement or orientation and measured magnitude, in model coordinates."""
    (normal, distance), axis, others = stock
    pool = list(planes)
    for old in others:
        matches = [i for i, item in enumerate(pool) if equal(item, old)]
        require(len(matches) == 1, "non-target plane changed or split")
        pool.pop(matches[0])
    require(len(pool) == 1, "missing or additional output plane")
    new, new_distance = pool[0]
    if mode == "rotate":
        require(all(abs(dot(p, new)-new_distance) < EPS for p in axis), "rotation axis left plane")
        cross = [normal[(i+1)%3]*new[(i+2)%3] - normal[(i+2)%3]*new[(i+1)%3] for i in range(3)]
        direction = [b-a for a, b in zip(*axis)]
        angle = math.degrees(math.atan2(math.hypot(*cross), dot(normal, new)))
        delta = math.copysign(angle, dot(direction, cross))
    else:
        require(math.dist(normal, new) < 1e-8, "direction of moved plane changed")
        delta = new_distance-distance
    require(abs(abs(delta)-expected) <= EPS, "moved plane differs from requested amount")
    return delta


def volume(doc):
    mass = _single_body(doc).GetMassProperties(1.0)
    require(isinstance(mass, (list, tuple)) and len(mass) >= 5 and type(mass[3]) in (int, float)
            and 0 < mass[3] < math.inf, "invalid volume")
    return mass[3]*1e9
