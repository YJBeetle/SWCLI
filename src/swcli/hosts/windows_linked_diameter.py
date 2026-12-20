"""One-shot, lease-bound creation or update of a sketch circle diameter group."""

from ..linked_diameter import TOL, center, preflight, require, validate_input, verify_graph
from .native_trace import native_call
from .windows import _com_value as read, _dispatch, _error
from .windows_circle_relations import observe_relations
from .windows_dimensions import (
    _CURRENT_CONFIGURATION, _INPUT_VALUE_ON_CREATE, _annotation_location, _boolean,
    _configuration, _descriptor, _equation_control, _require_writable, _same, _variant,
)
from .windows_document_detailing import _native_windows
from .windows_documents import _diagnose_features
from .windows_feature_depth import _running_command
from .windows_sketch_inspection import _segment, inspect_sketch_windows
from .windows_sketch_references import _key


def _call(name, func):
    return native_call("link-diameter", name, func)


def _health(document):
    state = _diagnose_features(document, 1000)
    require(state["healthy"] and not state["truncated"] and state["scanned_feature_count"] > 0,
            "feature tree is unhealthy or incomplete")


def _snapshot(app, document, feature, scope):
    indexed = {}
    result = inspect_sketch_windows(app=app, document=document, sketch_feature=feature,
                                     max_segments=256, reference_scope=scope,
                                     circle_relations=True, native_index=indexed)
    if not result["ok"]:
        raise ValueError(result["error"]["message"])
    return indexed, result["circle_relations"], result["model_to_sketch_transform"]


def _live(app, sketch, indexed):
    raw = read(sketch, "GetSketchSegments")
    require(isinstance(raw, (tuple, list)) and len(raw) == len(indexed), "segment count changed")
    live = {}
    for obj in raw:
        segment = _dispatch(obj)
        key = _key(app, sketch, segment)
        require(key in indexed and key not in live and read(segment, "ConstructionGeometry") is False
                and _segment(segment, 0)["geometry"] == indexed[key]["geometry"],
                "sketch identity or geometry changed entering edit")
        live[key] = segment
    return live


def _diameter(app, document, location, cleanup):
    original = app.GetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE)
    require(type(original) is bool, "unreadable dimension input preference")
    try:
        if original:
            app.SetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE, False)
        require(app.GetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE) is False, "dimension prompt still enabled")
        return _call("AddDiameterDimension2", lambda: document.AddDiameterDimension2(*location))
    finally:
        if original:
            try:
                app.SetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE, True)
                require(app.GetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE) is True, "prompt not restored")
            except Exception as exc:
                cleanup.append("restore dimension prompt: " + str(exc))


def _driver(app, document, feature, display, old_mm, config):
    require(display is not None and read(display, "Type2") == 6, "missing diameter display")
    dimension = display.GetDimension2(0)
    require(dimension is not None and _same(app, read(dimension, "GetFeatureOwner"), feature),
            "wrong dimension owner")
    facts = _descriptor(document, dimension)
    require(facts["configuration"] == config and abs(facts["value"] - old_mm) <= TOL,
            "diameter value or configuration changed")
    _require_writable(facts, _equation_control(document, facts["native_name"]),
                      _boolean(dimension, "IsDesignTableDimension"))
    return dimension, facts["native_name"]


def _edit(app, doc, feature, sketch, manager, indexed, keys, values, result, check, config, prior):
    create = values["mode"] == "create"
    ids = values["segment_ids"]
    cleanup = result["cleanup_errors"]
    selection = read(doc, "SelectionManager")
    require(selection.GetSelectedObjectCount2(-1) == 0, "clear existing selection first")
    check()
    result.update(attempted=True, may_have_changed=True)
    entered = False
    try:
        require(feature.Select2(False, 0) is True, "sketch selection failed")
        check()
        entered = True
        read(doc, "EditSketch")
        check(editing=True)
        doc.ClearSelection2(True)
        live = _live(app, sketch, indexed)
        driver = live[keys[0]]
        if create:
            rm = read(sketch, "RelationManager")
            require(rm.GetRelationsCount(0) == 0, "unexpected existing relations")
            for i, key in enumerate(keys[1:], 1):
                check(editing=True)
                pair = _variant("dispatch-array", (driver, live[key]))
                rel = _call("AddRelation.SAMELENGTH", lambda: rm.AddRelation(pair, 14))
                require(rel is not None, "equal-radius relation was not returned")
                result["added_pairs"] = i
                relations = observe_relations(app, doc, feature, sketch, indexed)
                require(len(relations) == i and all(r["kind"] == "equal_radius" for r in relations)
                        and {frozenset((r["first"], r["second"])) for r in relations}
                        == {frozenset((ids[0], token)) for token in ids[1:i+1]}, "wrong circle pair")
            check(editing=True)
            doc.ClearSelection2(True)
            require(driver.Select4(False, _variant("dispatch", None)) is True
                    and selection.GetSelectedObjectCount2(-1) == 1
                    and _key(app, sketch, selection.GetSelectedObject6(1, -1)) == keys[0],
                    "driver selection changed")
            x, y = center(indexed[keys[0]]["geometry"])
            offset = values["from_mm"]
            location = _annotation_location(app, sketch, (x-offset)/1000, (y-offset)/1000)
            check(editing=True)
            display = _diameter(app, doc, location, cleanup)
            require(not cleanup, "cannot confirm dimension prompt restoration")
        else:
            display = read(feature, "GetFirstDisplayDimension")
        check(editing=True)
        dimension, name = _driver(app, doc, feature, display, values["from_mm"], config)
        relations = observe_relations(app, doc, feature, sketch, indexed)
        require(verify_graph(relations, ids, values["from_mm"], config) == name
                and (create or name == prior), "dimension does not match requested driver")
        check(editing=True)
        result["setter_attempted"] = True
        status = _call("SetSystemValue3", lambda: dimension.SetSystemValue3(
            values["diameter_mm"]/1000, _CURRENT_CONFIGURATION, _variant("empty", None)))
        require(type(status) is int and status == 0, "diameter setter failed")
        return name
    finally:
        try:
            require(_same(app, read(app, "ActiveDoc"), doc), "foreign active document")
            active = read(manager, "ActiveSketch")
            if active is not None:
                require(entered and _same(app, active, sketch), "foreign sketch edit")
                _call("ExitSketch", lambda: manager.InsertSketch(True))
            require(read(manager, "ActiveSketch") is None, "sketch edit remained open")
            doc.ClearSelection2(True)
            require(selection.GetSelectedObjectCount2(-1) == 0, "selection not cleared")
        except Exception as exc:
            cleanup.append("exit sketch: " + str(exc))


def link_diameter(app, document, feature, scope, values, guard):
    result = dict(ok=False, action="sketch.link-diameter", attempted=False, may_have_changed=False,
                  setter_attempted=False, added_pairs=0, cleanup_errors=[], **values)
    try:
        validate_input(values)
        require(_native_windows() and read(app, "RevisionNumber") == "33.5.0", "expected native SW 2025 SP5")
        manager = read(document, "SketchManager")
        config = _configuration(document)
        sketch = read(feature, "GetSpecificFeature2")

        def check(editing=False):
            guard()
            require(_same(app, read(app, "ActiveDoc"), document)
                    and _configuration(document) == config and read(document, "IsOpenedReadOnly") is False
                    and read(document, "IsOpenedViewOnly") is False, "active writable target changed")
            active = read(manager, "ActiveSketch")
            if editing:
                require(active is not None and _same(app, active, sketch), "lost sketch edit")
            else:
                require(active is None, "unexpected sketch edit")
            if not result["attempted"]:
                require(read(document, "GetUpdateStamp") == scope[-1], "document changed before edit")

        check()
        require(not _running_command(app)["ui_active"], "command already in progress")
        _health(document)
        indexed, relations, frame = _snapshot(app, document, feature, scope)
        points = preflight(indexed.values(), values)
        lookup = {row["references"]["segment"]: key for key, row in indexed.items()}
        keys = [lookup[token] for token in values["segment_ids"]]
        prior = None
        if values["mode"] == "create":
            require(not relations and read(feature, "GetFirstDisplayDimension") is None,
                    "create requires an unconstrained sketch")
        else:
            prior = verify_graph(relations, values["segment_ids"], values["from_mm"], config)
            _, name = _driver(app, document, feature, read(feature, "GetFirstDisplayDimension"),
                              values["from_mm"], config)
            require(name == prior, "unexpected existing driver")
        name = _edit(app, document, feature, sketch, manager, indexed, keys, values, result, check, config, prior)
        require(not result["cleanup_errors"], "edit cleanup incomplete")
        check()
        require(_call("EditRebuild3", lambda: read(document, "EditRebuild3")) is True, "rebuild failed")
        _health(document)
        check()
        stamp = read(document, "GetUpdateStamp")
        require(type(stamp) is int and stamp != scope[-1], "missing updated stamp")
        final, graph, new_frame = _snapshot(app, document, feature, (*scope[:-1], stamp))
        require(indexed.keys() == final.keys() and frame == new_frame, "profile topology changed")
        for key, row in indexed.items():
            expected = dict(row["geometry"])
            if key in keys:
                expected["radius_mm"] = final[key]["geometry"]["radius_mm"]
            require(expected == final[key]["geometry"], "circle center or other geometry changed")
        ids = [final[key]["references"]["segment"] for key in keys]
        require(verify_graph(graph, ids, values["diameter_mm"], config) == name, "driver changed")
        diameters = [2*final[key]["geometry"]["radius_mm"] for key in keys]
        require(all(abs(v - values["diameter_mm"]) <= TOL for v in diameters), "diameter did not propagate")
        check()
        result.update(ok=True, native_name=name, configuration=config, centers_mm=points,
                      diameters_mm=diameters, rebuilt=True)
    except Exception as exc:
        result.update(ok=False, error=_error(exc))
    return result
