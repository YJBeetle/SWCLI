"""Geometry checks for the fixed SOLIDWORKS circular pattern fixture."""

import math

from .native_trace import native_call
from .windows_entity_references import capture_verified_reference
from .windows_feature_inspection import _same
from .windows_fillets import _chamfer_line, _check
from .windows_linear_patterns import _BOX_LINES, _near

AXIS_EDGE_MM = ((-30, -15, 0), (-30, -15, 10))
SEED_CENTER_MM = (-19, -12)
PITCH_DEGREES = 30
TOTAL_INSTANCES = 3


def _fixture_centers(count):
    axis_x, axis_y, _ = AXIS_EDGE_MM[0]
    radial_x = SEED_CENTER_MM[0] - axis_x
    radial_y = SEED_CENTER_MM[1] - axis_y
    centers = []
    for instance in range(count):
        angle = math.radians(PITCH_DEGREES * instance)
        cosine, sine = math.cos(angle), math.sin(angle)
        centers.append((axis_x + radial_x * cosine - radial_y * sine,
                        axis_y + radial_x * sine + radial_y * cosine))
    return sorted(centers)


def verify_fixture_geometry(faces, volume_mm3, count):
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
    expected = _fixture_centers(count)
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


def _fixture_axis_binding(app, document):
    from .windows import _com_value as get
    from .windows_edge_observation import observe_part_edges_with_handles

    observation, handles = observe_part_edges_with_handles(app, document)
    _check(observation["ok"], "complete edge observation failed")
    rows = observation["edges"]
    candidates = [binding for row, binding in zip(rows, handles) if _chamfer_line(row) == AXIS_EDGE_MM]
    _check(len(candidates) == 1, "expected exactly one calibrated axis edge")
    binding = candidates[0]
    points_up = verify_fixture_axis(app, get(document, "Extension"), binding, rows, handles)
    return binding, points_up


def observe_fixture_holes(app, document, count):
    from .windows_entity_observation import observe_part_faces_with_handles
    from .windows_fillets import _volume

    observation, _ = observe_part_faces_with_handles(app, document)
    _check(observation["ok"] and observation["body_count"] == 1, "complete single-solid observation failed")
    volume = _volume(document, "circular-pattern-calibration")
    return dict(volume_mm3=volume, centers_mm=verify_fixture_geometry(observation["faces"], volume, count))


def _settings(reverse):
    return dict(BodyPattern=False, Direction2=False, EqualSpacing=False, GeometryPattern=False,
                InstancesToVary=False, VarySketch=False, TotalInstances=TOTAL_INSTANCES,
                Spacing=math.radians(PITCH_DEGREES), ReverseDirection=reverse)


def observe_fixture_pattern(app, document, feature, seed, binding, reverse):
    from .windows import _com_value as get
    from .windows_entity_references import resolve_verified_reference
    from .windows_fillets import _null_dispatch

    data = get(feature, "GetDefinition")
    _check(data is not None and data.AccessSelections(document, _null_dispatch()) is True,
           "circular pattern definition access failed")
    try:
        actual = {key: get(data, key) for key in _settings(reverse)}
        for key, expected in _settings(reverse).items():
            value = actual[key]
            _check(type(value) is type(expected) and
                   (_near(value, expected, 1e-12) if key == "Spacing" else value == expected),
                   "native circular setting differs: " + key)
        seeds = get(data, "PatternFeatureArray")
        _check(isinstance(seeds, (list, tuple)) and len(seeds) == 1 and _same(app, seeds[0], seed),
               "native pattern seed identity differs")
        counts = {name: get(data, name) for name in ("GetPatternFeatureCount", "GetPatternFaceCount",
                                                     "GetPatternBodyCount", "GetSkippedItemCount")}
        _check(list(counts.values()) == [1, 0, 0, 0], "native pattern scope differs")
        extension = get(document, "Extension")
        axis = resolve_verified_reference(extension, binding.reference)
        _check(axis is not None and _same(app, get(data, "Axis"), axis), "native axis identity differs")
        return dict(settings=actual, counts=counts, axis_type=get(data, "GetAxisType"),
                    axis_edge_mm=AXIS_EDGE_MM, axis_matches=True, seed_matches=True)
    finally:
        data.ReleaseSelectionAccess()


def create_fixture_pattern(app, document, seed, feature_id, record):
    from .windows import _com_value as get
    from .windows_documents import _diagnose_features
    from .windows_feature_depth import _running_command
    from .windows_feature_inspection import _state, _types
    from .windows_fillets import _supported_chamfer_host
    from .windows_linear_patterns import _seed_is_unique

    _check(_supported_chamfer_host(app), "SOLIDWORKS 33.5.0 required")
    _check(get(document, "GetType") == 1 and get(document, "IsOpenedReadOnly") is False
           and get(document, "IsOpenedViewOnly") is False, "writable part required")
    before, _, foreground = _state(app, document)
    _check(not before["editing"] and _same(app, foreground, document)
           and get(document, "GetConfigurationCount") == 1 and not _running_command(app)["ui_active"],
           "active, idle single-configuration part required")
    selection = get(document, "SelectionManager")
    _check(selection.GetSelectedObjectCount2(-1) == 0, "selection must be empty")
    _check(_types(seed)[1] == "Cut" and _seed_is_unique(app, document, seed), "exact sole Cut required")
    cut = get(seed, "GetDefinition")
    _check(cut.GetEndCondition(True) == 0 and get(cut, "BothDirections") is False
           and _near(cut.GetDepth(True), .004, 1e-12), "calibrated blind Cut required")
    record["before"] = observe_fixture_holes(app, document, 1)
    binding, points_up = _fixture_axis_binding(app, document)
    reverse = not points_up
    record["axis_points_up"] = points_up
    manager = get(document, "FeatureManager")
    select_data = get(selection, "CreateSelectData")
    select_data.Mark = 1

    def verify_selection():
        _check([selection.GetSelectedObjectCount2(mark) for mark in (-1, 1, 4)] == [2, 1, 1]
               and [selection.GetSelectedObjectMark(index) for index in (1, 2)] == [1, 4]
               and _same(app, selection.GetSelectedObject6(1, 1), binding.edge)
               and _same(app, selection.GetSelectedObject6(1, 4), seed)
               and _state(app, document)[0] == before, "selected axis, seed or state differs")

    try:
        _check(binding.edge.Select4(False, select_data) is True and seed.Select2(True, 4) is True,
               "exact axis and seed selection failed")
        verify_selection()
        definition = manager.CreateDefinition(feature_id)
        _check(definition is not None, "CreateDefinition returned null")
        for key, value in _settings(reverse).items():
            setattr(definition, key, value)
        verify_selection()
        record["create_attempted"] = True
        feature = native_call("circular-pattern-calibration", "CreateFeature",
                              lambda: manager.CreateFeature(definition))
        record["creation_returned"] = feature is not None
        _check(feature is not None and get(feature, "GetTypeName2") == "CirPattern",
               "native pattern was not created")
    except Exception:
        try:
            document.ClearSelection2(True)
        except Exception as cleanup:
            record["selection_cleanup_error"] = str(cleanup)
        raise
    document.ClearSelection2(True)
    _check(get(document, "EditRebuild3") is True, "native rebuild failed")
    diagnostics = _diagnose_features(document, 200)
    _check(diagnostics["healthy"] and not diagnostics["truncated"], "rebuild diagnostics failed")
    record["diagnostics"] = diagnostics
    record["definition"] = observe_fixture_pattern(app, document, feature, seed, binding, reverse)
    record["after"] = observe_fixture_holes(app, document, TOTAL_INSTANCES)
    return feature
