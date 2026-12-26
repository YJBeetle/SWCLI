"""Read reference frames and mutate one bounded datum definition on the owning STA."""
from __future__ import annotations

from .. import datum_planes as contract
from ..datum_planes import check_frame, distance, require
from .native_trace import native_call
from .windows import _com_value as get
from .windows_documents import _diagnose_features
from .windows_feature_inspection import _same
from .windows_feature_selections import _null_dispatch
from .windows_reference_planes import as_plane, frame, guard, inventory
from .windows_sketches import _standard_plane


def _match(app, a, b):
    require(a is not None and b is not None, "absent datum identity")
    left, right = _same(app, a, b), _same(app, b, a)
    require(left == right, "asymmetric datum identity")
    return left


def _member(app, planes, expected):
    matches = [item for item in planes if _match(app, item, expected)]
    require(len(matches) == 1, "plane is not a unique member of this part")
    return matches[0]


def _planes(doc):
    items = inventory(doc)
    require(3 <= len(items) <= contract.LIMIT, "expected 3 to 128 reference planes")
    for item in items:
        require(get(item, "IsSuppressed") is False and get(item, "IsRolledBack") is False,
                "suppressed or rolled-back plane")
    return items


def _row(app, feature, primary, register):
    name = get(feature, "Name")
    require(type(name) is str and name.strip(), "unavailable datum display name")
    kinds = [k for k, std in primary.items() if _match(app, std, feature)]
    require(len(kinds) <= 1, "ambiguous standard plane")
    values = frame(feature)
    check_frame(values)
    return dict(name=name, primary=kinds[0] if kinds else "custom",
                plane_to_model=values, feature_id=register(feature))


def _check_definition(app, data, refs, signed):
    masks = [data.Constraint(i) for i in range(3)]
    expected = [128, 128, 0] if len(refs) == 2 else [264 if signed < 0 else 8, 0, 0]
    require(all(type(c) is int for c in masks) and masks == expected,
            f"datum constraints differ: {masks}")
    for i, ref in enumerate(refs):
        require(_match(app, data.Reference(i), ref), "unexpected datum base reference")
        value = data.AngleOrDistance(i)
        amount = 0. if len(refs) == 2 else abs(signed) / 1000
        require(type(value) in (float, int) and abs(value-amount) <= 1e-10,
                "native plane distance differs")
        require(data.ReversedReferenceDirection(i) is (len(refs) == 1 and signed < 0),
                "native datum reference direction differs")
    require(all(data.Reference(i) is None for i in range(len(refs), 3)), "unexpected additional reference")
    return masks


def _put(data, signed):
    # IRefPlaneFeatureData has indexed setters. Use the installed 2025 SP5
    # interface explicitly rather than modifying the COM wrapper's attributes.
    import pythoncom
    from win32com.client.dynamic import DumbDispatch

    iid = pythoncom.MakeIID("{02B5CBF8-5104-41F7-901D-A4DCBA547029}")
    interface = DumbDispatch(data)._oleobj_.QueryInterface(iid, pythoncom.IID_IDispatch)
    for dispid, vt, value in ((19, 5, abs(signed) / 1000), (22, 11, signed < 0)):
        native_call("datum-plane", f"PropertyPut[{dispid}]",
                    lambda: interface.InvokeTypes(dispid, 0, 4, (24, 0), ((3, 1), (vt, 1)), 0, value))


def _check_selection(app, selection, expected):
    count = selection.GetSelectedObjectCount2(-1)
    require(type(count) is int and count == len(expected), "unexpected datum selection count")
    for i, item in enumerate(expected):
        mark = selection.GetSelectedObjectMark(i+1)
        kind = selection.GetSelectedObjectType3(i+1, -1)
        require(type(kind) is int and kind == 4 and type(mark) is int and mark == i
                and _match(app, selection.GetSelectedObject6(i+1, -1), item),
                "datum selection, order or mark changed")


def _clear_owned(app, doc, expected, returned):
    selection = get(doc, "SelectionManager")
    count = selection.GetSelectedObjectCount2(-1)
    require(type(count) is int and count >= 0, "unreadable datum selection")
    if count == 0:
        return
    require(_match(app, get(app, "ActiveDoc"), doc), "active document changed during datum cleanup")
    if returned is not None and count == 1 and _match(app, selection.GetSelectedObject6(1, -1), returned):
        expected = [returned]
    _check_selection(app, selection, expected)
    for i in range(count, 0, -1):
        _check_selection(app, selection, expected[:i])
        selection.DeSelect2(i, -1)
    _check_selection(app, selection, [])


def _healthy(document):
    health = _diagnose_features(document, 10000)
    require(health["healthy"] and not health["truncated"], "datum operation requires a clean feature tree")


def _writable_offset(doc, target):
    children = get(target, "GetChildren")
    require(children is None or isinstance(children, (list, tuple)) and not children,
            "cannot edit a datum used by downstream features")
    require(get(target, "IsFrozen") is False and get(target, "GetOwnerFeature") is None,
            "cannot edit a frozen or absorbed datum")
    count = get(get(doc, "GetEquationMgr"), "GetCount")
    require(type(count) is int and count == 0 and get(get(doc, "Extension"), "HasDesignTable") is False,
            "equation and design table driven edits are unsupported")


def run(app, doc, operation, params, stamp, check_live, resolve, register):
    result = dict(ok=False, action=operation, cleanup_errors=[],
                  mutation=dict(attempted=False, creation_returned=False, may_have_changed=False))
    stage = "preflight"
    selected = []
    target = None
    writing = operation in contract.WRITES

    def fence(current, count=0):
        state, _ = guard(app, doc, current, writing=writing, selection_count=count)
        check_live(current)
        require(state["configuration"] == before["configuration"], "configuration changed during datum operation")
        return state

    def cleanup(label, method):
        try:
            method()
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage=label, error=str(exc)))

    def access(item, previous, edit=False):
        nonlocal stage
        data = get(item, "GetDefinition")
        require(data is not None, "datum definition unavailable")
        stage = "edit-access" if edit else "verify-access"
        result["mutation"].update(attempted=True, may_have_changed=True)
        require(native_call("datum-plane", "AccessSelections",
                            lambda: data.AccessSelections(doc, _null_dispatch())) is True,
                "cannot access plane references")
        committed = False
        try:
            live_stamp = get(doc, "GetUpdateStamp")
            stage = "definition"
            masks = _check_definition(app, data, refs, previous)
            if edit:
                check_live(live_stamp)
                stage = "set-offset"
                _put(data, signed)
                _check_definition(app, data, refs, signed)
                check_live(live_stamp)
                stage = "commit"
                committed = native_call("datum-plane", "ModifyDefinition", lambda:
                                        item.ModifyDefinition(data, doc, _null_dispatch())) is True
                require(committed, "ModifyDefinition refused plane offset")
        finally:
            if not committed:
                cleanup("ReleaseSelectionAccess", lambda: native_call(
                    "datum-plane", "ReleaseSelectionAccess", lambda: get(data, "ReleaseSelectionAccess")))
        require(not result["cleanup_errors"], "could not release datum selections")
        return masks

    try:
        contract.validate_request(operation, params)
        before, ro = guard(app, doc, stamp, writing=writing)
        check_live(stamp)
        items = _planes(doc)
        primary = {k: _member(app, items, _standard_plane(doc, k, primary_only=True)) for k in contract.PRIMARY}

        def row(item):
            return _row(app, item, primary, register)

        if operation == contract.LIST:
            result["planes"] = [row(f) for f in items]
            require(fence(stamp) == before, "part changed during datum listing")
        else:
            _healthy(doc)
            refs = [_member(app, items, resolve(params[k])) for k in ("base_id", "second_id") if k in params]
            anchors = [row(f) for f in refs]
            require(anchors[0]["feature_id"] == params["base_id"], "base plane binding changed")
            origin = anchors[0]["plane_to_model"]
            if len(refs) == 2:
                require(anchors[1]["feature_id"] == params["second_id"] and not _match(app, *refs),
                        "second plane binding changed")
                signed = distance(origin, anchors[1]["plane_to_model"]) / 2
                require(1e-5 <= abs(signed) <= 100000, "coincident or out-of-range mid-plane")
            else:
                signed = params["signed_offset_mm"]
            if operation == contract.EDIT:
                target = _member(app, items, resolve(params["feature_id"]))
                existing = row(target)
                require(existing["primary"] == "custom" and existing["feature_id"] == params["feature_id"]
                        and not _match(app, target, refs[0]), "target is not an editable custom datum")
                _writable_offset(doc, target)
                previous = distance(origin, existing["plane_to_model"])
                require(abs(previous-params["expected_offset_mm"]) <= 1e-6, "stale expected plane offset")
                require(fence(stamp) == before, "part changed before datum edit")
                access(target, previous, edit=True)
                result["previous_offset_mm"] = previous
                _clear_owned(app, doc, [], target)
            else:
                require(len(items) < contract.LIMIT, "datum plane inventory is full")
                arguments = ((128, 0., 128, 0., 0, 0.) if len(refs) == 2
                             else (264 if signed < 0 else 8, abs(signed)/1000, 0, 0., 0, 0.))
                selection = get(doc, "SelectionManager")
                manager = get(doc, "FeatureManager")
                stage = "select"
                for i, item in enumerate(refs):
                    require(fence(stamp, i) == before, "part changed while selecting datum references")
                    _check_selection(app, selection, selected)
                    require(item.Select2(i != 0, i) is True, "datum selection failed")
                    selected.append(item)
                require(fence(stamp, len(refs)) == before, "part changed before datum creation")
                _check_selection(app, selection, selected)
                stage = "insert"
                result["mutation"].update(attempted=True, may_have_changed=True)
                raw = native_call("datum-plane", "InsertRefPlane", lambda: manager.InsertRefPlane(*arguments))
                result["mutation"]["creation_returned"] = raw is not None
                require(raw is not None, "plane creation returned NULL")
                native = as_plane(raw)
                updated = _planes(doc)
                matches = [f for f in updated if _match(app, native, as_plane(get(f, "GetSpecificFeature2")))]
                require(len(updated) == len(items) + 1 and len(matches) == 1
                        and not any(_match(app, matches[0], f) for f in items),
                        "created plane is not a unique new feature")
                target = matches[0]
                result["partial_feature_id"] = register(target)
                owned, selected = selected, []
                _clear_owned(app, doc, owned, target)
            stage = "rebuild"
            fence(get(doc, "GetUpdateStamp"))
            require(native_call("datum-plane", "EditRebuild3", lambda: get(doc, "EditRebuild3")) is True,
                    "datum rebuild failed")
            _healthy(doc)
            stage = "verify"
            fence(get(doc, "GetUpdateStamp"))
            masks = access(target, signed)
            final_stamp = get(doc, "GetUpdateStamp")
            planes = _planes(doc)
            require(len(planes) == len(items) + int(operation == contract.CREATE)
                    and [row(_member(app, planes, f)) for f in refs] == anchors,
                    "datum references changed after rebuild")
            observed = row(_member(app, planes, target))
            require(observed["feature_id"] == result.get("partial_feature_id", params.get("feature_id")),
                    "written plane identity changed")
            actual = distance(origin, observed["plane_to_model"])
            require(abs(actual-signed) <= 1e-6, "native plane position differs")
            _healthy(doc)
            require(fence(final_stamp)["modified"] and final_stamp > stamp, "unchanged datum result")
            stamp = final_stamp
            result.update(plane=observed, base=anchors[0], constraints=masks, signed_offset_mm=actual,
                          references_verified=True, rebuilt=True)
            if len(refs) == 2:
                result["second"] = anchors[1]
            result.pop("partial_feature_id", None)
        result.update(ok=True, update_stamp=stamp, read_only=ro, configuration=before["configuration"])
    except Exception as exc:
        result.update(error=dict(type=type(exc).__name__, message=str(exc), stage=stage))
    finally:
        if selected:
            cleanup("datum-selection", lambda: _clear_owned(app, doc, selected, target))
    return result
