"""Read-only assertions for one private front capsule depth experiment."""

import math

from swcli.contour_geometry import TOLERANCE_MM, validate_public_contour
from swcli.hosts.windows import _com_value
from swcli.hosts.windows_contours import observe_contour
from swcli.hosts.windows_feature_depth import _controls
from swcli.hosts.windows_feature_depth_profiles import _body, _owned_profile, _profile_transform
from swcli.hosts.windows_feature_inspection import _integer, _read_exact_extrusion, _same, _state
from swcli.hosts.windows_measurements import measure_part_windows
from swcli.hosts.windows_sketch_inspection import _feature_id
from swcli.hosts.windows_sketches import _standard_plane

from .contour_native import _require, capsule


_FRONT = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)


def _measure(document, depth):
    result = measure_part_windows(document=document)
    _require(result["ok"] and not result.get("warnings"), "kernel measurement failed")
    return _check_metrics(result["metrics"], depth)


def _check_metrics(metrics, depth):
    area = 200 + 25 * math.pi
    perimeter = 40 + 10 * math.pi
    targets = (
        (metrics["volume_mm3"], area * depth),
        (metrics["surface_area_mm2"], 2 * area + perimeter * depth),
        *((metrics["centroid_mm"][axis], target) for axis, target in zip("xyz", (0, 0, depth / 2))),
    )
    _require(type(metrics["solid_body_count"]) is int and metrics["solid_body_count"] == 1 and all(
        type(actual) in (float, int) and math.isclose(actual, expected, rel_tol=0, abs_tol=1e-5) for actual, expected in targets
    ), "wrong capsule mass properties")
    return metrics


def _read(app, document, boss, profile, depth, reopened):
    payload, _ = _read_exact_extrusion(app, document, boss)
    definition = payload["definition"]
    _require(payload["feature"]["native_type"] == "Extrusion"
             and abs(definition["depth_mm"] - depth) <= TOLERANCE_MM
             and definition["end_condition"] == definition["from_type"] == 0
             and definition["merge"] and not any(definition[key] for key in (
                 "reverse_direction", "both_directions", "thin", "forward_draft", "reverse_draft")),
             "expected a forward blind capsule boss")
    controls = _controls(app, document, boss)
    _require(controls["read_only"] is reopened
             and controls["configurations"] == [controls["configuration"]]
             and not controls["command"]["ui_active"] and not any(controls[key] for key in (
                 "view_only", "equation_count", "has_design_table", "suppressed", "frozen", "rolled_back")),
             "unexpected capsule document or feature controls")
    parent, parents, sketch = _owned_profile(app, document, boss)
    _require(_same(app, profile, parent), "different absorbed sketch")
    front = _standard_plane(document, "front", primary_only=True)
    _require(front is not None and parents == sorted((_feature_id(parent), _feature_id(front))),
             "expected exactly the primary front plane and the live profile")
    transform = _profile_transform(sketch)
    _require(all(abs(a - b) <= 1e-9 for a, b in zip(transform, _FRONT)),
             "expected front sketch coordinates")
    contour = observe_contour(sketch, validate_public_contour("front", **capsule(False)))
    return dict(**payload, controls=controls, transform=transform, contour=contour,
                boss_id=_feature_id(boss), profile_id=_feature_id(parent), parent_ids=parents,
                body=_body(document))


def observe_capsule_depth(*, app, document, boss, profile, phase, previous=None):
    """Assert one stage on the caller's STA. Never select, edit, save or launch.

    Supply the same live handles before and after the edit. On reopen the
    supervisor must rediscover the unique boss and profile in the saved file.
    """
    _require(phase in ("before", "edited", "reopened"), "unknown capsule stage")
    reopened = phase == "reopened"
    if phase == "before":
        _require(previous is None, "expected fresh case")
    else:
        _require(previous is not None and previous["phase"] == ("edited" if reopened else "before"),
                 "missing prior capsule stage")
    depth = 10 if phase == "before" else 15
    state, edit, active = _state(app, document)
    _require(_integer(_com_value(document, "GetType"), "GetType") == 1
             and _same(app, document, active) and edit is None and not (reopened and state["modified"]),
             "expected active part outside sketch edit and clean reopen")
    frame = _read(app, document, boss, profile, depth, reopened)
    metrics = _measure(document, depth)
    _require(frame == _read(app, document, boss, profile, depth, reopened),
             "capsule observation changed during measurement")
    after, _, foreground = _state(app, document)
    _require(after == state and _same(app, document, foreground)
             and frame["controls"]["configuration"] == state["configuration"],
             "document changed during observation")
    if previous is not None:
        _require(previous["state"]["configuration"] == state["configuration"],
                 "configuration changed")
        if not reopened:
            _require(all(frame[key] == previous["frame"][key] for key in (
                "feature", "controls", "boss_id", "profile_id", "parent_ids", "transform", "contour")),
                "live capsule identity or geometry changed during edit")
    return dict(phase=phase, frame=frame, metrics=metrics, state=state, full_acceptance_eligible=False)
