"""Recognize only the complete top outer rim of the verified four-hole flange."""
import math

from .windows_cylinder_chamfer import _circle, _parallel
from .windows_entity_observation import _identical, observe_part_faces_with_handles
from .windows_face_circle import _members

_Z = (0, 0, 1)
_EPS = 1e-6


def _check(ok, reason):
    if not ok:
        raise ValueError("flange chamfer: " + reason)


def is_flange_candidate(row):
    # Routing hint only. Never authorize a write from this radius.
    return abs(row["curve_geometry"]["circle"]["radius_mm"] - 15) < _EPS


def _rims(rows, finished):
    expected = [(15, 0), (13, 6), (15, 4)] if finished else [(15, 0), (15, 6)]
    found = {}
    for i, row in enumerate(rows):
        if row["curve_kind"] != "circle" or row["curve_geometry"]["circle"]["radius_mm"] < 13-_EPS:
            continue
        circle = _circle(row)
        matches = [(r, h) for r, h in expected if abs(circle["radius_mm"]-r) < _EPS
                   and math.dist(circle["center_mm"], (20, 20, h)) < _EPS]
        _check(len(matches) == 1 and _parallel(circle["axis_direction"], _Z), "unexpected or duplicate rim")
        expected.remove(matches[0])
        found[matches[0][1]] = i
    _check(not expected, "missing rim")
    return found


def _faces(rows, finished):
    # Areas in multiples of pi. Top flange excludes the R4 boss and
    # four R1.5 holes. Its outer radius decreases to 13 after the cut.
    planes = {0: 207, 3: 6.75, 6: 144 if finished else 200, 14: 6.75, 16: 7}
    mounts = [(x, y) for x in (15, 25) for y in (15, 25)]
    axial = [1.5, 3, 3, 4, 15]
    transverse = [0, 0, 1, 1]
    top = wall = cone = None
    for i, row in enumerate(rows):
        kind, shape, area = row["surface_kind"], row["surface_geometry"], row["area_mm2"]
        _check(math.isfinite(area) and area > 0, "invalid area")
        if kind == "plane":
            plane = shape["plane"]
            hits = [z for z in planes if abs(plane["point_mm"][2]-z) < _EPS]
            _check(len(hits) == 1, "unexpected or duplicate end plane")
            z = hits[0]
            normal = (0, 0, -1 if z in (0, 3) else 1)
            _check(math.dist(plane["outward_normal"], normal) < 1e-8
                   and abs(area-planes.pop(z)*math.pi) < 1e-4, "shoulder normal or area")
            if z == 6:
                top = i
            continue
        if kind == "cone":
            c = shape["cone"]
            x, y, z = c["axis_point_mm"]
            _check(finished and cone is None and math.dist((x, y), (20, 20)) < _EPS
                   and abs(c["radius_mm"]+z-19) < _EPS and math.dist(c["axis_direction"], _Z) < 1e-9
                   and abs(c["half_angle_rad"]-math.pi/4) < 1e-9
                   and shape["face_normal_opposes_surface"] is False
                   and abs(area-56*math.sqrt(2)*math.pi) < 1e-4, "unexpected cone")
            cone = i
            continue
        _check(kind == "cylinder", "unexpected surface")
        c = shape["cylinder"]
        x, y, z = c["axis_point_mm"]
        r, axis = c["radius_mm"], c["axis_direction"]
        inner = shape["face_normal_opposes_surface"]
        if abs(r-.75) < _EPS:
            k = next((k for k in transverse if _parallel(axis, (1-k, k, 0))), None)
            _check(k is not None and abs((y if k == 0 else x)-20) < _EPS
                   and abs(z-11) < _EPS and inner is True, "cross bore axis or sense")
            transverse.remove(k)
            continue
        _check(_parallel(axis, _Z), "tilted wall")
        if math.dist((x, y), (20, 20)) < _EPS:
            radius = next((v for v in axial if abs(r-v) < _EPS), None)
            _check(radius is not None and inner is (radius < 4), "central wall radius or sense")
            axial.remove(radius)
            if radius == 15:
                _check(abs(area-(120 if finished else 180)*math.pi) < 1e-4, "outer wall area")
                wall = i
        else:
            center = next((p for p in mounts if math.dist(p, (x, y)) < _EPS), None)
            _check(center is not None and abs(r-1.5) < _EPS and inner is True
                   and abs(area-18*math.pi) < 1e-4, "mounting bore")
            mounts.remove(center)
    _check(not (planes or mounts or axial or transverse) and (cone is not None) == finished,
           "incomplete face census")
    return top, wall, cone


def both(app, left, right):
    forward = _identical(app, left, right)
    _check(_identical(app, right, left) == forward, "asymmetric native identity")
    return forward


def _boundary(app, face, count, *targets):
    edges = list(_members(face, "GetEdges", "GetEdgeCount", count))
    _check(len(edges) == count, "unexpected adjacent face boundary count")
    for target in targets:
        hits = [i for i, edge in enumerate(edges) if both(app, target, edge)]
        _check(len(hits) == 1, "missing or ambiguous adjacent edge")
        edges.pop(hits[0])


def verify_flange(app, document, rows, handles, *, selected=None, feature=None):
    finished = feature is not None
    _check(finished == (selected is None), "ambiguous verification stage")
    rims = _rims(rows, finished)
    _check(finished or selected == rims[6], "select the R15 upper rim")
    observed, faces = observe_part_faces_with_handles(app, document)
    _check(observed["ok"], "incomplete face observation")
    top, wall, cone = _faces(observed["faces"], finished)
    target, side = handles[rims[6]], handles[rims[4 if finished else 6]]
    _check(both(app, target.body, faces[top].body) and both(app, side.body, faces[wall].body),
           "rim owner differs")
    _boundary(app, faces[top].face, 6, target.edge)
    _boundary(app, faces[wall].face, 2, side.edge, handles[rims[0]].edge)
    if finished:
        _boundary(app, faces[cone].face, 2, target.edge, side.edge)
        created, = _members(feature, "GetFaces", "GetFaceCount", 1)
        _check(both(app, created, faces[cone].face), "created feature does not own the cone")
