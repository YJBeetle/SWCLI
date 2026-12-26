"""D9 context and visible model correspondence on the owning STA.

Visibility requires a unique bidirectional model/view correspondence.
Public preflight stays passive. The internal trial requires a dedicated caller.
"""
from math import isfinite
from pathlib import Path

from .drawing_geometry import require
from .windows import _dispatch
from .native_trace import native_call
from .windows_drawings import _get, _observe, _source
from .windows_drawing_sheets import _check_navigation, _names
from .windows_drawing_view import obstacles
from .windows_edge_observation import observe_part_edges_with_handles
from .windows_entity_references import resolve_verified_reference
from .windows_feature_inspection import _same


def _integer(value, expected, label):
    require(type(value) is int and value == expected, "unexpected " + label)


def _numbers(raw, length):
    require(isinstance(raw, (list, tuple)) and len(raw) == length
            and all(type(x) in (int, float) and isfinite(x) for x in raw), "unknown numeric native array")
    return list(raw)


def context(app, drawing, part, p, stamp):
    require(_get(app, "Visible") is False and _get(app, "RevisionNumber") == "33.5.0",
            "D9 context requires an owned hidden 33.5.0 host; this is not G0 calibration")
    _integer(_get(app, "GetDocumentCount"), 2, "open document count")
    require(_same(app, _get(app, "ActiveDoc"), drawing), "drawing must already be active")
    _integer(_get(drawing, "GetType"), 3, "drawing type")
    _integer(_get(drawing, "GetUpdateStamp"), stamp, "drawing update stamp")
    _integer(_get(_get(drawing, "Extension"), "NeedsRebuild2"), 0, "drawing rebuild state")
    require(_get(drawing, "GetSaveFlag") is False and _get(drawing, "IsOpenedViewOnly") is False
            and _get(drawing, "IsDetailingMode") is False, "drawing must be clean and resolved")
    readonly = _get(drawing, "IsOpenedReadOnly")
    require(type(readonly) is bool, "unknown drawing read-only state")
    path = _get(drawing, "GetPathName")
    require(type(path) is str and Path(path).suffix.lower() == ".slddrw", "saved drawing required")
    _check_navigation(app, drawing)
    active = _get(_get(drawing, "SketchManager"), "ActiveSketch")
    if active is not None:
        pseudo = _get(drawing, "GetFirstView")
        _integer(_get(pseudo, "Type"), 1, "sheet pseudo-view")
        own = _get(pseudo, "GetSketch")
        template = _get(_get(drawing, "GetCurrentSheet"), "GetTemplateSketch")
        require(own is not None and _same(app, active, own) and _same(app, own, active),
                "drawing sketch edit in progress")
        require(template is None or (not _same(app, active, template) and not _same(app, template, active)),
                "template sketch edit in progress")
    source = _source(part)
    _integer(source["type"], 1, "source part type")
    _integer(source["update_stamp"], p["source_update_stamp"], "source update stamp")
    _integer(source["needs_rebuild"], 0, "source rebuild state")
    require(source["modified"] is False and source["configuration"] == p["configuration"]
            and _get(part, "IsOpenedReadOnly") is True and _get(part, "IsOpenedViewOnly") is False
            and _get(_get(part, "SketchManager"), "ActiveSketch") is None, "source state/configuration differs")
    _integer(_get(part, "GetConfigurationCount"), 1, "source configuration count")
    require(type(source["path"]) is str and Path(source["path"]).suffix.lower() == ".sldprt", "saved source required")
    # Do not clear or borrow the source's selection either.
    manager = _get(part, "SelectionManager")
    _integer(native_call("drawing-dimension-preflight", "GetSelectedObjectCount2",
                         lambda: manager.GetSelectedObjectCount2(-1)), 0, "source selection")
    sheet = _get(drawing, "GetCurrentSheet")
    require(_names(drawing) == (p["sheet"],) and _get(sheet, "GetName") == p["sheet"], "sheet identity differs")
    frame = {}
    handles = _observe(drawing, frame)
    require(len(handles) == 1, "D9 requires one independent model view")
    view, = handles
    row, = frame["views"]
    require(row["name"] == p["view"] and row["configuration"] == p["configuration"]
            and Path(row["path"]).resolve() == Path(source["path"]).resolve()
            and _same(app, _get(view, "ReferencedDocument"), part), "view source/configuration/identity differs")
    _integer(_get(view, "Type"), 7, "view type")
    require(_get(view, "GetBaseView") is None and _get(view, "PositionLocked") is False
            and _get(view, "IsLightweight") is False and _get(view, "IsModelLoaded") is True,
            "unsupported dependent/locked/unresolved view")
    _integer(_get(view, "GetAlignment"), 0, "view alignment")
    _integer(native_call("drawing-dimension-preflight", "GetDependentViewCount",
                         lambda: view.GetDependentViewCount(True, 0)), 0, "view dependency count")
    require(_get(view, "UseParentScale") is False and type(_get(view, "UseSheetScale")) is bool,
            "unknown view scale inheritance")
    raw = _numbers(row["transform"], 16)
    require(raw[:9] == [1., 0., 0., 0., 1., 0., 0., 0., 1.], "only unrotated front orientation is a candidate")
    properties = frame["sheet"]["properties"]
    require(properties[5:7] == [.297, .210] and all(x > 0 for x in properties[2:4] + row["scale"]),
            "D9 requires landscape A4 and positive scales")
    require(all(type(x) in (int, float) and isfinite(x) for x in properties + row["scale"]), "unknown sheet numbers")
    obstacles(drawing, sheet, handles)  # Notes, sheet dimensions and existing annotations are not substitutes.
    return dict(path=path, read_only=readonly, source=source, frame=frame), sheet, view


def target(app, part, registry, p, view):
    require(registry is not None, "source entity registry is unavailable")
    bound = registry.resolve(p["entity_id"], kind="edge", configuration=p["configuration"],
                             update_stamp=p["source_update_stamp"])
    observed, bindings = observe_part_edges_with_handles(app, part)
    require(observed.get("ok") is True, "complete source edge observation failed: " + str(observed.get("error", {})))
    state = observed["observation"]["after"]
    require(state["configuration"] == p["configuration"] and type(state["update_stamp"]) is int
            and state["update_stamp"] == p["source_update_stamp"] and state["modified"] is False
            and state["editing"] is False and observed["observation"]["unchanged"] is True,
            "source changed during edge observation")
    # Existing source-local short handle + old persist reference + full fresh
    # membership. Never find an equal-length or similarly positioned replacement.
    resolved = resolve_verified_reference(_get(part, "Extension"), bound.binding.reference)

    def pair(left, right):
        require(left is not None and right is not None, "missing edge or body")
        same = _same(app, left, right)
        require(same == _same(app, right, left), "asymmetric model identity")
        return same

    require(pair(resolved, bound.binding.edge), "old target persistent identity changed")
    matches = [i for i, b in enumerate(bindings) if pair(bound.binding.edge, b.edge)
               and pair(bound.binding.body, b.body)]
    require(len(matches) == 1, "target is absent or ambiguous in complete source topology")
    edge = observed["edges"][matches[0]]
    require(edge["kind"] == "edge" and edge["curve_kind"] == "line", "D9 target must be a model line edge")
    _visible_model_edge(app, part, view, bound.binding.edge)
    data = edge["parameter_data"]
    require(data["coordinate_system"] == "part-model" and data["interpretation"] == "native-edge-parameter-data"
            and data["curve_and_edge_same_direction"] is True, "unverified edge parameter direction")
    a, b = [_numbers(data[field], 3) for field in ("start_point_mm", "end_point_mm")]
    points = [[x / 1000 for x in point] for point in (a, b)]
    a, b = points
    require(abs(b[0]-a[0]) > 1e-8 and all(abs(a[i]-b[i]) <= 1e-8 for i in (1, 2)),
            "D9 requires a nonzero model-X line; drawing projection is not yet verified")
    return points


def _visible_model_edge(app, part, view, edge):
    """Prove a unique visible counterpart and the reverse model mapping."""
    def paired(left, right):
        require(left is not None and right is not None, "missing edge or owner")
        forward = _same(app, left, right)
        require(forward == _same(app, right, left), "asymmetric drawing identity")
        return forward

    def wrapped(value):
        require(value is not None, "null visible entity")
        return _dispatch(value)

    components = _get(view, "GetVisibleComponents")
    require(isinstance(components, (list, tuple)) and len(components) == 1, "ambiguous visible component")
    component = wrapped(components[0])
    require(paired(_get(component, "GetModelDoc2"), part), "wrong visible model")
    visible = native_call("drawing-dimension-preflight", "GetVisibleEntities2",
                          lambda: view.GetVisibleEntities2(component, 1))
    require(isinstance(visible, (list, tuple)) and len(visible) > 0, "no visible edges")
    mapped = native_call("drawing-dimension-preflight", "GetCorrespondingEntity",
                         lambda: view.GetCorrespondingEntity(edge))
    require(mapped is not None, "target has no corresponding view edge")
    mapped = wrapped(mapped)
    require(sum(paired(wrapped(item), mapped) for item in visible) == 1,
            "target has no unique visible edge")
    extension = _get(part, "Extension")
    reverse = wrapped(native_call("drawing-dimension-preflight", "GetCorrespondingEntity2",
                                  lambda: extension.GetCorrespondingEntity2(mapped)))
    require(paired(reverse, edge), "reverse mapping differs from original model edge")
    return mapped


def projection_context(app, view, points):
    """Observe transformed endpoints, including native Z, without selecting the edge."""
    from .windows_dimensions import _variant
    from .windows_rectangle_dimensions import _prompt

    stage = "drawing-dimension-preflight"
    enabled = native_call(stage, "GetUserPreferenceToggle.swInputDimValOnCreate", lambda: _prompt(app))
    transform = _get(view, "ModelToViewTransform")
    utility = _get(app, "GetMathUtility")
    utility._FlagAsMethod("CreatePoint")
    projected = []
    for xyz in points:
        array = _variant("double-array", tuple(xyz))
        point = native_call(stage, "CreatePoint", lambda: utility.CreatePoint(array))
        require(point is not None, "missing model point")
        mapped = native_call(stage, "MultiplyTransform", lambda: point.MultiplyTransform(transform))
        require(mapped is not None, "missing transformed point")
        values = _get(mapped, "ArrayData")
        require(isinstance(values, (list, tuple)) and len(values) == 3 and
                all(type(v) in (float, int) and isfinite(v) for v in values), "invalid view point")
        projected.append(list(values))
    return projected, enabled


def _trial_horizontal_dimension(app, drawing, part, view, edge, receipt, *, insertion, length, recheck=None):
    """One unsaved dimension on the verified visible model edge. Caller owns prompt restoration."""
    from .windows_rectangle_dimensions import _prompt

    require(type(receipt) is dict and not receipt, "fresh trial receipt required")
    receipt.update(attempted=False, creation_returned=False, may_have_changed=False)

    def match(left, right):
        require(left is not None and right is not None and _same(app, left, right)
                and _same(app, right, left), "dimension attachment identity mismatch")

    def ready():
        require(_prompt(app) is False and _get(app, "Visible") is False
                and _get(app, "RevisionNumber") == "33.5.0"
                and _get(drawing, "IsOpenedReadOnly") is False, "unexpected prompt or host")
        _integer(_get(app, "GetDocumentCount"), 2, "document count")
        match(_get(app, "ActiveDoc"), drawing)
        match(_get(view, "ReferencedDocument"), part)

    ready()
    mapped = _visible_model_edge(app, part, view, edge)
    manager = _get(drawing, "SelectionManager")
    _integer(manager.GetSelectedObjectCount2(-1), 0, "initial selection")
    try:
        require(view.SelectEntity(edge, False) is True, "drawing edge selection failed")
        _integer(manager.GetSelectedObjectCount2(-1), 1, "selection count")
        _integer(manager.GetSelectedObjectType3(1, -1), 1, "selection kind")
        match(_dispatch(manager.GetSelectedObjectsDrawingView2(1, -1)), view)
        selected = _dispatch(manager.GetSelectedObject6(1, -1))
        match(selected, mapped)
        extension = _get(part, "Extension")
        match(_dispatch(extension.GetCorrespondingEntity2(selected)), edge)
        ready()
        if recheck is not None:
            recheck()
        ready()
        _integer(manager.GetSelectedObjectCount2(-1), 1, "final selection count")
        match(_dispatch(manager.GetSelectedObjectsDrawingView2(1, -1)), view)
        match(_dispatch(manager.GetSelectedObject6(1, -1)), mapped)
        receipt.update(attempted=True, may_have_changed=True)
        raw = native_call("drawing-dimension-create", "AddHorizontalDimension2",
                          lambda: drawing.AddHorizontalDimension2(*insertion))
        receipt["creation_returned"] = raw is not None
        require(raw is not None, "missing display dimension")
        display = _dispatch(raw)
        value = _get(_dispatch(display.GetDimension2(0)), "SystemValue")
        require(type(value) is float and abs(value - length) < 1e-9
                and _get(display, "GetOverride") is False, "dimension value or override differs")
        annotation = _dispatch(_get(display, "GetAnnotation"))
        attached = _get(annotation, "GetAttachedEntities3")
        require(isinstance(attached, (list, tuple)) and len(attached) == 1, "ambiguous attachment")
        entity = _dispatch(attached[0])
        match(entity, mapped)
        match(entity, _visible_model_edge(app, part, view, edge))
        match(_dispatch(extension.GetCorrespondingEntity2(entity)), edge)
        origin = _numbers(_get(annotation, "GetPosition"), 3)
        receipt.update(value_m=value, attached=True, annotation_origin_m=origin)
        return display
    finally:
        import sys
        primary = sys.exc_info()[1]
        try:
            match(_get(app, "ActiveDoc"), drawing)
            drawing.ClearSelection2(True)
            _integer(manager.GetSelectedObjectCount2(-1), 0, "final selection")
        except Exception as error:
            receipt["cleanup_error"] = str(error)
            receipt["may_have_changed"] = True
            if primary is None:
                raise


def write_dimension(app, drawing, part, view, edge, prompt, recheck, result, *, insertion, length):
    """Caller owns a hidden worker. Never leave the global input prompt suppressed."""
    import sys
    from ..host_processes import solidworks_process_ids
    from .windows_rectangle_dimensions import _prompt, _INPUT_VALUE_ON_CREATE

    pid = _get(app, "GetProcessID")
    require(type(pid) is int and pid > 0 and solidworks_process_ids() == [pid], "exclusive SOLIDWORKS required")
    require(_prompt(app) is prompt, "dimension prompt changed")
    recheck()
    receipt = {}
    try:
        if prompt:
            app.SetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE, False)
        _trial_horizontal_dimension(app, drawing, part, view, edge, receipt,
                                    insertion=insertion, length=length, recheck=recheck)
    finally:
        primary = sys.exc_info()[1]
        result["mutation"].update(attempted=receipt.get("attempted", False),
                                  may_have_changed=receipt.get("may_have_changed", False),
                                  native_succeeded=receipt.get("creation_returned", False))
        if "cleanup_error" in receipt:
            result["cleanup_errors"].append("selection: " + receipt["cleanup_error"])
        try:
            if prompt:
                app.SetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE, True)
            restored = _prompt(app)
            require(restored is prompt, "dimension prompt not restored")
        except Exception as exc:
            result["cleanup_errors"].append("restore-prompt: " + str(exc))
            result["mutation"]["may_have_changed"] = True
            if primary is None:
                raise
    return receipt["value_m"], receipt["annotation_origin_m"], restored
