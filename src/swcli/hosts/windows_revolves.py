"""Bounded, calibrated native Windows revolve on the owning COM STA.

Internal calibration uses the same candidate without creating a public bypass.
No retries, rollback, save, implicit sketch edit or preference changes.
"""

import math

from ..revolve_geometry import (validate_revolve_intent, cylinder_expectation,
                                verify_cylinder_metrics, sector_expectation, verify_sector_metrics,
                                PARTIAL_REVOLVE_ANGLES, PARTIAL_REVOLVE_AXIS_DIRECTION,
                                PARTIAL_REVOLVE_ROTATION_SIGN, STANDARD_PLANE_REVOLVE_ANGLE,
                                calibrated_revolve_frame, calibrated_revolve_plane,
                                public_revolve_intent_supported, OFFSET_RECTANGLE_BOUNDS_MM,
                                OFFSET_RECTANGLE_AXIS_MM, OFFSET_RECTANGLE_POINTS_MM,
                                offset_rectangle_expectation, offset_revolve_intent)
from .native_trace import native_call
from .windows import _com_value, _error
from .windows_documents import _diagnose_features
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _state, _same, _FeatureError
from .windows_feature_selections import _null_dispatch
from .windows_measurements import measure_part_windows
from .windows_rectangle_profiles import observe_rectangle_profile, _point_mm
from .windows_sketches import _standard_plane, _unabsorbed_profile



# Official SW2025 SP5 TLB + native save/reopen calibration:
# head 32812cb, run 42262911836, artifact 13526809695,
# sha256:69aca5b8480ed3f14547ba36e85a23730b042068c32854b6e87541fa1eeb3ac1.
# Installed SW 33.5.0 IRefPlane identity observed in both plane controls.
_REF_PLANE_IID = "{83A33D84-27C5-11CE-BFD4-00400513BB57}"
_CALIBRATED_CONSTANTS = {"swEndCondBlind": 0, "swThinWallOneDirection": 0,
                         "swRevolveTypeOneDirection": 0, "swSelSKETCHSEGS": 10}


def _native_constants(app):
    """Exact tested native Windows revision only; unknown detection closes."""
    import ctypes
    import sys
    if sys.platform != "win32":
        return None
    try:
        library = ctypes.WinDLL("ntdll")
        if getattr(library, "wine_get_version", None) is not None:
            return None
        if _com_value(app, "RevisionNumber") != "33.5.0":
            return None
    except (AttributeError, OSError):
        return None
    return dict(_CALIBRATED_CONSTANTS)


def _require(condition, code, message):
    if not condition:
        raise _FeatureError(code, message)


def _failure(result, exc):
    result["error"] = (dict(type=exc.code, message=str(exc))
                       if hasattr(exc, "code") else _error(exc))


def observe_revolve_definition(app, document, feature, axis, constants, evidence=None, *,
                               angle_deg=360, expected_axis_points_mm=None, construction_axis=False):
    """Owned access/release; exact native axis identity and full definition readback."""
    result = evidence if evidence is not None else {}
    result["cleanup_errors"] = []
    data = _com_value(feature, "GetDefinition")
    _require(data is not None, "RevolveDefinitionUnavailable", "native revolve definition is absent")
    try:
        _require(data.AccessSelections(document, _null_dispatch()) is True,
                 "RevolveSelectionAccessFailed", "native revolve selection access refused")
        result.update(angle_rad=data.GetRevolutionAngle(True),
                      reverse=_com_value(data, "ReverseDirection"),
                      kind=_com_value(data, "Type"), boss=_com_value(data, "IsBossFeature"),
                      thin=_com_value(data, "IsThinFeature"), merge=_com_value(data, "Merge"),
                      axis_type=_com_value(data, "GetAxisType"),
                      contour_count=_com_value(data, "GetContoursCount"))
        _require(type(result["angle_rad"]) in (int, float) and math.isfinite(result["angle_rad"]) and
                 math.isclose(result["angle_rad"], math.radians(angle_deg), rel_tol=0, abs_tol=1e-12) and
                 result["reverse"] is False and result["boss"] is True and
                 result["thin"] is False and result["merge"] is True and
                 type(result["kind"]) is int and result["kind"] == constants["swRevolveTypeOneDirection"] and
                 type(result["axis_type"]) is int and result["axis_type"] == constants["swSelSKETCHSEGS"] and
                 type(result["contour_count"]) is int and result["contour_count"] == 0,
                 "RevolveDefinitionMismatch", "native solid revolve settings differ from explicit request")
        native_axis = _com_value(data, "Axis")
        _require(_same(app, native_axis, axis), "RevolveAxisMismatch", "native axis is not the exact selected sketch segment")
        result["axis_matches"] = True
        if construction_axis:
            _require(_com_value(native_axis, "ConstructionGeometry") is True,
                     "RevolveAxisMismatch", "native definition no longer identifies the construction axis")
        if angle_deg != 360:
            result["axis_points_mm"] = [_point_mm(_com_value(native_axis, member))
                for member in ("GetStartPoint2", "GetEndPoint2")]
            _require(isinstance(expected_axis_points_mm, (list, tuple)) and
                len(expected_axis_points_mm) == 2 and all(len(p) == 3 for p in expected_axis_points_mm) and all(
                math.isclose(a, b, rel_tol=0, abs_tol=1e-6)
                for p, q in zip(result["axis_points_mm"], expected_axis_points_mm)
                for a, b in zip(p, q)), "RevolveAxisMismatch",
                "native ordered axis endpoints changed after creation")
    finally:
        import sys
        primary = sys.exc_info()[1]
        # AccessSelections can throw after partial acquisition. Always release,
        # preserving the primary exception if cleanup also fails.
        try:
            _com_value(data, "ReleaseSelectionAccess")
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage="ReleaseSelectionAccess", error=str(exc)))
            if primary is None:
                raise
    _require(not result["cleanup_errors"], "RevolveRestorationFailed", "native selection release failed")
    return result


def _revolve_receipt(expected_profile_mm, axis_mm, angle_deg):
    return dict(ok=False, action="feature.revolve", expected_profile_mm=list(expected_profile_mm),
                axis_mm=list(axis_mm), angle_deg=angle_deg,
                mutation=dict(attempted=False, creation_returned=False, may_have_changed=False), cleanup_errors=[])


def partial_revolve_refusal(expected_profile_mm, axis_mm, angle_deg):
    """Refusal receipt for an unevidenced public intent, before foreground activation."""
    validate_revolve_intent(expected_profile_mm, axis_mm, angle_deg)
    return dict(_revolve_receipt(expected_profile_mm, axis_mm, angle_deg), error=dict(
        type="RevolveNotCalibrated",
        message="partial revolve requires [0, -5, 10, 15] mm at 45, 90, 120, 180 or 270 degrees, "
                "or [2, -5, 12, 15] mm at 120 degrees with the construction axis on the standard front plane"))


def _require_standard_origin_plane(app, document, sketch, transform, *, front_only=False):
    plane = calibrated_revolve_plane(transform)
    _require(plane is not None, "UnsupportedRevolvePlane",
             "120-degree revolve requires a calibrated standard origin-plane frame")
    _require(not front_only or plane == "front", "UnsupportedRevolvePlane",
             "the offset rectangle candidate requires the standard front origin plane")
    standard = _standard_plane(document, plane, primary_only=True)
    _require(standard is not None and _sketch_has_plane(app, sketch, standard), "UnsupportedRevolvePlane",
             f"120-degree revolve requires the exact standard {plane} plane reference")
    return plane


def _sketch_has_plane(app, sketch, plane, *, trace_scope="revolve"):
    import pythoncom
    from win32com.client import VARIANT
    from win32com.client.dynamic import DumbDispatch

    # ISketch.GetReferenceEntity writes swSelectType_e (swSelDATUMPLANES = 4)
    # and returns the reference Feature for a datum plane.
    entity_type = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, -1)
    native = DumbDispatch(sketch)
    native._FlagAsMethod("GetReferenceEntity")
    reference = native_call(trace_scope, "ISketch.GetReferenceEntity",
                            lambda: native.GetReferenceEntity(entity_type))
    if type(entity_type.value) is not int or entity_type.value != 4 or reference is None:
        return False
    # The returned datum dispatch and the standard IFeature are different
    # interfaces. Compare native IRefPlane with IRefPlane in both directions.
    from pywintypes import IID

    plane_iid = IID(_REF_PLANE_IID)

    def as_plane(entity):
        raw = DumbDispatch(entity)._oleobj_
        queried = raw.QueryInterface(plane_iid, pythoncom.IID_IDispatch)
        return DumbDispatch(queried)

    actual = as_plane(reference)
    expected = as_plane(_com_value(plane, "GetSpecificFeature2"))
    forward = native_call(trace_scope, "IRefPlane.IsSame.forward", lambda: _same(app, actual, expected))
    reverse = native_call(trace_scope, "IRefPlane.IsSame.reverse", lambda: _same(app, expected, actual))
    return forward and reverse


def _sketch_transform(sketch):
    return list(_com_value(_com_value(sketch, "ModelToSketchTransform"), "ArrayData"))


def _coordinates_match(bounds, expected):
    return len(bounds) == len(expected) and all(
        math.isclose(actual, wanted, rel_tol=0, abs_tol=1e-6) for actual, wanted in zip(bounds, expected))


def _axis_points(segment):
    return tuple(_point_mm(_com_value(segment, name)) for name in ("GetStartPoint2", "GetEndPoint2"))


def observe_offset_rectangle_axis(sketch, profile):
    """Find the unique ordered native centerline and the two profile diagonals."""
    _require(_coordinates_match(profile.bounds_mm, OFFSET_RECTANGLE_BOUNDS_MM),
             "RevolveProfileConflict", "offset rectangle differs from the fixed candidate bounds")
    _require(profile.construction_segment_count == 3 and profile.native_segment_count == 7,
             "RevolveAxisMismatch", "offset rectangle requires two diagonals and one construction axis")
    segments = _com_value(sketch, "GetSketchSegments")
    _require(isinstance(segments, (list, tuple)) and len(segments) == 7,
             "RevolveAxisMismatch", "offset sketch segment collection changed")
    left, bottom, right, top = OFFSET_RECTANGLE_BOUNDS_MM
    diagonals = [((left, bottom, 0), (right, top, 0)), ((left, top, 0), (right, bottom, 0))]
    axis = None
    for segment in segments:
        if _com_value(segment, "ConstructionGeometry") is not True:
            continue
        kind = _com_value(segment, "GetType")
        _require(type(kind) is int and kind == 0,
                 "RevolveAxisMismatch", "offset rectangle construction geometry must be straight")
        first, second = _axis_points(segment)
        if _coordinates_match(first, OFFSET_RECTANGLE_POINTS_MM[0]) and _coordinates_match(second, OFFSET_RECTANGLE_POINTS_MM[1]):
            _require(axis is None, "RevolveAxisMismatch", "offset rectangle has multiple construction axes")
            axis = segment
            continue
        matched = next((pair for pair in diagonals if (
            (_coordinates_match(first, pair[0]) and _coordinates_match(second, pair[1])) or
            (_coordinates_match(first, pair[1]) and _coordinates_match(second, pair[0])))), None)
        _require(matched is not None, "RevolveAxisMismatch", "offset sketch lacks the exact construction geometry")
        diagonals.remove(matched)
    _require(axis is not None and not diagonals, "RevolveAxisMismatch",
             "offset rectangle requires the ordered +Y axis and both unique diagonals")
    return axis


def preflight_120_revolve_windows(*, app, document, sketch_feature, expected_profile_mm, axis_mm,
                                  offset_centerline=False):
    """Read the live, registered sketch plane before temporary activation."""
    result = _revolve_receipt(expected_profile_mm, axis_mm, STANDARD_PLANE_REVOLVE_ANGLE)
    try:
        _require(_native_constants(app) is not None, "RevolveNotCalibrated",
                 "bounded revolve is calibrated only for native Windows SOLIDWORKS revision 33.5.0")
        _require(_unabsorbed_profile(app, document, sketch_feature) is not None,
                 "SketchUnavailable", "exact unabsorbed sketch is unavailable")
        sketch = _com_value(sketch_feature, "GetSpecificFeature2")
        _require(sketch is not None and _com_value(sketch, "Is3D") is False,
                 "UnsupportedRevolveProfile", "120-degree revolve requires a readable 2D sketch")
        plane = _require_standard_origin_plane(app, document, sketch, _sketch_transform(sketch),
                                               front_only=offset_centerline)
        if offset_centerline:
            axis = observe_offset_rectangle_axis(sketch, observe_rectangle_profile(sketch))
            return (plane, axis), None
        return plane, None
    except Exception as exc:
        _failure(result, exc)
        return None, result


def _calibrate_offset_revolve_windows_with_handle(*, app, document, sketch_feature, preflight_plane, preflight_axis):
    """Fixed internal candidate, callable only after the offset preflight."""
    receipt = _revolve_receipt(OFFSET_RECTANGLE_BOUNDS_MM, OFFSET_RECTANGLE_AXIS_MM, STANDARD_PLANE_REVOLVE_ANGLE)
    constants = _native_constants(app)
    if constants is None or preflight_plane != "front" or preflight_axis is None:
        return dict(receipt, error=dict(type="RevolveNotCalibrated",
            message="offset rectangle calibration requires the proved native front plane and revision 33.5.0")), None
    return _calibrate_revolve_windows_with_handle(
        app=app, document=document, sketch_feature=sketch_feature,
        expected_profile_mm=OFFSET_RECTANGLE_BOUNDS_MM, axis_mm=OFFSET_RECTANGLE_AXIS_MM,
        angle_deg=STANDARD_PLANE_REVOLVE_ANGLE, constants=constants,
        rotation_sign=PARTIAL_REVOLVE_ROTATION_SIGN, axis_direction=PARTIAL_REVOLVE_AXIS_DIRECTION,
        preflight_plane=preflight_plane, preflight_axis=preflight_axis, offset_centerline=True)


def create_revolve_windows_with_handle(*, app, document, sketch_feature,
        expected_profile_mm, axis_mm, angle_deg, preflight_plane=None, preflight_axis=None):
    """Use only the version/platform and profile proven by native calibration."""
    validate_revolve_intent(expected_profile_mm, axis_mm, angle_deg)
    if not public_revolve_intent_supported(expected_profile_mm, axis_mm, angle_deg):
        return partial_revolve_refusal(expected_profile_mm, axis_mm, angle_deg), None
    offset = offset_revolve_intent(expected_profile_mm, axis_mm, angle_deg)
    if angle_deg == STANDARD_PLANE_REVOLVE_ANGLE and preflight_plane is None:
        return dict(_revolve_receipt(expected_profile_mm, axis_mm, angle_deg), error=dict(
            type="UnsupportedRevolvePlane", message="120-degree revolve requires the pre-activation plane proof")), None
    if offset and preflight_axis is None:
        return dict(_revolve_receipt(expected_profile_mm, axis_mm, angle_deg), error=dict(
            type="RevolveAxisMismatch", message="offset revolve requires the pre-activation native axis proof")), None
    constants = _native_constants(app)
    if constants is None:
        return (dict(ok=False, action="feature.revolve",
            mutation=dict(attempted=False, creation_returned=False, may_have_changed=False),
            cleanup_errors=[], error=dict(type="RevolveNotCalibrated",
            message="bounded revolve is calibrated only for native Windows SOLIDWORKS revision 33.5.0")), None)
    result, feature = _calibrate_revolve_windows_with_handle(
        app=app, document=document, sketch_feature=sketch_feature,
        expected_profile_mm=expected_profile_mm, axis_mm=axis_mm, angle_deg=angle_deg,
        constants=constants, rotation_sign=PARTIAL_REVOLVE_ROTATION_SIGN,
        axis_direction=PARTIAL_REVOLVE_AXIS_DIRECTION, preflight_plane=preflight_plane,
        preflight_axis=preflight_axis, offset_centerline=offset)
    result.pop("candidate", None)
    points = result.get("definition", {}).get("axis_points_mm")
    if points is not None:
        result["definition"]["axis_points_mm"] = [list(point) for point in points]
    return result, feature


def _calibrate_revolve_windows_with_handle(*, app, document, sketch_feature,
        expected_profile_mm, axis_mm, angle_deg, constants, rotation_sign=None, axis_direction=None,
        preflight_plane=None, preflight_axis=None, offset_centerline=False):
    """Native primitive shared by public writes and internal calibration."""
    result = _revolve_receipt(expected_profile_mm, axis_mm, angle_deg)
    feature = before = None
    selected = False

    def call(name, function):
        return native_call("revolve", name, function)

    def cleanup(name, function):
        try:
            call(name, function)
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage=name, error=str(exc)))

    try:
        validate_revolve_intent(expected_profile_mm, axis_mm, angle_deg)
        _require(offset_centerline == offset_revolve_intent(expected_profile_mm, axis_mm, angle_deg)
                 and (not offset_centerline or preflight_plane == "front" and preflight_axis is not None),
                 "UnsupportedRevolveCalibration", "offset centerline requires the fixed front 120-degree intent and native axis proof")
        if angle_deg != 360:
            _require(angle_deg in (*PARTIAL_REVOLVE_ANGLES, STANDARD_PLANE_REVOLVE_ANGLE) and
                     type(rotation_sign) is int and rotation_sign in (-1, 1) and
                     type(axis_direction) is int and axis_direction in (-1, 1),
                     "UnsupportedRevolveCalibration",
                     "private partial candidate requires a discrete angle and preregistered rotation/axis signs")
            if angle_deg == STANDARD_PLANE_REVOLVE_ANGLE:
                _require(public_revolve_intent_supported(expected_profile_mm, axis_mm, angle_deg)
                         and rotation_sign == PARTIAL_REVOLVE_ROTATION_SIGN
                         and axis_direction == PARTIAL_REVOLVE_AXIS_DIRECTION,
                         "UnsupportedRevolveCalibration", "120-degree revolve requires the fixed bounds and direction")
            result["candidate"] = dict(rotation_sign=rotation_sign, axis_direction=axis_direction)
        _require(type(_com_value(document, "GetType")) is int and _com_value(document, "GetType") == 1,
                 "UnsupportedDocumentType", "revolve requires a part")
        before, edit, foreground = _state(app, document)
        _require(not before["editing"] and _same(app, document, foreground),
                 "DocumentNotActive", "exact part must be active outside sketch edit")
        _require(_com_value(document, "IsOpenedReadOnly") is False and
                 _com_value(document, "IsOpenedViewOnly") is False,
                 "DocumentReadOnly", "revolve requires a writable part")
        names = _com_value(document, "GetConfigurationNames")
        _require(type(_com_value(document, "GetConfigurationCount")) is int and
                 _com_value(document, "GetConfigurationCount") == 1 and
                 isinstance(names, (list, tuple)) and list(names) == [before["configuration"]],
                 "UnsupportedRevolveConfiguration", "exactly one configuration is required")
        _require(not _running_command(app)["ui_active"], "NativeCommandInProgress", "native command is active")
        selection = _com_value(document, "SelectionManager")
        count = selection.GetSelectedObjectCount2(-1)
        _require(type(count) is int and count == 0, "SelectionNotEmpty", "existing selection is not owned")
        bodies = document.GetBodies2(-1, False)
        _require(bodies is None or isinstance(bodies, (list, tuple)) and len(bodies) == 0,
                 "UnsupportedRevolveBodyScope", "first revolve requires no existing bodies, including surfaces")
        _require(_unabsorbed_profile(app, document, sketch_feature) is not None,
                 "SketchUnavailable", "exact unabsorbed sketch is unavailable")
        sketch = _com_value(sketch_feature, "GetSpecificFeature2")
        _require(_com_value(sketch, "Is3D") is False, "UnsupportedRevolveProfile", "2D profile is required")
        profile = observe_rectangle_profile(sketch)
        _require(_coordinates_match(profile.bounds_mm, expected_profile_mm),
                 "RevolveProfileConflict", "complete live rectangle bounds differ from expected_profile_mm")
        if offset_centerline:
            axis = observe_offset_rectangle_axis(sketch, profile)
        else:
            _require(profile.construction_segment_count == 2 and profile.native_segment_count == 6,
                     "UnsupportedRevolveProfile", "only the existing center rectangle with two construction diagonals is a candidate")
            axis = profile.left_edge
        observed_axis = list(_axis_points(axis))
        wanted = [(0, axis_mm[1], 0), (0, axis_mm[3], 0)]
        _require(all(any(all(math.isclose(p[i], q[i], rel_tol=0, abs_tol=1e-6) for i in range(3))
                            for q in wanted) for p in observed_axis),
                 "RevolveAxisMismatch", "axis endpoints do not match explicit segment intent")
        if angle_deg != 360:
            result["candidate"]["axis_points_mm"] = observed_axis
            _require((observed_axis[1][1] - observed_axis[0][1]) * axis_direction > 0,
                     "RevolveAxisMismatch", "ordered axis disagrees with preregistered direction")
        transform = _sketch_transform(sketch)
        if angle_deg == STANDARD_PLANE_REVOLVE_ANGLE:
            plane = _require_standard_origin_plane(app, document, sketch, transform, front_only=offset_centerline)
            _require(preflight_plane is None or plane == preflight_plane, "UnsupportedRevolvePlane",
                     "registered sketch changed its standard origin plane during activation")
            if plane == "front":
                result["standard_front_plane_verified"] = True
            else:
                result["standard_origin_plane"] = plane
        else:
            _require(calibrated_revolve_frame(transform),
                     "UnsupportedRevolvePlane", "only the three calibrated origin-plane frames are supported")
        if offset_centerline:
            forward = call("Axis.IsSame.forward", lambda: _same(app, axis, preflight_axis))
            reverse = call("Axis.IsSame.reverse", lambda: _same(app, preflight_axis, axis))
            _require(forward and reverse, "RevolveAxisMismatch",
                     "registered sketch changed its construction axis during activation")
            expected = offset_rectangle_expectation()
        elif angle_deg == 360:
            expected = cylinder_expectation(expected_profile_mm, transform)
        else:
            expected = sector_expectation(expected_profile_mm, transform, angle_deg, rotation_sign=rotation_sign)
        result.update(model_to_sketch_transform=transform, expected_metrics=expected)
        ready, ready_edit, ready_foreground = _state(app, document)
        _require(ready == before and _same(app, edit, ready_edit) and _same(app, foreground, ready_foreground),
                 "DocumentUpdateConflict", "native state changed during preflight")
        selected = True
        _require(call("Sketch.Select2", lambda: sketch_feature.Select2(False, 0)) is True,
                 "SketchSelectionFailed", "exact profile selection failed")
        data = _com_value(selection, "CreateSelectData")
        data.Mark = 4
        _require(call("Axis.Select4", lambda: axis.Select4(True, data)) is True,
                 "AxisSelectionFailed", "exact axis selection failed")
        _require(selection.GetSelectedObjectCount2(-1) == 2 and
                 _same(app, selection.GetSelectedObject6(1, 4), axis),
                 "RevolveAxisMismatch", "marked selection does not identify exact axis")
        result["mutation"].update(attempted=True, may_have_changed=True)
        feature = call("FeatureRevolve2", lambda: _com_value(document, "FeatureManager").FeatureRevolve2(
            True, True, False, False, False, False,
            constants["swEndCondBlind"], constants["swEndCondBlind"], math.radians(angle_deg), 0.0,
            False, False, 0.0, 0.0, constants["swThinWallOneDirection"], 0.0, 0.0,
            True, False, False))
        result["mutation"]["creation_returned"] = feature is not None
        _require(feature is not None, "RevolveCreationFailed", "native creation returned no feature; do not retry")
        name = _com_value(feature, "Name")
        kind = _com_value(feature, "GetTypeName2")
        _require(isinstance(name, str) and bool(name.strip()) and isinstance(kind, str) and bool(kind.strip()),
                 "RevolveFeatureMetadataUnavailable", "created feature metadata is unreadable; retain its exact handle")
        result["feature"] = dict(name=name, type=kind)
        _require(kind == "Revolution", "RevolveDefinitionMismatch", "created feature is not a native revolution")
        document.ClearSelection2(True)
        result["definition"] = {}
        call("read-definition", lambda: observe_revolve_definition(app, document, feature, axis, constants, result["definition"],
            angle_deg=angle_deg, expected_axis_points_mm=observed_axis, construction_axis=offset_centerline))
        if offset_centerline:
            result["construction_axis_verified"] = True
        _require(call("EditRebuild3", lambda: _com_value(document, "EditRebuild3")) is True,
                 "ModelInvalid", "revolve rebuild failed")
        _require(len(tuple(document.GetBodies2(-1, False) or ())) == 1,
                 "RevolveGeometryMismatch", "revolve must leave exactly one body of any kind")
        result["diagnostics"] = _diagnose_features(document, 500)
        _require(result["diagnostics"]["healthy"] is True and result["diagnostics"]["truncated"] is False,
                 "ModelInvalid", "revolve diagnostics are incomplete or unhealthy")
        measured = measure_part_windows(document=document)
        _require(measured["ok"], "MeasurementUnavailable", "native mass properties unavailable")
        result["metrics"] = measured["metrics"]
        if angle_deg == 360:
            verify_cylinder_metrics(result["metrics"], expected)
        else:
            verify_sector_metrics(result["metrics"], expected)
        result["verified"] = True
    except Exception as exc:
        _failure(result, exc)
    finally:
        if selected:
            cleanup("ClearSelection2", lambda: document.ClearSelection2(True))
        if before is not None:
            def restored():
                after, after_edit, after_foreground = _state(app, document)
                if after["update_stamp"] != before["update_stamp"]:
                    result["mutation"]["may_have_changed"] = True
                _require(after["configuration"] == before["configuration"] and
                         _same(app, edit, after_edit) and _same(app, foreground, after_foreground),
                         "RevolveRestorationFailed", "native configuration/edit/foreground changed")
                if selected:
                    _require(selection.GetSelectedObjectCount2(-1) == 0,
                             "RevolveRestorationFailed", "owned selections remain")
            cleanup("verify-restoration", restored)
    if result["cleanup_errors"] and "error" not in result:
        result["error"] = dict(type="RevolveRestorationFailed", message="native cleanup failed")
    result["ok"] = "error" not in result
    return result, feature
