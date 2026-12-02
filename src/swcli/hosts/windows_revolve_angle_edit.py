"""Internal native calibration for editing the fixed offset boss from 120° to 90°."""

import math

from ..revolve_geometry import (OFFSET_RECTANGLE_POINTS_MM, OFFSET_REVOLVE_EDIT_ANGLE,
                                STANDARD_PLANE_REVOLVE_ANGLE, offset_rectangle_expectation,
                                verify_sector_metrics)
from .native_trace import native_call
from .windows import _com_value
from .windows_documents import _diagnose_features
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _same, _state
from .windows_feature_selections import _null_dispatch
from .windows_measurements import measure_part_windows
from .windows_rectangle_profiles import observe_rectangle_profile
from .windows_revolves import (_native_constants, _require, _require_standard_origin_plane,
                               observe_offset_rectangle_axis, observe_revolve_definition)
from .windows_sketch_inspection import _list_features


def observe_offset_revolve(app, document, feature, angle_deg):
    constants = _native_constants(app)
    _require(constants is not None, "UnsupportedRevolveCalibration", "native 33.5.0 constants required")
    features = tuple(_list_features(app, document))
    revolves = [item for item in features if _com_value(item, "GetTypeName2") == "Revolution"]
    _require(len(revolves) == 1 and _same(app, feature, revolves[0]),
             "RevolveFeatureConflict", "expected the exact sole native Revolution")
    profile_feature = _com_value(feature, "GetFirstSubFeature")
    _require(profile_feature is not None and _com_value(profile_feature, "GetTypeName2") == "ProfileFeature"
             and _com_value(profile_feature, "GetNextSubFeature") is None,
             "RevolveProfileConflict", "expected one absorbed profile")
    sketch = _com_value(profile_feature, "GetSpecificFeature2")
    transform = tuple(_com_value(_com_value(sketch, "ModelToSketchTransform"), "ArrayData"))
    _require_standard_origin_plane(app, document, sketch, transform, front_only=True)
    axis = observe_offset_rectangle_axis(sketch, observe_rectangle_profile(sketch))
    definition = observe_revolve_definition(
        app, document, feature, axis, constants, angle_deg=angle_deg,
        expected_axis_points_mm=OFFSET_RECTANGLE_POINTS_MM, construction_axis=True)
    diagnostics = _diagnose_features(document, 500)
    _require(diagnostics["healthy"] is True and diagnostics["truncated"] is False,
             "ModelInvalid", "revolve model diagnostics are unhealthy")
    measured = measure_part_windows(document=document)
    _require(measured["ok"] is True and len(tuple(document.GetBodies2(-1, False) or ())) == 1,
             "RevolveGeometryMismatch", "revolve must have exactly one measurable body")
    verify_sector_metrics(measured["metrics"], offset_rectangle_expectation(angle_deg))
    return dict(definition=definition, metrics=measured["metrics"], diagnostics=diagnostics), axis


def edit_offset_revolve_angle(app, document, feature, *, expected_update_stamp, angle_deg, evidence):
    """Mutate a disposable fixture. The caller owns the document and evidence."""
    mutation = evidence["mutation"] = dict(setter_attempted=False, commit_attempted=False, committed=False)
    _require(type(angle_deg) in (int, float) and angle_deg == OFFSET_REVOLVE_EDIT_ANGLE,
             "UnsupportedRevolveEditAngle", "offset edit requires a 90 degree target")
    before, edit, foreground = _state(app, document)
    _require(before["update_stamp"] == expected_update_stamp, "DocumentUpdateConflict", "stale document stamp")
    _require(not before["editing"] and _same(app, document, foreground),
             "DocumentNotActive", "part must be active outside sketch edit")
    _require(_com_value(document, "IsOpenedReadOnly") is False
             and _com_value(document, "IsOpenedViewOnly") is False,
             "DocumentReadOnly", "angle edit requires writable part access")
    _require(_com_value(document, "GetType") == 1 and _com_value(document, "GetConfigurationCount") == 1,
             "UnsupportedRevolveConfiguration", "angle edit requires a single-configuration part")
    _require(not _running_command(app)["ui_active"] and
             _com_value(document, "SelectionManager").GetSelectedObjectCount2(-1) == 0,
             "RevolveEditStateConflict", "angle edit requires no active command or selection")
    original, axis = observe_offset_revolve(app, document, feature, STANDARD_PLANE_REVOLVE_ANGLE)
    evidence["before"] = original
    current, current_edit, current_foreground = _state(app, document)
    stamp_delta = current["update_stamp"] - before["update_stamp"]
    _require(stamp_delta in (0, 2) and current == dict(before, update_stamp=current["update_stamp"])
             and _same(app, edit, current_edit) and _same(app, foreground, current_foreground),
             "DocumentUpdateConflict", "state changed during revolve preflight")

    data = _com_value(feature, "GetDefinition")
    try:
        _require(data.AccessSelections(document, _null_dispatch()) is True,
                 "RevolveSelectionAccessFailed", "could not access the edit definition")
        _require(_same(app, _com_value(data, "Axis"), axis) and
                 math.isclose(data.GetRevolutionAngle(True), math.radians(STANDARD_PLANE_REVOLVE_ANGLE),
                              abs_tol=1e-12, rel_tol=0),
                 "RevolveDefinitionMismatch", "edit definition changed before staging")
        mutation["setter_attempted"] = True
        native_call("revolve-angle-edit", "SetRevolutionAngle",
                    lambda: data.SetRevolutionAngle(True, math.radians(angle_deg)))
        _require(math.isclose(data.GetRevolutionAngle(True), math.radians(angle_deg), abs_tol=1e-12, rel_tol=0),
                 "RevolveDefinitionMismatch", "staged angle differs")
        mutation["commit_attempted"] = True
        mutation["committed"] = native_call(
            "revolve-angle-edit", "ModifyDefinition",
            lambda: feature.ModifyDefinition(data, document, _null_dispatch())) is True
        _require(mutation["committed"], "RevolveEditFailed", "native definition commit did not return true")
    finally:
        if not mutation["committed"]:
            import sys
            primary = sys.exc_info()[1]
            try:
                _com_value(data, "ReleaseSelectionAccess")
            except Exception as exc:
                evidence["cleanup_error"] = str(exc)
                if primary is None:
                    raise
    _require(_com_value(document, "EditRebuild3") is True, "ModelInvalid", "edited revolve did not rebuild")
    observed, observed_axis = observe_offset_revolve(app, document, feature, angle_deg)
    evidence["after"] = observed
    _require(_same(app, observed_axis, axis) and
             dict(observed["definition"], angle_rad=original["definition"]["angle_rad"]) == original["definition"],
             "RevolveDefinitionMismatch", "revolve bindings or settings changed beyond the angle")
