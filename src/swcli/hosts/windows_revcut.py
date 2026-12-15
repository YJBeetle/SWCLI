"""One-shot RevCut creation, restricted to the observed single-solid geometry."""
import math

from .. import revcut
from .windows import _com_value, _dispatch
from .native_trace import native_call
from .windows_documents import _diagnose_features
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _same, _state
from .windows_feature_selections import _null_dispatch
from .windows_measurements import measure_part_windows
from .windows_rectangle_profiles import observe_rectangle_profile
from .windows_revolves import (
    _require, _failure, _native_constants, _require_standard_origin_plane,
    _sketch_transform, _axis_points, _coordinates_match, observe_offset_rectangle_axis,
)
from .windows_sketches import _unabsorbed_profile, _features
from .windows_perpendicular_lines import _native_amd64
from .windows_revcut_geometry import check_stock, topology, axial_observation


_STOCK_TREE = (
    "FavoriteFolder", "HistoryFolder", "SelectionSetFolder", "SensorFolder", "DocsFolder",
    "DetailCabinet", "InkMarkupFolder", "EnvFolder", "SolidBodyFolder", "SurfaceBodyFolder",
    "CommentsFolder", "EqnFolder", "MaterialFolder", "RefPlane", "RefPlane", "RefPlane",
    "OriginProfileFeature", "ConfigTableFolder", "ProfileFeature", "Extrusion", "ProfileFeature",
)


def _verify_tree(app, document, last, *, cut=False):
    features = list(_features(document))
    expected = _STOCK_TREE + (("RevCut",) if cut else ())
    _require(tuple(_com_value(f, "GetTypeName2") for f in features) == expected and
             _same(app, features[-1], last) and _same(app, last, features[-1]),
             "RevCutTreeMismatch", "unsupported native tree or different terminal feature")


def _sample(document, body, *, cut):
    rays = {}
    axial_observation(document, body, rays, cut=cut)
    return dict(hits=rays["count"], inside=[sum(column) for column in zip(*rays["material"])])


def create_revcut_windows_with_handle(*, app, document, sketch_feature, expected_profile_mm,
                                      axis_mm, angle_deg, expected_update_stamp=None, guard=None):
    """Only the daemon supplies a live, revalidated document and lease binding."""
    result = revcut.refusal(expected_profile_mm, axis_mm, angle_deg)
    if not callable(guard) or not _native_amd64():
        return result, None
    constants = _native_constants(app)
    if constants is None:
        return result, None
    raw, feature = _run_revcut(app=app, document=document, sketch_feature=sketch_feature,
                               expected_update_stamp=expected_update_stamp, constants=constants,
                               single_body=True, guard=guard)
    result["mutation"] = raw["mutation"]
    result["cleanup_errors"] = raw["cleanup_errors"] + raw.get("definition", {}).get("cleanup_errors", [])
    if raw.get("probe_passed") is True:
        definition = raw["definition"]
        result.pop("error")
        result.update(ok=True, feature=raw["feature"], removed_mm3=raw["removed_mm3"],
                      native_execution_verified=True, update_stamp=raw["update_stamp"],
                      evidence=dict(axis_matches=definition["axis_matches"],
                                    scope_same=definition["scope"]["same"],
                                    scope_count=definition["scope"]["count"],
                                    angle_rad=definition["angle_rad"], rebuilt=raw["rebuilt"],
                                    stock=raw["stock"], cut=raw["cut"],
                                    before=raw["measurement_before"]["metrics"],
                                    after=raw["measurement_after"]["metrics"]))
    else:
        result["error"] = raw["error"]
    return result, feature


def _single_solid(document):
    bodies = document.GetBodies2(-1, False)
    _require(isinstance(bodies, (tuple, list)) and len(bodies) == 1,
             "RevCutBodyScopeMismatch", "one solid including hidden bodies, no surfaces or wires required")
    kind = _com_value(bodies[0], "GetType")
    _require(type(kind) is int and kind == 0, "RevCutBodyScopeMismatch", "target must be a solid")
    return bodies[0]


def _diagnose_scope(app, data, target, evidence):
    """Observe the rejected definition during its existing selection access."""
    evidence["unique_target"] = False
    evidence["auto_select"] = _com_value(data, "AutoSelect")
    count = evidence["count"] = _com_value(data, "GetFeatureScopeBodiesCount")
    if type(count) is not int or count != 1 or evidence["auto_select"] is not False:
        return
    bodies = _com_value(data, "FeatureScopeBodies")
    if not isinstance(bodies, (tuple, list)):
        return
    evidence["length"] = len(bodies)
    if len(bodies) != 1 or bodies[0] is None or target is None:
        return
    body = _dispatch(bodies[0])
    same = evidence["same"] = [app.IsSame(target, body), app.IsSame(body, target)]
    evidence["unique_target"] = all(type(v) is int and v == 1 for v in same)


def observe_revcut_definition(app, document, feature, axis, constants, evidence, *, diagnostic_target=None, single_target=None):
    """Strict cut readback with exact ordered axis; release preserves first error."""
    evidence["cleanup_errors"] = []
    data = _com_value(feature, "GetDefinition")
    _require(data is not None, "RevCutDefinitionUnavailable", "missing native cut definition")
    try:
        _require(data.AccessSelections(document, _null_dispatch()) is True,
                 "RevCutSelectionAccessFailed", "cut selection access refused")
        evidence.update(angle_rad=data.GetRevolutionAngle(True), second_angle_rad=data.GetRevolutionAngle(False),
                        reverse=_com_value(data, "ReverseDirection"), kind=_com_value(data, "Type"),
                        boss=_com_value(data, "IsBossFeature"), thin=_com_value(data, "IsThinFeature"),
                        axis_type=_com_value(data, "GetAxisType"), contour_count=_com_value(data, "GetContoursCount"),
                        feature_scope=_com_value(data, "FeatureScope"), merge=_com_value(data, "Merge"))
        if evidence["feature_scope"] is True and diagnostic_target is not None:
            # Supplemental evidence cannot make the original rejected call pass.
            observation = evidence["rejected_scope"] = {}
            try:
                _diagnose_scope(app, data, diagnostic_target, observation)
            except Exception as exc:
                observation["error"] = str(exc)
            try:
                observed = _com_value(data, "Axis")
                if observed is not None:
                    observation["axis_same"] = [app.IsSame(observed, axis), app.IsSame(axis, observed)]
                    observation["construction"] = _com_value(observed, "ConstructionGeometry")
                    observation["endpoints_mm"] = [list(point) for point in _axis_points(observed)]
            except Exception as exc:
                observation["axis_error"] = str(exc)
        # Distinguish the original no-scope experiment from the single-solid
        # variant. The latter must prove membership during selection access.
        if single_target is not None:
            _require(diagnostic_target is None and evidence["feature_scope"] is True
                     and evidence["merge"] is True, "RevCutDefinitionMismatch", "single-body settings differ")
            scope = evidence["scope"] = {}
            _diagnose_scope(app, data, single_target, scope)
            _require(scope["unique_target"] is True, "RevCutBodyScopeMismatch",
                     "explicit cut scope does not uniquely identify the original solid")
        _require(all(revcut._finite(evidence[k]) and math.isclose(evidence[k], target, rel_tol=0, abs_tol=1e-12)
                     for k, target in (("angle_rad", math.pi / 2), ("second_angle_rad", 0))) and
                 evidence["reverse"] is False and evidence["boss"] is False and evidence["thin"] is False and
                 evidence["feature_scope"] is (single_target is not None) and type(evidence["merge"]) is bool and
                 type(evidence["kind"]) is int and evidence["kind"] == constants["swRevolveTypeOneDirection"] and
                 type(evidence["axis_type"]) is int and evidence["axis_type"] == constants["swSelSKETCHSEGS"] and
                 type(evidence["contour_count"]) is int and evidence["contour_count"] == 0,
                 "RevCutDefinitionMismatch", "cut settings differ or a native readback is unknown")
        observed_axis = _com_value(data, "Axis")
        _require(_same(app, observed_axis, axis) and _same(app, axis, observed_axis) and
                 _com_value(observed_axis, "ConstructionGeometry") is True,
                 "RevCutAxisMismatch", "native cut axis is not the exact selected construction segment")
        points = _axis_points(observed_axis)
        evidence["axis_points_mm"] = [list(p) for p in points]
        _require(all(_coordinates_match(p, q) for p, q in zip(points, ((0, -5, 0), (0, 15, 0)))),
                 "RevCutAxisMismatch", "native cut axis endpoints changed order or position")
        evidence["axis_matches"] = True
    finally:
        import sys
        primary = sys.exc_info()[1]
        try:
            _com_value(data, "ReleaseSelectionAccess")
        except Exception as exc:
            evidence["cleanup_errors"].append(dict(stage="ReleaseSelectionAccess", error=str(exc)))
            if primary is None:
                raise


def _verify_marked_pair(app, manager, profile, axis):
    # Selection type 24 (external segment) differs from GetAxisType 10.
    for order, mark, kind, expected in ((1, 0, 9, profile), (2, 4, 24, axis)):
        for actual, wanted in ((manager.GetSelectedObjectMark(order), mark),
                               (manager.GetSelectedObjectType3(order, -1), kind),
                               (manager.GetSelectedObjectCount2(mark), 1)):
            _require(type(actual) is int and actual == wanted, "RevCutAxisMismatch",
                     "unexpected selected type, mark or count")
        for obj in (manager.GetSelectedObject6(order, -1), manager.GetSelectedObject6(1, mark)):
            _require(_same(app, expected, obj) and _same(app, obj, expected),
                     "RevCutAxisMismatch", "selected entity changed")


def _probe_revcut_windows_with_handle(*, app, document, sketch_feature, expected_update_stamp, constants, single_body=False):
    """Private single-shot calibration primitive, not registered as an operation.

    The caller must own an isolated host and frozen fixture. Only installed TLB
    constants matching the known base interface are admitted; this does NOT
    calibrate cut semantics. Even a matching probe returns ok=False and retains
    the feature for independent inspection; missing global proof is not zero.
    """
    return _run_revcut(app=app, document=document, sketch_feature=sketch_feature,
                       expected_update_stamp=expected_update_stamp, constants=constants,
                       single_body=single_body, guard=None)


def _run_revcut(*, app, document, sketch_feature, expected_update_stamp, constants, single_body, guard):
    result = revcut.refusal(revcut.BOUNDS, revcut.AXIS, revcut.ANGLE)
    result.pop("error")
    result.update(candidate_only=True, probe_passed=False, missing_evidence=list(revcut.MISSING_EVIDENCE))
    feature = before = None
    selected = False

    def call(name, function):
        return native_call("revcut-candidate", name, function)

    def cleanup(name, function):
        try:
            call(name, function)
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage=name, error=str(exc)))

    try:
        _require(type(single_body) is bool, "RevCutNotCalibrated", "unknown internal experiment")
        native = _native_constants(app)
        _require(native is not None and type(constants) is dict and set(constants) == set(native) and
                 all(type(constants[k]) is int and constants[k] == v for k, v in native.items()),
                 "RevCutNotCalibrated", "native Windows revision 33.5.0 and exact installed TLB constants required")
        _require(type(expected_update_stamp) is int and expected_update_stamp >= 0,
                 "DocumentUpdateConflict", "exact nonnegative update stamp required")
        kind = _com_value(document, "GetType")
        _require(type(kind) is int and kind == 1, "UnsupportedDocumentType", "RevCut requires a part")
        before, edit, foreground = _state(app, document)
        _require(before["update_stamp"] == expected_update_stamp, "DocumentUpdateConflict", "stale R13 fixture")
        _require(not before["editing"] and _same(app, document, foreground),
                 "DocumentNotActive", "owned part must already be active outside sketch editing")
        _require(_com_value(document, "IsOpenedReadOnly") is False and
                 _com_value(document, "IsOpenedViewOnly") is False, "DocumentReadOnly", "writable resolved fixture required")
        names = _com_value(document, "GetConfigurationNames")
        _require(type(_com_value(document, "GetConfigurationCount")) is int and
                 _com_value(document, "GetConfigurationCount") == 1 and
                 isinstance(names, (list, tuple)) and list(names) == [before["configuration"]],
                 "RevCutConfigurationMismatch", "one exact active configuration required")
        _require(_running_command(app)["ui_active"] is False, "NativeCommandInProgress", "native UI command active")
        selection = _com_value(document, "SelectionManager")
        count = selection.GetSelectedObjectCount2(-1)
        _require(type(count) is int and count == 0, "SelectionNotEmpty", "do not disturb unowned selection")
        target = _single_solid(document)
        _require(_unabsorbed_profile(app, document, sketch_feature) is not None,
                 "SketchUnavailable", "exact unabsorbed profile is missing")
        sketch = _com_value(sketch_feature, "GetSpecificFeature2")
        _require(sketch is not None and _com_value(sketch, "Is3D") is False,
                 "RevCutProfileMismatch", "planar profile required")
        profile = observe_rectangle_profile(sketch)
        axis = observe_offset_rectangle_axis(sketch, profile)
        _require_standard_origin_plane(app, document, sketch, _sketch_transform(sketch), front_only=True)
        result["measurement_before"] = measure_part_windows(document=document)
        _require(result["measurement_before"]["ok"] is True, "MeasurementUnavailable", "mother body metrics unavailable")
        revcut.verify_metrics(result["measurement_before"]["metrics"])
        result["diagnostics_before"] = _diagnose_features(document, 500)
        _require(result["diagnostics_before"]["healthy"] is True and
                 result["diagnostics_before"]["truncated"] is False, "ModelInvalid", "incomplete or unhealthy mother fixture")
        if guard is not None:
            _require(single_body and before["modified"] is False and _com_value(document, "GetPathName"),
                     "RevCutStockMismatch", "a clean saved part is required")
            _verify_tree(app, document, sketch_feature)
            check_stock(target, result["measurement_before"]["metrics"])
            topology(app, sketch, {})
            result["stock"] = _sample(document, target, cut=False)
            guard()
            _require(selection.GetSelectedObjectCount2(-1) == 0,
                     "SelectionNotEmpty", "selection changed during preflight")
        ready, ready_edit, ready_foreground = _state(app, document)
        _require(ready == before and _same(app, edit, ready_edit) and _same(app, foreground, ready_foreground) and
                 _same(app, target, _single_solid(document)), "DocumentUpdateConflict", "fixture changed during preflight")
        selected = True
        _require(call("Sketch.Select2", lambda: sketch_feature.Select2(False, 0)) is True,
                 "SketchSelectionFailed", "exact cut profile selection failed")
        data = _com_value(selection, "CreateSelectData")
        data.Mark = 4
        _require(call("Axis.Select4", lambda: axis.Select4(True, data)) is True,
                 "AxisSelectionFailed", "exact construction axis selection failed")
        _require(type(selection.GetSelectedObjectCount2(-1)) is int and selection.GetSelectedObjectCount2(-1) == 2 and
                 _same(app, selection.GetSelectedObject6(1, 0), sketch_feature) and
                 _same(app, selection.GetSelectedObject6(1, 4), axis), "RevCutAxisMismatch", "marked selection drift")
        if single_body:
            _verify_marked_pair(app, selection, sketch_feature, axis)
            _require(_same(app, target, _single_solid(document)) and
                     _state(app, document)[0] == before, "DocumentUpdateConflict", "target changed")
        if guard is not None:
            current = _single_solid(document)
            _require(_same(app, current, target) and _same(app, target, current) and
                     _com_value(document, "IsOpenedReadOnly") is False and
                     _com_value(document, "IsOpenedViewOnly") is False and
                     _running_command(app)["ui_active"] is False, "DocumentUpdateConflict", "write context changed")
            guard()
            _verify_marked_pair(app, selection, sketch_feature, axis)
            _require(selection.GetSelectedObjectCount2(-1) == 2,
                     "RevCutAxisMismatch", "selection count changed before cut")
            state, _, active = _state(app, document)
            _require(state == before and _same(app, active, document) and _same(app, document, active),
                     "DocumentUpdateConflict", "target changed before cut")
        result["mutation"].update(attempted=True, may_have_changed=True)
        feature = call("FeatureRevolve2", lambda: _com_value(document, "FeatureManager").FeatureRevolve2(
            True, True, False, True, False, False,
            constants["swEndCondBlind"], constants["swEndCondBlind"], math.pi / 2, 0.0,
            False, False, 0.0, 0.0, constants["swThinWallOneDirection"], 0.0, 0.0,
            single_body, False, single_body))
        result["mutation"]["creation_returned"] = feature is not None
        _require(feature is not None, "RevCutCreationFailed", "native creation returned NULL; do not retry")
        name, kind = _com_value(feature, "Name"), _com_value(feature, "GetTypeName2")
        result["feature"] = dict(name=name, type=kind)
        _require(type(name) is str and bool(name.strip()) and kind == "RevCut",
                 "RevCutDefinitionMismatch", "returned feature is not exact native RevCut")
        call("ClearSelection2", lambda: document.ClearSelection2(True))
        result["definition"] = {}
        call("read-definition", lambda: observe_revcut_definition(app, document, feature, axis, constants, result["definition"],
                                                                 single_target=target if single_body else None))
        _require(call("EditRebuild3", lambda: _com_value(document, "EditRebuild3")) is True,
                 "ModelInvalid", "native cut rebuild failed")
        result["rebuilt"] = True
        current = _single_solid(document)
        result["diagnostics"] = _diagnose_features(document, 500)
        _require(result["diagnostics"]["healthy"] is True and result["diagnostics"]["truncated"] is False,
                 "ModelInvalid", "cut diagnostics unhealthy or truncated")
        result["measurement_after"] = measure_part_windows(document=document)
        _require(result["measurement_after"]["ok"] is True, "MeasurementUnavailable", "cut metrics unavailable")
        result["removed_mm3"] = revcut.verify_removal(result["measurement_before"]["metrics"],
                                                     result["measurement_after"]["metrics"])
        if guard is not None:
            _verify_tree(app, document, feature, cut=True)
            post = _state(app, document)[0]
            _require(post["modified"] is True and post["update_stamp"] != expected_update_stamp,
                     "RevCutVerificationFailed", "missing native modification")
            result["cut"] = _sample(document, current, cut=True)
            result["update_stamp"] = post["update_stamp"]
            guard()
        result["probe_passed"] = True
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
                         "RevCutRestorationFailed", "configuration/edit/foreground restoration failed")
                if guard is not None and result["probe_passed"]:
                    _require(after == post, "DocumentUpdateConflict", "post-write document changed")
                if selected:
                    _require(selection.GetSelectedObjectCount2(-1) == 0, "RevCutRestorationFailed", "owned selection remains")
            cleanup("verify-restoration", restored)
    if result["cleanup_errors"]:
        result["probe_passed"] = False
        result.setdefault("error", dict(type="RevCutRestorationFailed", message="native cleanup failed"))
    result.setdefault("error", dict(type="RevCutEvidenceIncomplete", message="bounded probe is not full native acceptance"))
    result["ok"] = False
    return result, feature
