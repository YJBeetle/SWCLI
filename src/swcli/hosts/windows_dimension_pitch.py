"""Add driving dimensions without moving an existing equal-diameter grid."""

import math
from contextlib import contextmanager

from ..hole_pitch import TOL, pitch_frames, validate_initial_pitch
from ..linked_diameter import center, require, verify_graph
from .native_trace import native_call
from .windows import _com_value as read, _error
from .windows_circle_positions import _length, _origin, _select_pair
from .windows_dimensions import (_INPUT_VALUE_ON_CREATE, _annotation_location, _configuration,
                                 _integer, _same, _variant)
from .windows_document_detailing import _native_windows
from .windows_feature_depth import _running_command
from .windows_hole_pitch import _bindings
from .windows_linked_diameter import _driver, _health, _live, _snapshot
from .windows_rectangle_center import _key
from .windows_sketch_inspection import inspect_sketch_windows


@contextmanager
def _quiet_input(app, errors):
    original = app.GetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE)
    require(type(original) is bool, "unreadable dimension prompt")
    try:
        if original:
            app.SetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE, False)
        require(app.GetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE) is False, "dimension prompt enabled")
        yield
    finally:
        try:
            if original:
                app.SetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE, True)
            require(app.GetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE) is original, "prompt not restored")
        except Exception as exc:
            errors.append("restore dimension prompt: " + str(exc))


def _add_grid(app, doc, feature, sketch, indexed, keys, config, check, result):
    origin = _origin(app, doc)
    manager = read(doc, "SketchManager")
    selection = read(doc, "SelectionManager")
    check()
    result["may_have_changed"] = True
    entered = False
    try:
        require(feature.Select2(False, 0) is True, "sketch selection failed")
        check(selected=True)
        entered = True
        read(doc, "EditSketch")
        check(editing=True)
        doc.ClearSelection2(True)
        live = _live(app, sketch, indexed)
        points = [read(live[k], "GetCenterPoint2") for k in keys]
        local = {_key(app, sketch, p): i for i, p in enumerate(points)}
        require(len(local) == 4, "duplicate centers")
        rm = read(sketch, "RelationManager")
        for i, j, kind in ((0, 2, 25), (1, 3, 25), (0, 1, 26), (2, 3, 26)):
            check(editing=True)
            pair = _variant("dispatch-array", (points[i], points[j]))
            relation = native_call("dimension-pitch", "AddRelation", lambda: rm.AddRelation(pair, kind))
            require(relation is not None, "point alignment failed")
            result["added_alignments"] += 1
            counts = [rm.GetRelationsCount(f) for f in range(4)]
            require(counts == [4 + result["added_alignments"], 0, 0, 0], "unexpected alignment count")
            _live(app, sketch, indexed)

        x, y = center(indexed[keys[0]]["geometry"])
        w, h = result["pitch_x_mm"], result["pitch_y_mm"]
        gap = 2 * indexed[keys[0]]["geometry"]["radius_mm"]
        with _quiet_input(app, result["cleanup_errors"]):
            for role, idx, horizontal, px, py, old in (
                ("center_x", 0, True, x/2, y-2*gap, x),
                ("center_y", 0, False, x-2*gap, y/2, y),
                ("center_x", 2, True, x+w/2, y-gap, w),
                ("center_y", 1, False, x-gap, y+h/2, h),
            ):
                check(editing=True)
                source = (sketch, points[0]) if idx else origin
                _select_pair(app, doc, source, sketch, points[idx])
                location = _annotation_location(app, sketch, px/1000, py/1000)
                method = "AddHorizontalDimension2" if horizontal else "AddVerticalDimension2"
                check(editing=True)
                require(app.GetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE) is False, "dimension prompt enabled")
                display = native_call("dimension-pitch", method, lambda: getattr(doc, method)(*location))
                require(display is not None, "missing linear dimension")
                result["added_dimensions"] += 1
                facts, _ = _length(app, doc, feature, display, role, config, False)
                require(abs(facts["value"]-old) <= TOL, "unexpected linear dimension value")
                _live(app, sketch, indexed)
        return local
    finally:
        try:
            require(_same(app, read(app, "ActiveDoc"), doc), "foreign active document")
            active = read(manager, "ActiveSketch")
            if active is not None:
                require(entered and _same(app, active, sketch), "foreign sketch edit")
                doc.ClearSelection2(True)
                native_call("dimension-pitch", "ExitSketch", lambda: manager.InsertSketch(True))
            require(read(manager, "ActiveSketch") is None, "sketch edit remained open")
            doc.ClearSelection2(True)
            require(selection.GetSelectedObjectCount2(-1) == 0, "selection not cleared")
        except Exception as exc:
            result["cleanup_errors"].append("exit sketch: " + str(exc))


def dimension_pitch(app, doc, feature, scope, values, guard):
    result = dict(ok=False, action="sketch.dimension-pitch", added_alignments=0, added_dimensions=0,
                  may_have_changed=False, cleanup_errors=[], **values)
    try:
        validate_initial_pitch(values)
        require(_native_windows() and read(app, "RevisionNumber") == "33.5.0", "expected SW 2025 SP5")
        config = _configuration(doc)
        sketch = read(feature, "GetSpecificFeature2")

        def check(editing=False, selected=False):
            guard()
            require(_same(app, read(app, "ActiveDoc"), doc) and _integer(doc, "GetType") == 1
                    and _configuration(doc) == config and read(doc, "IsOpenedReadOnly") is False
                    and read(doc, "IsOpenedViewOnly") is False, "active part changed")
            active = read(read(doc, "SketchManager"), "ActiveSketch")
            if editing:
                require(active is not None and _same(app, active, sketch), "wrong active sketch")
            else:
                require(active is None and not _running_command(app)["ui_active"], "unexpected active edit")
                if not selected:
                    require(read(doc, "SelectionManager").GetSelectedObjectCount2(-1) == 0, "clear selection first")
                if selected or not result["may_have_changed"]:
                    require(_integer(doc, "GetUpdateStamp") == scope[-1], "stale pitch request")

        check()
        _health(doc)
        indexed, relations, transform = _snapshot(app, doc, feature, scope)
        frame = pitch_frames(indexed.values(), from_xy=(values["pitch_x_mm"], values["pitch_y_mm"]),
                             to_xy=None)[0]
        require(min(frame[0]) > TOL, "expected a positive quadrant grid")
        keys = []
        for xy in frame:
            key, = [k for k, row in indexed.items() if row["geometry"].get("complete_circle")
                    and math.dist(center(row["geometry"]), xy) <= TOL]
            keys.append(key)
        require(indexed[keys[0]]["references"]["center"] == values["anchor_id"], "stale or wrong anchor")
        ids = [indexed[k]["references"]["segment"] for k in keys]
        diameter = 2 * indexed[keys[0]]["geometry"]["radius_mm"]
        name = verify_graph(relations, ids, diameter, config)
        display = read(feature, "GetFirstDisplayDimension")
        require(_driver(app, doc, feature, display, diameter, config)[1] == name
                and feature.GetNextDisplayDimension(display) is None, "expected only the diameter driver")
        points = _add_grid(app, doc, feature, sketch, indexed, keys, config, check, result)
        require(not result["cleanup_errors"], "incomplete cleanup")
        check()
        require(native_call("dimension-pitch", "EditRebuild3", lambda: read(doc, "EditRebuild3")) is True,
                "grid rebuild failed")
        check()
        _health(doc)
        stamp = _integer(doc, "GetUpdateStamp")
        require(stamp != scope[-1], "missing update stamp")
        final = {}
        raw = inspect_sketch_windows(app=app, document=doc, sketch_feature=feature, max_segments=256,
                                     reference_scope=(*scope[:-1], stamp), native_index=final)
        require(raw["ok"] and raw["model_to_sketch_transform"] == transform and indexed.keys() == final.keys()
                and all(row["geometry"] == final[k]["geometry"] for k, row in indexed.items()),
                "geometry changed while adding grid")
        names, _, now = _bindings(app, doc, feature, read(feature, "GetSpecificFeature2"), final, keys, config)
        check()
        require(points == now and names["diameter"] == name and _integer(doc, "GetUpdateStamp") == stamp,
                "grid identity changed")
        result.update(ok=True, centers_mm=[center(final[k]["geometry"]) for k in keys],
                      diameter_mm=diameter, configuration=config, drivers=[names["width"], names["height"]])
    except Exception as exc:
        result["error"] = _error(exc)
    return result
