"""Narrow single-edge fillet and chamfer creation on the resident COM STA.

No rollback, persistence, activation or automatic retry. Partial features remain
available to the caller even when native verification or cleanup fails.
"""

from itertools import product
import math
import sys

from .. import cylinder_chamfer, flange_chamfer, hub_chamfer
from ..windows_tray import is_wine

from .native_trace import native_call
from .windows import _com_value, _error
from .windows_documents import _diagnose_features
from .windows_edge_observation import EdgeBinding, observe_part_edges_with_handles
from .windows_entity_observation import _identical, _single_body
from .windows_entity_references import capture_verified_reference
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _state, _same

# SW2025 swconst: swFmFillet, swConstRadiusFillet, swFeatureFilletCircular.
# Calibrated against the installed official type library on Windows and Wine.
_FILLET, _CONSTANT_RADIUS, _CIRCULAR = 1, 0, 0


def _check(condition, message):
    if not condition:
        raise RuntimeError(message)


def _null_dispatch():
    import pythoncom
    from win32com.client import VARIANT
    return VARIANT(pythoncom.VT_DISPATCH, None)


def _volume(document, stage="feature-fillet"):
    body = _single_body(document)
    value = native_call(stage, "Body.GetMassProperties", lambda: body.GetMassProperties(1.0))[3]
    _check(type(value) in (int, float) and math.isfinite(value) and value > 0,
           "solid volume must be finite and positive")
    converted = value * 1e9
    _check(math.isfinite(converted) and converted > 0, "converted solid volume is invalid")
    return converted


def _fillet_settings(data, radius_mm, tangent=False):
    radius = _com_value(data, "DefaultRadius")
    _check(type(radius) in (int, float) and math.isfinite(radius) and
           math.isclose(radius, radius_mm / 1000, rel_tol=0, abs_tol=1e-12),
           "native fillet radius differs from requested radius")
    profile = _com_value(data, "ConicTypeForCrossSectionProfile")
    _check(type(profile) is int and profile == _CIRCULAR and
           _com_value(data, "PropagateToTangentFaces") is tangent,
           "native fillet profile or tangent propagation differs")
    return dict(radius_mm=radius * 1000, profile="circular", tangent_propagation=tangent)


def _prepare_fillet(manager, radius_mm, call, *, tangent=False):
    definition = call("CreateDefinition", lambda: manager.CreateDefinition(_FILLET))
    _check(definition is not None, "fillet definition is absent")
    _check(call("Initialize", lambda: definition.Initialize(_CONSTANT_RADIUS)) is True,
           "constant-radius initialization failed")
    for name, value in (("ConicTypeForCrossSectionProfile", _CIRCULAR),
                        ("DefaultRadius", radius_mm / 1000), ("PropagateToTangentFaces", tangent)):
        call("set." + name, lambda n=name, v=value: setattr(definition, n, v))
    _fillet_settings(definition, radius_mm, tangent)
    return lambda: call("CreateFeature", lambda: manager.CreateFeature(definition))


# Proven with SOLIDWORKS 2025 SP5.0 on the fixed box fixture.
_ANGLE_CHAMFER_MM = 2.54
_EQUAL_CHAMFER_MM = 2.0
_EDITED_CHAMFER_MM = 3.0
_CHAMFER_ANGLE_RAD = math.pi / 4
_CHAMFER_VERTICES = tuple(product((-20, 20), (-15, 15), (0, 10)))
_CHAMFER_BOX_LINES = {
    (a, b) for a in _CHAMFER_VERTICES for b in _CHAMFER_VERTICES
    if a < b and sum(x != y for x, y in zip(a, b)) == 1
}
_CHAMFER_EDGE = ((20, 15, 0), (20, 15, 10))


def _chamfer_line(row):
    if row["curve_kind"] != "line":
        return None
    data = row["parameter_data"]
    return tuple(sorted(tuple(round(value, 5) for value in data[key])
                        for key in ("start_point_mm", "end_point_mm")))


def _chamfer_fixture(rows, selected_index):
    lines = [_chamfer_line(row) for row in rows]
    return (len(lines) == 12 and set(lines) == _CHAMFER_BOX_LINES
            and lines[selected_index] == _CHAMFER_EDGE)


def _chamfer_setbacks(rows, distance_mm):
    lines = [_chamfer_line(row) for row in rows]
    return (_CHAMFER_EDGE not in lines and
            all(lines.count(((x, y, 0), (x, y, 10))) == 1
                for x, y in ((20 - distance_mm, 15), (20, 15 - distance_mm))))


def _supported_chamfer_host(app):
    return sys.platform == "win32" and not is_wine() and _com_value(app, "RevisionNumber") == "33.5.0"


def _prepare_equal_chamfer(manager, distance_m, call):
    definition = call("CreateDefinition", lambda: manager.CreateDefinition(_FILLET))
    _check(definition is not None, "chamfer initialization definition is absent")
    _check(call("Initialize", lambda: definition.Initialize(_CONSTANT_RADIUS)) is True,
           "constant-radius chamfer initialization failed")

    # The recorder prepends the initialization enum. IFeatureManager accepts
    # only the eight arguments after it.
    return lambda: call("InsertFeatureChamfer", lambda: manager.InsertFeatureChamfer(
        2, 2, distance_m, 0.0, distance_m, 0.0, 0.0, 0.0))


def _chamfer_settings(data, distance_mm, call):
    symmetric = distance_mm in (_EQUAL_CHAMFER_MM, _EDITED_CHAMFER_MM)
    chamfer_type = _com_value(data, "Type")
    equal_distance = _com_value(data, "EqualDistance")
    tangent = _com_value(data, "TangentPropagation")
    _check(type(chamfer_type) is int and type(equal_distance) is bool and type(tangent) is bool,
           "native chamfer settings are unreadable")
    counts = tuple(_com_value(data, key) for key in ("GetEdgeCount", "GetFaceCount", "LoopCount"))
    _check(all(type(value) is int for value in counts) and counts == (1, 0, 0),
           "native chamfer target scope differs")

    def measured_distance(side):
        value = call("GetEdgeChamferDistance", lambda: data.GetEdgeChamferDistance(side))
        _check(type(value) in (int, float) and math.isclose(value, distance_mm / 1000, rel_tol=0, abs_tol=1e-12),
               f"native chamfer distance on side {side} differs: {value!r}")
        return value * 1000

    if symmetric:
        _check(chamfer_type == 2 and not tangent,
               f"native distance-distance mode differs: type={chamfer_type}, equal={equal_distance}, tangent={tangent}")
        return dict(distance_mm=measured_distance(0), second_distance_mm=measured_distance(1),
                    tangent_propagation=tangent)
    _check(chamfer_type == 1 and not equal_distance and tangent,
           "native angle-distance mode or tangent propagation differs")
    angle = _com_value(data, "EdgeChamferAngle")
    _check(type(angle) in (int, float) and math.isclose(angle, _CHAMFER_ANGLE_RAD, rel_tol=0, abs_tol=1e-10),
           "native chamfer angle differs")
    return dict(distance_mm=measured_distance(0), angle_deg=math.degrees(angle), tangent_propagation=tangent)


def _verify_selected_edge(app, selection, edge, mark):
    count = selection.GetSelectedObjectCount2(-1)
    marked = selection.GetSelectedObjectCount2(mark)
    actual = selection.GetSelectedObjectMark(1)
    _check(type(count) is int and count == 1 and type(marked) is int and marked == 1
           and type(actual) is int and actual == mark
           and _identical(app, selection.GetSelectedObject6(1, mark), edge),
           "marked selection does not identify exact edge")


def _clear_selected_edge(app, document, edge, mark):
    selection = _com_value(document, "SelectionManager")
    count = selection.GetSelectedObjectCount2(-1)
    if type(count) is int and count == 0:
        return
    _verify_selected_edge(app, selection, edge, mark)
    document.ClearSelection2(True)
    remaining = selection.GetSelectedObjectCount2(-1)
    _check(type(remaining) is int and remaining == 0, "owned selection was not cleared")


def create_edge_fillet_windows_with_handle(*, app, document, binding: EdgeBinding, radius_mm):
    return _create_edge_feature(app, document, binding, "Fillet", "radius_mm", radius_mm)


def create_edge_chamfer_windows_with_handle(*, app, document, binding: EdgeBinding, distance_mm):
    return _create_edge_feature(app, document, binding, "Chamfer", "distance_mm", distance_mm)


def _create_edge_feature(app, document, binding, kind, size_field, size_mm):
    operation = kind.lower()
    result = dict(ok=False, action="feature." + operation,
                  mutation=dict(attempted=False, creation_returned=False, may_have_changed=False),
                  cleanup_errors=[])
    result[size_field] = size_mm
    feature = selection = None
    before = None
    stock = None
    rim_contract = None
    selection_attempted = False
    cleanup_attempted = False

    def call(name, function):
        return native_call("feature-" + operation, name, function)

    def cleanup(name, function):
        try:
            call(name, function)
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage=name, error=str(exc)))

    try:
        if kind == "Chamfer":
            _check(size_mm in (_EQUAL_CHAMFER_MM, _ANGLE_CHAMFER_MM) and _supported_chamfer_host(app),
                   "chamfer requires native Windows SOLIDWORKS 33.5.0 and a verified 2 or 2.54 mm width")
        _check(type(size_mm) in (int, float) and math.isfinite(size_mm) and
               size_mm > 2e-6 and math.ulp(size_mm) <= 1e-6 and
               math.isfinite(size_mm / 1000) and size_mm / 1000 > 0,
               f"{size_field} must be finite, greater than 2e-6 mm and numerically resolvable")
        _check(isinstance(binding, EdgeBinding), "an exact edge binding is required")
        _check(type(_com_value(document, "GetType")) is int and _com_value(document, "GetType") == 1,
               f"{operation} requires a part")
        before, edit_before, foreground_before = _state(app, document)
        _check(_same(app, document, foreground_before) and not before["editing"],
               f"{operation} requires the active part outside sketch edit")
        _check(_com_value(document, "IsOpenedReadOnly") is False and
               _com_value(document, "IsOpenedViewOnly") is False, "part is not writable")
        names = _com_value(document, "GetConfigurationNames")
        _check(type(_com_value(document, "GetConfigurationCount")) is int and
               _com_value(document, "GetConfigurationCount") == 1 and
               isinstance(names, (tuple, list)) and list(names) == [before["configuration"]],
               f"{operation} requires exactly one configuration")
        _check(not _running_command(app)["ui_active"], "native command is in progress")
        selection = _com_value(document, "SelectionManager")
        initial_count = selection.GetSelectedObjectCount2(-1)
        _check(type(initial_count) is int and initial_count == 0, "existing selection is not owned or unreadable")
        observed, live = observe_part_edges_with_handles(app, document)
        _check(observed["ok"], "complete live edge observation failed: " + str(observed.get("error")))
        matches = [item for item in live if _identical(app, item.edge, binding.edge)]
        _check(len(matches) == 1 and matches[0].reference == binding.reference and
               _identical(app, matches[0].body, binding.body), "edge identity or owning solid changed")
        if kind == "Chamfer":
            index = next(i for i, item in enumerate(live) if item is matches[0])
            circle = observed["edges"][index]["curve_kind"] == "circle"
            if circle and len(live) in (2, 3, 4, 5):
                from .windows_cylinder_chamfer import verify_cylinder
                _check(size_mm == 2, "cylinder rim requires equal 2 mm distances")
                stock = verify_cylinder(app, document, observed["edges"], live, selected=index)
            elif circle:
                from .windows_flange_chamfer import both, is_flange_candidate, verify_flange
                _check(size_mm == 2, "hub rim requires equal 2 mm distances")
                if is_flange_candidate(observed["edges"][index]):
                    rim_contract = flange_chamfer
                    count = _com_value(app, "GetDocumentCount")
                    _check(type(count) is int and count == 1 and before["modified"] is False
                           and _same(app, foreground_before, document)
                           and both(app, matches[0].edge, binding.edge)
                           and both(app, matches[0].body, binding.body), "flange requires one clean owned part")
                    diagnostics = call("diagnose-before", lambda: _diagnose_features(document, 200))
                    _check(diagnostics["healthy"] is True and diagnostics["truncated"] is False,
                           "flange preflight diagnostics are incomplete or unhealthy")
                    verify_flange(app, document, observed["edges"], live, selected=index)
                else:
                    from .windows_hub_chamfer import verify_hub
                    rim_contract = hub_chamfer
                    verify_hub(app, document, observed["edges"], live, index)
            else:
                _check(_chamfer_fixture(observed["edges"], index),
                       "chamfer requires the verified straight edge on the centered 40 x 30 x 10 mm box")
        extension = _com_value(document, "Extension")
        _check(capture_verified_reference(app, extension, binding.edge) == binding.reference,
               "target persistent reference changed")
        result["before_volume_mm3"] = _volume(document, "feature-" + operation)
        if kind == "Chamfer":
            expected = rim_contract.STOCK_VOLUME_MM3 if rim_contract else 12000
            if stock is not None:
                expected, after_expected = cylinder_chamfer.volumes(*stock[2:])
            _check(math.isclose(result["before_volume_mm3"], expected, rel_tol=0, abs_tol=1e-5),
                   "chamfer fixture volume differs")
        if rim_contract is flange_chamfer:
            state, _, foreground = _state(app, document)
            count = selection.GetSelectedObjectCount2(-1)
            _check(state == before and _same(app, document, foreground)
                   and type(count) is int and count == 0, "flange changed before selection")
        data = _com_value(selection, "CreateSelectData")
        mark = 0 if kind == "Chamfer" else 1
        data.Mark = mark
        count = selection.GetSelectedObjectCount2(-1)
        _check(type(count) is int and count == 0, "selection changed before edge selection")
        selection_attempted = True
        _check(call("Edge.Select4", lambda: binding.edge.Select4(False, data)) is True,
               "exact edge selection failed")
        _verify_selected_edge(app, selection, binding.edge, mark)
        if kind == "Chamfer":
            selected_state, _, selected_foreground = _state(app, document)
            _check(selected_state == before and _same(app, document, selected_foreground),
                   "chamfer stamp or active document differs")
        manager = _com_value(document, "FeatureManager")
        if kind == "Chamfer":
            distance_m = size_mm / 1000
            if size_mm == _EQUAL_CHAMFER_MM:
                create = _prepare_equal_chamfer(manager, distance_m, call)
            else:
                create = lambda: call("InsertFeatureChamfer", lambda: manager.InsertFeatureChamfer(
                    4, 1, distance_m, _CHAMFER_ANGLE_RAD, 0.0, 0.0, 0.0, 0.0))
        else:
            create = _prepare_fillet(manager, size_mm, call)
        # Initialization can change the foreground or the selected target.
        if rim_contract is flange_chamfer:
            docs = _com_value(app, "GetDocumentCount")
            _check(type(docs) is int and docs == 1
                   and capture_verified_reference(app, extension, binding.edge) == binding.reference,
                   "flange target changed during initialization")
        state, _, foreground = _state(app, document)
        _check(state == before and _same(app, document, foreground)
               and not _running_command(app)["ui_active"]
               and _com_value(document, "IsOpenedReadOnly") is False
               and _com_value(document, "IsOpenedViewOnly") is False,
               f"{operation} state changed during initialization")
        selection = _com_value(document, "SelectionManager")
        if rim_contract is flange_chamfer:
            _check(_same(app, foreground, document)
                   and both(app, selection.GetSelectedObject6(1, 0), binding.edge),
                   "flange selection changed during initialization")
        _verify_selected_edge(app, selection, binding.edge, mark)
        result["mutation"].update(attempted=True, may_have_changed=True)
        feature = create()
        result["mutation"]["creation_returned"] = feature is not None
        _check(feature is not None, f"{operation} creation returned no feature; do not retry")
        result["feature"] = dict(name=_com_value(feature, "Name"), type=_com_value(feature, "GetTypeName2"))
        _check(result["feature"]["type"] == kind, f"created feature is not a {operation}")
        cleanup_attempted = True
        try:
            _clear_selected_edge(app, document, binding.edge, mark)
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage="ClearSelection2", error=str(exc)))
            raise
        readback = call("GetDefinition", lambda: _com_value(feature, "GetDefinition"))
        _check(readback is not None, "created definition is absent")
        try:
            _check(call("AccessSelections", lambda: readback.AccessSelections(document, _null_dispatch())) is True,
                   "created selection access was refused")
            targets = _com_value(readback, "Edges")
            _check(isinstance(targets, (tuple, list)) and len(targets) == 1 and
                   capture_verified_reference(app, extension, targets[0]) == binding.reference,
                   f"created {operation} targets another edge")
            verification = (_chamfer_settings(readback, size_mm, call) if kind == "Chamfer"
                            else _fillet_settings(readback, size_mm))
        finally:
            cleanup("ReleaseSelectionAccess", lambda: _com_value(readback, "ReleaseSelectionAccess"))
        _check(not result["cleanup_errors"], "selection access release failed")
        count = selection.GetSelectedObjectCount2(-1)
        _check(type(count) is int and count == 0, "unexpected selection after definition access")
        _check(call("EditRebuild3", lambda: _com_value(document, "EditRebuild3")) is True, "rebuild failed")
        result["rebuilt"] = True
        result["diagnostics"] = call("diagnose", lambda: _diagnose_features(document, 200))
        _check(result["diagnostics"]["healthy"] is True and result["diagnostics"]["truncated"] is False,
               "rebuild diagnostics are incomplete or unhealthy")
        result["after_volume_mm3"] = _volume(document, "feature-" + operation)
        before_volume, after_volume = result["before_volume_mm3"], result["after_volume_mm3"]
        _check(not math.isclose(before_volume, after_volume, rel_tol=1e-12, abs_tol=1e-9),
               f"{operation} did not measurably change solid volume")
        if stock is not None:
            post, post_handles = observe_part_edges_with_handles(app, document)
            _check(post["ok"], "incomplete chamfer edge observation")
            verify_cylinder(app, document, post["edges"], post_handles, stock=stock)
            _check(math.isclose(after_volume, after_expected, rel_tol=0, abs_tol=1e-5),
                   "cylinder chamfer volume differs")
            verification.update(target=cylinder_chamfer.SECOND_TARGET if stock[5] else cylinder_chamfer.TARGET,
                                outer_radius_mm=stock[2],
                                bore_radius_mm=stock[3], length_mm=stock[4])
        elif rim_contract:
            post, post_handles = observe_part_edges_with_handles(app, document)
            _check(post["ok"], "incomplete chamfer edge observation")
            if rim_contract is flange_chamfer:
                verify_flange(app, document, post["edges"], post_handles, feature=feature)
                state, _, foreground = _state(app, document)
                _check(state["modified"] is True and state["update_stamp"] != before["update_stamp"]
                       and _same(app, document, foreground) and _same(app, foreground, document),
                       "unexpected flange post-state")
            else:
                verify_hub(app, document, post["edges"], post_handles)
            _check(math.isclose(before_volume-after_volume, rim_contract.REMOVAL_MM3,
                                rel_tol=0, abs_tol=rim_contract.REMOVAL_TOLERANCE_MM3),
                   "hub chamfer removal differs")
            verification["target"] = rim_contract.TARGET
        elif kind == "Chamfer":
            post, _ = observe_part_edges_with_handles(app, document)
            _check(post["ok"] and _chamfer_setbacks(post["edges"], size_mm)
                   and math.isclose(after_volume, 12000 - 5 * size_mm ** 2, rel_tol=0, abs_tol=1e-5),
                   "chamfer fixture setbacks or volume differ")
        result.update(bodies=1, verification=dict(passed=True, edge_count=1, **verification))
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if selection_attempted and not cleanup_attempted:
            cleanup("ClearSelection2", lambda: _clear_selected_edge(app, document, binding.edge, mark))
        if before is not None:
            def verify_state():
                after, edit_after, foreground_after = _state(app, document)
                if after["update_stamp"] != before["update_stamp"]:
                    result["mutation"]["may_have_changed"] = True
                _check(after["configuration"] == before["configuration"] and
                       _same(app, edit_before, edit_after) and _same(app, foreground_before, foreground_after),
                       "configuration, foreground or edit state was not restored")
                if selection_attempted:
                    count = _com_value(document, "SelectionManager").GetSelectedObjectCount2(-1)
                    _check(type(count) is int and count == 0, "owned selection was not cleared")
            cleanup("verify-restoration", verify_state)
    if result["cleanup_errors"] and "error" not in result:
        result["error"] = dict(type=kind + "RestorationFailed", message="native cleanup or restoration failed")
    result["ok"] = "error" not in result
    return result, feature
