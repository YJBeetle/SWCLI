"""K20 native candidate orchestration, preserving partial handles and first errors."""
from ..three_hole_plate import OPERATION, INSPECT, QUALIFICATION, parameters, validate, near
from .native_trace import native_call
from .windows import _com_value as read, _error
from .windows_dimension_discovery import _state
from .windows_document_detailing import _native_windows
from .windows_documents import _diagnose_features
from .windows_feature_depth import _running_command
from .windows_feature_depth_profiles import _owned_profile
from .windows_feature_inspection import _same, _observe, _read_exact_extrusion
from .windows_features import extrude_sketch_windows_with_handle
from .windows_measurements import measure_part_windows
from .windows_sketches import _create_profile_sketch_windows_with_handle, _create_without_inference, _standard_plane
from .windows_three_hole_topology import checked, array, observe_sketch, observe_solid
from .windows_two_hole_plate import create_segments
from .windows_weldments import _require_empty_part


def native_context(app, document):
    checked(_native_windows() and read(app, "RevisionNumber") == "33.5.0", "requires native SOLIDWORKS 2025 SP5")
    checked(type(read(document, "GetType")) is int and read(document, "GetType") == 1, "expected a part")
    checked(read(document, "IsOpenedViewOnly") is False and _same(app, document, read(app, "ActiveDoc")),
            "requires active resolved part")
    checked(not _running_command(app)["ui_active"], "command in progress")
    checked(read(read(document, "SketchManager"), "ActiveSketch") is None, "sketch edit in progress")
    count = read(document, "SelectionManager").GetSelectedObjectCount2(-1)
    checked(type(count) is int and count == 0, "selection is not owned")
    checked(read(document, "GetConfigurationCount") == 1, "expected single configuration")


def inspect_payload(app, document, feature, expected, dimensions):
    native_context(app, document)
    observed, _ = _read_exact_extrusion(app, document, feature)
    d = observed["definition"]
    checked(observed["feature"]["native_type"] == "Extrusion" and d["end_condition"] == 0
            and near(d["depth_mm"], 10, 1e-6) and d["merge"] is True
            and not any(d[k] for k in ("reverse_direction", "both_directions", "thin", "forward_draft", "reverse_draft"))
            and d["from_type"] == 0, "not the fixed positive blind boss")
    checked(read(feature, "GetNextFeature") is None, "boss is not final")
    profile, _, sketch = _owned_profile(app, document, feature)
    front = _standard_plane(document, "front", primary_only=True)
    parents = array(read(feature, "GetParents"), "boss parents", 2)
    checked(front is not None and len(parents) == 2
            and sum(_same(app, p, front) for p in parents) == 1
            and sum(_same(app, p, profile) for p in parents) == 1, "unsupported profile support")
    sketch_proof = observe_sketch(app, sketch, expected)
    measured = measure_part_windows(document=document)
    checked(measured["ok"] and not measured.get("warnings"), "measurement unavailable")
    solid_proof = observe_solid(app, document, measured["metrics"], expected)
    diagnostics = _diagnose_features(document, 500)
    checked(diagnostics["healthy"] is True and diagnostics["truncated"] is False
            and read(document.Extension, "NeedsRebuild2") == 0, "unhealthy or incomplete rebuild diagnostics")
    return dict(dimensions=dimensions, qualification=QUALIFICATION, metrics=measured["metrics"],
                **{k: v for k, v in sketch_proof.items() if k != "passed"}, **solid_proof,
                update_stamp=_state(document)[0]["update_stamp"]), profile


def inspect_plate(*, app, document, feature):
    values = parameters()
    expected = validate(**values)

    def observe():
        payload, profile = inspect_payload(app, document, feature, expected, values)
        return payload, [profile]

    result, handles = _observe(action=INSPECT, app=app, document=document, read=observe)
    return result, handles[0] if handles else None


def create_plate(*, app, document, expected_stamp, check_target, values):
    result = dict(action=OPERATION, ok=False, modification_may_have_happened=False)
    profile = boss = None
    warnings = []

    def call(label, fn):
        return native_call("three-hole-plate", label, fn)

    def writable(stamp):
        checked(read(document, "IsOpenedReadOnly") is False and read(document, "IsOpenedViewOnly") is False
                and _same(app, document, read(app, "ActiveDoc")), "active writable part required")
        check_target(stamp)

    try:
        expected = validate(**values)
        native_context(app, document)
        writable(expected_stamp)
        _require_empty_part(document)
        before = _state(document)[0]
        checked(not before["editing"] and before["update_stamp"] == expected_stamp, "unexpected stamp or edit")
        result["modification_may_have_happened"] = True
        made, profile = _create_profile_sketch_windows_with_handle(
            app=app, document=document, plane="front", action=OPERATION, dimensions=values,
            check_target=lambda: writable(expected_stamp),
            create_segments=lambda manager: _create_without_inference(
                manager, lambda: create_segments(manager, expected, call), warnings,
                native_method="CreateLine/CreateCircleByRadius", shape="K20 four-loop profile"),
            verify_sketch=lambda sketch: observe_sketch(app, sketch, expected))
        warnings.extend(made.get("warnings", []))
        if warnings:
            result["warnings"] = warnings
        if not made["ok"] or profile is None or warnings:
            result["error"] = made.get("error", dict(type="K20SketchFailed", message="sketch or restoration failed"))
            return result, profile, None
        current = _state(document)[0]
        checked(current["configuration"] == before["configuration"] and not current["editing"], "sketch context changed")
        checked(not document.GetBodies2(-1, False), "body appeared during sketch creation")
        native_context(app, document)
        writable(current["update_stamp"])
        built, boss = call("blind-boss", lambda: extrude_sketch_windows_with_handle(
            app=app, document=document, sketch_feature=profile, depth_mm=10, reverse=False))
        if built.get("warnings"):
            result.setdefault("warnings", []).extend(built["warnings"])
        if not built["ok"] or boss is None or result.get("warnings"):
            result["error"] = built.get("error", dict(type="K20BossFailed", message="boss or cleanup failed"))
            return result, profile, boss
        checked(built["rebuilt"] is True and built["diagnostics"]["truncated"] is False, "incomplete rebuild")
        payload, parent = inspect_payload(app, document, boss, expected, values)
        checked(_same(app, profile, parent), "wrong absorbed sketch")
        final = _state(document)[0]
        checked(final["configuration"] == before["configuration"] and not final["editing"], "final context changed")
        writable(final["update_stamp"])
        result.update(ok=True, rebuilt=True, **payload)
    except Exception as exc:
        result["error"] = _error(exc)
        if warnings and not result.get("warnings"):
            result["warnings"] = warnings
    return result, profile, boss
