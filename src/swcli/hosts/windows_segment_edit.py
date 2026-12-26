"""Bounded native changes to a single free 2D sketch. No save or retry."""
import math

from ..segment_edit import LEDGER, OP, require, validate, validate_snapshot
from .native_trace import native_call
from .windows import _com_value as read, _dispatch, _error
from .windows_dimensions import _configuration, _variant
from .windows_document_detailing import _native_windows
from .windows_entity_observation import _sequence
from .windows_entity_references import _reference_bytes, resolve_verified_reference
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _integer
from .windows_link_selection import _both, _count, _selected, empty, selected_sketch
from .windows_linked_diameter import _health
from .windows_segment_references import signature
from .windows_sketch_inspection import _segment, inspect_sketch_windows
from .windows_sketch_rebuild import force_verified_edit
from .windows_sketch_references import SketchElementStale, _key
from .windows_sketches import _create_without_inference

TOL = 1e-6  # mm


def _call(member, f):
    return native_call(OP, member, f)


def _free(feature, sketch):
    require(read(sketch, "Is3D") is False and read(feature, "IsSuppressed") is False
            and read(feature, "IsFrozen") is False and read(feature, "GetOwnerFeature") is None
            and not _sequence(read(feature, "GetChildren"), "sketch children")
            and read(feature, "GetFirstDisplayDimension") is None,
            "only standalone unconsumed planar sketches without dimensions are editable")
    require(_integer(read(sketch, "GetConstrainedStatus"), "solver state") in (2, 3),
            "sketch constraint state is unresolved or over-defined")
    rm = read(sketch, "RelationManager")
    require(all(_integer(rm.GetRelationsCount(k), "relation count") == 0 for k in range(4))
            and not _sequence(rm.GetRelations(0), "sketch relations"),
            "constrained or dangling sketch geometry is not editable")


def _snapshot(app, doc, feature, scope):
    index = {}
    result = inspect_sketch_windows(app=app, document=doc, sketch_feature=feature,
                                     reference_scope=scope, native_index=index,
                                     max_segments=256, segment_references=True)
    require(result["ok"], result.get("error", {}).get("message", "sketch inspection failed"))
    validate_snapshot(result)
    return index, result


def _matches(row, values):
    shape = row["geometry"]
    mode = values["mode"]

    def xy(key):
        return (shape[key]["x"], shape[key]["y"])

    if mode == "add-circle":
        return (shape.get("complete_circle") and math.dist(xy("center_mm"), values["center_mm"]) <= TOL
                and abs(shape["radius_mm"]-values["radius_mm"]) <= TOL)
    if shape.get("complete_circle") or (mode == "add-line") != (shape["kind"] == "line"):
        return False
    start, end = values["start_mm"], values["end_mm"]
    for sign, a, b in ((1, start, end), (-1, end, start)):
        if math.dist(xy("start_mm"), a) > TOL or math.dist(xy("end_mm"), b) > TOL:
            continue
        if mode == "add-line":
            return abs(row["length_mm"]-math.dist(start, end)) <= TOL
        center = values["center_mm"]
        radius = math.dist(start, center)
        angles = [math.atan2(y-center[1], x-center[0]) for x, y in (start, end)]
        sweep = ((angles[1]-angles[0])*values["rotation"]) % math.tau
        return (math.dist(xy("center_mm"), center) <= TOL and abs(shape["radius_mm"]-radius) <= TOL
                and row["rotation"] == sign*values["rotation"] and abs(row["length_mm"]-radius*sweep) <= TOL)
    return False


def _target(app, doc, feature, scope, index, values):
    mode = values["mode"]
    if mode.startswith("add-"):
        require(len(index) < 256, "segment limit reached")
        require(not any(_matches(r, values) for r in index.values()), "duplicate sketch segment")
        return None
    token = values["segment_id"]
    matches = [k for k, row in index.items() if row["references"]["segment"] == token]
    if not matches:
        # Older closed-profile references include contour membership in their digest.
        closed = {}
        observed = inspect_sketch_windows(app=app, document=doc, sketch_feature=feature,
                                         reference_scope=scope, native_index=closed, max_segments=256)
        if observed["ok"] and closed.keys() == index.keys() and all(
                not row["construction"] and row["geometry"] == index[k]["geometry"] for k, row in closed.items()):
            matches = [k for k, row in closed.items() if row["references"]["segment"] == token]
    if len(matches) != 1:
        raise SketchElementStale("expected one current segment ID, not a point or contour")
    key, = matches
    if mode == "delete":
        require(len(index) > 1, "cannot delete the last sketch segment")
    else:
        require(index[key]["construction"] != values["construction"], "construction state already set")
    return key


def _canonical(app, ext, sketch, obj, key, row):
    """Segment wrappers may differ. Require resolved ownership, geometry and native point identities."""
    ref = _reference_bytes(_call("GetPersistReference3", lambda: ext.GetPersistReference3(obj)))
    confirmed = resolve_verified_reference(ext, ref)
    for candidate in (obj, confirmed):
        require(_key(app, sketch, candidate) == key
                and signature(_segment(candidate, 0, free=True)) == signature(row),
                "resolved segment or trim changed")
    for label, getter in (("start_mm", "GetStartPoint2"), ("end_mm", "GetEndPoint2"),
                          ("center_mm", "GetCenterPoint2")):
        if label in row["geometry"]:
            require(_both(app, read(obj, getter), read(confirmed, getter)), "resolved point identity changed")
    return ref, confirmed


def _live(app, ext, sketch, index, refs):
    segments = _sequence(read(sketch, "GetSketchSegments"), "live segments")
    require(len(segments) == len(index), "live segment count differs")
    live = {}
    for raw in segments:
        obj = _dispatch(raw)
        key = _key(app, sketch, obj)
        require(key in index and key not in live, "unbound or duplicate live segment")
        ref, canonical = _canonical(app, ext, sketch, obj, key, index[key])
        if key in refs:
            require(_both(app, canonical, resolve_verified_reference(ext, refs[key])),
                    "original segment identity changed")
        else:
            refs[key] = ref
        live[key] = canonical
    return live


def _create(manager, values, check, result):
    mode = values["mode"]

    def point(k):
        x, y = values[k]
        return (x/1000, y/1000, 0.0)

    if mode == "add-circle":
        name, args = "CreateCircleByRadius", (*point("center_mm"), values["radius_mm"]/1000)
    elif mode == "add-arc":
        name = "CreateArc"
        args = (*point("center_mm"), *point("start_mm"), *point("end_mm"), values["rotation"])
    else:
        name, args = "CreateLine", (*point("start_mm"), *point("end_mm"))

    def invoke():
        check()
        result["write_attempted"] = True
        return _call(name, lambda: getattr(manager, name)(*args))

    warnings = []
    try:
        obj = _create_without_inference(manager, invoke, warnings, native_method=name, shape="segment")
    finally:
        result["cleanup_errors"].extend("AddToDB: " + w["message"] for w in warnings)
    require(not warnings and obj is not None, "segment creation or direct mode restore failed")
    result["write_returned"] = True
    return obj


def _verify_change(before, after, target, changed, values):
    mode = values["mode"]
    others = set(before) - {target}
    require(set(after) == (others if mode == "delete" else others | {changed}), "unexpected topology change")
    for key in others:
        require(signature(before[key]) == signature(after[key]), "unrelated sketch segment changed")
    if mode != "delete":
        row = after[changed]
        require(row["construction"] is values.get("construction", False), "construction flag differs")
        if mode.startswith("add-"):
            require(changed not in before and _matches(row, values), "new segment geometry differs")
        else:
            require(target == changed and signature(dict(before[target], construction=values["construction"]))
                    == signature(row), "converted segment moved")
    return len(others)


def _deselect_segment(selection):
    import pythoncom
    from win32com.client import VARIANT

    return selection.DeSelect2(VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_I4, (1,)), 0)


def _release_selection(app, selection, ext, sketch, key, row, canonical, ready, stage):
    """A native call can select its own result. Never clear an unverified selection."""
    detail = {}
    try:
        ready(selected=True)
        for mark in (-1, 0):
            count = _integer(selection.GetSelectedObjectCount2(mark), "selection count")
            detail[f"count[{mark}]"] = count
        if detail["count[-1]"] == detail["count[0]"] == 0:
            return
        if detail["count[-1]"] == 1:
            detail["mark"] = _integer(selection.GetSelectedObjectMark(1), "selection mark")
            detail["type"] = _integer(selection.GetSelectedObjectType3(1, -1), "selection type")
        require(detail["count[-1]"] == detail["count[0]"] == 1
                and detail["mark"] == 0 and detail["type"] == 10, "expected only one unmarked segment")

        def verify(mark):
            selected = _selected(selection, 1, mark, 10)
            _, resolved = _canonical(app, ext, sketch, selected, key, row)
            require(_both(app, resolved, canonical), "selected object differs from edited segment")

        for mark in (-1, 0):
            verify(mark)
        ready(selected=True)
        _count(selection, 1)
        verify(0)
        status = _call(stage + ".DeSelect2", lambda: _deselect_segment(selection))
        detail["deselected"] = _integer(status, "deselect status")
        require(status in (-1, 1), "native deselection failed")
        ready()
    except Exception as exc:
        raise ValueError(f"{stage} selection {detail}: {exc}") from exc


def _change(app, doc, feature, sketch, index, target, values, refs, result, check):
    manager, selection, ext = (read(doc, name) for name in ("SketchManager", "SelectionManager", "Extension"))
    require(read(manager, "AddToDB") is False, "unexpected direct mode")
    entered = False
    mode = values["mode"]
    check()
    empty(selection)
    result.update(attempted=True, may_have_changed=True)
    try:
        require(feature.Select2(True, 0) is True, "sketch selection failed")
        check()
        selected_sketch(app, selection, feature)
        entered = True
        _call("EditSketch", lambda: read(doc, "EditSketch"))
        check(True)
        empty(selection)
        stamp = _integer(read(doc, "GetUpdateStamp"), "entered stamp")
        _free(feature, sketch)
        live = _live(app, ext, sketch, index, refs)

        def ready(selected=False):
            check(True)
            require(_integer(read(doc, "GetUpdateStamp"), "edit stamp") == stamp, "concurrent sketch change")
            if not selected:
                empty(selection)

        ready()
        changed = target
        if mode.startswith("add-"):
            obj = _create(manager, values, ready, result)
            stamp = _integer(read(doc, "GetUpdateStamp"), "creation stamp")
            changed = _key(app, sketch, obj)
            require(changed not in index, "new segment aliases an original")
            row = _segment(obj, 0, free=True)
            require(_matches(row, values), "returned segment differs")
            refs[changed], obj = _canonical(app, ext, sketch, obj, changed, row)
            _release_selection(app, selection, ext, sketch, changed, row, obj, ready, "after-create")
        else:
            obj = live[target]
            row = index[target]
        if mode == "delete":
            require(obj.Select4(True, _variant("dispatch", None)) is True, "segment selection failed")
            ready(selected=True)
            _count(selection, 1)
            for mark in (-1, 0):
                actual = _selected(selection, 1, mark, 10)
                _, resolved = _canonical(app, ext, sketch, actual, target, index[target])
                require(_both(app, resolved, obj), "wrong deletion target")
            ready(selected=True)
            _count(selection, 1)
            selected = _selected(selection, 1, 0, 10)
            _, resolved = _canonical(app, ext, sketch, selected, target, index[target])
            require(_both(app, resolved, obj), "deletion target changed")
            result["write_attempted"] = True
            require(_call("DeleteSelection2", lambda: ext.DeleteSelection2(0)) is True, "deletion unconfirmed")
            result["write_returned"] = True
        elif mode == "set-construction" or values.get("construction"):
            ready()
            require(_both(app, obj, resolve_verified_reference(ext, refs[changed])), "conversion target changed")
            result["write_attempted"] = True
            _call("ConstructionGeometry.set", lambda: setattr(obj, "ConstructionGeometry", values["construction"]))
            result["write_returned"] = True
            stamp = _integer(read(doc, "GetUpdateStamp"), "construction stamp")
            require(read(obj, "ConstructionGeometry") is values["construction"], "construction setting failed")
            _release_selection(app, selection, ext, sketch, changed,
                               dict(row, construction=values["construction"]), obj, ready, "after-conversion")
        check(True)
        empty(selection)
        return changed
    finally:
        try:
            require(_both(app, read(app, "ActiveDoc"), doc), "foreign active document")
            active = read(manager, "ActiveSketch")
            if active is not None:
                require(entered and _both(app, active, sketch), "foreign sketch edit")
                _call("ExitSketch", lambda: manager.InsertSketch(True))
            elif selection.GetSelectedObjectCount2(-1):
                selected_sketch(app, selection, feature)
                _call("ClearSelection2", lambda: doc.ClearSelection2(True))
            require(read(manager, "ActiveSketch") is None, "owned edit still active")
            empty(selection)
        except Exception as exc:
            result["cleanup_errors"].append("exit sketch: " + str(exc))


def edit_segment(app, doc, feature, scope, values, guard):
    result = dict.fromkeys(LEDGER, False)
    result.update(ok=False, action=OP, input=dict(values), before_update_stamp=scope[-1], cleanup_errors=[])
    try:
        validate(values)
        require(_native_windows() and read(app, "RevisionNumber") == "33.5.0", "native SW 2025 SP5 required")
        manager = read(doc, "SketchManager")
        config = _configuration(doc)
        sketch = read(feature, "GetSpecificFeature2")

        def check(editing=False):
            guard()
            require(_both(app, read(app, "ActiveDoc"), doc) and _configuration(doc) == config
                    and read(doc, "IsOpenedReadOnly") is False and read(doc, "IsOpenedViewOnly") is False
                    and _integer(read(doc, "GetType"), "type") == 1
                    and _integer(read(doc, "GetConfigurationCount"), "configs") == 1,
                    "clean context requires the active writable single-configuration part")
            active = read(manager, "ActiveSketch")
            require(_both(app, active, sketch) if editing else active is None, "sketch edit context changed")
            if not editing and not result["write_attempted"]:
                require(_integer(read(doc, "GetUpdateStamp"), "stamp") == scope[-1], "stale sketch snapshot")

        check()
        require(not _running_command(app)["ui_active"], "active command")
        _health(doc, tree_end=True)
        _free(feature, sketch)
        index, initial = _snapshot(app, doc, feature, scope)
        result["before_count"] = len(index)
        target = _target(app, doc, feature, scope, index, values)
        refs = {}
        ext = read(doc, "Extension")
        _live(app, ext, sketch, index, refs)
        changed = _change(app, doc, feature, sketch, index, target, values, refs, result, check)
        require(not result["cleanup_errors"], "edit cleanup incomplete")
        check()
        require(_call("EditRebuild3", lambda: read(doc, "EditRebuild3")) is True, "rebuild failed")
        result["rebuilt"] = True

        def verify_rebuild():
            check()
            _health(doc, tree_end=True)
            _free(feature, sketch)
            stamp = _integer(read(doc, "GetUpdateStamp"), "final stamp")
            require(stamp >= 0, "negative native update stamp")
            result["final_update_stamp"] = stamp
            dirty = read(doc, "GetSaveFlag")
            require(type(dirty) is bool, "unreadable native save flag")
            observation = (f"edit not observable: GetUpdateStamp={scope[-1]}->{stamp}, GetSaveFlag={dirty}")
            require(stamp >= scope[-1] and dirty, observation)
            # An unconsumed sketch may change without invalidating the document stamp.
            # Collect diagnostic evidence, but do not publish IDs or allow callers to
            # reuse document-level tickets on the strength of a local geometry delta.
            try:
                final, observed = _snapshot(app, doc, feature, (*scope[:-1], stamp))
                result["after_count"] = len(final)
                solver = _integer(observed["sketch"]["constraint_status"], "final solver state")
                require(solver in (2, 3), "sketch solver state changed")
                result["constraint_status"] = solver
                require(initial["model_to_sketch_transform"] == observed["model_to_sketch_transform"],
                        "sketch transform changed")
                others = _verify_change(index, final, target, changed, values)
                _live(app, ext, sketch, final, refs)
                before_ids = {token for row in index.values() for token in row["references"].values()}
                require(all(before_ids.isdisjoint(row["references"].values()) for row in final.values()),
                        "previous segment or point ID survived the edit")
                check()
                empty(read(doc, "SelectionManager"))
                require(_integer(read(doc, "GetUpdateStamp"), "verification stamp") == stamp
                        and read(doc, "GetSaveFlag") is True,
                        "document changed during verification")
                result["verified_others"] = others
            except Exception as exc:
                if stamp == scope[-1]:
                    raise ValueError(f"{observation}; post-edit inspection failed: {exc}") from exc
                raise
            return stamp, final, observation

        stamp, final, observation = verify_rebuild()
        if stamp == scope[-1]:
            # Local postconditions alone cannot invalidate document-wide handles.
            # Only rebuild, never re-enter the sketch or replay the original edit.
            try:
                try:
                    force_verified_edit(app, doc, stamp=stamp, check=check, operation=OP, result=result)
                finally:
                    if result.get("force_rebuild_attempted"):
                        # The first pass cannot stand in for the new native state.
                        for field in ("final_update_stamp", "after_count", "constraint_status", "verified_others"):
                            result.pop(field, None)
                stamp, final, observation = verify_rebuild()
            except Exception as exc:
                raise ValueError(f"{observation}; ordinary edit verified; forced rebuild: {exc}") from exc
            require(stamp > scope[-1], observation + "; local geometry, persistent identities and reference rotation "
                    "verified, document stamp did not advance after ForceRebuild3")
        result["ok"] = True
        if values["mode"] != "delete":
            result.update(new_segment_id=final[changed]["references"]["segment"],
                          construction=final[changed]["construction"])
    except Exception as exc:
        result.update(ok=False, error=_error(exc))
    return result
