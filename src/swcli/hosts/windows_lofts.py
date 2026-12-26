"""Native SOLIDWORKS 2025 SP5 loft with two ordered coaxial circles."""

import math

from .native_trace import native_call
from .windows import _com_value, _error
from .windows_document_detailing import _native_windows
from .windows_documents import _diagnose_features
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _FeatureError, _same, _state
from .windows_feature_selections import _null_dispatch
from .windows_guided_loft import _check_selection, _post_selection
from .windows_loft_scope import same
from .windows_measurements import measure_part_windows
from .windows_sketch_inspection import inspect_sketch_windows
from .windows_sketches import _unabsorbed_profile
from .windows_sweeps import _is_source
from ..revolve_geometry import STANDARD_REVOLVE_FRAMES
from ..loft_geometry import verify_loft_box, verify_loft_metrics


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_section(observation, y_mm):
    """Require the full circle at the specified ordered model position."""
    require(observation["ok"] and len(observation["segments"]) == 1,
            "section must contain one readable segment")
    transform = observation["model_to_sketch_transform"]
    expected = list(STANDARD_REVOLVE_FRAMES["top"])
    expected[11] = -y_mm / 1000
    require(len(transform) == len(expected) and all(
        math.isclose(got, want, rel_tol=0, abs_tol=1e-12)
        for got, want in zip(transform, expected)), "section frame or offset differs")
    segment = observation["segments"][0]
    geometry = segment["geometry"] or {}
    require(segment["construction"] is False and geometry.get("kind") == "arc" and
            geometry["complete_circle"] is True and
            math.isclose(geometry["radius_mm"], 5, rel_tol=0, abs_tol=1e-6) and all(
                math.isclose(geometry["center_mm"][axis], 0, rel_tol=0, abs_tol=1e-6)
                for axis in "xyz"), "section must be an origin-centered full 10 mm circle")


def observe_loft_box(document):
    bodies = tuple(document.GetBodies2(0, False) or ())
    require(len(bodies) == 1, "bounding box requires one solid")
    coordinates = [float(value) * 1000 for value in _com_value(bodies[0], "GetBodyBox")]
    verify_loft_box(coordinates[:3], coordinates[3:])
    return {"method": "IBody2.GetBodyBox", "accuracy": "approximate", "coordinate_system": "model",
            "maximum_component_error_mm": 0.25,
            "minimum_mm": coordinates[:3], "maximum_mm": coordinates[3:]}


def read_definition(app, document, feature, sections, cleanup):
    data = _com_value(feature, "GetDefinition")
    require(data is not None, "native loft definition is unavailable")
    try:
        require(data.AccessSelections(document, _null_dispatch()) is True,
                "loft definition refused selection access")
        profiles = _com_value(data, "Profiles")
        require(_com_value(data, "GetProfileCount") == 2 and
                isinstance(profiles, (tuple, list)) and len(profiles) == 2 and all(
                    _is_source(app, actual, expected) for actual, expected in zip(profiles, sections)),
                "native loft definition does not bind the two sections in order")
        require(_com_value(data, "IsThinFeature") is False and
                _com_value(data, "GetGuideCurvesCount") == 0,
                "expected a solid loft without guide curves")
        return {"ordered_profiles_match": True, "profile_count": 2, "thin": False, "guide_count": 0}
    finally:
        cleanup("ReleaseSelectionAccess", lambda: _com_value(data, "ReleaseSelectionAccess"))


def _clear_sections(app, document, before, selected, attempted, feature):
    """Never clear a changed list, or retry a failed post-creation cleanup."""
    def observe():
        current, edit, active = _state(app, document)
        require(same(app, document, active) and edit is None and
                current["configuration"] == before["configuration"] and not _running_command(app)["ui_active"],
                "loft cleanup context changed")
        manager = _com_value(document, "SelectionManager")
        if feature is not None:
            return _post_selection(app, manager, selected, feature)
        count = manager.GetSelectedObjectCount2(-1)
        require(type(count) is int and 0 <= count <= len(selected), "unexpected loft selection count")
        if count == 0:
            return "empty"
        # A failed selection may have left only the acquired prefix. Once
        # creation was called a partial list no longer has a known owner.
        require(not attempted or count == len(selected), "partial selection after loft creation")
        _check_selection(app, manager, selected[:count])
        return count

    observed = observe()
    if observed != "empty":
        require(observe() == observed, "loft selection changed before cleanup")
        document.ClearSelection2(True)
        _check_selection(app, _com_value(document, "SelectionManager"), [])


def create_loft_windows_with_handle(*, app, document, sections, expected_update_stamp, recheck_context=None):
    """Create one bounded native loft, retaining the first failure."""
    receipt = {"ok": False, "action": "feature.loft", "cleanup_errors": [],
               "mutation": dict(attempted=False, creation_returned=False, may_have_changed=False)}
    feature = before = None
    selected = []
    checked_cleanup = False
    stage = "preflight"

    def cleanup(stage, call):
        try:
            call()
        except Exception as exc:
            receipt["cleanup_errors"].append(dict(stage=stage, error=str(exc)))

    try:
        if not _native_windows() or _com_value(app, "RevisionNumber") != "33.5.0":
            raise _FeatureError("LoftRevisionUnsupported", "native SOLIDWORKS 2025 SP5 required")
        before, edit, foreground = _state(app, document)
        if before["update_stamp"] != expected_update_stamp:
            raise _FeatureError("DocumentUpdateConflict", "part update stamp changed during activation")
        require(not before["editing"] and _same(app, document, foreground),
                "exact part must be active outside sketch edit")
        if _com_value(document, "IsOpenedReadOnly") is not False or _com_value(document, "IsOpenedViewOnly") is not False:
            raise _FeatureError("DocumentReadOnly", "loft requires a writable part")
        require(_com_value(document, "GetType") == 1 and _com_value(document, "GetConfigurationCount") == 1
                and not _running_command(app)["ui_active"], "expected an idle single-configuration part")
        bodies = document.GetBodies2(-1, False)
        if bodies is not None and (not isinstance(bodies, (list, tuple)) or bodies):
            raise _FeatureError("LoftBodyConflict", "first loft requires an empty part")
        try:
            require(len(sections) == 2 and not _same(app, *sections), "two distinct ordered sections required")
            for section, y_mm in zip(sections, (0, 30)):
                require(_unabsorbed_profile(app, document, section) is not None,
                        "section must be an exact, unabsorbed sketch")
                verify_section(inspect_sketch_windows(
                    app=app, document=document, sketch_feature=section, max_segments=1), y_mm)
        except ValueError as exc:
            raise _FeatureError("LoftSectionConflict", str(exc)) from exc
        selection = _com_value(document, "SelectionManager")
        require(selection.GetSelectedObjectCount2(-1) == 0, "existing selection is not owned")
        manager = _com_value(document, "FeatureManager")
        ready, ready_edit, ready_foreground = _state(app, document)
        require(ready == before and _same(app, edit, ready_edit) and _same(app, foreground, ready_foreground),
                "document changed during preflight")

        require(callable(recheck_context), "loft requires a live registry and lease check")
        stage = "select-sections"
        for section in sections:
            _check_selection(app, selection, selected)
            selected.append((1, section))
            require(section.Select2(True, 1) is True, "loft section selection failed")
        stage = "commit-guard"
        recheck_context()
        require(_com_value(document, "IsOpenedReadOnly") is False and
                _com_value(document, "IsOpenedViewOnly") is False and
                _com_value(document, "GetConfigurationCount") == 1 and not _running_command(app)["ui_active"],
                "loft part no longer writable or idle")
        selection = _com_value(document, "SelectionManager")
        _check_selection(app, selection, selected)
        require(selection.GetSelectedObjectCount2(1) == 2
                and all(_is_source(app, selection.GetSelectedObject6(index, 1), section)
                        for index, section in enumerate(sections, start=1)),
                "marked sections do not match the requested order")
        current, current_edit, current_foreground = _state(app, document)
        if (current != before or not _same(app, edit, current_edit)
                or not _same(app, document, current_foreground) or not _same(app, current_foreground, document)):
            raise _FeatureError("DocumentUpdateConflict", "loft context changed after section selection")
        stage = "InsertProtrusionBlend2"
        receipt["mutation"].update(attempted=True, may_have_changed=True)
        # No start/end constraints, guides, centerline or thin walls.
        # 2 is swGuideCurveInfluenceNextEdge in the SW2025 API.
        feature = native_call("loft", "IFeatureManager.InsertProtrusionBlend2", lambda: manager.InsertProtrusionBlend2(
            False, True, False, 1.0, 0, 0, 1.0, 1.0, True, True,
            False, 0.0, 0.0, 0, True, True, True, 2))
        receipt["mutation"]["creation_returned"] = feature is not None
        require(feature is not None, "native loft creation returned no feature")
        stage = "read-definition"
        name, kind = _com_value(feature, "Name"), _com_value(feature, "GetTypeName2")
        if isinstance(name, str) and isinstance(kind, str):
            receipt["feature"] = {"name": name, "type": kind}
        require(kind == "Blend" and isinstance(name, str) and name.strip(),
                "creation did not return a named native loft")
        stage = "post-selection"
        checked_cleanup = True
        try:
            _clear_sections(app, document, before, selected, True, feature)
        except Exception as exc:
            receipt["cleanup_errors"].append(dict(stage=stage, error=str(exc)))
            raise
        stage = "read-definition"
        receipt["definition"] = read_definition(app, document, feature, sections, cleanup)
        require(not receipt["cleanup_errors"], "loft definition cleanup failed")
        stage = "measure"
        require(_com_value(document, "EditRebuild3") is True and len(document.GetBodies2(-1, False) or ()) == 1,
                "loft rebuild must leave one body")
        receipt["diagnostics"] = _diagnose_features(document, 500)
        require(receipt["diagnostics"]["healthy"] is True and receipt["diagnostics"]["truncated"] is False,
                "loft feature diagnostics are unhealthy or incomplete")
        measured = measure_part_windows(document=document)
        require(measured["ok"], "loft body could not be measured")
        receipt["metrics"] = measured["metrics"]
        verify_loft_metrics(receipt["metrics"])
        receipt["bounding_box"] = observe_loft_box(document)
    except Exception as exc:
        receipt["error"] = (dict(type=exc.code, message=str(exc)) if isinstance(exc, _FeatureError) else _error(exc))
        receipt["error"]["stage"] = stage
    finally:
        if selected and not checked_cleanup:
            cleanup("ClearSelection2", lambda: _clear_sections(
                app, document, before, selected, receipt["mutation"]["attempted"], feature))
        if before is not None:
            def verify_restore():
                after, after_edit, after_foreground = _state(app, document)
                if after["update_stamp"] != before["update_stamp"]:
                    receipt["mutation"]["may_have_changed"] = True
                require(after["configuration"] == before["configuration"] and
                        _same(app, edit, after_edit) and _same(app, foreground, after_foreground),
                        "native configuration, edit state, or foreground changed")
                if selected:
                    _check_selection(app, _com_value(document, "SelectionManager"), [])
            cleanup("verify-restoration", verify_restore)
    if receipt["cleanup_errors"]:
        receipt.setdefault("error", dict(type="LoftCleanupFailed", message="native cleanup failed"))
    receipt["ok"] = "error" not in receipt
    return receipt, feature
