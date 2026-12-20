"""Native fixed one-direction feature pattern on the calibrated blind-cut fixture."""

from itertools import product
import math

from ..linear_pattern import PITCHES_MM
from .native_trace import native_call
from .windows import _com_value as get, _error
from .windows_documents import _diagnose_features
from .windows_edge_observation import observe_part_edges_with_handles
from .windows_entity_observation import observe_part_faces_with_handles
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _same, _state, _types
from .windows_fillets import _check, _chamfer_line, _null_dispatch, _supported_chamfer_host, _volume

# SW2025 SP5.0 installed swconst, verified by private native calibration.
_LINEAR_PATTERN = 6
_DIRECTION = ((-30, 15, 0), (30, 15, 0))
_VERTICES = tuple(product((-30, 30), (-15, 15), (0, 10)))
_BOX_LINES = {(a, b) for a in _VERTICES for b in _VERTICES
              if a < b and sum(x != y for x, y in zip(a, b)) == 1}


def _settings(pitch_mm, reverse):
    return dict(D1EndCondition=0, D1Spacing=pitch_mm / 1000, D1TotalInstances=3,
                GeometryPattern=False, VarySketch=False, D1ReverseDirection=reverse)


def _near(actual, expected, tol=1e-5):
    return type(actual) in (int, float) and math.isclose(actual, expected, rel_tol=0, abs_tol=tol)


def _geometry(faces, volume, centers):
    holes = []
    for face in faces:
        if face["surface_kind"] != "cylinder":
            continue
        cylinder = face["surface_geometry"]["cylinder"]
        x, y, _ = cylinder["axis_point_mm"]
        ax, ay, az = cylinder["axis_direction"]
        _check(_near(y, 0) and _near(ax, 0) and _near(ay, 0) and _near(abs(az), 1)
               and _near(cylinder["radius_mm"], 2) and _near(face["area_mm2"], 16 * math.pi),
               "cylindrical blind hole differs from calibrated fixture")
        holes.append(x)
    holes.sort()
    _check(len(holes) == len(centers) and all(_near(a, b) for a, b in zip(holes, centers))
           and _near(volume, 18000 - len(centers) * 16 * math.pi), "fixture hole centers or volume differ")
    return holes


def _seed_is_unique(app, document, seed, *, pattern_type="LPattern"):
    feature = get(document, "FirstFeature")
    cuts = []
    for _ in range(200):
        if feature is None:
            return len(cuts) == 1 and _same(app, cuts[0], seed)
        kind = _types(feature)[1]
        if kind == pattern_type:
            return False
        if kind == "Cut":
            cuts.append(feature)
        feature = get(feature, "GetNextFeature")
    return False


def _check_settings(data, values):
    for key, expected in values.items():
        actual = get(data, key)
        _check(type(actual) is type(expected) and
               (_near(actual, expected, 1e-12) if key == "D1Spacing" else actual == expected),
               "native pattern setting differs: " + key)
    return values


def create_linear_pattern(*, app, document, binding, seed, pitch_mm=10, total_instances=3):
    result = dict(ok=False, action="feature.linear-pattern",
                  mutation=dict(attempted=False, creation_returned=False, may_have_changed=False),
                  cleanup_errors=[])
    feature = before = selection = None
    selection_owned = False

    def call(name, function):
        return native_call("feature-linear-pattern", name, function)

    def cleanup(name, function):
        try:
            call(name, function)
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage=name, error=str(exc)))

    def measure(centers):
        observed, _ = observe_part_faces_with_handles(app, document)
        _check(observed["ok"] and observed["body_count"] == 1, "complete single-solid face observation failed")
        volume = _volume(document, "feature-linear-pattern")
        return volume, _geometry(observed["faces"], volume, centers)

    try:
        _check(type(pitch_mm) in (int, float) and pitch_mm in PITCHES_MM
               and type(total_instances) is int and total_instances == 3,
               "expected 6, 8, 10 or 12 mm pitch and three total instances")
        centers = [0, pitch_mm, 2 * pitch_mm]
        _check(_supported_chamfer_host(app), "linear pattern requires native Windows SOLIDWORKS 33.5.0")
        _check(get(document, "GetType") == 1 and get(document, "IsOpenedReadOnly") is False
               and get(document, "IsOpenedViewOnly") is False, "writable part required")
        before, edit, foreground = _state(app, document)
        _check(not before["editing"] and _same(app, foreground, document)
               and get(document, "GetConfigurationCount") == 1
               and not _running_command(app)["ui_active"], "active single-configuration part required")
        selection = get(document, "SelectionManager")
        count = selection.GetSelectedObjectCount2(-1)
        _check(type(count) is int and count == 0, "existing or unreadable selection")
        _check(_types(seed)[1] == "Cut" and _seed_is_unique(app, document, seed),
               "seed must be the exact sole blind Cut feature")
        cut = get(seed, "GetDefinition")
        _check(cut is not None and cut.GetEndCondition(True) == 0
               and get(cut, "BothDirections") is False and _near(cut.GetDepth(True), .004, 1e-12),
               "seed must be the calibrated 4 mm blind Cut")
        observed, live = observe_part_edges_with_handles(app, document)
        _check(observed["ok"], "complete edge observation failed")
        targets = [row for row, item in zip(observed["edges"], live)
                   if _same(app, item.edge, binding.edge) and _same(app, item.body, binding.body)
                   and item.reference == binding.reference]
        lines = [_chamfer_line(row) for row in observed["edges"]]
        _check(len(targets) == 1 and _chamfer_line(targets[0]) == _DIRECTION
               and _BOX_LINES <= set(lines), "direction must be the exact calibrated box edge")
        row = targets[0]
        x, y, z = row["curve_geometry"]["line"]["direction"]
        aligned = row["parameter_data"]["curve_and_edge_same_direction"]
        _check(type(aligned) is bool and _near(abs(x), 1) and _near(y, 0) and _near(z, 0),
               "native direction orientation differs")
        reverse = (x < 0) == aligned
        extension = get(document, "Extension")
        _check(capture_verified_reference(app, extension, binding.edge) == binding.reference,
               "direction persistent reference changed")
        result["before_volume_mm3"], _ = measure([0])
        manager = get(document, "FeatureManager")
        select_data = get(selection, "CreateSelectData")
        select_data.Mark = 1
        selection_owned = True
        _check(call("Edge.Select4", lambda: binding.edge.Select4(False, select_data)) is True
               and call("Feature.Select2", lambda: seed.Select2(True, 4)) is True,
               "exact direction or seed selection failed")

        def verify_selection():
            counts = [selection.GetSelectedObjectCount2(mark) for mark in (-1, 1, 4)]
            marks = [selection.GetSelectedObjectMark(index) for index in (1, 2)]
            state, _, active = _state(app, document)
            _check(all(type(value) is int for value in counts + marks) and
                   counts == [2, 1, 1] and marks == [1, 4]
                   and _same(app, selection.GetSelectedObject6(1, 1), binding.edge)
                   and _same(app, selection.GetSelectedObject6(1, 4), seed)
                   and state == before and _same(app, document, active),
                   "selected references, marks or stamp differ")

        verify_selection()
        definition = call("CreateDefinition", lambda: manager.CreateDefinition(_LINEAR_PATTERN))
        _check(definition is not None, "native pattern definition unavailable")
        settings = _settings(pitch_mm, reverse)
        for name, value in settings.items():
            setattr(definition, name, value)
        _check_settings(definition, settings)
        verify_selection()
        result["mutation"].update(attempted=True, may_have_changed=True)
        feature = call("CreateFeature", lambda: manager.CreateFeature(definition))
        result["mutation"]["creation_returned"] = feature is not None
        _check(feature is not None, "CreateFeature returned null; do not retry")
        result["feature"] = dict(name=get(feature, "Name"), type=get(feature, "GetTypeName2"))
        _check(result["feature"]["type"] == "LPattern", "native returned feature is not LPattern")
        document.ClearSelection2(True)
        _check(call("EditRebuild3", lambda: get(document, "EditRebuild3")) is True, "native rebuild failed")
        result["rebuilt"] = True
        result["diagnostics"] = call("diagnose", lambda: _diagnose_features(document, 200))
        _check(result["diagnostics"]["healthy"] is True and result["diagnostics"]["truncated"] is False,
               "rebuild diagnostics are incomplete or unhealthy")
        result["after_volume_mm3"], holes = measure(centers)
        data = call("GetDefinition", lambda: get(feature, "GetDefinition"))
        _check(data is not None, "pattern definition unavailable")
        try:
            _check(call("AccessSelections", lambda: data.AccessSelections(document, _null_dispatch())) is True,
                   "native definition access failed")
            _check_settings(data, settings)
            seeds, axis = get(data, "PatternFeatureArray"), get(data, "D1Axis")
            seed_count, skipped = get(data, "GetPatternFeatureCount"), get(data, "GetSkippedItemCount")
            _check(isinstance(seeds, (list, tuple)) and len(seeds) == 1 and _same(app, seeds[0], seed)
                   and _same(app, axis, resolve_verified_reference(extension, binding.reference))
                   and type(seed_count) is int and seed_count == 1 and type(skipped) is int and skipped == 0
                   and get(data, "IsDirection2Specified") is False, "native pattern references or scope differ")
        finally:
            cleanup("ReleaseSelectionAccess", lambda: get(data, "ReleaseSelectionAccess"))
        _check(not result["cleanup_errors"], "native definition release failed")
        _, final_holes = measure(centers)
        _check(all(_near(a, b) for a, b in zip(final_holes, holes)), "definition access changed the result")
        result["verification"] = dict(passed=True, seed_matches=True, direction_matches=True,
                                      pitch_mm=pitch_mm, total_instances=3, hole_centers_x_mm=final_holes)
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if selection_owned:
            cleanup("ClearSelection2", lambda: document.ClearSelection2(True))
        if before is not None:
            def restore():
                after, edit_after, foreground_after = _state(app, document)
                if after["update_stamp"] != before["update_stamp"]:
                    result["mutation"]["may_have_changed"] = True
                _check(after["configuration"] == before["configuration"] and _same(app, edit, edit_after)
                       and _same(app, foreground, foreground_after), "document state changed")
                if selection_owned:
                    count_after = selection.GetSelectedObjectCount2(-1)
                    _check(type(count_after) is int and count_after == 0, "owned selection was not cleared")
            cleanup("verify-restoration", restore)
    if result["cleanup_errors"]:
        result.setdefault("error", dict(type="PatternRestorationFailed", message="native cleanup failed"))
    result["ok"] = "error" not in result
    return result, feature
