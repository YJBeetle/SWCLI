"""Uniform edge fillets. Re-resolve original references inside rollback, never by array index."""
import math
import sys

from ..fillet_edges import MAX, check_definition, decode, encode
from .native_trace import native_call
from .windows import _com_value
from .windows_drawing_view import _deselect_first
from .windows_edge_observation import EdgeBinding, observe_part_edges_with_handles
from .windows_entity_observation import _single_body
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_fillet_geometry import adjacent_faces
from .windows_fillet_radius_edit import _matches, access, diagnose, require, supported_host
from .windows_fillets import _null_dispatch, _prepare_fillet, _volume
from .windows_paired_fillet import _context, _integer, _selected
from .windows_sketch_inspection import _list_features


def call(name, fn):
    return native_call("fillet-edges", name, fn)


def _resolve(ext, ref):
    return resolve_verified_reference(ext, decode(ref))


def _capture(app, ext, obj):
    ref = encode(capture_verified_reference(app, ext, obj))
    require(_matches(app, obj, _resolve(ext, ref)), "asymmetric persistent identity")
    return ref


def _unique(app, edge, objects):
    indices = [i for i, other in enumerate(objects) if _matches(app, edge, other)]
    require(len(indices) == 1, "missing or ambiguous native identity")
    return indices[0]


def _confirm_edges(app, doc, edges):
    body = _single_body(doc)
    for i, edge in enumerate(edges):
        require(_matches(app, body, _com_value(edge, "GetBody")), "foreign fillet edge")
        require(not any(_matches(app, edge, other) for other in edges[:i]), "duplicate edge")
        adjacent_faces(app, edge, body)


def _live(app, doc, bindings):
    if not bindings:
        return []
    result, live = observe_part_edges_with_handles(app, doc)
    require(result["ok"] and len(live) == result["edge_count"], "incomplete live edge census")
    ext = _com_value(doc, "Extension")
    refs = []
    for binding in bindings:
        require(isinstance(binding, EdgeBinding), "edge handle required")
        match = live[_unique(app, binding.edge, [b.edge for b in live])]
        require(match.reference == binding.reference and _matches(app, binding.body, match.body)
                and _matches(app, binding.edge, _resolve(ext, encode(binding.reference))), "stale target edge")
        refs.append(encode(binding.reference))
    _confirm_edges(app, doc, [b.edge for b in bindings])
    return refs


def _read(app, doc, data, feature_ref, expected=None):
    for member in ("Type", "ConicTypeForCrossSectionProfile", "GetLoopCount", "GetFeatureCount",
                   "GetHoldLineCount", "GetSetbackVerticesCount"):
        require(_integer(call(member, lambda: _com_value(data, member)), 0), member + " must be zero")
    require(_integer(call("GetFaceCount", lambda: data.GetFaceCount(0)), 0), "face fillet unsupported")
    for member in ("AsymmetricFillet", "IsMultipleRadius", "ConstantWidth", "CurvatureContinuous",
                   "EnablePartialEdgeParameters"):
        require(call(member, lambda: _com_value(data, member)) is False, member + " unsupported or unreadable")
    radius = call("DefaultRadius", lambda: _com_value(data, "DefaultRadius"))
    tangent = call("PropagateToTangentFaces", lambda: _com_value(data, "PropagateToTangentFaces"))
    require(type(radius) is float and math.isfinite(radius) and radius > 0 and type(tangent) is bool,
            "unreadable radius or tangent propagation")
    edges = call("Edges", lambda: _com_value(data, "Edges"))
    require(isinstance(edges, (tuple, list)) and 1 <= len(edges) <= MAX
            and _integer(call("GetEdgeCount", lambda: _com_value(data, "GetEdgeCount")), len(edges)),
            "invalid native edge array")
    _confirm_edges(app, doc, edges)
    ext = _com_value(doc, "Extension")
    if expected is None:
        expected = dict(fillet=feature_ref, edges=[_capture(app, ext, edge) for edge in edges],
                        radius_mm=radius*1000, tangent_propagation=tangent)
    check_definition(expected)
    require(expected["fillet"] == feature_ref and expected["tangent_propagation"] is tangent
            and math.isclose(expected["radius_mm"]/1000, radius, abs_tol=1e-12, rel_tol=0),
            "fillet settings differ")
    indices = [_unique(app, _resolve(ext, ref), edges) for ref in expected["edges"]]
    require(sorted(indices) == list(range(len(edges))), "fillet edge references differ")
    return expected


def _put(data, key, value):
    """33.5.0 ISimpleFilletFeatureData2 PROPERTYPUT signatures from the installed TLB."""
    import pythoncom as com
    from win32com.client import VARIANT
    iid = com.MakeIID("{9FE7C8DB-8A4C-41BB-8E3B-7600692DBC92}")
    dispatch = data._oleobj_.QueryInterface(iid, com.IID_IDispatch)
    dispid, vt = {"Edges": (21, com.VT_VARIANT), "PropagateToTangentFaces": (6, com.VT_BOOL),
                  "DefaultRadius": (2, com.VT_R8)}[key]
    if key == "Edges":
        value = VARIANT(com.VT_ARRAY | com.VT_DISPATCH, tuple(value))
    return dispatch.InvokeTypes(dispid, 0, com.DISPATCH_PROPERTYPUT, (com.VT_VOID, 0), ((vt, 1),), value)


def _create(app, doc, edges, values, guard, result):
    selection = _com_value(doc, "SelectionManager")
    data = _com_value(selection, "CreateSelectData")
    data.Mark = 1
    owned = ()
    mutation = result["mutation"]
    try:
        for i, edge in enumerate(edges):
            guard()
            _selected(app, selection, owned)
            mutation.update(selection_attempted=True, may_have_changed=True)
            require(call("Edge.Select4", lambda: edge.Select4(i != 0, data)) is True, "edge selection failed")
            owned = tuple(edges[:i+1])
            _selected(app, selection, owned)
        create = _prepare_fillet(_com_value(doc, "FeatureManager"), values["radius_mm"], call,
                                 tangent=values["tangent_propagation"])
        guard()
        _selected(app, selection, edges)
        mutation["creation_attempted"] = True
        feature = create()
        mutation["creation_returned"] = feature is not None
        require(feature is not None, "fillet creation returned no feature")
        return feature
    finally:
        primary = sys.exc_info()[1]
        if mutation["selection_attempted"]:
            try:
                require(_matches(app, doc, _com_value(app, "ActiveDoc")), "foreground changed")
                count = selection.GetSelectedObjectCount2(-1)
                require(type(count) is int and 0 <= count <= len(owned), "unknown selection ownership")
                _selected(app, selection, owned[:count])
                if count:
                    require(_integer(selection.GetSelectedObjectCount2(-1), count), "selection drift")
                    call("ClearSelection2", lambda: doc.ClearSelection2(True))
                    _selected(app, selection, ())
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="ClearSelection2", error=str(exc)))
                if primary is None:
                    raise


def _edit(app, doc, feature, values, added, guard, before, result):
    source = values["expected"]
    removed = values.get("remove_references", [])
    refs = [ref for ref in source["edges"] if ref not in removed] + added
    target = dict(source, edges=refs, **{k: values[k] for k in ("radius_mm", "tangent_propagation") if k in values})
    check_definition(target)
    ext = _com_value(doc, "Extension")
    live = dict(before, update_stamp=before["update_stamp"] + 1)
    mutation = result["mutation"]

    def enter():
        guard(before)
        _selected(app, _com_value(doc, "SelectionManager"), ())

    with access(feature, doc, result, committing=True, guard=enter) as data:
        guard(live)
        result["before"] = _read(app, doc, data, source["fillet"], source)
        # Resolve added IDs in rollback. An edge generated by the fillet itself
        # cannot serve as a new input. Never substitute a geometric neighbour.
        all_edges = [_resolve(ext, ref) for ref in source["edges"] + added]
        _confirm_edges(app, doc, all_edges)
        changes = []
        if added or removed:
            by_reference = dict(zip(source["edges"] + added, all_edges))
            changes.append(("Edges", [by_reference[ref] for ref in refs]))
        if source["radius_mm"] != target["radius_mm"]:
            changes.append(("DefaultRadius", target["radius_mm"]/1000))
        if source["tangent_propagation"] != target["tangent_propagation"]:
            changes.append(("PropagateToTangentFaces", target["tangent_propagation"]))
        for key, value in changes:
            guard(live)
            mutation["setter_attempted"] = True
            require(call("set."+key, lambda: _put(data, key, value)) is None, "unexpected setter result")
        # Staged getters can lag a successful PUT on 33.5.0. Accept only exact
        # old/target settings and complete old/target membership before commit.
        staged = _read(app, doc, data, source["fillet"])
        for key in ("radius_mm", "tangent_propagation"):
            if key == "radius_mm":
                require(any(math.isclose(staged[key], item[key], abs_tol=1e-9, rel_tol=0)
                            for item in (source, target)), "unexpected staged radius")
            else:
                require(staged[key] in (source[key], target[key]), "unexpected staged propagation")
        staged_edges = [_resolve(ext, ref) for ref in staged["edges"]]
        observed = {_unique(app, edge, all_edges) for edge in staged_edges}
        allowed = (set(range(len(source["edges"]))),
                   {i for i, ref in enumerate(source["edges"] + added) if ref in refs})
        require(observed in allowed, "unexpected staged edge membership")
        guard(live)
        mutation["commit_attempted"] = True
        mutation["committed"] = call("ModifyDefinition", lambda: feature.ModifyDefinition(
            data, doc, _null_dispatch())) is True
        require(mutation["committed"], "fillet commit uncertain, do not retry")
    return target


def _finish_commit_selection(app, doc, feature, guard, confirm_feature):
    """Only the just-committed fillet may replace the initially empty selection."""
    def read(name, fn):
        return native_call("fillet-commit-selection", name, fn)

    def owned(manager, *, allow_empty):
        count = read("GetSelectedObjectCount2", lambda: manager.GetSelectedObjectCount2(-1))
        if allow_empty and _integer(count, 0):
            return False
        require(_integer(count, 1), f"post-commit fillet selection count={count!r}, expected one")
        kind = read("GetSelectedObjectType3", lambda: manager.GetSelectedObjectType3(1, -1))
        mark = read("GetSelectedObjectMark", lambda: manager.GetSelectedObjectMark(1))
        require(_integer(kind, 22) and _integer(mark, 0),
                f"post-commit fillet selection type={kind!r}, mark={mark!r}, expected 22/0")
        for scope, expected in ((0, 1), (1, 0)):
            actual = read("GetSelectedObjectCount2", lambda: manager.GetSelectedObjectCount2(scope))
            require(_integer(actual, expected), f"post-commit mark {scope} count={actual!r}")
        for scope in (-1, 0):
            selected = read("GetSelectedObject6", lambda: manager.GetSelectedObject6(1, scope))
            require(selected is not None, "missing post-commit selection")
            forward = read("IsSame", lambda: app.IsSame(selected, feature))
            reverse = read("IsSame", lambda: app.IsSame(feature, selected))
            require(_integer(forward, 1) and _integer(reverse, 1),
                    f"post-commit fillet identity differs at mark {scope}: {forward!r}/{reverse!r}")
        require(_integer(read("GetSelectedObjectCount2", lambda: manager.GetSelectedObjectCount2(-1)), 1),
                "selection changed during post-commit identity check")
        return True

    if not owned(_com_value(doc, "SelectionManager"), allow_empty=True):
        return
    # Revalidate the persistent feature and document/lease/stamp, then repeat
    # both identity lookups in case the foreground selection was replaced.
    confirm_feature()
    guard()
    manager = _com_value(doc, "SelectionManager")
    owned(manager, allow_empty=False)
    returned = read("DeSelect2", lambda: _deselect_first(manager))
    require(type(returned) is int and returned in (-1, 1),
            f"post-commit fillet deselection returned {returned!r}, do not retry")
    remaining = read("GetSelectedObjectCount2", lambda: manager.GetSelectedObjectCount2(-1))
    require(_integer(remaining, 0), f"post-commit fillet selection remains: {remaining!r}")
    guard()


def execute(app, doc, values, bindings, feature, expected_stamp, check_target, register, result):
    mode = values["mode"]
    require(supported_host(app), "requires native Windows SOLIDWORKS 33.5.0")
    before = _context(app, doc, inspect=mode == "inspect")
    require(_integer(expected_stamp, before["update_stamp"]), "stale fillet stamp")
    ext = _com_value(doc, "Extension")
    target = values.get("expected")

    def guard(state):
        check_target(state["update_stamp"])
        require(_context(app, doc, inspect=mode == "inspect") == state, "fillet context changed")

    def confirm_feature():
        require(_com_value(feature, "GetTypeName2") == "Fillet", "expected a fillet")
        _unique(app, feature, [f for f in _list_features(app, doc) if _com_value(f, "GetTypeName2") == "Fillet"])
        if target:
            require(_matches(app, feature, _resolve(ext, target["fillet"])), "feature reference mismatch")

    guard(before)
    _selected(app, _com_value(doc, "SelectionManager"), ())
    diagnose(app, doc)
    added = _live(app, doc, bindings)
    result["before_volume_mm3"] = _volume(doc, "fillet-edges")
    if mode == "create":
        feature = _create(app, doc, [b.edge for b in bindings], values, lambda: guard(before), result)
        confirm_feature()
        result["feature_id"] = register(feature)
        target = dict(fillet=_capture(app, ext, feature), edges=added, radius_mm=values["radius_mm"],
                      tangent_propagation=values["tangent_propagation"])
    else:
        confirm_feature()
        if mode == "edit":
            target = _edit(app, doc, feature, values, added, guard, before, result)
    if mode != "inspect":
        pre_rebuild = _context(app, doc)
        require(pre_rebuild["configuration"] == before["configuration"], "configuration changed before rebuild")
        guard(pre_rebuild)
        if mode == "edit":
            require(result["mutation"]["committed"] is True and result["rollback_restored"] is True,
                    "commit ownership uncertain")
            try:
                _finish_commit_selection(app, doc, feature, lambda: guard(pre_rebuild), confirm_feature)
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="post-commit-selection", error=str(exc)))
                raise
        _selected(app, _com_value(doc, "SelectionManager"), ())
        result["rebuilt"] = call("EditRebuild3", lambda: _com_value(doc, "EditRebuild3")) is True
        require(result["rebuilt"], "fillet rebuild failed")
        diagnose(app, doc)
        confirm_feature()
    current = _context(app, doc, inspect=mode == "inspect")
    require(current == before if mode == "inspect" else (
        current["update_stamp"] > expected_stamp and current == dict(
            before, modified=True, update_stamp=current["update_stamp"])), "unexpected post-fillet state")
    _selected(app, _com_value(doc, "SelectionManager"), ())
    ref = target["fillet"] if target else _capture(app, ext, feature)
    live = dict(current, update_stamp=current["update_stamp"] + 1)
    restored = dict(current, update_stamp=current["update_stamp"] + 2)

    def enter_read():
        guard(current)
        _selected(app, _com_value(doc, "SelectionManager"), ())

    with access(feature, doc, result, guard=enter_read) as data:
        guard(live)
        result["after"] = _read(app, doc, data, ref, target)
        guard(live)
    guard(restored)
    confirm_feature()
    _selected(app, _com_value(doc, "SelectionManager"), ())
    result["after_volume_mm3"] = _volume(doc, "fillet-edges")
    guard(restored)
    require(result["rollback_restored"] is True and not result["cleanup_errors"], "fillet restoration failed")
    return restored
