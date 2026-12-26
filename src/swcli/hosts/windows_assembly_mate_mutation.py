"""Edit or delete one uniquely identified top-level standard mate."""
from . import windows_assembly_mates as native
from . import windows_assembly_mate_create as common
from .native_trace import native_call
from .windows_feature_depth import _running_command
from .windows_feature_selections import _null_dispatch

STAGE = "assembly-mate-mutation"


def _target(inventory, mate_id):
    matches = [i for i, row in enumerate(inventory.mates) if row["mate_id"] == mate_id]
    native.require(len(matches) == 1, "mate ID does not uniquely identify this writable snapshot",
                   "AssemblyMateNotFound")
    index, = matches
    return index, inventory.tree[index]


def _idle(app):
    native.require(_running_command(app)["ui_active"] is False, "native UI command is active", "CommandInProgress")


def _current(app, before, feature, mate_id, inspect_again):
    current = inspect_again()
    index, target = _target(current, mate_id)
    native.require(native.same(app, feature, target), "mate feature identity changed during staging", "AssemblyMateStale")
    _all_features(app, before, current, None, code="AssemblyMateStale")
    current.verify_context()
    _idle(app)
    return current, index, target


def _meaning(row):
    return {key: row[key] for key in ("name", "kind", "alignment", "endpoints")}


def _all_features(app, before, after, removed, *, code="MateVerificationFailed"):
    expected = [item for i, item in enumerate(before.features) if i != removed]
    native.require(len(expected) == len(before.features) - int(removed is not None)
                   and len(expected) == len(after.features), "complete feature count differs", code)
    seen = set()
    for kind, feature in expected:
        matches = [i for i, (other_kind, other) in enumerate(after.features)
                   if kind == other_kind and native.same(app, feature, other)]
        native.require(len(matches) == 1 and matches[0] not in seen,
                       "an unrelated native feature was removed, replaced or duplicated", code)
        seen.add(matches[0])


def _verify(app, document, before, index, indices, inspect_again, verify_lease, *, removed=None):
    common.verify_rebuild_target(app, document, before.assembly, verify_lease)
    native.require(native.read(document, "EditRebuild3") is True, "native mate rebuild failed", "MateSolveFailed")
    stamp = native.integer(native.read(document, "GetUpdateStamp"), "post-mutation stamp")
    after = inspect_again(stamp)
    common.verify_assembly_change(app, before, after)
    _all_features(app, before, after, removed)
    native.require(len(after.tree) == len(before.tree) - int(removed is not None),
                   "unexpected MateGroup size after mutation", "MateVerificationFailed")
    seen = set()
    edited = None
    for i, row in enumerate(before.mates):
        if i == index and removed is not None:
            continue
        found = native.unique_index(app, before.tree[i], after.tree, "surviving mate feature")
        native.require(found not in seen, "two mates alias one survivor", "MateVerificationFailed")
        seen.add(found)
        observed = after.mates[found]
        expected = _meaning(row)
        if i == index:
            expected["endpoints"] = [dict(end, face_index=face) for end, face in zip(row["endpoints"], indices)]
            edited = observed
        native.require(_meaning(observed) == expected, "mate definition does not match the exact requested change",
                       "MateVerificationFailed")
        common._geometry_check(after, observed)
    common._root_health(document)
    return after, edited


def edit(app, document, before, *, mate_id, indices, inspect_again, commit, verify_lease, mutation):
    native.require(all(row["kind"] in ("coincident", "concentric") for row in before.mates),
                   "dimensional mate editing and deletion require a separate native gate", "UnsupportedAssemblyMateScope")
    index, feature = _target(before, mate_id)
    prior = before.mates[index]
    kind = prior["kind"]
    native.require(tuple(row["face_index"] for row in prior["endpoints"]) != indices,
                   "replacement must change at least one endpoint", "MateTargetMismatch")
    common._root_health(document)
    _idle(app)
    _, surface, interface = common.TYPES[kind]
    faces = common._bindings(before, indices, surface)
    data = native.read(feature, "GetDefinition")
    native.require(data is not None, "mate feature definition is unavailable", "MateEditFailed")
    data = native.OfficialInterfaces(app).bind_dispatch(data, interface)
    native.require(native.integer(native.read(data, "MateAlignment"), "existing definition alignment") == 0,
                   "existing mate definition is not aligned")
    if kind == "concentric":
        native.require(native.read(data, "LockRotation") is False, "existing concentric mate is locked")
    common.stage_entities(data, faces, stage=STAGE)
    common.verify_staged_entities(app, data, faces)
    current, current_index, target = _current(app, before, feature, mate_id, inspect_again)
    native.require(all(native.same(app, a, b) for a, b in zip(faces, common._bindings(current, indices, surface))),
                   "staged endpoint identity changed", "AssemblyMateStale")
    no_component = _null_dispatch()
    commit()
    mutation.update(attempted=True, may_have_changed=True)
    returned = native_call(STAGE, "IFeature.ModifyDefinition",
                           lambda: target.ModifyDefinition(data, document, no_component))
    native.require(returned is True, "ModifyDefinition did not return true", "MateEditFailed")
    mutation["native_succeeded"] = True
    return _verify(app, document, current, current_index, indices, inspect_again, verify_lease)


def _selection(manager):
    return native.integer(native.read(manager, "GetSelectedObjectCount2", -1), "selected object count")


def _selected_target(app, manager, target):
    return _selection(manager) == 1 and native.same(app, native.read(manager, "GetSelectedObject6", 1, -1), target)


def _require_leaf(target):
    native.require(not native.sequence(native.read(target, "GetChildren"), "mate dependent features", native.MAX_FEATURES)
                   and native.read(target, "GetFirstSubFeature") is None,
                   "mate has dependent or absorbed features", "MateDeleteHasDependents")


def delete(app, document, before, *, mate_id, inspect_again, commit, verify_lease, mutation, cleanup_errors):
    native.require(all(row["kind"] in ("coincident", "concentric") for row in before.mates),
                   "dimensional mate editing and deletion require a separate native gate", "UnsupportedAssemblyMateScope")
    _, feature = _target(before, mate_id)
    common._root_health(document)
    current, index, target = _current(app, before, feature, mate_id, inspect_again)
    removed = native.unique_index(app, target, [item for _, item in current.features], "deletion feature inventory")
    _require_leaf(target)
    extension = native.read(document, "Extension")
    manager = native.read(document, "SelectionManager")
    native.require(_selection(manager) == 0, "selection is not empty", "MateSelectionChanged")
    try:
        selected = native_call(STAGE, "IFeature.Select2", lambda: target.Select2(True, 0))
        native.require(selected is True and _selected_target(app, manager, target),
                       "selection does not contain exactly the requested native feature", "MateSelectionChanged")
        native.require_active_assembly(app, document, stage=STAGE)
        native.require(native.document_state(document) == current.assembly,
                       "assembly changed after selecting mate", "AssemblyMateStale")
        _idle(app)
        native.require(_selected_target(app, manager, target), "selected feature changed", "MateSelectionChanged")
        commit()
        mutation.update(attempted=True, may_have_changed=True)
        returned = native_call(STAGE, "IModelDocExtension.DeleteSelection2", lambda: extension.DeleteSelection2(0))
        native.require(returned is True, "DeleteSelection2 did not return true", "MateDeleteFailed")
        mutation["native_succeeded"] = True
    finally:
        try:
            if _selection(manager):
                native.require_active_assembly(app, document, stage=STAGE)
                native.require(_selected_target(app, manager, target),
                               "selection cleanup ownership could not be proved", "MateSelectionChanged")
                native_call(STAGE, "IModelDoc2.ClearSelection2", lambda: document.ClearSelection2(True))
                native.require(_selection(manager) == 0, "owned selection did not clear", "MateSelectionChanged")
        except Exception as error:
            cleanup_errors.append(dict(type=getattr(error, "code", type(error).__name__), message=str(error)))
    native.require(not cleanup_errors, "mate selection cleanup failed", "MateCleanupFailed")
    return _verify(app, document, current, index, None, inspect_again, verify_lease, removed=removed)



def suppress(app, document, feature, configuration, mutation, commit, *, previous, configuration_ids, verify_lease):
    import pythoncom
    from win32com.client import VARIANT

    _idle(app)
    names = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BSTR, (configuration,))
    commit()
    mutation.update(attempted=True, may_have_changed=True)
    returned = native.read(feature, "SetSuppression2", 0, 3, names)
    native.require(returned is True, "named mate suppression failed", "MateSuppressionFailed")
    mutation["native_succeeded"] = True
    common.verify_rebuild_target(app, document, previous, verify_lease, configuration_ids=configuration_ids)
    native.require(native.read(document, "EditRebuild3") is True,
                   "assembly rebuild after suppression failed", "MateSolveFailed")
