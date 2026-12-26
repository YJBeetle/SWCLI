"""Prove the internal point pair of a pierce against its independent definition."""

import math

from ..sketch_constraints import TOL, require, verify_geometry
from .windows import _com_value as read, _dispatch
from .windows_assembly_target_observation import OfficialInterfaces
from .windows_constraint_selection import _identity, _verify_point, bind_inputs
from .windows_rectangle_center import _key as point_key
from .windows_segment_edit import _canonical
from .windows_sketch_references import _key as segment_key


def _owner(profiles, obj):
    sketch = read(obj, "GetSketch")
    flags = tuple(_identity(p.app, sketch, p.sketch) for p in profiles)
    require(flags in ((1, 0), (0, 1)), "ambiguous pierce sketch owner")
    return flags.index(1)


def _exclude(interfaces, obj, name):
    try:
        interfaces.bind_dispatch(obj, name)
    except Exception as exc:
        if getattr(exc, "hresult", None) == -2147467262:  # E_NOINTERFACE
            return
        raise
    raise ValueError(f"unexpected pierce interface {name}")


def _point(interfaces, obj):
    point = interfaces.bind_dispatch(obj, "ISketchPoint")
    _exclude(interfaces, obj, "ISketchSegment")
    kind = read(point, "Type")
    require(type(kind) is int and kind in (-1, 0), "unexpected pierce point type")
    return kind, point


def _guide(interfaces, profile, ext, raw, inputs):
    segment = interfaces.bind_dispatch(raw, "ISketchSegment")
    line = interfaces.bind_dispatch(raw, "ISketchLine")
    _exclude(interfaces, raw, "ISketchPoint")
    app = profile.app
    key = segment_key(app, profile.sketch, segment)
    require(type(key[0]) is int and key[0] == 0 and key in profile.live
            and read(segment, "ConstructionGeometry") is False and segment_key(app, profile.sketch, raw) == key,
            "expected a bound pierce guide line")
    profile.check_segment(raw, key)
    _, resolved = _canonical(app, ext, profile.sketch, raw, key, profile.rows[key])
    original = profile.live[key]
    if inputs is not None:
        require(_identity(app, inputs[1], original) == 1, "pierce input line changed")
    for obj in (raw, resolved):
        require(_identity(app, obj, original) == 1, "guide line identity changed")
    getters = {"start": "GetStartPoint2", "end": "GetEndPoint2"}
    for role, getter in getters.items():
        endpoint = read(line, getter)
        require(profile.check_point(endpoint) == profile.membership[key, role], "guide endpoint role changed")
        for other, member in getters.items():
            require(_identity(app, endpoint, read(original, member)) == int(role == other),
                    "guide endpoint identity changed")
    return key


def verify_pair(profiles, doc, relation, definitions, inputs, refs):
    """Only the definition line is a guide. The internal point witnesses the intersection."""
    target, guide = profiles
    app, ext = target.app, read(doc, "Extension")
    interfaces = OfficialInterfaces(app)
    members = {}
    for entry in definitions:
        obj = _dispatch(entry)
        owner = _owner(profiles, obj)
        require(owner not in members, "duplicate pierce definition owner")
        members[owner] = obj
    kind, point = _point(interfaces, members[0])
    require(kind == 0, "internal point in pierce definition")
    key = target.check_point(point)
    line_key = _guide(interfaces, guide, ext, members[1], inputs)
    actual = read(relation, "GetEntities")
    require(isinstance(actual, (list, tuple)) and len(actual) == 2, "incomplete pierce point array")
    pair = {}
    for entry in actual:
        obj = _dispatch(entry)
        require(_owner(profiles, obj) == 0, "foreign pierce point")
        kind, handle = _point(interfaces, obj)
        require(kind not in pair, "duplicate pierce point type")
        pair[kind] = handle

    # Reopening has no input handles. Reconstruct a fresh, unique segment
    # role and bind its own native point before trusting either wrapper.
    roles = [role for role, value in target.membership.items() if value == key]
    require(len(roles) == 1, "pierce requires a unique point role")
    current, xy = target.resolve(roles[0])
    if inputs is None:
        original = current
        try:
            refs = bind_inputs(app, doc, target, {(0, 2, key): original})
        except Exception as exc:
            raise ValueError(f"pierce graph point binding at {roles[0]}: {exc}") from exc
    else:
        # Keep the pre-write input as the anchor even when querying its
        # segment after AddRelation now returns a different point wrapper.
        original = inputs[0]
        require(refs is not None, "missing pierce input binding")
        if not _identity(app, current, original):
            _verify_point(app, ext, target, key, original, current, refs)
    for source, wrapper in (("GetDefinitionEntities2", point), ("GetEntities", pair[0])):
        try:
            _identity(app, wrapper, original)  # Reject unsupported or asymmetric comparisons.
            _verify_point(app, ext, target, key, original, wrapper, refs)
        except Exception as exc:
            raise ValueError(f"pierce {source} point at {roles[0]}: {exc}") from exc

    internal = pair[-1]
    require(point_key(app, target.sketch, internal) not in target.points
            and all(not _identity(app, internal, obj)
                    for obj in (original, current, refs.points[key].anchor, point, pair[0])),
            "internal pierce point aliases a sketch point")
    xyz = tuple(read(internal, name) for name in "XYZ")
    require(all(type(v) in (int, float) for v in xyz)
            and math.dist(tuple(1000*v for v in xyz), (*xy, 0.)) <= TOL,
            "internal pierce point differs from the sketch point")
    geometry = guide.rows[line_key]["geometry"]
    for candidate in (xy, (1000*xyz[0], 1000*xyz[1])):
        verify_geometry({"relation": "pierce"}, [candidate, geometry], target.frame, guide.frame)
    return (0, 2, key), (1, 3, line_key)
