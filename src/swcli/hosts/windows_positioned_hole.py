"""Verified stock, cut and document-local bindings around native circle dimensions."""

from __future__ import annotations

from ..circle_position import CREATE, DISCOVER, MOVE, verify_geometry
from .windows import _com_value
from .windows_circle_positions import (
    _check, _circle, _guard, create_circle_position_dimensions, inspect_reopened_circle,
    move_circle_axis,
)
from .windows_dimension_discovery import _profile
from .windows_dimensions import _boolean, _failure, _integer, _same
from .windows_feature_depth_profiles import _body, _owned_profile, _profile as stock_profile, _profile_transform
from .windows_feature_inspection import _types
from .windows_measurements import measure_part_windows
from .windows_sketches import _features

_FRONT = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1)


def require_position_host(app, *, owned, visible):
    if not owned or visible or _com_value(app, "Visible") is not False:
        raise RuntimeError("circle position requires a daemon-owned hidden instance")
    if _com_value(app, "RevisionNumber") != "33.5.0":
        raise RuntimeError("circle position requires SOLIDWORKS 2025 SP5")


def _front(frame):
    _check(all(abs(value - target) < 1e-9 for value, target in zip(frame, _FRONT)),
           "expected the front plane at the part origin")


def _plate(app, document, feature, geometry, *, cut):
    _body(document)
    features = [(item, _types(item)[1]) for item in _features(document)]
    bosses = [item for item, kind in features if kind in ("Extrusion", "Boss", "BaseBody")]
    cuts = [item for item, kind in features if kind == "Cut"]
    _check(len(bosses) == 1 and len(cuts) == int(cut), "expected one boss and the requested cut state")
    stock = stock_profile(app, document, bosses[0])
    _front(stock["model_to_sketch_transform"])
    shape = stock["geometry"]
    _check(shape["kind"] == "rectangle" and abs(shape["width_mm"] - 40) <= 1e-6
           and abs(shape["height_mm"] - 30) <= 1e-6
           and all(abs(v) <= 1e-6 for v in shape["center_mm"].values()),
           "expected a centered 40×30 mm rectangle")
    if cut:
        profile, _, _ = _owned_profile(app, document, cuts[0])
        _check(_same(app, feature, profile), "cut belongs to another sketch")
        data = _com_value(cuts[0], "GetDefinition")
        end = data.GetEndCondition(True)
        _check(type(end) is int and end == 1 and _boolean(data, "ReverseDirection")
               and _integer(data, "FromType") == 0 and data.GetDraftWhileExtruding(True) is False
               and not any(_boolean(data, key) for key in ("BothDirections", "IsThinFeature", "FeatureScope")),
               "expected the single forward through-all cut")
    measured = measure_part_windows(document=document)
    _check(measured["ok"], "solid measurement failed")
    verify_geometry(geometry, measured["metrics"], cut=cut)
    return measured["metrics"]


def position_hole(*, app, document, feature, action, expected_stamp, diameter=None,
                  binding=None, axis=None, value_mm=None):
    """Return a binding only after successful creation, never on rediscovery."""
    result = {"ok": False, "action": action}
    new_binding = None
    read = action == DISCOVER
    try:
        state = _guard(app, document, readonly=read)
        _check(state["update_stamp"] == expected_stamp, "stale circle request")
        if read:
            _check(bool(_com_value(document, "GetPathName")) and not _boolean(document, "GetSaveFlag"),
                   "expected a clean reopened part")
        _, sketch = _profile(app, document, feature)
        _front(_profile_transform(sketch))
        _, geometry = _circle(sketch)
        metrics = _plate(app, document, feature, geometry, cut=action != CREATE)
        _check(_guard(app, document, readonly=read) == state, "state changed during plate checks")
        kwargs = dict(app=app, document=document, sketch_feature=feature)
        if action == CREATE:
            _check(binding is None, "position dimensions already registered")
            native, handles = create_circle_position_dimensions(**kwargs, diameter=diameter)
            if native["ok"]:
                new_binding = (state["configuration"], handles)
        elif action == MOVE:
            _check(binding is not None, "no live circle position binding from this sketch")
            result.update(axis=axis, value_mm=value_mm)
            native = move_circle_axis(**kwargs, handles=binding[1], axis=axis, value_mm=value_mm,
                                      expected_stamp=expected_stamp, expected_configuration=binding[0])
        else:
            _check(read, "unknown circle operation")
            native = inspect_reopened_circle(**kwargs)
        for key in ("created", "cleanup_errors", "modification_may_have_happened", "native_status",
                    "rebuilt", "needs_rebuild", "diagnostics", "error"):
            if key in native:
                result[key] = native[key]
        if not native["ok"]:
            return result, None
        frame = native if read else native["after"]
        if read:
            _check(frame["state"] == state and not _boolean(document, "GetSaveFlag"),
                   "read-only observation changed the part")
        else:
            result["before_mm"] = native["before"]["geometry_mm"]
            metrics = _plate(app, document, feature, frame["geometry_mm"], cut=action == MOVE)
        _check(_guard(app, document, readonly=read) == frame["state"], "state changed after verification")
        result.update(ok=True, dimensions=frame["dimensions"], geometry_mm=frame["geometry_mm"],
                      metrics=metrics, configuration=frame["state"]["configuration"],
                      update_stamp=frame["state"]["update_stamp"])
        return result, new_binding
    except Exception as exc:
        return _failure(result, exc), None
