"""Create a blind extrusion from exactly one previously inspected material profile."""

import math
import re

from ..contour_geometry import TOLERANCE_MM
from ..revolve_geometry import calibrated_revolve_plane
from .native_trace import native_call
from .windows import _com_value as read
from .windows_documents import _diagnose_features
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _FeatureError, _integer, _state, _read_exact_extrusion
from .windows_features import _blind_boss
from .windows_profile_material import blind_cut, inspect_stock, recheck_stock, verify_change
from .windows_profile_selection import _both, selected_profile
from .windows_profile_solid import verify_profile_solid
from .windows_sketch_inspection import inspect_sketch_windows


def _require(value, message):
    if not value:
        raise ValueError(message)


def _writable(app, doc):
    state, edit, active = _state(app, doc)
    _require(_both(app, active, doc) and edit is None and _running_command(app)["ui_active"] is False,
             "expected the active part without a sketch edit or command")
    _require(_integer(read(doc, "GetType"), "type") == 1
             and _integer(read(doc, "GetConfigurationCount"), "configuration count") == 1
             and read(doc, "IsOpenedReadOnly") is False and read(doc, "IsOpenedViewOnly") is False,
             "expected a writable single-configuration part")
    return state


def _empty(doc):
    bodies = native_call("profile-preflight", "GetBodies2", lambda: doc.GetBodies2(-1, False))
    _require(bodies is None or isinstance(bodies, (tuple, list)) and not bodies,
             "profile extrusion requires an empty part without any existing bodies")


def _health(doc):
    features = []
    health = _diagnose_features(doc, 1000, observations=features)
    _require(health["healthy"] is True and health["truncated"] is False
             and health["scanned_feature_count"] == len(features) > 0,
             "unhealthy or incomplete feature tree")
    _require(all(row["rolled_back"] is False for row in features), "part is rolled back")
    return health


def _check_rollback(doc, expected_count):
    # Recheck the root chain without reading feature errors or equations again.
    feature = read(doc, "FirstFeature")
    for _ in range(expected_count):
        _require(feature is not None and read(feature, "IsRolledBack") is False,
                 "feature tree changed or part is rolled back")
        feature = read(feature, "GetNextFeature")
    _require(feature is None, "feature tree changed during selection")


def _definition(app, document, feature, depth, reverse, cut=False):
    observed, _ = _read_exact_extrusion(app, document, feature)
    definition = observed["definition"]
    value = definition["depth_mm"]
    _require(observed["feature"]["kind"] == ("cut-extrude" if cut else "boss-extrude")
             and math.isfinite(value) and value > 0
             and abs(value - depth) <= TOLERANCE_MM, "wrong feature family or blind extrusion depth")
    _require(definition["reverse_direction"] is (not reverse if cut else reverse) and not definition["both_directions"]
             and definition["end_condition"] == definition["from_type"] == 0
             and not (definition["thin"] or definition["forward_draft"] or definition["reverse_draft"]),
             "expected a solid one-sided blind extrusion without draft")
    return observed


def create_profile_boss(*, app, document, sketch_feature, scope, profile_id, depth_mm, reverse, check_target,
                        material=None, support_distance_mm=0.):
    """No whole-sketch selection or automatic retry. A failed write retains its outcome."""
    mutation = dict(attempted=False, creation_returned=False, may_have_changed=False)
    result = dict(ok=False, action="feature.extrude-profile", sketch_id=scope[2],
                  profile_id=profile_id, depth_mm=depth_mm, reverse=reverse, before_update_stamp=scope[-1],
                  mutation=mutation, selection_attempted=False, selection_verified=False,
                  cleanup_errors=[], stage="preflight")
    if material is not None:
        result.update(material=material, support_distance_mm=support_distance_mm)
    feature = stock = None
    cut = material == "cut"
    try:
        _require(type(depth_mm) in (int, float) and 2*TOLERANCE_MM < depth_mm <= 1e6
                 and type(reverse) is bool and re.fullmatch("sp-[0-9a-f]{32}", profile_id)
                 and type(scope[-1]) is int and scope[-1] >= 0,
                 "invalid depth, direction, profile or update stamp")
        check_target()
        before = _writable(app, document)
        _require(before["update_stamp"] == scope[-1], "stale profile document")
        if material is None:
            _empty(document)
        roots = _health(document)["scanned_feature_count"]
        bindings = {}
        snapshot = inspect_sketch_windows(app=app, document=document, sketch_feature=sketch_feature,
                                         reference_scope=scope, max_segments=256, material_profiles=True,
                                         profile_bindings=bindings)
        if not snapshot["ok"]:
            raise ValueError(snapshot["error"]["message"])
        plane = calibrated_revolve_plane(snapshot["model_to_sketch_transform"])
        _require(not snapshot["sketch"]["absorbed"] and read(sketch_feature, "IsSuppressed") is False
                 and read(sketch_feature, "IsFrozen") is False and (material is not None or plane is not None),
                 "expected an unconsumed profile in a standard origin frame")
        chosen = bindings["profiles"].get(profile_id)
        if chosen is None:
            raise _FeatureError("ProfileReferenceStale", "inspect material profiles again for this sketch")
        result["profile"] = next(p for p in snapshot["material_profiles"] if p["profile_id"] == profile_id)
        result["plane"] = plane or "sketch"
        if material is not None:
            stock = inspect_stock(app, document, chosen.geometry, snapshot["model_to_sketch_transform"],
                                  material, reverse, depth_mm, support_distance_mm)

        def checkpoint():
            check_target()
            _require(_writable(app, document) == before, "profile document changed")

        def before_write():
            check_target()
            if stock is None:
                _empty(document)
            else:
                recheck_stock(app, document, stock)
            _check_rollback(document, roots)
            _require(read(sketch_feature, "IsSuppressed") is False and read(sketch_feature, "IsFrozen") is False
                     and read(sketch_feature, "GetOwnerFeature") is None
                     and _both(app, read(sketch_feature, "GetSpecificFeature2"), bindings["sketch"]),
                     "source profile was replaced or consumed")
            _require(_writable(app, document) == before, "profile document changed")

        manager = read(document, "FeatureManager")
        method = "FeatureCut4" if cut else "FeatureExtrusion3"
        _require(callable(getattr(manager, method, None)), "blind extrusion unavailable")
        result["stage"] = "selection"
        with selected_profile(app, document, bindings, chosen, checkpoint, result,
                              before_write=before_write, returned_feature=lambda: feature):
            result["stage"] = "create"
            mutation.update(attempted=True, may_have_changed=True)
            if cut:
                feature = native_call("profile-cut", method, lambda: blind_cut(manager, depth_mm, reverse))
            else:
                feature = native_call("profile-boss", method, lambda: _blind_boss(manager, depth_mm, reverse, True))
            mutation["creation_returned"] = feature is not None
            _require(feature is not None, method + " did not return a feature")

        result["stage"] = "verification"
        if result["cleanup_errors"]:
            raise ValueError(result["cleanup_errors"][0])
        _require(_both(app, read(app, "ActiveDoc"), document), "active document changed after creation")
        result["rebuilt"] = read(document, "EditRebuild3") is True
        _require(result["rebuilt"], "profile extrusion failed to rebuild")
        result["diagnostics"] = _health(document)
        result.update(_definition(app, document, feature, depth_mm, reverse, cut))
        _require(_both(app, read(sketch_feature, "GetOwnerFeature"), feature),
                 "the new feature does not own the source sketch")
        if stock is not None:
            _require(result["definition"]["feature_scope" if cut else "merge"] is True,
                     "unexpected feature scope or merge mode")
            measured = verify_change(app, document, feature, stock, chosen.geometry, depth_mm, reverse, cut)
        else:
            measured = verify_profile_solid(app, document, chosen.geometry, depth_mm, reverse=reverse, plane=plane)
        after = _writable(app, document)
        _require(after["configuration"] == before["configuration"] and after["modified"]
                 and after["update_stamp"] > before["update_stamp"], "unverified document state after extrusion")
        result.update(ok=True, stage="complete", final_update_stamp=after["update_stamp"],
                      geometry_verification=dict(passed=True, method="native-profile-solid",
                                                 actual_depth_mm=result["definition"]["depth_mm"],
                                                 actual_reverse=reverse,
                                                 outer_segment_count=len(chosen.geometry.segments), **measured))
    except Exception as exc:
        result["error"] = dict(type=getattr(exc, "code", "ProfileExtrusionFailed"), message=str(exc))
    return result, feature
