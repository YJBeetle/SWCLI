"""Derive cylinder dimensions from complete rims and verify the trimmed result."""
import math

from ..cylinder_chamfer import volumes
from .windows_entity_observation import _identical, observe_part_faces_with_handles
from .windows_face_circle import _members, circular_support


def _check(ok, reason):
    if not ok:
        raise ValueError("cylinder chamfer: " + reason)


def _circle(row):
    _check(row["curve_kind"] == "circle", "expected circular rims")
    data = row["parameter_data"]
    _check(abs(data["u_max_native"] - data["u_min_native"] - math.tau) < 1e-9
           and math.dist(data["start_point_mm"], data["end_point_mm"]) < 1e-6, "partial rim")
    return row["curve_geometry"]["circle"]


def _parallel(axis, direction):
    return min(math.dist(axis, direction), math.dist(axis, [-x for x in direction])) < 1e-8


def _shift(center, normal, depth):
    return [p - depth*n for p, n in zip(center, normal)]


def _match(edges, center, normal, radius, bore, length, finished, opposite=False):
    far = _shift(center, normal, length)
    expected = {"end": (center, radius-2 if finished else radius), "base": (far, radius-2 if opposite else radius)}
    if opposite:
        expected["far_wall"] = (_shift(center, normal, length-2), radius)
    if bore:
        expected.update(inner=(center, bore), bottom=(far, bore))
    if finished:
        expected["wall"] = (_shift(center, normal, 2), radius)
    indices = {}
    for i, edge in enumerate(edges):
        c = _circle(edge)
        matches = [k for k, (p, r) in expected.items()
                   if math.dist(c["center_mm"], p) < 1e-6 and abs(c["radius_mm"]-r) < 1e-6]
        _check(len(matches) == 1 and _parallel(c["axis_direction"], normal), "rim geometry differs")
        key = matches[0]
        indices[key] = i
        del expected[key]
    _check(not expected, "missing rim")
    return indices


def _bind(app, face, handles, indices):
    native = list(_members(face, "GetEdges", "GetEdgeCount", 2))
    for i in indices:
        target = handles[i].edge
        hits = [j for j, item in enumerate(native)
                if _identical(app, item, target) and _identical(app, target, item)]
        _check(len(hits) == 1, "face boundary identity differs")
        native.pop(hits[0])
    _check(not native, "unexpected boundary")


def verify_cylinder(app, document, edges, handles, *, selected=None, stock=None):
    observed, bindings = observe_part_faces_with_handles(app, document)
    _check(observed["ok"], "incomplete face enumeration")
    rows = observed["faces"]
    planes = [i for i, row in enumerate(rows) if row["surface_kind"] == "plane"]
    _check(len(planes) == 2, "expected two end planes")
    finished = stock is not None
    if not finished:
        c = _circle(edges[selected])
        center, radius = c["center_mm"], c["radius_mm"]
        radii = [circle["radius_mm"] for circle in map(_circle, edges)]
        bore = min(radii) if len(edges) in (4, 5) else 0
        _check(len(edges) in (2, 3, 4, 5) and abs(radius-max(radii)) < 1e-6, "select an outer rim")
        other = [p for p in map(_circle, edges) if math.dist(p["center_mm"], center) > 1e-6]
        _check(bool(other), "missing opposite rim")
        far = max(other, key=lambda p: math.dist(center, p["center_mm"]))
        length = math.dist(center, far["center_mm"])
        normal = [(a-b)/length for a, b in zip(center, far["center_mm"])]
        opposite = len(edges) in (3, 5)
        volumes(radius, bore, length, opposite)
        stock = center, normal, radius, bore, length, opposite
    center, normal, radius, bore, length, opposite = stock
    indices = _match(edges, center, normal, radius, bore, length, finished, opposite)
    _check(finished or indices["end"] == selected, "wrong rim")
    for end, inner, sign in (("end", "inner", 1), ("base", "bottom", -1)):
        matches = [i for i in planes if math.dist(rows[i]["surface_geometry"]["plane"]["outward_normal"],
                                                  [sign*x for x in normal]) < 1e-8]
        _check(len(matches) == 1, "end plane orientation")
        face = bindings[matches[0]].face
        _bind(app, face, handles, [indices[end]] + ([indices[inner]] if bore else []))
        support = circular_support(app, face)
        outer, = [loop for loop in support["loops"] if loop["outer"] is True]
        _check(abs(_circle(outer["edge"])["radius_mm"]-_circle(edges[indices[end]])["radius_mm"]) < 1e-6,
               "wrong outer boundary")
    walls = {radius: [indices.get("wall", indices["end"]), indices.get("far_wall", indices["base"])]}
    if bore:
        walls[bore] = [indices["inner"], indices["bottom"]]
    cones = {}
    if finished:
        cones["end"] = ("wall", normal)
    if opposite:
        cones["base"] = ("far_wall", [-n for n in normal])
    for i, row in enumerate(rows):
        if i in planes:
            continue
        g = row["surface_geometry"]
        kind = row["surface_kind"]
        _check(kind == "cylinder" or kind == "cone", "unexpected surface")
        c = g[kind]
        offset = sum((x-p)*n for x, p, n in zip(center, c["axis_point_mm"], normal))
        _check(math.dist(_shift(center, normal, offset), c["axis_point_mm"]) < 1e-6
               and _parallel(c["axis_direction"], normal), "surface axis")
        if kind == "cone":
            matches = [end for end, (_, axis) in cones.items() if math.dist(c["axis_direction"], axis) < 1e-8]
            _check(len(matches) == 1, "unexpected cone direction")
            end = matches[0]
            wall, _ = cones.pop(end)
            depth = offset if end == "end" else length-offset
            _check(abs(c["half_angle_rad"]-math.pi/4) < 1e-9 and not g["face_normal_opposes_surface"]
                   and abs(c["radius_mm"]-(radius-2+depth)) < 1e-6, "cone parameters")
            _bind(app, bindings[i].face, handles, [indices[end], indices[wall]])
        else:
            r, = [r for r in walls if abs(r-c["radius_mm"]) < 1e-6]
            _check(g["face_normal_opposes_surface"] == (r == bore), "wall sense")
            _bind(app, bindings[i].face, handles, walls.pop(r))
    _check(not walls and not cones, "missing wall or cone")
    return stock
