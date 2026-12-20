"""One-shot, lease-bound creation or update of a sketch circle diameter group."""

from ..linked_diameter import TOL, center, preflight, profile_membership, require, validate_input, verify_graph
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
from .windows_feature_inspection import _integer
from .windows_sketch_inspection import _segment, inspect_sketch_windows
from .windows_sketch_references import _key


def _call(name, func):
    return native_call("link-diameter", name, func)


def _health(document, *, tree_end=False):
    features = [] if tree_end else None
    state = _diagnose_features(document, 1000, observations=features)
    require(state["healthy"] and not state["truncated"] and state["scanned_feature_count"] > 0,
            "feature tree is unhealthy or incomplete")
    if tree_end:
        require(len(features) == state["scanned_feature_count"] and
                all(row["rolled_back"] is False for row in features), "part is rolled back")


def _snapshot(app, document, feature, scope, *, profiles=None):
    indexed = {}
    result = inspect_sketch_windows(app=app, document=document, sketch_feature=feature,
                                     max_segments=256, reference_scope=scope,
                                     circle_relations=True, native_index=indexed,
                                     material_profiles=profiles is not None)
    if not result["ok"]:
        raise ValueError(result["error"]["message"])
    if profiles is not None:
        profiles.extend(result["material_profiles"])
    return indexed, result["circle_relations"], result["model_to_sketch_transform"]


def _live(app, sketch, indexed, *, scoped=False):
    raw = read(sketch, "GetSketchSegments")
    require(isinstance(raw, (tuple, list)) and len(raw) == len(indexed), "segment count changed")
    live = {}
    for obj in raw:
        segment = _dispatch(obj)
        key = _key(app, sketch, segment)
        observed = _segment(segment, 0, profile=scoped)
        require(key in indexed and key not in live and read(segment, "ConstructionGeometry") is False
                and observed["geometry"] == indexed[key]["geometry"]
                and (not scoped or all(observed.get(k) == indexed[key].get(k) for k in ("rotation", "length_mm"))),
                "sketch identity or geometry changed entering edit")
        live[key] = segment
    return live


def _empty(selection):
    require(_integer(selection.GetSelectedObjectCount2(-1), "selection count") == 0,
            "expected empty selection")


def _selected(app, selection, expected, kind, *, sketch=None, key=None):
    # A change of the selected item need not change the document stamp.
    require(_integer(selection.GetSelectedObjectCount2(-1), "selection count") == 1
            and _integer(selection.GetSelectedObjectCount2(0), "unmarked count") == 1
            and _integer(selection.GetSelectedObjectMark(1), "selection mark") == 0,
            "selection count or mark changed")
    for mark in (-1, 0):
        require(_integer(selection.GetSelectedObjectType3(1, mark), "selection type") == kind,
                "selection type changed")
        raw = selection.GetSelectedObject6(1, mark)
        require(raw is not None, "missing selected object")
        actual = _dispatch(raw)
        if sketch is not None:
            require(_key(app, sketch, actual) == key, "driver selection changed")
        require(_same(app, actual, expected) and _same(app, expected, actual),
                "selected object identity changed")


def _diameter(app, document, location, cleanup, before_add):
    original = app.GetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE)
    require(type(original) is bool, "unreadable dimension input preference")
    try:
        if original:
            app.SetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE, False)
        require(app.GetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE) is False, "dimension prompt still enabled")
        before_add()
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
    check()
    _empty(selection)
    result.update(attempted=True, may_have_changed=True)
    entered = False
    try:
        require(feature.Select2(True, 0) is True, "sketch selection failed")
        check()
        _selected(app, selection, feature, 9)  # swSelSKETCHES
        entered = True
        read(doc, "EditSketch")
        check(editing=True)
        _empty(selection)
        live = _live(app, sketch, indexed, scoped="profile_id" in values)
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
            _empty(selection)
            require(driver.Select4(True, _variant("dispatch", None)) is True, "driver selection failed")

            def selected_driver():
                check(editing=True)
                _selected(app, selection, driver, 10, sketch=sketch, key=keys[0])  # swSelSKETCHSEGS

            selected_driver()
            x, y = center(indexed[keys[0]]["geometry"])
            offset = values["from_mm"]
            location = _annotation_location(app, sketch, (x-offset)/1000, (y-offset)/1000)
            display = _diameter(app, doc, location, cleanup, selected_driver)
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
            # Leaving our edit normally consumes the selection. Never clear
            # a replacement selection, including on a failed EditSketch.
            _empty(selection)
        except Exception as exc:
            cleanup.append("exit sketch: " + str(exc))


def link_diameter(app, document, feature, scope, values, guard):
    result = dict(ok=False, action="sketch.link-diameter", attempted=False, may_have_changed=False,
                  setter_attempted=False, added_pairs=0, cleanup_errors=[], **values)
    try:
        validate_input(values)
        scoped = "profile_id" in values
        if scoped:
            result["before_update_stamp"] = scope[-1]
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
        if scoped:
            count = read(document, "GetConfigurationCount")
            require(type(count) is int and count == 1 and read(document, "GetType") == 1
                    and read(feature, "IsSuppressed") is False and read(feature, "IsFrozen") is False,
                    "expected a single-configuration part and an active sketch feature")
        _health(document, tree_end=scoped)
        profiles = [] if scoped else None
        indexed, relations, frame = _snapshot(app, document, feature, scope, profiles=profiles)
        points = preflight(indexed.values(), values, profiles)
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
        _health(document, tree_end=scoped)
        check()
        stamp = read(document, "GetUpdateStamp")
        require(type(stamp) is int and stamp != scope[-1], "missing updated stamp")
        current = [] if scoped else None
        final, graph, new_frame = _snapshot(app, document, feature, (*scope[:-1], stamp), profiles=current)
        require(indexed.keys() == final.keys() and frame == new_frame, "profile topology changed")
        for key, row in indexed.items():
            expected = dict(row["geometry"])
            if key in keys:
                expected["radius_mm"] = final[key]["geometry"]["radius_mm"]
            require(expected == final[key]["geometry"], "circle center or other geometry changed")
            if scoped:
                require(all(row.get(k) == final[key].get(k) for k in ("rotation", "length_mm")),
                        "profile curve trim changed")
        if scoped:
            require(profile_membership(indexed, profiles) == profile_membership(final, current),
                    "material region or hole ownership changed")
        ids = [final[key]["references"]["segment"] for key in keys]
        require(verify_graph(graph, ids, values["diameter_mm"], config) == name, "driver changed")
        diameters = [2*final[key]["geometry"]["radius_mm"] for key in keys]
        require(all(abs(v - values["diameter_mm"]) <= TOL for v in diameters), "diameter did not propagate")
        check()
        if scoped:
            require(stamp > scope[-1] and read(document, "GetUpdateStamp") == stamp,
                    "profile changed while verifying diameter")
            result.update(verified_profile_count=len(current), final_update_stamp=stamp,
                          other_circle_count=sum(len(p["hole_contour_ids"]) for p in current) - len(keys))
        result.update(ok=True, native_name=name, configuration=config, centers_mm=points,
                      diameters_mm=diameters, rebuilt=True)
    except Exception as exc:
        result.update(ok=False, error=_error(exc))
    return result
