"""Internal calibration for one inward shell on a fixed single-solid box."""

import math

from .native_trace import native_call
from .windows import _com_value, _error
from .windows_documents import _diagnose_features
from .windows_entity_observation import FaceBinding, _identical, observe_part_faces_with_handles
from .windows_entity_references import capture_verified_reference
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _same, _state
from .windows_fillets import _check, _null_dispatch, _volume
from .windows_owned_selection import OwnedSelection
from .windows_shell_geometry import (
    BOX_FACES, INPUT_VOLUME_MM3, OPENING_FACE, SHELL_FACES, SHELL_VOLUME_MM3,
    THICKNESS_MM, matches_face, matches_faces,
)
from .windows_sketches import _features


def shell_features(document):
    return [feature for feature in _features(document)
            if _com_value(feature, "GetTypeName2") == "Shell"]


def observe_shell_geometry(app, document, result):
    observation, bindings = observe_part_faces_with_handles(app, document)
    result["faces"] = observation
    _check(observation["ok"] and matches_faces(observation["faces"], SHELL_FACES),
           "shell faces differ from the expected inward shell")
    rim = next(binding.face for row, binding in zip(observation["faces"], bindings)
               if matches_face(row, SHELL_FACES[-1]))
    result["rim_loop_count"] = _com_value(rim, "GetLoopCount")
    _check(type(result["rim_loop_count"]) is int and result["rim_loop_count"] == 2,
           "opening rim must have one exterior and one interior loop")
    result["volume_mm3"] = _volume(document, "feature-shell")
    _check(math.isclose(result["volume_mm3"], SHELL_VOLUME_MM3, rel_tol=0, abs_tol=1e-5),
           "solid volume differs from the expected inward shell")


def normalize_shell_direction(value):
    # The installed help specifies integers; SW2025 late-bound COM returns bool.
    _check(type(value) in (bool, int) and value in (0, 1), "native shell direction is unreadable")
    return int(value)


def observe_shell_definition(app, document, feature, result, cleanup_errors, *, binding=None):
    call = lambda name, fn: native_call("feature-shell", name, fn)
    _check(_com_value(feature, "GetTypeName2") == "Shell", "feature is not a native shell")
    definition = call("GetDefinition", lambda: _com_value(feature, "GetDefinition"))
    _check(definition is not None, "native shell definition is absent")
    try:
        _check(call("AccessSelections", lambda: definition.AccessSelections(document, _null_dispatch())) is True,
               "native shell selection access failed")
        result.update(
            thickness_m=_com_value(definition, "Thickness"),
            direction_raw=_com_value(definition, "Direction"),
            removed_faces=_com_value(definition, "FacesRemovedCount"),
            multiple_thickness_faces=_com_value(definition, "GetMultipleThicknessFacesCount"),
        )
        thickness = result["thickness_m"]
        _check(type(thickness) in (int, float) and
               math.isclose(thickness, THICKNESS_MM / 1000, rel_tol=0, abs_tol=1e-12),
               "native wall thickness differs")
        result["direction"] = normalize_shell_direction(result["direction_raw"])
        _check(result["direction"] == 0 and
               type(result["removed_faces"]) is int and result["removed_faces"] == 1 and
               type(result["multiple_thickness_faces"]) is int and result["multiple_thickness_faces"] == 0,
               "native shell direction or target counts are unreadable or out of scope")
        faces = _com_value(definition, "FacesRemoved")
        _check(isinstance(faces, (tuple, list)) and len(faces) == 1,
               "native removed face array is ambiguous")
        observation, prior = observe_part_faces_with_handles(app, document)
        _check(observation["ok"] and matches_faces(observation["faces"], BOX_FACES),
               "shell rollback does not expose the exact box")
        opening = next(item for row, item in zip(observation["faces"], prior)
                       if matches_face(row, OPENING_FACE))
        _check(_identical(app, opening.face, faces[0]) and
               capture_verified_reference(app, _com_value(document, "Extension"), faces[0]) == opening.reference and
               (binding is None or opening.reference == binding.reference),
               "native removed face does not identify the requested opening")
        result["opening_face_verified"] = True
    finally:
        try:
            call("ReleaseSelectionAccess", lambda: _com_value(definition, "ReleaseSelectionAccess"))
        except Exception as exc:
            cleanup_errors.append(dict(stage="ReleaseSelectionAccess", error=_error(exc)))
    _check(not cleanup_errors, "shell selection access release failed")


def create_box_shell_windows_with_handle(*, app, document, binding, thickness_mm):
    result = dict(ok=False, action="feature.shell", cleanup_errors=[],
                  mutation=dict(attempted=False, may_have_changed=False, feature_identified=False))
    feature = before = selection = None
    owned = None
    try:
        _check(type(thickness_mm) in (int, float) and thickness_mm == THICKNESS_MM,
               "fixed shell requires 2 mm thickness")
        _check(isinstance(binding, FaceBinding), "exact face binding is required")
        _check(_com_value(document, "GetType") == 1, "shell requires a part")
        before, edit_before, foreground = _state(app, document)
        _check(_same(app, document, foreground) and not before["editing"] and
               not _running_command(app)["ui_active"], "shell requires an idle active part")
        _check(_com_value(document, "IsOpenedReadOnly") is False and
               _com_value(document, "IsOpenedViewOnly") is False, "part is not writable")
        names = _com_value(document, "GetConfigurationNames")
        _check(isinstance(names, (list, tuple)) and list(names) == [before["configuration"]],
               "shell requires exactly one configuration")
        selection = _com_value(document, "SelectionManager")
        count = selection.GetSelectedObjectCount2(-1)
        _check(type(count) is int and count == 0, "pre-existing or unreadable selection")
        observation, bindings = observe_part_faces_with_handles(app, document)
        result["before_faces"] = observation
        _check(observation["ok"] and matches_faces(observation["faces"], BOX_FACES),
               "shell requires the centered 40 x 30 x 10 mm box")
        opening = next(item for row, item in zip(observation["faces"], bindings)
                       if matches_face(row, OPENING_FACE))
        _check(_identical(app, opening.face, binding.face) and
               _identical(app, opening.body, binding.body) and opening.reference == binding.reference,
               "requested face does not identify the sole allowed opening")
        result["before_volume_mm3"] = _volume(document, "feature-shell")
        _check(math.isclose(result["before_volume_mm3"], INPUT_VOLUME_MM3, rel_tol=0, abs_tol=1e-5),
               "box volume differs")
        _check(not shell_features(document), "existing native shell is out of scope")
        data = _com_value(selection, "CreateSelectData")
        # Installed IModelDoc2.InsertFeatureShell help specifies mark 1 for removed faces.
        data.Mark = 1
        owned = OwnedSelection(app, document, selection)
        _check(owned.append(1, opening.face, lambda: native_call(
            "feature-shell", "Face.Select4", lambda: opening.face.Select4(True, data))),
               "opening face selection failed")
        checks = (selection.GetSelectedObjectCount2(-1), selection.GetSelectedObjectCount2(1),
                  selection.GetSelectedObjectMark(1))
        state, edit, active = _state(app, document)
        _check(all(type(value) is int for value in checks) and checks == (1, 1, 1) and
               _identical(app, selection.GetSelectedObject6(1, 1), opening.face) and
               state == before and _same(app, edit_before, edit) and _same(app, foreground, active),
               "selected face, selection mark or document state differs")
        result["selected_mark"] = checks[-1]
        result["mutation"].update(attempted=True, may_have_changed=True)
        native_call("feature-shell", "IModelDoc2.InsertFeatureShell",
                    lambda: document.InsertFeatureShell(thickness_mm / 1000, False))
        created = shell_features(document)
        _check(len(created) == 1, "native shell feature could not be uniquely identified")
        feature = created[0]
        result["feature"] = dict(name=_com_value(feature, "Name"), type=_com_value(feature, "GetTypeName2"))
        result["mutation"]["feature_identified"] = True
        try:
            owned.clear(feature)
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage="clear-selection", error=_error(exc)))
            raise
        observe_shell_definition(app, document, feature, result.setdefault("definition", {}),
                                 result["cleanup_errors"], binding=opening)
        _check(selection.GetSelectedObjectCount2(-1) == 0, "selection changed after shell observation")
        _check(native_call("feature-shell", "EditRebuild3", lambda: _com_value(document, "EditRebuild3")) is True,
               "shell rebuild failed")
        result["diagnostics"] = _diagnose_features(document, 200)
        _check(result["diagnostics"]["healthy"] is True and result["diagnostics"]["truncated"] is False,
               "shell diagnostics are unhealthy or incomplete")
        observe_shell_geometry(app, document, result.setdefault("geometry", {}))
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        for stage in ("clear-selection", "check-state"):
            try:
                if stage == "clear-selection" and owned is not None:
                    owned.clear()
                if stage == "check-state" and before is not None:
                    state, edit, active = _state(app, document)
                    if state != before or not _same(app, edit_before, edit) or not _same(app, foreground, active):
                        result["mutation"]["may_have_changed"] = True
                    _check(state["configuration"] == before["configuration"] and
                           _same(app, edit_before, edit) and _same(app, foreground, active) and
                           (owned is None or selection.GetSelectedObjectCount2(-1) == 0),
                           "shell did not restore configuration, foreground, edit or selection state")
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage=stage, error=_error(exc)))
    result["ok"] = "error" not in result and not result["cleanup_errors"]
    return result, feature
