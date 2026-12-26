"""Blind material change on a single identified planar support, in sketch coordinates."""
import math

from ..contour_geometry import TOLERANCE_MM
from .windows_entity_geometry import _numbers
from .windows_entity_observation import _geometry, _identical
from .windows_profile_solid import (
    _call, _cap, _check_side, _in_sketch, _measure, _near, _point_in_sketch, _require, _side_index,
)
from .windows_simple_hole_geometry import metrics, single_body
from .windows_three_hole_topology import array, read


def axes_for(frame):
    """Columns of the rigid model-to-sketch transform, translations in mm."""
    _require(len(frame) == 16 and all(type(x) in (int, float) and math.isfinite(x) for x in frame)
             and abs(frame[12]-1.) < 1e-10, "invalid or scaled sketch frame")
    u, v, w = tuple(zip(frame[:3], frame[3:6], frame[6:9]))
    cross = (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
    _require(all(abs(math.hypot(*a)-1.) < 1e-10 for a in (u, v, w))
             and abs(math.fsum(x*y for x, y in zip(u, v))) < 1e-10
             and math.dist(cross, w) < 1e-10, "sketch transform is not a proper rotation")
    return tuple((*a, 1000*t) for a, t in zip((u, v, w), frame[9:12]))


def _model_m(point, axes):
    return tuple(math.fsum((p-a[3])*a[i] for p, a in zip(point, axes))/1000 for i in range(3))


def _faces(body):
    values = array(read(body, "GetFaces"), "single solid faces", 2048)
    count = read(body, "GetFaceCount")
    _require(type(count) is int and count == len(values), "incomplete face census")
    return values


def _plane(face, axes, sign):
    if read(read(face, "GetSurface"), "IsPlane") is not True:
        return None
    row = _geometry(face)
    plane = row["surface_geometry"]["plane"]
    if _near(_in_sketch(plane["outward_normal"], axes), (0, 0, sign)):
        return _point_in_sketch(plane["point_mm"], axes)[2], row["area_mm2"]
    return None


def _footprint(geometry):
    for part in geometry.segments:
        yield part.start
        if part.center is None:
            yield tuple((a+b)/2 for a, b in zip(part.start, part.end))
        else:
            x, y = part.center
            angle = math.atan2(part.start[1]-y, part.start[0]-x) + part.sweep/2
            yield x+part.radius*math.cos(angle), y+part.radius*math.sin(angle)
    for (x, y), r in geometry.holes:
        yield from ((x+r, y), (x-r, y), (x, y+r), (x, y-r))


def _on(face, axes, xy, z):
    target = _model_m((*xy, z), axes)
    point = _numbers(_call("IFace2.GetClosestPointOn", lambda: face.GetClosestPointOn(*target)), 5, "closest point")
    return math.dist(point[:3], target)*1000 <= TOLERANCE_MM


def inspect_stock(app, doc, geometry, frame, material, reverse, depth, gap):
    axes = axes_for(frame)
    _require(material in ("add", "cut") and type(gap) in (int, float)
             and 0 <= gap < depth-2*TOLERANCE_MM, "invalid material mode or support distance")
    body = single_body(doc)
    faces = _faces(body)
    sign = (-1 if reverse else 1) * (-1 if material == "cut" else 1)
    support_z = -gap if reverse else gap
    candidates = []
    for face in faces:
        match = _plane(face, axes, sign)
        if (match and abs(match[0]-support_z) <= TOLERANCE_MM
                and match[1] > abs(geometry.signed_area_mm2)
                and all(_on(face, axes, xy, support_z) for xy in _footprint(geometry))):
            candidates.append(face)
    _require(len(candidates) == 1 and _identical(app, read(candidates[0], "GetBody"), body),
             "expected exactly one matching planar support on the target solid")
    before = metrics(body)
    _require(before["surface_area_mm2"] > 0 and before["volume_mm3"] > 0
             and (material != "cut" or before["volume_mm3"] > abs(geometry.signed_area_mm2)*(depth-gap)),
             "insufficient stock")
    return dict(body=body, support=candidates[0], axes=axes, sign=sign, faces=len(faces), before=before, gap=gap)


def recheck_stock(app, doc, stock):
    body = single_body(doc)
    _require(_identical(app, body, stock["body"]) and _identical(app, read(stock["support"], "GetBody"), body)
             and read(body, "GetFaceCount") == stock["faces"], "support or target changed")
    live = metrics(body)
    _require(all(_measure(live[k], stock["before"][k]) for k in ("volume_mm3", "surface_area_mm2")),
             "stock geometry changed before writing")


def blind_cut(manager, depth, reverse):
    return manager.FeatureCut4(
        True, False, not reverse, 0, 0, depth/1000, 0.,
        False, False, False, False, 0., 0., False, False, False, False,
        False, True, True, False, False, False, 0, 0., False, False,
    )


def verify_change(app, doc, feature, stock, geometry, depth, reverse, cut):
    body, axes = single_body(doc), stock["axes"]
    values = _faces(body)
    before = stock["before"]
    actual = metrics(body)
    count = len(geometry.segments) + len(geometry.holes)
    effective = depth - stock["gap"]
    area = abs(geometry.signed_area_mm2)
    change = (-1 if cut else 1)*area*effective
    perimeter = math.fsum(s.length for s in geometry.segments)+math.tau*math.fsum(r for _, r in geometry.holes)
    _require(_measure(actual["volume_mm3"]-before["volume_mm3"], change)
             and _measure(actual["surface_area_mm2"]-before["surface_area_mm2"], perimeter*effective),
             "material volume or surface area change differs")
    end = -depth if reverse else depth
    owned = array(read(feature, "GetFaces"), "extrusion feature faces", 82)
    _require(len(owned) == count+1 and len(values) == stock["faces"] + count + 1 + len(geometry.holes),
             "target has split or missing faces")
    cap, sides = None, []
    for face in owned:
        _require(_identical(app, read(face, "GetBody"), body), "foreign feature face")
        match = _plane(face, axes, stock["sign"])
        if match and abs(match[0]-end) <= TOLERANCE_MM:
            _require(cap is None and _measure(match[1], area), "ambiguous end face")
            cap = face
        else:
            sides.append((face, _geometry(face)))
    _require(cap is not None, "missing end face")
    used = set()
    for key, edge in _cap(app, cap, geometry, end, axes).items():
        index = _side_index(app, edge, cap, sides)
        _require(index not in used, "duplicate side adjacency")
        used.add(index)
        _check_side(sides[index][1], geometry, key, effective, axes, cut=cut)
    _require(len(used) == count, "incomplete side boundaries")
    return dict(solid_body_count=1, face_count=len(values), hole_count=len(geometry.holes),
                volume_mm3=actual["volume_mm3"], area_mm2=actual["surface_area_mm2"],
                before_volume_mm3=before["volume_mm3"], before_area_mm2=before["surface_area_mm2"],
                before_face_count=stock["faces"])
