"""Geometry checks for the fixed SOLIDWORKS circular pattern fixture."""

import math

from ..circular_pattern import validate_pair
from .native_trace import native_call
from .windows_entity_references import capture_verified_reference
from .windows_feature_inspection import _same
from .windows_fillets import _chamfer_line, _check
from .windows_linear_patterns import _BOX_LINES, _near

AXIS_EDGE_MM = ((-30, -15, 0), (-30, -15, 10))
SEED_CENTER_MM = (-19, -12)
PITCH_DEGREES = 30
TOTAL_INSTANCES = 3


def _fixture_centers(count, pitch_deg):
    axis_x, axis_y, _ = AXIS_EDGE_MM[0]
    radial_x = SEED_CENTER_MM[0] - axis_x
    radial_y = SEED_CENTER_MM[1] - axis_y
    centers = []
    for instance in range(count):
        angle = math.radians(pitch_deg * instance)
        cosine, sine = math.cos(angle), math.sin(angle)
        centers.append((axis_x + radial_x * cosine - radial_y * sine,
                        axis_y + radial_x * sine + radial_y * cosine))
    return sorted(centers)


def verify_fixture_geometry(faces, volume_mm3, count, *, pitch_deg=PITCH_DEGREES):
    """Verify the exact XY multiset for a counterclockwise pattern about +Z."""
    centers = []
    for face in faces:
        if face["surface_kind"] != "cylinder":
            continue
        cylinder = face["surface_geometry"]["cylinder"]
        x, y, _ = cylinder["axis_point_mm"]
        dx, dy, dz = cylinder["axis_direction"]
        _check(_near(dx, 0) and _near(dy, 0) and _near(abs(dz), 1)
               and _near(cylinder["radius_mm"], 2) and _near(face["area_mm2"], 16 * math.pi),
               "cylindrical blind hole differs from circular pattern fixture")
        centers.append((x, y))
    centers.sort()
    expected = _fixture_centers(count, pitch_deg)
    _check(len(centers) == count and
           all(_near(x, expected_x) and _near(y, expected_y)
               for (x, y), (expected_x, expected_y) in zip(centers, expected))
           and _near(volume_mm3, 18000 - count * 16 * math.pi),
           "circular pattern hole centers or volume differ")
    return centers


def verify_fixture_axis(app, extension, binding, rows, handles):
    """Match the vertical box edge by native identity, persistent ID and geometry."""
    lines = [_chamfer_line(row) for row in rows]
    _check(len(rows) == len(handles) and _BOX_LINES <= set(lines)
           and lines.count(AXIS_EDGE_MM) == 1, "circular fixture must have the calibrated box edges")
    index = lines.index(AXIS_EDGE_MM)
    observed = handles[index]
    _check(binding.reference == observed.reference and _same(app, observed.edge, binding.edge)
           and _same(app, observed.body, binding.body)
           and capture_verified_reference(app, extension, binding.edge) == binding.reference,
           "axis must be the exact calibrated vertical edge")
    row = rows[index]
    x, y, z = row["curve_geometry"]["line"]["direction"]
    aligned = row["parameter_data"]["curve_and_edge_same_direction"]
    _check(type(aligned) is bool and _near(x, 0) and _near(y, 0) and _near(abs(z), 1),
           "native circular axis orientation differs")
    return (z > 0) == aligned


def _fixture_axis_binding(app, document, binding=None):
    from .windows import _com_value as get
    from .windows_edge_observation import observe_part_edges_with_handles

    observation, handles = observe_part_edges_with_handles(app, document)
    _check(observation["ok"], "complete edge observation failed")
    rows = observation["edges"]
    candidates = [binding for row, binding in zip(rows, handles) if _chamfer_line(row) == AXIS_EDGE_MM]
    _check(len(candidates) == 1, "expected exactly one calibrated axis edge")
    if binding is None:
        binding = candidates[0]
    points_up = verify_fixture_axis(app, get(document, "Extension"), binding, rows, handles)
    return binding, points_up


def observe_fixture_holes(app, document, count, *, pitch_deg=PITCH_DEGREES):
    from .windows_entity_observation import observe_part_faces_with_handles
    from .windows_fillets import _volume

    observation, _ = observe_part_faces_with_handles(app, document)
    _check(observation["ok"] and observation["body_count"] == 1, "complete single-solid observation failed")
    volume = _volume(document, "circular-pattern-calibration")
    centers = verify_fixture_geometry(observation["faces"], volume, count, pitch_deg=pitch_deg)
    return dict(volume_mm3=volume, centers_mm=centers)


def _settings(reverse, pitch_deg, total_instances):
    return dict(BodyPattern=False, Direction2=False, EqualSpacing=False, GeometryPattern=False,
                InstancesToVary=False, VarySketch=False, TotalInstances=total_instances,
                Spacing=math.radians(pitch_deg), ReverseDirection=reverse)


def observe_fixture_pattern(app, document, feature, seed, binding, reverse, *,
                            pitch_deg=PITCH_DEGREES, total_instances=TOTAL_INSTANCES, cleanup_errors=None):
    from .windows import _com_value as get
    from .windows_entity_references import resolve_verified_reference
    from .windows_fillets import _null_dispatch

    data = get(feature, "GetDefinition")
    _check(data is not None and data.AccessSelections(document, _null_dispatch()) is True,
           "circular pattern definition access failed")
    try:
        expected_settings = _settings(reverse, pitch_deg, total_instances)
        actual = {key: get(data, key) for key in expected_settings}
        for key, expected in expected_settings.items():
            value = actual[key]
            _check(type(value) is type(expected) and
                   (_near(value, expected, 1e-12) if key == "Spacing" else value == expected),
                   "native circular setting differs: " + key)
        seeds = get(data, "PatternFeatureArray")
        _check(isinstance(seeds, (list, tuple)) and len(seeds) == 1 and _same(app, seeds[0], seed),
               "native pattern seed identity differs")
        counts = {name: get(data, name) for name in ("GetPatternFeatureCount", "GetPatternFaceCount",
                                                     "GetPatternBodyCount", "GetSkippedItemCount")}
        _check(all(type(value) is int for value in counts.values()) and list(counts.values()) == [1, 0, 0, 0],
               "native pattern scope differs")
        extension = get(document, "Extension")
        axis = resolve_verified_reference(extension, binding.reference)
        _check(axis is not None and _same(app, get(data, "Axis"), axis), "native axis identity differs")
        proof = dict(settings=actual, counts=counts, axis_type=get(data, "GetAxisType"),
                     axis_edge_mm=AXIS_EDGE_MM, axis_matches=True, seed_matches=True)
    except Exception:
        try:
            data.ReleaseSelectionAccess()
        except Exception as cleanup:
            if cleanup_errors is not None:
                cleanup_errors.append(dict(stage="ReleaseSelectionAccess", error=str(cleanup)))
        raise
    try:
        data.ReleaseSelectionAccess()
    except Exception as cleanup:
        if cleanup_errors is not None:
            cleanup_errors.append(dict(stage="ReleaseSelectionAccess", error=str(cleanup)))
        raise
    return proof


def create_fixture_pattern(app, document, seed, feature_id, record, *, binding=None, created=None,
                           pitch_deg=PITCH_DEGREES, total_instances=TOTAL_INSTANCES):
    from .windows import _com_value as get
    from .windows_documents import _diagnose_features
    from .windows_feature_depth import _running_command
    from .windows_feature_inspection import _state, _types
    from .windows_fillets import _supported_chamfer_host
    from .windows_linear_patterns import _seed_is_unique

    validate_pair(pitch_deg, total_instances)
    _check(_supported_chamfer_host(app), "SOLIDWORKS 33.5.0 required")
    _check(get(document, "GetType") == 1 and get(document, "IsOpenedReadOnly") is False
           and get(document, "IsOpenedViewOnly") is False, "writable part required")
    before, _, foreground = _state(app, document)
    _check(not before["editing"] and _same(app, foreground, document)
           and get(document, "GetConfigurationCount") == 1 and not _running_command(app)["ui_active"],
           "active, idle single-configuration part required")
    selection = get(document, "SelectionManager")
    _check(selection.GetSelectedObjectCount2(-1) == 0, "selection must be empty")
    _check(_types(seed)[1] == "Cut" and _seed_is_unique(app, document, seed, pattern_type="CirPattern"), "exact sole Cut required")
    cut = get(seed, "GetDefinition")
    _check(cut.GetEndCondition(True) == 0 and get(cut, "BothDirections") is False
           and _near(cut.GetDepth(True), .004, 1e-12), "calibrated blind Cut required")
    record["before"] = observe_fixture_holes(app, document, 1)
    binding, points_up = _fixture_axis_binding(app, document, binding)
    reverse = not points_up
    record["axis_points_up"] = points_up
    manager = get(document, "FeatureManager")
    select_data = get(selection, "CreateSelectData")
    select_data.Mark = 1

    def verify_selection():
        _check([selection.GetSelectedObjectCount2(mark) for mark in (-1, 1, 4)] == [2, 1, 1]
               and [selection.GetSelectedObjectMark(index) for index in (1, 2)] == [1, 4],
               "selected axis or seed marks differ")
        axis = selection.GetSelectedObject6(1, 1)
        cut_feature = selection.GetSelectedObject6(1, 4)
        _check(_same(app, axis, binding.edge) and _same(app, binding.edge, axis)
               and _same(app, cut_feature, seed) and _same(app, seed, cut_feature),
               "selected axis or seed differs")
        state, _, active = _state(app, document)
        _check(state == before and _same(app, active, document) and _same(app, document, active),
               "active document or state changed")

    record["selection_owned"] = True
    try:
        _check(binding.edge.Select4(False, select_data) is True and seed.Select2(True, 4) is True,
               "exact axis and seed selection failed")
        verify_selection()
        definition = manager.CreateDefinition(feature_id)
        _check(definition is not None, "CreateDefinition returned null")
        for key, value in _settings(reverse, pitch_deg, total_instances).items():
            setattr(definition, key, value)
        verify_selection()
        record["create_attempted"] = True
        feature = native_call("circular-pattern-calibration", "CreateFeature",
                              lambda: manager.CreateFeature(definition))
        record["creation_returned"] = feature is not None
        if feature is not None and created is not None:
            created.append(feature)
        _check(feature is not None and get(feature, "GetTypeName2") == "CirPattern",
               "native pattern was not created")
    except Exception:
        try:
            document.ClearSelection2(True)
        except Exception as cleanup:
            record["selection_cleanup_error"] = str(cleanup)
        raise
    try:
        document.ClearSelection2(True)
    except Exception as exc:
        record["selection_cleanup_error"] = str(exc)
        raise
    _check(get(document, "EditRebuild3") is True, "native rebuild failed")
    record["rebuilt"] = True
    diagnostics = _diagnose_features(document, 200)
    _check(diagnostics["healthy"] and not diagnostics["truncated"], "rebuild diagnostics failed")
    record["diagnostics"] = diagnostics
    record["definition"] = observe_fixture_pattern(
        app, document, feature, seed, binding, reverse, pitch_deg=pitch_deg, total_instances=total_instances,
        cleanup_errors=record.setdefault("cleanup_errors", []),
    )
    record["after"] = observe_fixture_holes(app, document, total_instances, pitch_deg=pitch_deg)
    return feature


# Confirmed by the SOLIDWORKS 2025 SP5.0 installed swconst type library.
_CIRCULAR_PATTERN = 5


def create_circular_pattern(*, app, document, binding, seed,
                            pitch_deg=PITCH_DEGREES, total_instances=TOTAL_INSTANCES):
    from .windows import _com_value as get, _error
    from .windows_feature_inspection import _state

    result = dict(ok=False, action="feature.circular-pattern", cleanup_errors=[])
    record, created = {}, []
    before = None
    try:
        validate_pair(pitch_deg, total_instances)
        before, edit, foreground = _state(app, document)
        before_count = get(document, "SelectionManager").GetSelectedObjectCount2(-1)
        create_fixture_pattern(app, document, seed, _CIRCULAR_PATTERN, record,
                               binding=binding, created=created, pitch_deg=pitch_deg,
                               total_instances=total_instances)
        result["verification"] = dict(
            passed=True, seed_matches=True, axis_matches=True, pitch_deg=pitch_deg,
            total_instances=total_instances, hole_centers_xy_mm=[list(pair) for pair in record["after"]["centers_mm"]],
        )
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        attempted = record.get("create_attempted", False)
        result["mutation"] = dict(attempted=attempted, creation_returned=record.get("creation_returned", False),
                                  may_have_changed=attempted)
        result["cleanup_errors"].extend(record.get("cleanup_errors", ()))
        if "selection_cleanup_error" in record:
            result["cleanup_errors"].append(dict(stage="ClearSelection2", error=record["selection_cleanup_error"]))
        if before is not None:
            try:
                after, edit_after, foreground_after = _state(app, document)
                if after["update_stamp"] != before["update_stamp"]:
                    result["mutation"]["may_have_changed"] = True
                _check(after["configuration"] == before["configuration"] and _same(app, edit, edit_after)
                       and _same(app, foreground, foreground_after), "document state changed")
                if record.get("selection_owned"):
                    _check(get(document, "SelectionManager").GetSelectedObjectCount2(-1) == before_count,
                           "owned selection was not cleared")
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="verify-restoration", error=str(exc)))
    if created:
        try:
            result["feature"] = dict(name=get(created[0], "Name"), type=get(created[0], "GetTypeName2"))
        except Exception as exc:
            result.setdefault("error", _error(exc))
    for phase, field in (("before", "before_volume_mm3"), ("after", "after_volume_mm3")):
        if phase in record:
            result[field] = record[phase]["volume_mm3"]
    for field in ("rebuilt", "diagnostics"):
        if field in record:
            result[field] = record[field]
    if result["cleanup_errors"]:
        result.setdefault("error", dict(type="PatternRestorationFailed", message="native cleanup failed"))
    result["ok"] = "error" not in result
    return result, created[0] if created else None
