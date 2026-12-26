"""Equal-spacing pattern of a single through-cut about a disk's outer wall."""

from contextlib import contextmanager

from ..cut_end import THROUGH_ALL
from ..full_circle import OP, inspect_disk
from .native_trace import native_call
from .windows import _com_value as get, _error
from .windows_circular_patterns import _CIRCULAR_PATTERN, _settings
from .windows_documents import _diagnose_features
from .windows_entity_observation import (
    _identical, _integer, _sequence, observe_part_faces_with_handles,
)
from .windows_entity_references import resolve_verified_reference
from .windows_feature_depth import _running_command
from .windows_feature_inspection import _same, _state, _types
from .windows_fillets import _check, _null_dispatch, _supported_chamfer_host, _volume
from .windows_linear_patterns import _check_settings, _seed_is_unique


def _match(app, left, right, label):
    _check(_identical(app, left, right) and _identical(app, right, left),
           label + " identity differs")


@contextmanager
def _cleanup(result, stage, release):
    """Preserve the first error even when restoring native state also fails."""
    failed = True
    try:
        yield
        failed = False
    finally:
        try:
            native_call(OP, stage, release)
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage=stage, error=str(exc)))
            if not failed:
                raise


def _disk(app, document, binding, seed, count, result, before=None, *, principal_axis=None):
    # The complete census captures and round-trips every face reference.
    observation, handles = observe_part_faces_with_handles(app, document)
    if not observation["ok"]:
        raise RuntimeError(observation["error"]["message"])
    rows = observation["faces"]
    volume = _volume(document, OP)
    result["before_volume_mm3" if before is None else "after_volume_mm3"] = volume
    proof = inspect_disk(rows, volume, count, before=before, principal_axis=principal_axis)
    radius = (before if before is not None else proof)["outer_radius_mm"]
    outer, = [handle for row, handle in zip(rows, handles)
              if row["surface_kind"] == "cylinder"
              and abs(row["surface_geometry"]["cylinder"]["radius_mm"] - radius) <= 1e-6]
    # The old COM wrapper need not survive creation. Resolve again at full
    # rebuild depth, independently of the resolution during selection access.
    axis = resolve_verified_reference(get(document, "Extension"), binding.reference)
    _match(app, outer.face, axis, "resolved exterior face")
    if before is None:
        _match(app, outer.body, binding.body, "registered body")
        _match(app, outer.face, binding.face, "registered exterior face")
        hole, = [handle for row, handle in zip(rows, handles)
                 if row["surface_kind"] == "cylinder" and handle is not outer]
        _check(_integer(get(seed, "GetFaceCount"), "seed face count") == 1,
               "seed must own exactly one hole face")
        owned, = _sequence(get(seed, "GetFaces"), "seed faces")
        _match(app, owned, hole.face, "seed hole")
    return proof


def _verify_definition(app, document, feature, seed, reference, settings, result):
    data = get(feature, "GetDefinition")
    _check(data is not None and native_call(
        OP, "AccessSelections", lambda: data.AccessSelections(document, _null_dispatch())
    ) is True, "pattern definition access failed")
    with _cleanup(result, "ReleaseSelectionAccess", lambda: data.ReleaseSelectionAccess()):
        _check_definition(app, document, data, seed, reference, settings)


def _check_definition(app, document, data, seed, reference, settings):
    _check_settings(data, settings)
    counts = [_integer(get(data, key), key) for key in (
        "GetPatternFeatureCount", "GetPatternFaceCount", "GetPatternBodyCount", "GetSkippedItemCount")]
    _check(counts == [1, 0, 0, 0], "pattern scope differs")
    source, = _sequence(get(data, "PatternFeatureArray"), "pattern seeds")
    _match(app, source, seed, "pattern seed")
    axis = resolve_verified_reference(get(document, "Extension"), reference)
    _match(app, get(data, "Axis"), axis, "pattern axis")


def _guard(app, document, initial):
    state, _, active = _state(app, document)
    _match(app, active, document, "active document")
    _check(not state["editing"] and state["configuration"] == initial["configuration"]
           and not _running_command(app)["ui_active"]
           and _integer(get(document, "GetConfigurationCount"), "configuration count") == 1
           and get(document, "IsOpenedReadOnly") is False and get(document, "IsOpenedViewOnly") is False,
           "idle writable single-configuration part required")
    return state


def _count(selection, mark=-1):
    return _integer(selection.GetSelectedObjectCount2(mark), "selection count")


def _axis_only(app, selection, face):
    _check(_count(selection) == _count(selection, 1) == 1
           and _integer(selection.GetSelectedObjectMark(1), "selection mark") == 1,
           "expected only the marked exterior face")
    _match(app, selection.GetSelectedObject6(1, 1), face, "selected exterior face")


def _marked_pair(app, selection, face, seed):
    _check([_count(selection, mark) for mark in (-1, 1, 4)] == [2, 1, 1]
           and [_integer(selection.GetSelectedObjectMark(i), "selection mark") for i in (1, 2)] == [1, 4],
           "expected only exterior face and seed in order")
    _match(app, selection.GetSelectedObject6(1, 1), face, "selected exterior face")
    _match(app, selection.GetSelectedObject6(1, 4), seed, "selected seed")


def _selected(app, document, initial, selection, face, seed):
    _marked_pair(app, selection, face, seed)
    _check(_guard(app, document, initial) == initial, "part changed during selection")


def _clear_owned(app, document, initial, selection, face, seed, acquired, feature):
    # A failed second selection may leave just the axis. After creation
    # the host may already have consumed both selections.
    count = _count(selection)
    if count == 0:
        return
    _check(0 < count <= acquired, f"selection ownership changed (count={count})")
    _guard(app, document, initial)
    if count == 1:
        mark = _integer(selection.GetSelectedObjectMark(1), "selection mark")
        if mark == 1:
            _axis_only(app, selection, face)
        elif mark == 4 and acquired == 2:
            _match(app, selection.GetSelectedObject6(1, 4), seed, "remaining seed")
        else:
            _check(mark == 0 and feature is not None and get(feature, "GetTypeName2") == "CirPattern",
                   f"unexpected remaining selection mark {mark}")
            _match(app, selection.GetSelectedObject6(1, 0), feature, "new pattern")
    else:
        _marked_pair(app, selection, face, seed)
    _check(_count(selection) == count, "selection changed before cleanup")
    document.ClearSelection2(True)


def create_full_circle(*, app, document, binding, seed, total_instances, capture=None, principal_axis=None):
    mutation = dict(attempted=False, creation_returned=False, may_have_changed=False)
    result = dict(ok=False, action=OP, cleanup_errors=[], mutation=mutation)
    feature = initial = None
    owned = False
    try:
        _check(_supported_chamfer_host(app), "SOLIDWORKS 33.5.0 required")
        _check(_integer(get(document, "GetType"), "document type") == 1, "part required")
        initial, edit, foreground = _state(app, document)
        _check(_guard(app, document, initial) == initial, "part changed before inspection")
        selection = get(document, "SelectionManager")
        _check(_count(selection) == 0, "empty selection required")
        _check(_types(seed)[1] == "Cut" and _seed_is_unique(app, document, seed, pattern_type="CirPattern"),
               "exact sole Cut required")
        cut = get(seed, "GetDefinition")
        _check(_integer(cut.GetEndCondition(True), "cut end condition") == THROUGH_ALL
               and get(cut, "BothDirections") is False, "single-direction through-all Cut required")
        before = _disk(app, document, binding, seed, total_instances, result, principal_axis=principal_axis)
        if capture is not None:
            capture.update(geometry=dict(before), reference=binding.reference)
        settings = dict(_settings(False, 360, total_instances), EqualSpacing=True)
        manager = get(document, "FeatureManager")
        mark = get(selection, "CreateSelectData")
        mark.Mark = 1
        _check(_guard(app, document, initial) == initial and _count(selection) == 0,
               "part or selection changed before selection")
        owned = True
        acquired = 0
        with _cleanup(result, "ClearSelection2", lambda: _clear_owned(
                app, document, initial, selection, binding.face, seed, acquired, feature)):
            _check(binding.face.Select4(True, mark) is True, "axis selection failed")
            acquired = 1
            _axis_only(app, selection, binding.face)
            _check(_guard(app, document, initial) == initial, "part changed before seed selection")
            _check(seed.Select2(True, 4) is True, "seed selection failed")
            acquired = 2
            _selected(app, document, initial, selection, binding.face, seed)
            definition = native_call(OP, "CreateDefinition", lambda: manager.CreateDefinition(_CIRCULAR_PATTERN))
            _check(definition is not None, "missing pattern definition")
            for key, value in settings.items():
                setattr(definition, key, value)
            _selected(app, document, initial, selection, binding.face, seed)
            mutation.update(attempted=True, may_have_changed=True)
            feature = native_call(OP, "CreateFeature", lambda: manager.CreateFeature(definition))
            mutation["creation_returned"] = feature is not None
            _check(feature is not None and get(feature, "GetTypeName2") == "CirPattern",
                   "native circular pattern was not created")
        _check(_count(selection) == 0, "owned selection not cleared")
        _guard(app, document, initial)
        result["rebuilt"] = native_call(OP, "ForceRebuild3", lambda: document.ForceRebuild3(False)) is True
        _check(result["rebuilt"], "forced rebuild failed")
        _verify_definition(app, document, feature, seed, binding.reference, settings, result)
        stable = _guard(app, document, initial)
        diagnostics = result["diagnostics"] = _diagnose_features(document, 200)
        _check(diagnostics["healthy"] is True and diagnostics["truncated"] is False, "pattern diagnostics failed")
        result["verification"] = _disk(app, document, binding, seed, total_instances, result, before)
        _check(_guard(app, document, initial) == stable, "part changed during verification")
    except Exception as exc:
        result["error"] = _error(exc)
    if initial is not None:
        try:
            after, edit_after, foreground_after = _state(app, document)
            if after != initial:
                mutation["may_have_changed"] = True
            _check(after["configuration"] == initial["configuration"] and _same(app, edit, edit_after)
                   and _same(app, foreground, foreground_after), "document state changed")
            if owned:
                _check(_count(selection) == 0, "owned selection not restored")
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage="verify-restoration", error=str(exc)))
    if feature is not None:
        try:
            result["feature"] = dict(name=get(feature, "Name"), type=get(feature, "GetTypeName2"))
        except Exception as exc:
            result.setdefault("error", _error(exc))
    if result["cleanup_errors"]:
        result.setdefault("error", dict(type="PatternRestorationFailed", message="native cleanup failed"))
    result["ok"] = "error" not in result
    return result, feature
