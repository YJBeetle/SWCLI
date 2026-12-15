"""Candidate single-shot Shell edit on the owning STA; never retry or repair.

All observed COM shapes are checked. Unknown selection-access ownership after a
commit attempt is preserved, not guessed by releasing/undoing a second time.
"""

import hashlib
import math
from pathlib import Path

from .. import shell_edit as contract
from .native_trace import native_call
from .windows import _com_value, _error
from .windows_entity_observation import _identical, _single_body, observe_part_faces_with_handles
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_feature_depth import _controls, _running_command
from .windows_feature_inspection import _state, _same, _integer
from .windows_fillets import _check, _null_dispatch, _volume
from .windows_shell_geometry import BOX_FACES, OPENING_FACE, SHELL_FACES, matches_face, matches_faces
from .windows_shells import normalize_shell_direction
from .windows_sketch_inspection import _list_features
from .windows_part_template import _TEMPLATE, check_controls


def _call(name, fn):
    return native_call("shell-edit", name, fn)


def _near(value, expected, tolerance=1e-12):
    return type(value) in (int, float) and math.isfinite(value) and math.isclose(value, expected, rel_tol=0, abs_tol=tolerance)


def _feature_error(feature):
    import pythoncom
    from win32com.client import VARIANT
    warning = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BOOL, False)
    code = _call("Feature.GetErrorCode2", lambda: feature.GetErrorCode2(warning))
    _check(type(code) is int and code == 0 and type(warning.value) is bool and warning.value is False,
           "feature error or warning is present or unreadable")


def _tree(app, document, feature):
    items = list(_list_features(app, document))
    tree = [(item, _com_value(item, "GetTypeName2")) for item in items]
    shells = [item for item, kind in tree if kind == "Shell"]
    _check(len(shells) == 1 and _identical(app, shells[0], feature), "exact unique Shell is no longer present")
    # Do not infer that an unknown feature type is harmless, even with equal volume.
    metadata = {"CommentsFolder", "FavoriteFolder", "HistoryFolder", "SelectionSetFolder", "SensorFolder",
                "DocsFolder", "SurfaceBodyFolder", "SolidBodyFolder", "EnvFolder", "InkMarkupFolder",
                "RefPlane", "OriginProfileFeature", "MaterialFolder", "LightsCameraFolder"}
    types = tuple(kind for _, kind in tree)
    if types[:len(_TEMPLATE)] == _TEMPLATE:
        _check(types[len(_TEMPLATE):] in (("ProfileFeature", "Extrusion", "Shell"),
                                          ("ProfileFeature", "Boss", "Shell")),
               "unexpected feature after standard template")
        check_controls(app, document, tree, read=_com_value, require=_check, identical=_identical)
        kinds = types[-2:]
    else:
        kinds = tuple(kind for kind in types if kind not in metadata | {"ProfileFeature"})
    _check(len(kinds) == 2 and kinds[0] in ("Boss", "Extrusion", "BaseBody") and kinds[1] == "Shell",
           "only the original boss followed by one Shell is supported")
    for item in items:
        _feature_error(item)
    return items


def _guard(app, document, feature, *, read_only=False):
    _check(type(_com_value(document, "GetType")) is int and _com_value(document, "GetType") == 1, "part required")
    state, edit, active = _state(app, document)
    _check(_same(app, active, document) and edit is None and not state["editing"], "idle active part required")
    _check(_com_value(document, "IsOpenedReadOnly") is read_only and
           _com_value(document, "IsOpenedViewOnly") is False, "actual document open mode is unsupported")
    _check(not _running_command(app)["ui_active"], "native command is active")
    selection = _com_value(document, "SelectionManager")
    count = selection.GetSelectedObjectCount2(-1)
    _check(type(count) is int and count == 0, "pre-existing or unknown selection")
    items = _tree(app, document, feature)
    for item in items:
        if _com_value(item, "GetTypeName2") in ("Shell", "Boss", "Extrusion", "BaseBody"):
            controls = _controls(app, document, item)
            _check(controls["configurations"] == [state["configuration"]] and not controls["equation_count"]
                   and not any(controls[k] for k in ("has_design_table", "view_only", "suppressed", "frozen", "rolled_back"))
                   and controls["read_only"] is read_only and not controls["command"]["ui_active"],
                   "unsupported configuration, controls or protected feature state")
    return state, edit, active


def geometry(app, document, thickness):
    expected = SHELL_FACES if thickness == 2 else contract.AFTER_FACES
    observation, bindings = observe_part_faces_with_handles(app, document)
    _check(observation["ok"] and matches_faces(observation["faces"], expected), "shell face set differs")
    body = _single_body(document)
    _check(_com_value(body, "IsSheetMetal") is False and _com_value(body, "Visible") is True,
           "body must be visible and non-sheet-metal")
    faults = _call("Body.Check3", lambda: _com_value(body, "Check3"))
    _check(faults is not None, "Body.Check3 returned no readable fault object; validity is unknown")
    count = _com_value(faults, "Count")
    _check(type(count) is int and count == 0, "body faults are present or unknown")
    ordered = []
    for spec in expected:
        candidates = [(row, binding) for row, binding in zip(observation["faces"], bindings) if matches_face(row, spec)]
        _check(len(candidates) == 1, "face matching is not bijective")
        row, binding = candidates[0]
        loops = _com_value(binding.face, "GetLoopCount")
        _check(type(loops) is int and loops == (2 if spec is expected[-1] else 1), "shell face loop count differs")
        ordered.append(row["surface_geometry"]["plane"]["point_mm"][spec[0]])
    distances = [ordered[5] - ordered[0], ordered[1] - ordered[6], ordered[7] - ordered[2],
                 ordered[3] - ordered[8], ordered[9] - ordered[4]]
    _check(all(_near(v, thickness, 2e-5) for v in distances), "independent wall distances differ")
    volume = _volume(document, "shell-edit")
    _check(_near(volume, 4512 if thickness == 2 else 6288, 1e-5), "shell volume differs")
    return dict(volume_mm3=volume, face_count=11, rim_loop_count=2, wall_distances_mm=distances, body_check_faults=0)


def _definition(app, document, definition, feature, feature_reference, opening_reference, thickness):
    extension = _com_value(document, "Extension")
    resolved_feature = resolve_verified_reference(extension, feature_reference)
    _check(_identical(app, feature, resolved_feature) and _identical(app, resolved_feature, feature), "original Shell identity differs")
    value = _com_value(definition, "Thickness")
    _check(_near(value, thickness / 1000), "native thickness differs")
    _check(normalize_shell_direction(_com_value(definition, "Direction")) == 0, "only inward shells are supported")
    for member, expected in (("FacesRemovedCount", 1), ("GetMultipleThicknessFacesCount", 0)):
        value = _com_value(definition, member)
        _check(type(value) is int and value == expected, "removed/multiple-thickness face count differs")
    removed = _com_value(definition, "FacesRemoved")
    _check(isinstance(removed, (tuple, list)) and len(removed) == 1 and removed[0] is not None, "removed face array differs")
    opening = resolve_verified_reference(extension, opening_reference)
    _check(_identical(app, opening, removed[0]) and _identical(app, removed[0], opening), "original opening identity differs")
    observation, bindings = observe_part_faces_with_handles(app, document)
    _check(observation["ok"] and matches_faces(observation["faces"], BOX_FACES), "rollback must expose the original full box")
    match = [(row, binding) for row, binding in zip(observation["faces"], bindings) if matches_face(row, OPENING_FACE)]
    _check(len(match) == 1 and _identical(app, match[0][1].face, opening)
           and _identical(app, match[0][1].body, _com_value(opening, "GetBody")), "opening belongs to a different face/body")
    _check(_near(_volume(document, "shell-edit-rollback"), 12000, 1e-5), "rollback volume differs")
    return dict(thickness_mm=thickness, direction="inward", removed_faces=1, multiple_thickness_faces=0,
                opening_identity_verified=True, feature_identity_verified=True)


def _failure(result, exc, stage=None):
    if stage:
        result["cleanup_errors"].append(dict(stage=stage, error=str(exc)))
    result.setdefault("error", _error(exc))
    result["ok"] = False


def _stable(app, document, state, edit, active):
    current, new_edit, new_active = _state(app, document)
    _check(current == state and _same(app, edit, new_edit) and _same(app, active, new_active), "native state changed outside the owned scope")


def _read_definition(app, document, feature, feature_ref, opening_ref, thickness, result, *, checkpoint=None):
    definition = _call("GetDefinition(read)", lambda: _com_value(feature, "GetDefinition"))
    _check(definition is not None, "Shell definition is unavailable")
    owned = False
    try:
        if checkpoint:
            checkpoint(0)
        result["mutation"]["scope_attempted"] = True
        result["mutation"]["may_have_changed"] = True
        accessed = _call("AccessSelections(read)", lambda: definition.AccessSelections(document, _null_dispatch()))
        _check(accessed is True, "Shell selection access is unknown or failed")
        owned = True
        if checkpoint:
            checkpoint(1)
        evidence = _definition(app, document, definition, feature, feature_ref, opening_ref, thickness)
        if checkpoint:
            checkpoint(1)
        return evidence
    except Exception as exc:
        _failure(result, exc)
        raise
    finally:
        if owned:
            # Keep the first observation error separate from a release failure.
            first_error = "error" in result
            try:
                _call("ReleaseSelectionAccess(read)", lambda: _com_value(definition, "ReleaseSelectionAccess"))
                if checkpoint:
                    result["release_completed"] = True
            except Exception as exc:
                _failure(result, exc, "release-read")
                if not first_error:
                    raise


def _empty(action):
    return dict(ok=False, action=action, mutation={key: False for key in contract.MUTATION},
                cleanup_errors=[], native_acceptance="pending")


def set_shell_thickness(*, app, document, feature, opening_reference, thickness_mm, check_context, consume):
    result = _empty(contract.EDIT)
    before = None
    definition = None
    owned = False
    feature_ref = None
    try:
        contract.target(thickness_mm)
        before, edit, active = _guard(app, document, feature)
        check_context(before["update_stamp"])
        result["before_volume_mm3"] = geometry(app, document, 2)["volume_mm3"]
        extension = _com_value(document, "Extension")
        feature_ref = capture_verified_reference(app, extension, feature)
        _stable(app, document, before, edit, active)
        check_context(before["update_stamp"])
        definition = _call("GetDefinition(edit)", lambda: _com_value(feature, "GetDefinition"))
        _check(definition is not None, "Shell definition is unavailable")
        _stable(app, document, before, edit, active)
        check_context(before["update_stamp"])
        # Burn before the first possibly state-changing call, including rollback.
        consume()
        result["mutation"].update(scope_attempted=True, may_have_changed=True)
        accessed = _call("AccessSelections(edit)", lambda: definition.AccessSelections(document, _null_dispatch()))
        _check(accessed is True, "Shell selection access is unknown or failed")
        owned = True
        scoped, scope_edit, scope_active = _state(app, document)
        _check(scoped["configuration"] == before["configuration"] and not scoped["editing"]
               and _same(app, scope_active, active), "rollback changed configuration/edit/foreground")
        _definition(app, document, definition, feature, feature_ref, opening_reference, 2)
        check_context(scoped["update_stamp"])
        _stable(app, document, scoped, scope_edit, scope_active)
        result["mutation"]["staging_attempted"] = True
        _call("Shell.Thickness.set", lambda: setattr(definition, "Thickness", .003))
        _check(_near(_com_value(definition, "Thickness"), .003), "Thickness setter readback differs")
        # Non-thickness fields and original opening must remain exact after staging.
        _definition(app, document, definition, feature, feature_ref, opening_reference, 3)
        _stable(app, document, scoped, scope_edit, scope_active)
        check_context(scoped["update_stamp"])
        result["mutation"]["commit_attempted"] = True
        owned = False  # Never guess ownership or double-release after an attempted commit.
        committed = _call("Feature.ModifyDefinition", lambda: feature.ModifyDefinition(definition, document, _null_dispatch()))
        _check(committed is True, "ModifyDefinition failed or returned an unknown value; no retry")
        result["mutation"]["committed"] = True
        _check(_call("EditRebuild3", lambda: _com_value(document, "EditRebuild3")) is True, "edited Shell did not rebuild")
        _guard(app, document, feature)
        result["definition"] = _read_definition(app, document, feature, feature_ref, opening_reference, 3, result)
        result["geometry"] = geometry(app, document, 3)
        _guard(app, document, feature)
        result["readback_reference"] = contract.encode_readback(feature_ref, opening_reference, before["configuration"])
        result["ok"] = True
    except Exception as exc:
        _failure(result, exc)
    finally:
        if owned:
            try:
                _call("ReleaseSelectionAccess(abort-before-commit)", lambda: _com_value(definition, "ReleaseSelectionAccess"))
            except Exception as exc:
                _failure(result, exc, "release-before-commit")
        if before is not None:
            try:
                final, final_edit, final_active = _state(app, document)
                if final != before:
                    result["mutation"]["may_have_changed"] = True
                _check(final["configuration"] == before["configuration"] and _same(app, edit, final_edit)
                       and _same(app, active, final_active)
                       and _integer(_com_value(document, "SelectionManager").GetSelectedObjectCount2(-1), "final selection count") == 0,
                       "final native context was not restored")
            except Exception as exc:
                result["mutation"]["may_have_changed"] = True
                _failure(result, exc, "final-state")
    return result


def inspect_shell(*, app, document, readback_reference):
    """Passive observations cannot prove the identity of a removed face."""
    result = _empty(contract.INSPECT)
    result["error"] = dict(type="ShellOpeningAccessRequired",
                           message="Opening identity requires temporary rollback. "
                                   "Use feature.verify-shell-opening with an explicit lease and stamp.")
    return result


def _saved_part(document):
    path = Path(_com_value(document, "GetPathName"))
    _check(path.is_absolute() and path.suffix.lower() == ".sldprt" and path.is_file()
           and not path.is_symlink() and path.stat().st_size > 0, "saved part file required")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return path, digest.hexdigest()


def verify_shell_opening(*, app, document, readback_reference, expected_update_stamp, check_context):
    """One acknowledged rollback on a clean, active, read-only saved part."""
    result = _empty(contract.VERIFY)
    before = saved = None

    def checkpoint(step):
        stamp = expected_update_stamp + step
        _check(_com_value(document, "IsOpenedReadOnly") is True
               and _com_value(document, "IsOpenedViewOnly") is False,
               "read-only mode changed during opening verification")
        count = _com_value(document, "SelectionManager").GetSelectedObjectCount2(-1)
        _check(type(count) is int and count == 0, "unexpected selection in verification scope")
        _check(Path(_com_value(document, "GetPathName")) == saved[0], "saved part path changed")
        check_context(stamp)
        _stable(app, document, dict(before, update_stamp=stamp), edit, active)
        result[("initial_stamp", "access_stamp", "final_stamp")[step]] = stamp

    try:
        feature_ref, opening_ref, configuration = contract.decode_readback(readback_reference)
        check_context(expected_update_stamp)
        feature = resolve_verified_reference(_com_value(document, "Extension"), feature_ref)
        before, edit, active = _guard(app, document, feature, read_only=True)
        _check(before["configuration"] == configuration and before["modified"] is False
               and before["update_stamp"] == expected_update_stamp, "reopen configuration/dirty state/stamp differs")
        saved = _saved_part(document)
        checkpoint(0)
        result["definition"] = _read_definition(
            app, document, feature, feature_ref, opening_ref, 3, result, checkpoint=checkpoint)
        checkpoint(2)
        _guard(app, document, feature, read_only=True)
        result["geometry"] = geometry(app, document, 3)
        _guard(app, document, feature, read_only=True)
        resolved = resolve_verified_reference(_com_value(document, "Extension"), feature_ref)
        _check(_identical(app, feature, resolved) and _identical(app, resolved, feature),
               "Shell identity changed after release")
        result.update(ok=True, readback_reference=readback_reference, read_only=True, model_sha256=saved[1])
    except Exception as exc:
        _failure(result, exc)
    finally:
        if before is not None and saved is not None:
            try:
                _check(_saved_part(document) == saved, "saved model bytes changed")
                checkpoint(2 if result["mutation"]["scope_attempted"] else 0)
            except Exception as exc:
                result["mutation"]["may_have_changed"] = True
                _failure(result, exc, "readback-state")
    return result
