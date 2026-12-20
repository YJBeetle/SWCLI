"""Guard the outer top rim of the single-solid, cross-drilled hub."""
import math

from .windows_entity_observation import _identical, observe_part_faces_with_handles
from .windows_face_circle import _members, circular_support

_EPS = 1e-6


def _check(ok, reason):
    if not ok:
        raise ValueError("hub chamfer: " + reason)


def _rings(edges, selected):
    expected = [(8, 0), (3, 0), (3, 10), (1.5, 3), (1.5, 8), (3, 3), (3, 8)]
    expected += [(8, 10)] if selected is not None else [(6, 10), (8, 8)]
    trims = 0
    rims = {}
    for i, edge in enumerate(edges):
        data = edge["parameter_data"]
        if edge["curve_kind"] == "unclassified" and data["curve_type"] == 3004:
            trims += 1
            continue
        _check(edge["curve_kind"] == "circle", "unexpected edge")
        c = edge["curve_geometry"]["circle"]
        x, y, z = c["center_mm"]
        _check(math.dist([x, y], [2, 1]) < _EPS and abs(abs(c["axis_direction"][2])-1) < 1e-9
               and abs(data["u_max_native"]-data["u_min_native"]-math.tau) < 1e-9
               and math.dist(data["start_point_mm"], data["end_point_mm"]) < _EPS, "partial or shifted rim")
        matches = [r for r in expected if math.dist(r, (c["radius_mm"], z)) < _EPS]
        _check(len(matches) == 1, "wrong or duplicate rim")
        rim = matches[0]
        expected.remove(rim)
        rims[rim] = i
    _check(not expected and trims == 4, "incomplete hub edges")
    if selected is not None:
        _check(rims[8, 10] == selected, "select the outer top rim")
    return rims


def _faces(rows, finished):
    planes, cylinders, cones = {}, [], []
    for i, row in enumerate(rows):
        g = row["surface_geometry"]
        if row["surface_kind"] == "plane":
            plane = g["plane"]
            z, = [z for z in (0, 3, 8, 10) if abs(plane["point_mm"][2]-z) < _EPS]
            sign = 1 if z in (8, 10) else -1
            _check(z not in planes and math.dist(plane["outward_normal"], [0, 0, sign]) < 1e-8,
                   "wrong shoulder")
            planes[z] = i
        elif row["surface_kind"] == "cylinder":
            c = g["cylinder"]
            x, y, z = c["axis_point_mm"]
            r = c["radius_mm"]
            axis = 1 if r < 1 else 2
            dist = math.dist((x, z), (2, 5.5)) if axis == 1 else math.dist((x, y), (2, 1))
            _check(dist < _EPS and abs(abs(c["axis_direction"][axis])-1) < 1e-9
                   and g["face_normal_opposes_surface"] == (r < 8-_EPS), "cylinder axis or sense")
            cylinders.append(r)
        elif row["surface_kind"] == "cone" and finished:
            c = g["cone"]
            _check(math.dist(c["axis_point_mm"], (2, 1, 10)) < _EPS
                   and math.dist(c["axis_direction"], (0, 0, 1)) < 1e-9
                   and abs(c["radius_mm"]-6) < _EPS and abs(c["half_angle_rad"]-math.pi/4) < 1e-9
                   and not g["face_normal_opposes_surface"], "wrong cone")
            cones.append(i)
        else:
            raise ValueError("hub chamfer: unsupported face")
    _check(len(planes) == 4 and len(cones) == int(finished) and len(cylinders) == 6
           and math.dist(sorted(cylinders), [.75, .75, 1.5, 3, 3, 8]) < _EPS, "face census")
    return cones[0] if finished else planes[10]


def verify_hub(app, document, edges, handles, selected=None):
    finished = selected is None
    rims = _rings(edges, selected)
    observed, bindings = observe_part_faces_with_handles(app, document)
    _check(observed["ok"], "face observation failed")
    face = bindings[_faces(observed["faces"], finished)].face
    if not finished:
        support = circular_support(app, face)
        outer, = [loop for loop in support["loops"] if loop["outer"] is True]
        _check(abs(outer["edge"]["curve_geometry"]["circle"]["radius_mm"]-8) < _EPS,
               "outer boundary differs")
    remaining = list(_members(face, "GetEdges", "GetEdgeCount", 2))
    for ring in ([(6, 10), (8, 8)] if finished else [(8, 10), (3, 10)]):
        target = handles[rims[ring]].edge
        match, = [i for i, edge in enumerate(remaining)
                  if _identical(app, edge, target) and _identical(app, target, edge)]
        remaining.pop(match)
    _check(not remaining, "unexpected boundary")
