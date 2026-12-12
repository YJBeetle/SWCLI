"""Private positive-quadrant hole-position experiment on one owned STA.

Only the generated, unsaved front-plane fixture may be edited. The caller
retains the native handles from creation through both edits. Fresh discovery
after read-only reopen confers no edit authority. No public operation is wired.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Tuple

from .native_trace import native_call
from .windows import _com_value
from .windows_dimension_discovery import _profile, _state
from .windows_dimensions import (
    _CURRENT_CONFIGURATION, _DRIVING, _INPUT_VALUE_ON_CREATE, _TOLERANCE_MM,
    _DimensionError, _annotation_location, _boolean, _circle_geometry, _configuration,
    _descriptor, _equation_control, _failure, _integer, _millimeters, _positive_length,
    _require_writable, _same, _same_dimension, _variant,
)
from .windows_documents import _diagnose_features
from .windows_feature_inspection import _types
from .windows_rectangle_center import _key
from .windows_rectangle_dimensions import _prompt
from .windows_sketch_inspection import _list_features

_TYPES = {6: "diameter", 11: "center_x", 12: "center_y"}


def _check(condition, message):
    if not condition:
        raise _DimensionError("DimensionVerificationFailed", message)


def _offset(value):
    # Native linear dimensions encode an unsigned length. Do not infer a
    # quadrant change from a sign, or try to drive a zero-length dimension.
    if not (_positive_length(value) and value > 2 * _TOLERANCE_MM
            and math.ulp(value) <= _TOLERANCE_MM):
        raise _DimensionError("InvalidArgument", "expected a resolvable positive offset in mm")


def _matches(actual, expected):
    return math.isclose(actual, expected, rel_tol=0, abs_tol=_TOLERANCE_MM)


def _guard(app, document, *, readonly):
    _check(_integer(document, "GetType") == 1
           and _integer(app, "GetDocumentCount") == 1
           and _same(app, document, _com_value(app, "ActiveDoc")),
           "expected exactly one active owned part")
    _check(_boolean(document, "IsOpenedReadOnly") is readonly
           and not _boolean(document, "IsOpenedViewOnly"), "wrong part access mode")
    if not readonly:
        _check(_com_value(document, "GetPathName") == "", "refusing edits on a saved model")
    count = _com_value(document, "SelectionManager").GetSelectedObjectCount2(-1)
    _check(type(count) is int and count == 0, "selection is not empty")
    state, edit = _state(document)
    _check(edit is None, "unexpected sketch edit")
    names = _com_value(document, "GetConfigurationNames")
    _check(_integer(document, "GetConfigurationCount") == 1
           and isinstance(names, (tuple, list)) and tuple(names) == (state["configuration"],),
           "expected a single matching configuration")
    return state


def _circle(sketch):
    arc, radius, x, y, _ = _circle_geometry(sketch)
    _offset(x)
    _offset(y)
    _offset(2 * radius)
    return arc, {"diameter": 2 * radius, "center_x": x, "center_y": y}


def _length(app, document, feature, display, role, configuration, readonly):
    _check(_TYPES.get(_integer(display, "Type2")) == role, "unexpected display direction")
    dimension = display.GetDimension2(0)
    owner = _com_value(dimension, "GetFeatureOwner") if dimension is not None else None
    _check(owner is not None and _integer(dimension, "GetType") == 0
           and _same(app, owner, feature),
           "length parameter is missing or belongs to another profile")
    facts = _descriptor(document, dimension, kind=role)
    _check(facts["configuration"] == configuration and facts["driven_state"] == _DRIVING,
           "configuration drift or non-driving parameter")
    equation = _equation_control(document, facts["native_name"])
    design = _boolean(dimension, "IsDesignTableDimension")
    if readonly:
        _check(not equation["controlled"] and not design, "unexpected external control")
    else:
        _require_writable(facts, equation, design)
    return facts, dimension


def _snapshot(app, document, feature, *, readonly, bound=None, diameter_only=False):
    """Bound the complete chain by the expected count, independent of order."""
    state = _guard(app, document, readonly=readonly)
    feature, sketch = _profile(app, document, feature)
    _, geometry = _circle(sketch)
    roles = {"diameter"} if diameter_only else set(_TYPES.values())
    if bound is not None:
        _check(set(bound) == roles, "incomplete live dimension bindings")
    display = _com_value(feature, "GetFirstDisplayDimension")
    handles, dimensions = {}, {}
    for _ in range(len(roles)):
        _check(display is not None, "incomplete display chain")
        role = _TYPES.get(_integer(display, "Type2"))
        _check(role in roles and role not in handles, "duplicate or unexpected display")
        facts, handle = _length(app, document, feature, display, role,
                                state["configuration"], readonly)
        _check(not any(_same_dimension(app, handle, other) for other in handles.values()),
               "duplicate native dimension identity")
        if bound is not None:
            _check(_same_dimension(app, handle, bound[role]), "stale dimension binding")
        _check(_matches(facts["value"], geometry[role]), "parameter differs from circle geometry")
        handles[role], dimensions[role] = handle, facts
        display = feature.GetNextDisplayDimension(display)
    _check(display is None, "extra or cyclic display chain")
    _check(_guard(app, document, readonly=readonly) == state, "state changed during observation")
    return {"state": state, "geometry_mm": geometry, "dimensions": dimensions}, handles


def inspect_reopened_circle(*, app: Any, document: Any, sketch_feature: Any) -> Dict[str, Any]:
    result = {"ok": False}
    try:
        facts, _ = _snapshot(app, document, sketch_feature, readonly=True)
        result.update(facts, ok=True)
    except Exception as exc:
        _failure(result, exc)
    return result


def _origin(app, document):
    origins = [f for f in _list_features(app, document)
               if _com_value(f, "GetTypeName2") == "OriginProfileFeature"]
    _check(len(origins) == 1, "missing or ambiguous part origin")
    owner = _com_value(origins[0], "GetSpecificFeature2")
    points = _com_value(owner, "GetSketchPoints2")
    _check(isinstance(points, (tuple, list)) and len(points) == 1
           and all(_matches(_millimeters(points[0], a), 0) for a in "XYZ"),
           "expected a unique native origin point")
    return owner, points[0]


def _select_pair(app, document, origin, sketch, center):
    owner, point = origin
    document.ClearSelection2(True)
    selection = _com_value(document, "SelectionManager")
    for append, entity in ((False, point), (True, center)):
        _check(entity.Select4(append, _variant("dispatch", None)) is True,
               "failed to select exact origin and center")
    count = selection.GetSelectedObjectCount2(-1)
    _check(type(count) is int and count == 2, "unexpected point selection count")
    for index, (parent, entity) in enumerate(((owner, point), (sketch, center)), 1):
        selected = selection.GetSelectedObject6(index, -1)
        _check(_key(app, parent, selected) == _key(app, parent, entity),
               "selected point differs from the requested sketch-local identity")


def create_circle_position_dimensions(
    *, app: Any, document: Any, sketch_feature: Any, diameter: Any,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Dimension the existing positive offsets without changing the circle."""
    result = {"ok": False, "created": {}}
    handles = {"diameter": diameter}
    selected = entered = restore = False
    try:
        _check(diameter is not None, "missing live diameter")
        before, _ = _snapshot(app, document, sketch_feature, readonly=False,
                              bound=handles, diameter_only=True)
        result["before"] = before
        configuration = before["state"]["configuration"]
        feature, sketch = _profile(app, document, sketch_feature)
        _check(_com_value(feature, "GetOwnerFeature") is None, "profile already consumed")
        origin = _origin(app, document)
        manager = _com_value(document, "SketchManager")
        prompt = _prompt(app)
        _check(_guard(app, document, readonly=False) == before["state"], "stale creation state")
        selected = True
        _check(feature.Select2(False, 0) is True, "sketch selection failed")
        entered = True
        _com_value(document, "EditSketch")
        active = _com_value(manager, "ActiveSketch")
        _check(active is not None and _same(app, active, sketch), "wrong active sketch")
        restore = True
        app.SetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE, False)
        _check(not _prompt(app), "dimension prompt suppression failed")
        expected = before["geometry_mm"]
        x, y, d = expected["center_x"], expected["center_y"], expected["diameter"]
        for role, method, px, py in (
            ("center_x", "AddHorizontalDimension2", x / 2, y + d),
            ("center_y", "AddVerticalDimension2", x + d, y / 2),
        ):
            arc, actual = _circle(sketch)
            _check(all(_matches(actual[k], v) for k, v in expected.items()),
                   "circle moved before positioning")
            location = _annotation_location(app, sketch, px / 1000, py / 1000)
            _select_pair(app, document, origin, sketch, _com_value(arc, "GetCenterPoint2"))
            _check(_same(app, _com_value(manager, "ActiveSketch"), sketch)
                   and _configuration(document) == configuration and not _prompt(app),
                   "sketch, configuration or dialog state changed")
            result["modification_may_have_happened"] = True
            display = native_call("circle-position", method, lambda: getattr(document, method)(*location))
            _check(display is not None, "no display returned for " + role)
            facts, handle = _length(app, document, feature, display, role, configuration, False)
            _check(_matches(facts["value"], expected[role]) and
                   not any(_same_dimension(app, handle, h) for h in handles.values()),
                   "created parameter is aliased or has the wrong value")
            result["created"][role] = facts
            handles[role] = handle
    except Exception as exc:
        _failure(result, exc)
    finally:
        def cleanup(name, action):
            try:
                action()
            except Exception as exc:
                result.setdefault("cleanup_errors", []).append({"stage": name, "message": str(exc)})
                if "error" not in result:
                    _failure(result, exc)

        if entered:
            def close_edit():
                active = _com_value(manager, "ActiveSketch")
                if active is not None:
                    _check(_same(app, active, sketch), "refusing to exit an unrelated edit")
                    manager.InsertSketch(True)
                    _check(_com_value(manager, "ActiveSketch") is None, "edit remained active")
            cleanup("exit-sketch", close_edit)
        if selected:
            cleanup("clear-selection", lambda: document.ClearSelection2(True))
        if restore:
            def restore_prompt():
                app.SetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE, prompt)
                _check(_prompt(app) is prompt, "failed to restore the dimension prompt")
            cleanup("restore-prompt", restore_prompt)
    if "error" not in result:
        try:
            after, _ = _snapshot(app, document, feature, readonly=False, bound=handles)
            result["after"] = after
            _check(after["state"]["configuration"] == configuration and
                   all(_matches(after["geometry_mm"][k], v) for k, v in expected.items()),
                   "circle geometry or configuration changed on exit")
            result["ok"] = True
        except Exception as exc:
            _failure(result, exc)
    # Never grant an edit binding after partial mutation or cleanup failure.
    return result, handles if result["ok"] else {}


def move_circle_axis(
    *, app: Any, document: Any, sketch_feature: Any, handles: Dict[str, Any],
    axis: str, value_mm: float, expected_stamp: int, expected_configuration: str,
) -> Dict[str, Any]:
    """Edit one bound parameter once. Never retry, roll back or save on failure."""
    result = {"ok": False}
    try:
        _offset(value_mm)
        if (axis not in ("x", "y") or type(expected_stamp) is not int
                or not isinstance(expected_configuration, str) or not expected_configuration.strip()
                or not isinstance(handles, dict) or set(handles) != set(_TYPES.values())
                or any(handle is None for handle in handles.values())):
            raise _DimensionError("InvalidArgument", "expected x/y, stamp and configuration")
        role = "center_" + axis
        before, live = _snapshot(app, document, sketch_feature, readonly=False, bound=handles)
        result["before"] = before
        state = before["state"]
        _check(state["update_stamp"] == expected_stamp
               and state["configuration"] == expected_configuration, "stale edit request")
        owner = _com_value(sketch_feature, "GetOwnerFeature")
        _check(owner is not None and _types(owner)[1] == "Cut", "expected a consumed cut profile")
        _check(_integer(_com_value(document, "Extension"), "NeedsRebuild2") == 0,
               "profile requires rebuild before movement")
        expected = dict(before["geometry_mm"])
        _check(not _matches(expected[role], value_mm), "no change requested")
        expected[role] = value_mm
        # The private plate is 40 by 30, centered on the sketch origin.
        radius = expected["diameter"] / 2
        _check(expected["center_x"] + radius < 20 - _TOLERANCE_MM
               and expected["center_y"] + radius < 15 - _TOLERANCE_MM,
               "requested hole reaches the fixture boundary")
        new_value = value_mm / 1000
        empty = _variant("empty", None)
        _check(_guard(app, document, readonly=False) == state, "state changed before setter")
        result["modification_may_have_happened"] = True
        status = native_call(
            "circle-position", "SetSystemValue3." + axis,
            lambda: live[role].SetSystemValue3(new_value, _CURRENT_CONFIGURATION, empty),
        )
        result["native_status"] = status if type(status) in (int, bool) else None
        _check(type(status) is int and status == 0, "native setter failed")
        result["rebuilt"] = _boolean(document, "EditRebuild3")
        result["needs_rebuild"] = _integer(_com_value(document, "Extension"), "NeedsRebuild2")
        diagnostics = result["diagnostics"] = _diagnose_features(document, 500)
        _check(result["rebuilt"] and result["needs_rebuild"] == 0
               and diagnostics["healthy"] is True and diagnostics["truncated"] is False,
               "incomplete or failed rebuild")
        after, _ = _snapshot(app, document, sketch_feature, readonly=False, bound=handles)
        result["after"] = after
        _check(_same(app, owner, _com_value(sketch_feature, "GetOwnerFeature")),
               "profile ownership changed on rebuild")
        _check(after["state"]["configuration"] == expected_configuration and
               all(_matches(after["geometry_mm"][k], v) for k, v in expected.items()),
               "configuration, position or diameter differed after rebuild")
        result["ok"] = True
    except Exception as exc:
        _failure(result, exc)
    return result
