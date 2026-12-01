"""Native full-feature mirror for one offset blind cut on the fixed part fixture."""

import math

from .native_trace import native_call
from .windows import _com_value as get, _error
from .windows_documents import _diagnose_features
from .windows_edge_observation import observe_part_edges_with_handles
from .windows_entity_observation import observe_part_faces_with_handles
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _same, _state, _types
from .windows_fillets import _chamfer_line, _check, _null_dispatch, _supported_chamfer_host, _volume
from .windows_linear_patterns import _BOX_LINES
from .windows_sketches import _features, _standard_plane


def _near(actual, expected):
    return math.isclose(actual, expected, rel_tol=0, abs_tol=1e-5)


def _geometry(app, document, centers):
    observation, _ = observe_part_faces_with_handles(app, document)
    count = len(tuple(document.GetBodies2(-1, False) or ()))
    _check(observation["ok"] and count == observation["body_count"] == 1,
           "expected one observed solid body")
    edges, _ = observe_part_edges_with_handles(app, document)
    _check(edges["ok"] and _BOX_LINES <= {_chamfer_line(row) for row in edges["edges"]},
           "verified rectangular block edges required")
    holes = []
    for face in observation["faces"]:
        if face["surface_kind"] != "cylinder":
            continue
        cylinder = face["surface_geometry"]["cylinder"]
        x, y, _ = cylinder["axis_point_mm"]
        ax, ay, az = cylinder["axis_direction"]
        _check(_near(y, 0) and _near(ax, 0) and _near(ay, 0) and _near(abs(az), 1)
               and _near(cylinder["radius_mm"], 2) and _near(face["area_mm2"], 16 * math.pi),
               "blind hole geometry differs from the verified fixture")
        holes.append(x)
    holes.sort()
    volume = _volume(document, "feature-mirror")
    _check(len(holes) == len(centers) and all(_near(x, y) for x, y in zip(holes, centers))
           and _near(volume, 18000 - len(centers) * 16 * math.pi), "hole centers or volume differ")
    return volume, holes


def _identity(app, candidate, expected):
    return candidate is not None and _same(app, candidate, expected) and _same(app, expected, candidate)


def _as_ref_plane(entity):
    import pythoncom
    from pywintypes import IID
    from win32com.client.dynamic import DumbDispatch

    from .windows_revolves import _REF_PLANE_IID

    native = DumbDispatch(entity)._oleobj_
    return DumbDispatch(native.QueryInterface(IID(_REF_PLANE_IID), pythoncom.IID_IDispatch))


def _matches_datum(app, candidate, expected):
    if candidate is None:
        return False
    if _identity(app, candidate, expected):
        return True
    # The definition can expose an IRefPlane while the prelude exposes IFeature.
    # Compare the same native interface on both sides, including the exact datum.
    return _identity(app, _as_ref_plane(candidate), _as_ref_plane(get(expected, "GetSpecificFeature2")))


def _feature_tree(document):
    return [(feature, get(feature, "Name"), _types(feature)[1]) for feature in _features(document)]


def _verify_neighbors(app, document, feature, original):
    current = _feature_tree(document)
    existing = [item for item in current if not _identity(app, item[0], feature)]
    _check(len(current) == len(original) + 1 and len(existing) == len(original)
           and all(before[1:] == after[1:] and _identity(app, after[0], before[0])
                   for before, after in zip(original, existing)), "original feature tree changed")


def _definition(app, document, feature, plane, seed, call, cleanup, observed):
    definition = call("GetDefinition", lambda: get(feature, "GetDefinition"))
    _check(definition is not None, "MirrorPattern definition unavailable")
    _check(call("AccessSelections", lambda: definition.AccessSelections(document, _null_dispatch())) is True,
           "MirrorPattern definition access failed")
    try:
        observed["plane_type"] = get(definition, "GetMirrorPlaneType")
        _check(type(observed["plane_type"]) is int and observed["plane_type"] == 1,
               "MirrorPattern definition is not a datum plane")
        observed["plane_matches"] = _matches_datum(app, get(definition, "Plane"), plane)
        seeds = tuple(get(definition, "PatternFeatureArray") or ())
        observed["seed_count"] = len(seeds)
        observed["seed_matches"] = len(seeds) == 1 and _identity(app, seeds[0], seed)
        observed["geometry_pattern"] = get(definition, "GeometryPattern")
        _check(observed["plane_matches"], "MirrorPattern datum identity differs")
        _check(observed["seed_count"] == 1, "MirrorPattern seed count differs")
        _check(observed["seed_matches"], "MirrorPattern seed identity differs")
        _check(observed["geometry_pattern"] is False, "MirrorPattern solve mode differs")
    finally:
        cleanup("ReleaseSelectionAccess", lambda: get(definition, "ReleaseSelectionAccess"))


def create_mirror(*, app, document, seed, plane, expected_update_stamp):
    result = dict(ok=False, action="feature.mirror",
                  mutation=dict(attempted=False, creation_returned=False, may_have_changed=False),
                  cleanup_errors=[])
    feature = before = None
    selection_owned = False

    def call(name, function):
        return native_call("feature-mirror", name, function)

    def cleanup(name, function):
        try:
            call(name, function)
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage=name, error=str(exc)))

    try:
        _check(plane == "right", "the standard right plane is required")
        _check(_supported_chamfer_host(app), "mirror requires native Windows SOLIDWORKS 33.5.0")
        _check(get(document, "GetType") == 1 and get(document, "IsOpenedReadOnly") is False
               and get(document, "IsOpenedViewOnly") is False, "writable part required")
        before, edit, foreground = _state(app, document)
        _check(before["update_stamp"] == expected_update_stamp and not before["editing"]
               and _same(app, foreground, document) and get(document, "GetConfigurationCount") == 1
               and not _running_command(app)["ui_active"], "active, unchanged single-configuration part required")
        selection = get(document, "SelectionManager")
        _check(selection.GetSelectedObjectCount2(-1) == 0, "existing selection must be empty")
        original = _feature_tree(document)
        _check(all(kind != "MirrorPattern" for _, _, kind in original), "a feature mirror already exists")
        cuts = [item for item, _, kind in original if kind == "Cut"]
        _check(len(cuts) == 1 and _identity(app, cuts[0], seed), "exact sole Cut feature required")
        cut = get(seed, "GetDefinition")
        _check(cut is not None and cut.GetEndCondition(True) == 0 and get(cut, "BothDirections") is False
               and math.isclose(cut.GetDepth(True), .004, rel_tol=0, abs_tol=1e-12),
               "single-direction 4 mm blind Cut required")
        datum = _standard_plane(document, plane, primary_only=True)
        _check(datum is not None, "standard right origin datum was not found")
        result["before_volume_mm3"], _ = _geometry(app, document, (10,))
        manager = get(document, "FeatureManager")
        selection_owned = True
        _check(call("seed.Select2", lambda: seed.Select2(False, 1)) is True
               and call("plane.Select2", lambda: datum.Select2(True, 2)) is True, "native selection failed")
        selected_state, _, active = _state(app, document)
        _check([selection.GetSelectedObjectCount2(mark) for mark in (-1, 1, 2)] == [2, 1, 1]
               and [selection.GetSelectedObjectMark(i) for i in (1, 2)] == [1, 2]
               and _identity(app, selection.GetSelectedObject6(1, 1), seed)
               and _identity(app, selection.GetSelectedObject6(1, 2), datum)
               and _identity(app, _standard_plane(document, plane, primary_only=True), datum)
               and selected_state == before and _same(app, document, active), "selection, datum or stamp changed")
        result["mutation"].update(attempted=True, may_have_changed=True)
        feature = call("InsertMirrorFeature2", lambda: manager.InsertMirrorFeature2(False, False, False, False, 0))
        result["mutation"]["creation_returned"] = feature is not None
        _check(feature is not None, "InsertMirrorFeature2 returned null")
        result["feature"] = dict(name=get(feature, "Name"), type=_types(feature)[1])
        _check(result["feature"]["type"] == "MirrorPattern", "native result is not a MirrorPattern")
        document.ClearSelection2(True)
        _check(call("EditRebuild3", lambda: get(document, "EditRebuild3")) is True, "native rebuild failed")
        result["rebuilt"] = True
        result["definition"] = {}
        _definition(app, document, feature, datum, seed, call, cleanup, result["definition"])
        _check(not result["cleanup_errors"], "native definition release failed")
        _verify_neighbors(app, document, feature, original)
        result["diagnostics"] = call("diagnose", lambda: _diagnose_features(document, 200))
        _check(result["diagnostics"]["healthy"] is True and result["diagnostics"]["truncated"] is False,
               "feature diagnostics incomplete or unhealthy")
        result["after_volume_mm3"], holes = _geometry(app, document, (-10, 10))
        result["verification"] = dict(passed=True, seed_matches=True, plane_matches=True,
                                      neighbors_preserved=True, geometry_pattern=False,
                                      body_count=1, hole_centers_x_mm=holes)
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
                    _check(selection.GetSelectedObjectCount2(-1) == 0, "owned selection was not cleared")
            cleanup("verify-restoration", restore)
    if result["cleanup_errors"]:
        result.setdefault("error", dict(type="MirrorRestorationFailed", message="native cleanup failed"))
    result["ok"] = "error" not in result
    return result, feature
