"""Read native disk/annulus boundaries before creating a face-supported circle."""
import math

from .windows import _com_value
from .windows_entity_observation import _geometry, _identical
from .windows_three_hole_topology import edge_shape


def _members(owner, collection, count, limit):
    size = _com_value(owner, count)
    if type(size) is not int or not 1 <= size <= limit:
        raise ValueError("unsupported face-circle topology")
    items = _com_value(owner, collection)
    if not isinstance(items, (list, tuple)) or len(items) != size or any(x is None for x in items):
        raise ValueError("incomplete face-circle topology")
    return items


def circular_support(app, face):
    """Observe one full edge per loop, checking face membership and trimmed length."""
    surface = _geometry(face)
    if surface["surface_kind"] != "plane":
        raise ValueError("expected a planar support face")
    loops = _members(face, "GetLoops", "GetLoopCount", 2)
    remaining = list(_members(face, "GetEdges", "GetEdgeCount", 2))
    observed = []
    for loop in loops:
        edge, = _members(loop, "GetEdges", "GetEdgeCount", 1)
        matches = [i for i, candidate in enumerate(remaining)
                   if _identical(app, candidate, edge) and _identical(app, edge, candidate)]
        if len(matches) != 1:
            raise ValueError("loop edge does not bind a unique face edge")
        remaining.pop(matches[0])
        row = edge_shape(edge)
        if row["curve_kind"] != "circle":
            raise ValueError("expected circular boundary")
        radius = row["curve_geometry"]["circle"]["radius_mm"]
        data = row["parameter_data"]
        if (not math.isclose(data["u_max_native"] - data["u_min_native"], math.tau,
                             rel_tol=0, abs_tol=1e-9)
                or not math.isclose(row["length_mm"], math.tau*radius, rel_tol=0, abs_tol=1e-6)
                or math.dist(data["start_point_mm"], data["end_point_mm"]) > 1e-6):
            raise ValueError("expected a complete circular boundary")
        observed.append(dict(outer=_com_value(loop, "IsOuter"), edge=row, full_circle_verified=True))
    if remaining:
        raise ValueError("unaccounted face edge")
    return dict(surface=surface["surface_geometry"], loops=observed)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _support_matches(app, sketch, face):
    import pythoncom
    from win32com.client import VARIANT
    from win32com.client.dynamic import DumbDispatch

    kind = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, -1)
    native = DumbDispatch(sketch)
    native._FlagAsMethod("GetReferenceEntity")
    reference = native.GetReferenceEntity(kind)
    _require(kind.value == 2 and _identical(app, reference, face) and _identical(app, face, reference),
             "sketch support differs from the requested face")


def create_circle(app, document, binding, values, stamp, check_target, result):
    from ..face_circle import check_boundary, prepare_face_circle
    from .windows_simple_holes import _guard
    from .windows_simple_hole_geometry import single_body
    from .windows_sketches import _circle_verification, _create_circle_without_inference, _sketch_feature

    before = _guard(app, document, write=True)
    _require(before["update_stamp"] == stamp, "stale face")
    face = binding.face
    _require(_identical(app, binding.body, single_body(document))
             and _identical(app, _com_value(face, "GetBody"), binding.body), "face body changed")
    support = circular_support(app, face)
    geometry = dict(**support, center_mm=values["center_mm"], radius_mm=values["radius_mm"])
    center, radius, normal = check_boundary(**geometry)
    # A point on the requested circumference lies strictly inside the material
    # band even when the center lies inside a bore.
    axis = min(range(3), key=lambda i: abs(normal[i]))
    tangent = [int(i == axis) - normal[i]*normal[axis] for i in range(3)]
    point = [(x + radius*t/math.hypot(*tangent))/1000 for x, t in zip(center, tangent)]
    selection = _com_value(document, "SelectionManager")
    manager = _com_value(document, "SketchManager")
    data = _com_value(selection, "CreateSelectData")
    data.Mark = 0
    data.X, data.Y, data.Z = point
    check_target(stamp)
    _require(_guard(app, document, write=True) == before, "state changed before selection")
    entered = feature = None
    errors = result["cleanup_errors"]
    mutation = result["mutation"]
    try:
        _require(face.Select4(False, data) is True and selection.GetSelectedObjectCount2(-1) == 1
                 and selection.GetSelectedObjectType3(1, -1) == 2 and selection.GetSelectedObjectMark(1) == 0
                 and _identical(app, selection.GetSelectedObject6(1, -1), face), "face selection failed")
        check_target(stamp)
        _require(_guard(app, document, write=True, selected=1) == before, "state changed before sketch")
        mutation.update(attempted=True, may_have_changed=True)
        manager.InsertSketch(True)
        entered = _com_value(manager, "ActiveSketch")
        _require(entered is not None, "sketch entry failed")
        feature = _sketch_feature(app, document, entered)
        _require(feature is not None, "cannot identify new sketch")
        _support_matches(app, entered, face)
        transform = _com_value(entered, "ModelToSketchTransform")
        plan = prepare_face_circle(**geometry, model_to_sketch=_com_value(transform, "ArrayData"),
                                   sketch_to_model=_com_value(_com_value(transform, "Inverse"), "ArrayData"))
        x, y, _ = plan["center_sketch_m"]
        check_target(None)
        _require(_identical(app, entered, _com_value(manager, "ActiveSketch")), "active sketch changed")
        warnings = []
        try:
            segment = _create_circle_without_inference(manager, x, y, plan["radius_m"], warnings)
        finally:
            errors.extend(str(warning) for warning in warnings)
        _require(segment is not None, "circle creation failed")
    finally:
        if entered is not None:
            try:
                _require(_identical(app, document, _com_value(app, "ActiveDoc"))
                         and _identical(app, entered, _com_value(manager, "ActiveSketch")), "edit ownership changed")
                manager.InsertSketch(True)
                _require(_com_value(manager, "ActiveSketch") is None, "sketch still active")
            except Exception as exc:
                errors.append("exit sketch: " + str(exc))
        try:
            _require(_identical(app, document, _com_value(app, "ActiveDoc")), "document changed")
            if selection.GetSelectedObjectCount2(-1):
                _require(selection.GetSelectedObjectCount2(-1) == 1
                         and selection.GetSelectedObjectMark(1) == 0, "unexpected selection count or mark")
                kind = selection.GetSelectedObjectType3(1, -1)
                selected = selection.GetSelectedObject6(1, -1)
                expected = feature if kind == 9 else face if kind == 2 else None
                _require(expected is not None and _identical(app, selected, expected)
                         and _identical(app, expected, selected), f"unowned selection type {kind}")
                document.ClearSelection2(True)
            _require(selection.GetSelectedObjectCount2(-1) == 0, "selection not cleared")
            if not mutation["attempted"]:
                _require(_guard(app, document, write=True) == before, "state changed during selection")
        except Exception as exc:
            errors.append("selection cleanup: " + str(exc))
        if errors:
            mutation["may_have_changed"] = True
    _require(not errors, "failed to restore sketch or selection state")
    check_target(None)
    saved_sketch = _com_value(feature, "GetSpecificFeature2")
    _require(_identical(app, saved_sketch, entered), "sketch identity changed")
    _support_matches(app, saved_sketch, face)
    verified = _circle_verification(saved_sketch, radius, x*1000, y*1000)
    _require(verified["passed"] and verified["segment_count"] == 1, "circle readback differs")
    after = _guard(app, document, write=True)
    _require(after["configuration"] == before["configuration"] and after["modified"]
             and after["update_stamp"] != stamp, "unexpected document state after circle creation")
    return feature, list(plan["center_sketch_mm"]), after["update_stamp"]
