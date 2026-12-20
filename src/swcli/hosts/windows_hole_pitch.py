"""Edit only an existing origin-anchored four-circle grid, outside sketch edit."""

import math

from ..hole_pitch import GRID_ROLES, TOL, axes, grid_plan, pitch_frames
from ..linked_diameter import center, require
from .native_trace import native_call
from .windows import _com_value as read, _dispatch, _error
from .windows_circle_positions import _origin
from .windows_circle_relations import _members
from .windows_dimensions import (
    _CURRENT_CONFIGURATION, _boolean, _configuration, _descriptor, _equation_control,
    _integer, _require_writable, _same, _variant,
)
from .windows_document_detailing import _native_windows
from .windows_feature_depth import _running_command
from .windows_linked_diameter import _health, _live
from .windows_rectangle_center import _key
from .windows_sketch_inspection import inspect_sketch_windows


def _pair(a, b):
    return frozenset((a, b))


def _bindings(app, doc, feature, sketch, indexed, keys, config):
    segments = _live(app, sketch, indexed)
    points = [read(segments[key], "GetCenterPoint2") for key in keys]
    origin, zero = _origin(app, doc)
    local = {_key(app, sketch, p): i for i, p in enumerate(points)}
    require(len(local) == 4, "duplicate circle centers")

    def role(obj):
        pt = _dispatch(obj)
        parent = read(pt, "GetSketch")
        if _same(app, parent, origin) and _same(app, origin, parent):
            owner, target, index = origin, zero, -1
        else:
            require(_same(app, sketch, parent), "foreign center")
            index = local[_key(app, sketch, pt)]
            owner, target = sketch, points[index]
        require(_key(app, owner, pt) == _key(app, owner, target)
                and all(abs(read(pt, axis)-read(target, axis)) <= TOL/1000 for axis in "XYZ"),
                "point binding changed")
        return index

    rm = read(sketch, "RelationManager")
    counts = [rm.GetRelationsCount(i) for i in range(4)]
    require(all(type(v) is int for v in counts) and counts == [12, 0, 0, 2], "unexpected grid relations")
    ids = [indexed[k]["references"]["segment"] for k in keys]
    equal = {_pair(ids[0], other) for other in ids[1:]}
    align = {(25, _pair(0, 2)), (25, _pair(1, 3)), (26, _pair(0, 1)), (26, _pair(2, 3))}
    lengths = {(11, _pair(-1, 0)): "center_x", (12, _pair(-1, 0)): "center_y",
               (11, _pair(0, 2)): "width", (12, _pair(0, 1)): "height"}
    dims, names = {}, {}
    x, y = center(indexed[keys[0]]["geometry"])
    expected = dict(center_x=x, center_y=y, width=center(indexed[keys[2]]["geometry"])[0]-x,
                    height=center(indexed[keys[1]]["geometry"])[1]-y,
                    diameter=2*indexed[keys[0]]["geometry"]["radius_mm"])
    require(min(expected.values()) > 0, "expected a positive quadrant grid")
    relations = rm.GetRelations(0)
    require(len(relations) == 12, "incomplete relation list")
    for raw in relations:
        rel = _dispatch(raw)
        k = _integer(rel, "GetRelationType")
        require(read(rel, "Suppressed") is False and k in (1, 14, 15, 25, 26), "unexpected relation")
        if k == 14:
            equal.remove(_pair(*_members(app, sketch, indexed, rel, 2)))
            continue
        if k == 15:
            require(_members(app, sketch, indexed, rel, 1) == ids[:1], "wrong diameter anchor")
        else:
            types = read(rel, "GetEntitiesType")
            require(_integer(rel, "GetEntitiesCount") == 2 and list(types) == [2, 2], "expected point pair")
            a, b = read(rel, "GetDefinitionEntities2")
            pair = _pair(role(a), role(b))
            if k != 1:
                align.remove((k, pair))
                continue
        display = _dispatch(read(rel, "GetDisplayDimension"))
        code = _integer(display, "Type2")
        label = "diameter" if k == 15 else lengths.pop((code, pair))
        dim = display.GetDimension2(0)
        require((k != 15 or code == 6) and label not in dims and _integer(dim, "GetType") == 0
                and _same(app, read(dim, "GetFeatureOwner"), feature), "wrong dimension owner or type")
        facts = _descriptor(doc, dim, kind=label)
        require(facts["configuration"] == config and abs(facts["value"]-expected[label]) <= TOL,
                "dimension and measured geometry differ")
        name = facts["native_name"]
        _require_writable(facts, _equation_control(doc, name), _boolean(dim, "IsDesignTableDimension"))
        names[label], dims[label] = name, dim
    require(not (equal or align or lengths) and len(set(names.values())) == 5, "incomplete grid")
    external = []
    for raw in rm.GetRelations(3):
        rel = _dispatch(raw)
        require(_integer(rel, "GetRelationType") == 1, "unexpected external relation")
        display = _dispatch(read(rel, "GetDisplayDimension"))
        external.append(read(display.GetDimension2(0), "FullName"))
    require(sorted(external) == sorted([names["center_x"], names["center_y"]]), "foreign external link")
    return names, dims, local


def set_pitch(app, doc, feature, scope, values, guard):
    return _edit_grid(app, doc, feature, scope, values, guard, centered=False)


def set_grid(app, doc, feature, scope, values, guard):
    return _edit_grid(app, doc, feature, scope, values, guard, centered=True)


def _edit_grid(app, doc, feature, scope, values, guard, *, centered):
    attempted, completed = [], []
    progress = (dict(action="sketch.set-grid", attempted_steps=attempted, completed_steps=completed)
                if centered else dict(action="sketch.set-pitch", attempted_axes=attempted, completed_axes=completed))
    result = dict(ok=False, may_have_changed=False, cleanup_errors=[], **progress, **values)
    try:
        require(_native_windows() and read(app, "RevisionNumber") == "33.5.0", "expected SW 2025 SP5")
        config = _configuration(doc)
        stamp = scope[-1]

        def check():
            guard()
            require(_same(app, read(app, "ActiveDoc"), doc) and _configuration(doc) == config
                    and read(doc, "IsOpenedReadOnly") is False and read(doc, "IsOpenedViewOnly") is False
                    and read(read(doc, "SketchManager"), "ActiveSketch") is None
                    and read(doc, "SelectionManager").GetSelectedObjectCount2(-1) == 0
                    and not _running_command(app)["ui_active"]
                    and _integer(doc, "GetUpdateStamp") == stamp, "document state changed")

        def snapshot():
            check()
            _health(doc)
            rows = {}
            raw = inspect_sketch_windows(app=app, document=doc, sketch_feature=feature, max_segments=256,
                                         reference_scope=(*scope[:-1], stamp), native_index=rows)
            require(raw["ok"], "cannot inspect closed profile")
            return rows, raw["model_to_sketch_transform"]

        initial, transform = snapshot()
        frames = pitch_frames(initial.values(), from_xy=(values["from_x_mm"], values["from_y_mm"]),
                              to_xy=None if centered else (values["pitch_x_mm"], values["pitch_y_mm"]))
        keys = []
        for xy in frames[0]:
            key, = [k for k, row in initial.items() if row["geometry"].get("complete_circle")
                    and math.dist(center(row["geometry"]), xy) <= TOL]
            keys.append(key)
        require(initial[keys[0]]["references"]["center"] == values["anchor_id"], "stale or wrong anchor")
        diameter = 2*initial[keys[0]]["geometry"]["radius_mm"]
        if centered:
            plan = grid_plan(initial.values(), values)
            result["original_center_mm"] = [(a+b)/2 for a, b in zip(frames[0][0], frames[0][-1])]
        else:
            plan = [(axis, values["pitch_" + axis + "_mm"], frames[1 if axis == "x" else 2], diameter)
                    for axis in axes(values)]
        sketch = read(feature, "GetSpecificFeature2")
        names, dims, points = _bindings(app, doc, feature, sketch, initial, keys, config)
        roles = GRID_ROLES if centered else ("width", "height")
        result.update(drivers=[names[role] for role in roles], configuration=config)
        for axis, target, expected, expected_diameter in plan:
            label = axis if centered else ("width" if axis == "x" else "height")
            check()
            attempted.append(axis)
            result["may_have_changed"] = True
            status = native_call("hole-pitch", "SetSystemValue3." + axis,
                                 lambda: dims[label].SetSystemValue3(target/1000, _CURRENT_CONFIGURATION,
                                                                     _variant("empty", None)))
            require(type(status) is int and status == 0, "pitch setter failed")
            guard()
            require(_same(app, read(app, "ActiveDoc"), doc) and _configuration(doc) == config,
                    "target changed before rebuild")
            require(native_call("hole-pitch", "EditRebuild3", lambda: read(doc, "EditRebuild3")) is True,
                    "pitch rebuild failed")
            new_stamp = _integer(doc, "GetUpdateStamp")
            require(new_stamp != stamp, "missing update stamp")
            stamp = new_stamp
            current, frame = snapshot()
            require(frame == transform and initial.keys() == current.keys(), "profile topology changed")
            for k, row in initial.items():
                g = current[k]["geometry"]
                original = row["geometry"]
                if k in keys:
                    require(g.get("complete_circle") and abs(2*g["radius_mm"]-expected_diameter) <= TOL
                            and math.dist(center(g), expected[keys.index(k)]) <= TOL, "unexpected hole movement")
                else:
                    require(g == original, "profile boundary changed")
            fresh = read(feature, "GetSpecificFeature2")
            after, dims, now = _bindings(app, doc, feature, fresh, current, keys, config)
            require(after == names and now == points, "driver or center identity changed")
            check()
            completed.append(axis)
        centers = [center(current[k]["geometry"]) for k in keys]
        if centered:
            actual = [(a+b)/2 for a, b in zip(centers[0], centers[-1])]
            require(math.dist(actual, result["original_center_mm"]) <= TOL, "grid center changed")
            result["measured_diameter_mm"] = 2*current[keys[0]]["geometry"]["radius_mm"]
        else:
            result["diameter_mm"] = 2*current[keys[0]]["geometry"]["radius_mm"]
        result.update(ok=True, centers_mm=centers)
    except Exception as exc:
        result["error"] = _error(exc)
    return result
