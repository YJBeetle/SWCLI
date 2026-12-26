"""Native creation of one guided loft. No activation, save or recovery write."""
import math

from ..guided_loft import OP, REQUIRED, require, validate
from ..parametric_edits import loft_reference_digest
from .native_trace import native_call
from .windows import _com_value as read, _dispatch, _error
from .windows_document_detailing import _native_windows
from .windows_documents import diagnose_active_windows_document
from .windows_entity_observation import _sequence
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _state
from .windows_feature_selections import _null_dispatch
from .windows_guided_bodies import bind_after_cut, _matrix
from .windows_guided_sections import sources
from .windows_loft_scope import _body_order, _sources, _tree_bodies, objects, same
from .windows_parametric import _numbers
from .windows_sweep_cuts import _exact_source


def _mass(body):
    values = _numbers(body.GetMassProperties(1.), 12)
    require(values[3] > 0 and values[4] > 0, "missing solid volume or area")
    return values


def _controls(bodies, index):
    rows = []
    for i, body in enumerate(bodies):
        if i != index:
            count = read(body, "GetFaceCount")
            edges = _sequence(read(body, "GetEdges"), "control edges")
            require(type(count) is int and count > 0 and edges, "missing control topology")
            rows.append((count, len(edges), _mass(body)))
    return rows


def _unchanged(before, after):
    require(len(before) == len(after) and all(
        a[:2] == b[:2] and all(math.isclose(x, y, rel_tol=1e-9, abs_tol=1e-15)
                               for x, y in zip(a[2], b[2]))
        for a, b in zip(before, after)), "non-target mass or topology changed")


def _inspect(app, doc, plan):
    reply = diagnose_active_windows_document(app=app, document=doc, parametric=True)
    require(reply["ok"] and reply["diagnostics"]["healthy"] and not reply["diagnostics"]["truncated"]
            and reply["needs_rebuild"] == 0, "incomplete or unhealthy part")
    frame = reply["parametric"]
    require(frame["scope"] == "tree_end" and frame["configuration"] == plan["configuration"],
            "wrong configuration or rollback")
    return frame


def _guard(context, plan, stamp):
    registry, entry = context.documents, context.entry
    doc, app = entry.document, context.app
    require(registry.resolve(context.document_id, session_id=context.session_id) is entry
            and registry.is_active(entry) and registry.require_lease(
                entry, session_id=context.session_id, lease_id=context.lease_id) is not None,
            "document or lease changed")
    state, _, active = _state(app, doc)
    require(same(app, doc, active) and not state["editing"] and state["configuration"] == plan["configuration"]
            and state["update_stamp"] == stamp and read(doc, "GetType") == 1
            and read(doc, "GetConfigurationCount") == 1 and read(doc, "IsOpenedReadOnly") is False
            and read(doc, "IsOpenedViewOnly") is False and not _running_command(app)["ui_active"],
            "expected active idle writable single-configuration part at requested stamp")
    return state


def _check_selection(app, selection, selected):
    count = selection.GetSelectedObjectCount2(-1)
    require(type(count) is int and count == len(selected),
            f"foreign or unreadable selection: count={count!r}, expected={len(selected)}")
    for i, (mark, source) in enumerate(selected, 1):
        actual = selection.GetSelectedObject6(i, -1)
        observed = selection.GetSelectedObjectMark(i)
        require(type(observed) is int and observed == mark and
                (same(app, actual, source) if mark == 8 else _exact_source(app, actual, source)),
                f"selection identity or order differs: index={i}, mark={observed!r}, expected={mark}")


def _post_selection(app, selection, selected, feature):
    # The loft can consume its inputs, retain the complete marked list, or
    # replace it with the exact feature it returned (swSelBODYFEATURES).
    count = selection.GetSelectedObjectCount2(-1)
    require(type(count) is int and count >= 0, f"invalid post-selection count={count!r}")
    if count == 0:
        return "empty"
    if count == len(selected):
        _check_selection(app, selection, selected)
        return "inputs"
    marks = [selection.GetSelectedObjectMark(i) for i in range(1, min(count, 12)+1)]
    kinds = [selection.GetSelectedObjectType3(i, -1) for i in range(1, min(count, 12)+1)]
    info = f"count={count}, input_count={len(selected)}, marks={marks!r}, types={kinds!r}"
    require(count == 1 and type(marks[0]) is int and marks[0] == 0 and
            type(kinds[0]) is int and kinds[0] == 22, "unowned post-selection: " + info)
    counts = [selection.GetSelectedObjectCount2(m) for m in (0, 1, 2, 8)]
    require(all(type(n) is int for n in counts) and counts == [1, 0, 0, 0],
            f"unexpected feature selection counts (0,1,2,8)={counts!r}: " + info)
    for mark in (-1, 0):
        raw = selection.GetSelectedObject6(1, mark)
        kind = selection.GetSelectedObjectType3(1, mark)
        require(type(kind) is int and kind == 22 and raw is not None,
                f"missing created feature at mark={mark}, type={kind!r}: " + info)
        item = _dispatch(raw)
        pair = (app.IsSame(item, feature), app.IsSame(feature, item))
        require(all(type(n) is int for n in pair) and pair == (1, 1),
                f"post-selection is not the returned feature at mark={mark}, IsSame={pair!r}: " + info)
    return "feature"


def _clear_after_creation(context, plan, stamp, selection, selected, feature):
    app, doc = context.app, context.entry.document
    observed = _post_selection(app, selection, selected, feature)
    if observed != "empty":
        _guard(context, plan, stamp)
        require(observed == _post_selection(app, selection, selected, feature),
                "selection changed before loft cleanup")
        doc.ClearSelection2(True)
    _check_selection(app, selection, [])


def _ordered_bodies(app, doc, originals):
    live = objects(doc.GetBodies2(0, False), "solids", len(originals))
    order = _matrix(app, originals, live, "rollback")
    require(sorted(order) == list(range(len(live))), f"rollback body order differs: {order}")
    return [live[i] for i in order]


def _definition(app, doc, feature, profiles, guides, solids, index, result):
    data = read(feature, "GetDefinition")
    require(data is not None and native_call("guided-loft", "ILoftFeatureData.AccessSelections",
            lambda: data.AccessSelections(doc, _null_dispatch())) is True, "selection access failed")
    try:
        order, anchors = _sources(app, data, profiles, guides)
        require(order == list(range(len(profiles))) and anchors == list(range(len(guides)))
                and read(data, "IsThinFeature") is False, "loft definition differs")
        if solids:
            count = read(data, "GetFeatureScopeBodiesCount")
            scope, auto = read(data, "FeatureScope"), read(data, "AutoSelect")
            require(scope is True and auto is False and type(count) is int and count == 1,
                    f"unexpected loft scope: FeatureScope={scope!r}, AutoSelect={auto!r}, count={count!r}")
            scoped, = objects(read(data, "FeatureScopeBodies"), "scope body", 1)
            rollback = _ordered_bodies(app, doc, solids)
            for phase, group in (("rebuilt", solids), ("rollback", rollback)):
                matches = [i for i, b in enumerate(group) if same(app, scoped, b)]
                require(matches == [index], f"scope does not bind selected body at {phase}: "
                        f"matches={matches}, expected={index}")
    finally:
        try:
            native_call("guided-loft", "ILoftFeatureData.ReleaseSelectionAccess",
                        lambda: read(data, "ReleaseSelectionAccess"))
            result["released"] = True
        except Exception as exc:
            result["cleanup_errors"].append("ReleaseSelectionAccess: " + str(exc))
    require(result["released"], "selection release failed")
    result["definition_verified"] = True


def create(context, plan):
    app, doc = context.app, context.entry.document
    stamp = context.expected_update_stamp
    result = dict(ok=False, action=OP, stage="preflight", attempted=False, may_have_changed=False,
                  creation_returned=False, released=False, definition_verified=False, rebuilt=False,
                  cleanup_errors=[], stamp_before=stamp, **{k: plan[k] for k in REQUIRED})
    selected = []
    owns = False
    try:
        snapshot = validate(plan, stamp)
        index = plan.get("target_body_index", 0)
        if plan["kind"] == "cut":
            result["target_body_index"] = index
        if snapshot is not None:
            result["target_reference_sha256"] = loft_reference_digest(plan["target_reference"])
        require(_native_windows() and read(app, "RevisionNumber") == "33.5.0", "expected native 2025 SP5")
        before = _guard(context, plan, stamp)
        selection = read(doc, "SelectionManager")
        _check_selection(app, selection, [])
        frame = _inspect(app, doc, plan)
        require(frame["update_stamp"] == stamp, "stale loft sources")
        profiles, guides, hits = sources(app, doc, frame, plan)
        originals = [] if plan["kind"] == "boss" else _tree_bodies(app, doc, snapshot, "loft preflight")
        require(len(_sequence(doc.GetBodies2(-1, False), "all bodies")) == len(originals), "unexpected bodies")
        if originals:
            # Conservative exclusion only. Body identity comes from the full native snapshot.
            box = _numbers(read(originals[index], "GetBodyBox"), 6)
            require(all(box[i]-1e-8 <= p[i] <= box[i+3]+1e-8 for p in hits for i in range(3)),
                    "section intersections outside target bounds")
        controls = _controls(originals, index)
        result["volume_before_mm3"] = _mass(originals[index])[3]*1e9 if originals else 0.
        manager = read(doc, "FeatureManager")
        result["stage"] = "selection"
        require(_guard(context, plan, stamp) == before, "document changed during preflight")
        _check_selection(app, selection, [])
        owns = True
        for mark, group in ((1, profiles), (2, guides)):
            for source in group:
                _check_selection(app, selection, selected)
                selected.append((mark, source))
                require(source.Select2(True, mark) is True, "source selection failed")
        _check_selection(app, selection, selected)
        if originals:
            data = read(selection, "CreateSelectData")
            data.Mark = 8
            selected.append((8, originals[index]))
            require(originals[index].Select2(True, data) is True, "scope selection failed")
        require(_guard(context, plan, stamp) == before, "document changed before loft")
        _check_selection(app, selection, selected)
        result.update(stage="create", attempted=True, may_have_changed=True)
        if originals:
            feature = native_call("guided-loft", "IFeatureManager.InsertCutBlend", lambda:
                                  manager.InsertCutBlend(False, True, False, 1., 0, 0, False, 0., 0., 0, True, False))
        else:
            feature = native_call("guided-loft", "IFeatureManager.InsertProtrusionBlend2", lambda:
                                  manager.InsertProtrusionBlend2(False, True, False, 1., 0, 0, 1., 1., True, True,
                                                                  False, 0., 0., 0, True, True, True, 2))
        result["creation_returned"] = feature is not None
        require(feature is not None, "native loft returned null")
        # Never let the pre-write prefix cleanup clear a post-write
        # replacement, even after a failed ownership check.
        owns = False
        result["stage"] = "post-selection"
        created_stamp = read(doc, "GetUpdateStamp")
        _guard(context, plan, created_stamp)
        name, kind = read(feature, "Name"), read(feature, "GetTypeName2")
        require(kind == ("BlendCut" if originals else "Blend") and isinstance(name, str) and name.strip(),
                "unexpected feature")
        result.update(feature_name=name, feature_type=kind)
        require(same(app, doc.FeatureByName(name), feature), "returned feature not found in active part")
        try:
            _clear_after_creation(context, plan, created_stamp, selection, selected, feature)
        except Exception as exc:
            result["cleanup_errors"].append("post-selection: " + str(exc))
            raise
        result["stage"] = "rebuild"
        _guard(context, plan, created_stamp)
        _check_selection(app, selection, [])
        require(native_call("guided-loft", "IModelDoc2.ForceRebuild3",
                            lambda: doc.ForceRebuild3(False)) is True, "loft rebuild failed")
        result.update(rebuilt=True, stage="definition")
        _check_selection(app, selection, [])
        rebuilt_stamp = read(doc, "GetUpdateStamp")
        _guard(context, plan, rebuilt_stamp)
        solids = []
        if originals:
            result["stage"] = "rebuilt-bodies"
            solids = bind_after_cut(app, doc, feature, originals, index, snapshot, "rebuilt", result)
            _unchanged(controls, _controls(solids, index))
            result["stage"] = "definition"
        _guard(context, plan, rebuilt_stamp)
        _check_selection(app, selection, [])
        _definition(app, doc, feature, profiles, guides, solids, index, result)
        result["stage"] = "postflight"
        released_stamp = read(doc, "GetUpdateStamp")
        _guard(context, plan, released_stamp)
        _check_selection(app, selection, [])
        require(len(_sequence(doc.GetBodies2(-1, False), "all bodies")) == (len(originals) or 1), "unexpected body count")
        if originals:
            result["stage"] = "released-bodies"
            final = bind_after_cut(app, doc, feature, originals, index, snapshot, "released", result)
            require(_body_order(app, solids, final) == list(range(len(solids))),
                    "rebuilt and released solid identities differ")
            result["stage"] = "postflight"
        else:
            final = objects(doc.GetBodies2(0, False), "boss", 1)
        _unchanged(controls, _controls(final, index))
        volume = _mass(final[index])[3]*1e9
        require(not originals or volume < result["volume_before_mm3"], "cut did not remove material")
        require(same(app, doc.FeatureByName(name), feature), "created feature identity changed")
        after = _inspect(app, doc, plan)
        final_stamp = after["update_stamp"]
        require(final_stamp == released_stamp > stamp and _guard(context, plan, final_stamp)["modified"], "missing modified state")
        _check_selection(app, selection, [])
        result.update(ok=True, stage="complete", volume_after_mm3=volume,
                      controls_verified=len(controls), stamp_after=final_stamp)
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if owns:
            try:
                require(same(app, read(app, "ActiveDoc"), doc), "active document changed")
                count = selection.GetSelectedObjectCount2(-1)
                if count:
                    # Failed Select2 can leave the already checked prefix.
                    _check_selection(app, selection, selected if result["attempted"] else selected[:count])
                    doc.ClearSelection2(True)
                _check_selection(app, selection, [])
            except Exception as exc:
                result["cleanup_errors"].append("selection cleanup: " + str(exc))
    return result
