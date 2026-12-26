"""Single-configuration part feature state transitions, without cascade flags."""

from ..feature_lifecycle import OP, require
from .native_trace import native_call
from .windows import _com_value as get, _dispatch
from .windows_documents import _diagnose_features
from .windows_feature_inspection import _boolean, _integer, _state, _string, _types
from .windows_fillets import _supported_chamfer_host
from .windows_full_circle import _count, _guard, _match
from .windows_sketch_inspection import _feature_id, _list_features


def _inventory(app, document):
    rows = {}
    for item in _list_features(app, document):
        key = _feature_id(item)
        name = _string(get(item, "Name"), "feature name")
        require(get(item, "IsRolledBack") is False, "part must be at the end of its feature tree")
        rows[key] = (item, name, _types(item), _boolean(get(item, "IsSuppressed"), "IsSuppressed"))
    return rows


def _relations(app, target, member, rows):
    raw = get(target, member)
    if raw is None:
        return {}
    require(isinstance(raw, (list, tuple)) and len(raw) <= len(rows), "invalid " + member)
    result = {}
    for value in raw:
        require(value is not None, "missing dependency")
        item = _dispatch(value)
        key = _feature_id(item)
        require(key in rows and key not in result and key != _feature_id(target), "ambiguous dependency")
        _match(app, item, rows[key][0], member)
        result[key] = rows[key][1]
    return result


def _leaf(app, target, rows, result):
    change = result["change"]
    require(get(target, "GetOwnerFeature") is None, "cannot edit an absorbed feature")
    children = _relations(app, target, "GetChildren", rows)
    parents = _relations(app, target, "GetParents", rows)
    result.update(dependent_names=list(children.values()), parent_names=list(parents.values()))
    require(not children, "dependent features prevent a non-cascading change")
    require(all(not rows[key][3] for key in parents), "suppressed parent")
    if change == "delete":
        require(get(target, "GetFirstSubFeature") is None, "cannot delete a feature with absorbed geometry")
    return frozenset(parents)


def _names(configuration):
    import pythoncom
    from win32com.client import VARIANT
    return VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BSTR, (configuration,))


def _selected(app, manager, target):
    require(_count(manager) == 1 and _integer(manager.GetSelectedObjectMark(1), "selection mark") == 0,
            "expected only the requested feature selection")
    _match(app, manager.GetSelectedObject6(1, -1), target, "selected feature")


def _healthy(document):
    diagnostics = _diagnose_features(document, 1000)
    require(diagnostics["healthy"] and not diagnostics["truncated"], "healthy complete tree required")


def change(app, document, target, result, guard):
    change = result["change"]
    mutation = result["mutation"]
    require(_supported_chamfer_host(app), "requires SOLIDWORKS 2025 SP5 on Windows")
    require(_integer(get(document, "GetType"), "document type") == 1, "part required")
    initial = _state(app, document)[0]
    selection = get(document, "SelectionManager")
    require(_guard(app, document, initial) == initial and _count(selection) == 0, "idle unselected part required")
    require(get(get(document, "Extension"), "HasDesignTable") is False and
            _integer(get(get(document, "GetEquationMgr"), "GetCount"), "equation count") == 0,
            "equations and design tables are not supported")
    _healthy(document)
    rows = _inventory(app, document)
    key = _feature_id(target)
    require(key in rows, "registered feature is absent")
    current, name, kinds, suppressed = rows[key]
    _match(app, target, current, "registered feature")
    require((name, kinds[1]) == (result["expected_name"], result["expected_type"]), "feature name or type changed")
    result["before_state"] = "suppressed" if suppressed else "active"
    require(suppressed == (change == "unsuppress"), "unexpected prior suppression state")
    parents = _leaf(app, current, rows, result)

    def ready():
        require(_guard(app, document, initial) == initial, "part changed before feature edit")
        require(_feature_id(current) == key and get(current, "Name") == name and _types(current) == kinds
                and get(current, "IsSuppressed") is suppressed, "target changed")
        _match(app, current, target, "registered target")
        guard(initial["update_stamp"])

    def commit(method, write):
        mutation.update(attempted=True, may_have_changed=True)
        returned = native_call(OP, method, write)
        require(returned is True, method + (" returned false" if returned is False else " returned an unknown status"))
        mutation["native_succeeded"] = True

    if change == "delete":
        extension = get(document, "Extension")
        ready()
        require(_count(selection) == 0, "unexpected selection before delete")
        try:
            require(native_call(OP, "Select2", lambda: current.Select2(True, 0)) is True, "feature selection failed")
            require(_leaf(app, current, rows, result) == parents, "parents changed")
            ready()
            _selected(app, selection, current)
            commit("DeleteSelection2", lambda: extension.DeleteSelection2(0))
        finally:
            try:
                if _count(selection):
                    _match(app, get(app, "ActiveDoc"), document, "cleanup document")
                    _selected(app, selection, current)
                    native_call(OP, "ClearSelection2", lambda: document.ClearSelection2(True))
                    require(_count(selection) == 0, "failed to release selection")
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="selection", error=str(exc)))
        require(not result["cleanup_errors"], "selection cleanup failed")
    else:
        names = _names(initial["configuration"])
        action = 0 if change == "suppress" else 1
        ready()
        require(_count(selection) == 0, "selection changed")
        commit("SetSuppression2", lambda: current.SetSuppression2(action, 3, names))

    _guard(app, document, initial)
    require(_count(selection) == 0, "selection changed after feature change")
    mutation["rebuilt"] = native_call(OP, "EditRebuild3", lambda: get(document, "EditRebuild3")) is True
    require(mutation["rebuilt"], "rebuild failed")
    final = _guard(app, document, initial)
    require(_integer(get(document, "GetType"), "document type") == 1, "part required after feature change")
    require(final["modified"] and final["update_stamp"] > initial["update_stamp"] >= 0,
            "feature update stamp did not advance")
    _healthy(document)
    after = _inventory(app, document)
    expected = [identity for identity in rows if change != "delete" or identity != key]
    require(list(after) == expected, "unexpected feature inventory change")
    for identity, (item, new_name, new_types, state) in after.items():
        old, old_name, old_types, old_state = rows[identity]
        _match(app, item, old, "surviving feature")
        require((new_name, new_types) == (old_name, old_types) and
                state is (not old_state if identity == key else old_state), "unexpected feature state change")
    if key in after:
        require(_leaf(app, after[key][0], after, result) == parents, "feature dependencies changed")
    require(_guard(app, document, initial) == final and _count(selection) == 0, "part changed during verification")
    result["after_state"] = "deleted" if change == "delete" else ("suppressed" if after[key][3] else "active")
    return final["update_stamp"]
