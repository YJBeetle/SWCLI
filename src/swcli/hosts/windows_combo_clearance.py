"""Conservative transverse clearance for paired through-cut patterns."""
import math
from itertools import combinations

from ..combo_pattern import supported_wall_counts
from .native_trace import native_call
from .windows import _com_value as get
from .windows_entity_observation import _identical, _sequence, face_dispatch
from .windows_feature_inspection import _state

_OP = "radial-combo-clearance"
# Expand both intervals by 0.1 micrometre for native and arithmetic tolerance.
_MARGIN_MM = 1e-4
_MAX_COORD_MM = 1e6


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _finite_vector(values, limit):
    return (isinstance(values, (list, tuple)) and len(values) == 3
            and all(type(v) in (int, float) and abs(v) <= limit for v in values))


def _dot(a, b):
    return math.fsum(x*y for x, y in zip(a, b))


def _basis(axis):
    _require(_finite_vector(axis, 1.000001), "invalid pattern clearance axis")
    length = math.hypot(*axis)
    _require(abs(length-1.) <= 1e-8, "pattern clearance axis is not unit length")
    normal = tuple(v/length for v in axis)
    k = min(range(3), key=lambda i: abs(normal[i]))
    projection = tuple(int(i == k)-normal[k]*v for i, v in enumerate(normal))
    magnitude = math.hypot(*projection)
    u = tuple(v/magnitude for v in projection)
    x, y, z = normal
    a, b, c = u
    return u, (y*c-z*b, z*a-x*c, x*b-y*a)


def _bind_faces(app, body, seed_faces):
    bound = []
    for group in seed_faces:
        for face in group:
            parent = face_dispatch(face, "GetBody", _OP)
            _require(_identical(app, parent, body) and _identical(app, body, parent),
                     "clearance face does not belong to the target body")
            _require(all(not _identical(app, face, other) and not _identical(app, other, face) for other in bound),
                     "duplicate clearance face")
            bound.append(face)


def _sheet(face, dispatch):
    # This API copies the entire trimmed face as a transient sheet, with no
    # activation, selection, or insertion into the document.
    raw = getattr(face, "_oleobj_", face)
    member = native_call(_OP, "GetIDsOfNames.CreateSheetBody", lambda: raw.GetIDsOfNames("CreateSheetBody"))
    _require(type(member) is int and member == 59, "unexpected CreateSheetBody member")
    sheet = native_call(_OP, "IFace2.CreateSheetBody", lambda: raw.InvokeTypes(member, 0, 1, (9, 0), ()))
    _require(sheet is not None, "native clearance sheet is unavailable")
    sheet = dispatch(sheet)
    _require(get(sheet, "IsTemporaryBody") is True,
             "native clearance sheet is not a temporary surface body")
    kind = get(sheet, "GetType")
    _require(type(kind) is int and kind == 1, "native clearance sheet is not a surface body")
    count = get(sheet, "GetFaceCount")
    faces = _sequence(get(sheet, "GetFaces"), "clearance sheet faces")
    _require(type(count) is int and count == len(faces) == 1, "expected one complete clearance sheet face")
    copied, = faces
    edges = get(face, "GetEdgeCount")
    copied_edges = get(copied, "GetEdgeCount")
    _require(type(edges) is int and type(copied_edges) is int and edges == copied_edges and edges > 0,
             "native clearance sheet has different trim edges")
    source_area, copy_area = (get(item, "GetArea") for item in (face, copied))
    _require(all(type(v) in (int, float) and math.isfinite(v) and v > 0. for v in (source_area, copy_area))
             and math.isclose(source_area, copy_area, rel_tol=1e-8, abs_tol=1e-14),
             "native clearance sheet has different trimmed area")
    return sheet


def _extreme(body, direction):
    import pythoncom
    from win32com.client import VARIANT

    outputs = [VARIANT(pythoncom.VT_BYREF | pythoncom.VT_R8, float("nan")) for _ in range(3)]
    ok = native_call(_OP, "IBody2.GetExtremePoint", lambda: body.GetExtremePoint(*direction, *outputs))
    point = tuple(item.value for item in outputs)
    _require(ok is True and _finite_vector(point, _MAX_COORD_MM/1000.),
             "native clearance extreme point is unavailable")
    return tuple(1000.*v for v in point)


def _bounds(group, origin, basis, dispatch):
    intervals = [[], []]
    for face in group:
        sheet = _sheet(face, dispatch)
        sheet._FlagAsMethod("GetExtremePoint")
        for i, direction in enumerate(basis):
            low, high = (_extreme(sheet, tuple(sign*v for v in direction)) for sign in (-1, 1))
            interval = tuple(_dot(direction, (v-o for v, o in zip(point, origin))) for point in (low, high))
            _require(interval[0] <= interval[1]+_MARGIN_MM, "native clearance extreme points are reversed")
            intervals[i].append((min(interval), max(interval)))
    return tuple((min(lo for lo, _ in limits), max(hi for _, hi in limits)) for limits in intervals)


def _rectangles(bounds, count):
    rectangles = []
    for seed, ((xmin, xmax), (ymin, ymax)) in enumerate(bounds, 1):
        for index in range(count):
            angle = math.tau*index/count
            c, s = math.cos(angle), math.sin(angle)
            corners = [(c*x-s*y, s*x+c*y) for x in (xmin, xmax) for y in (ymin, ymax)]
            rectangles.append(((seed, index), corners, ((c, s), (-s, c))))
    return rectangles


def _separation(bounds, count):
    gap = math.inf
    checked = 0
    for first, second in combinations(_rectangles(bounds, count), 2):
        first_id, first_corners, first_axes = first
        second_id, second_corners, second_axes = second
        axes_gaps = []
        for axis in (*first_axes, *second_axes):
            a = [_dot(axis, corner) for corner in first_corners]
            b = [_dot(axis, corner) for corner in second_corners]
            axes_gaps.append(max(min(b)-max(a), min(a)-max(b)))
        separation = max(axes_gaps)-2*_MARGIN_MM
        _require(separation > 0, "cannot prove separation of seed %d position %d and seed %d position %d"
                 % (*first_id, *second_id))
        gap = min(gap, separation)
        checked += 1
    return dict(method="native-trimmed-face-extrema", checked_pairs=checked, minimum_gap_mm=gap)


def prove_clearance(app, document, body, seed_faces, origin_mm, direction, total_instances, *, radius_mm=None):
    """Prove every rotated pair is disjoint using native extrema of complete sidewalls.

    The caller must have verified each through-cut is bounded by the supplied
    trimmed walls and two planar openings whose edges lie on those walls.
    A linear functional attains its planar opening extreme on its boundary.
    The wall extrema therefore bound the entire closed cut volume.
    """
    _require(type(total_instances) is int and 2 <= total_instances <= 60, "invalid clearance instance count")
    _require(_finite_vector(origin_mm, _MAX_COORD_MM), "invalid clearance axis origin")
    _require(supported_wall_counts([len(group) for group in seed_faces]),
             "clearance requires all four loft walls and three to six through-cut walls")
    basis = _basis(direction)
    before, _, active = _state(app, document)
    _require(not before["editing"] and _identical(app, active, document) and _identical(app, document, active),
             "bound document must be active and idle before clearance")
    _bind_faces(app, body, seed_faces)
    from win32com.client.dynamic import DumbDispatch

    bounds = [_bounds(group, origin_mm, basis, DumbDispatch) for group in seed_faces]
    if radius_mm is not None:
        _require(type(radius_mm) in (int, float) and 0. < radius_mm <= _MAX_COORD_MM
                 and all(math.hypot(x, y)+2*_MARGIN_MM < radius_mm for xs, ys in bounds for x in xs for y in ys),
                 "cannot prove separation from the cylindrical rim")
    current, _, active = _state(app, document)
    _require(current == before and _identical(app, active, document) and _identical(app, document, active),
             "document changed during clearance")
    return _separation(bounds, total_instances)
