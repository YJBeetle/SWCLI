"""Edit an original disk pattern, preserving the seed, pattern and cylindrical axis."""

from ..circle_count import OP
from .native_trace import native_call
from .windows import _com_value as get
from .windows_circular_patterns import _settings
from .windows_documents import _diagnose_features
from .windows_entity_references import resolve_verified_reference
from .windows_fillets import _check, _null_dispatch, _supported_chamfer_host
from .windows_full_circle import (
    _check_definition, _count, _disk, _guard, _match, _verify_definition,
)
from .windows_linear_pattern_edits import feature_error


def _submit(app, document, binding, target, result, guard):
    mutation = result["mutation"]
    data = get(binding.pattern, "GetDefinition")
    null = _null_dispatch()
    selection = get(document, "SelectionManager")

    def current():
        _check(_count(selection) == 0, "unexpected selection during pattern edit")
        return _guard(app, document, binding.state)

    before = current()
    start = binding.state["update_stamp"]
    _check(before["update_stamp"] == start and before["modified"] is False,
           "part changed before pattern access")
    mutation.update(selection_access_attempted=True, may_have_changed=True)
    _check(native_call(OP, "AccessSelections", lambda: data.AccessSelections(document, null)) is True,
           "pattern selection access failed")

    try:
        # Native rollback can advance the stamp. Freeze it before reading any definition fields.
        live = current()
        _check(live["update_stamp"] >= start and live == dict(before, update_stamp=live["update_stamp"]),
               "part changed during pattern access")
        settings = dict(_settings(False, 360, binding.count), EqualSpacing=True)
        _check_definition(app, document, data, binding.seed, binding.reference, settings)
        guard(live["update_stamp"])
        _check(current() == live, "part changed before pattern setter")
        mutation["setter_attempted"] = True
        native_call(OP, "TotalInstances.set", lambda: setattr(data, "TotalInstances", target))
        _check_definition(app, document, data, binding.seed, binding.reference, dict(settings, TotalInstances=target))
        guard(live["update_stamp"])
        _check(current() == live, "part changed before pattern commit")
        mutation["commit_attempted"] = True
        ok = native_call(OP, "ModifyDefinition", lambda: binding.pattern.ModifyDefinition(data, document, null))
        _check(ok is True, "pattern commit failed or unknown")
        mutation["committed"] = True
    finally:
        if not mutation["commit_attempted"]:
            try:
                native_call(OP, "ReleaseSelectionAccess", lambda: data.ReleaseSelectionAccess())
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="ReleaseSelectionAccess", error=str(exc)))


def edit(app, document, binding, target, result, guard):
    _check(_supported_chamfer_host(app) and get(document, "GetType") == 1, "33.5.0 part required")
    initial = _guard(app, document, binding.state)
    selection = get(document, "SelectionManager")
    _check(not initial["modified"] and get(document, "GetPathName") and _count(selection) == 0
           and initial["update_stamp"] == binding.state["update_stamp"], "clean saved creation state required")

    def identities():
        for obj, ref in zip((binding.seed, binding.pattern), binding.refs):
            resolved = resolve_verified_reference(get(document, "Extension"), ref)
            _match(app, obj, resolved, "pattern or seed")

    identities()
    feature_error(binding.pattern)
    previous = {}
    _disk(app, document, binding, binding.seed, binding.count, previous, binding.geometry)
    result["before_volume_mm3"] = previous["after_volume_mm3"]
    _check(_guard(app, document, binding.state) == initial and _count(selection) == 0,
           "part changed during pattern preflight")
    guard(initial["update_stamp"])
    _submit(app, document, binding, target, result, guard)
    result["rebuilt"] = native_call(OP, "ForceRebuild3", lambda: document.ForceRebuild3(False)) is True
    _check(result["rebuilt"], "forced rebuild failed")
    feature_error(binding.pattern)
    identities()
    settings = dict(_settings(False, 360, target), EqualSpacing=True)
    _verify_definition(app, document, binding.pattern, binding.seed, binding.reference, settings, result)
    stable = _guard(app, document, binding.state)
    _check(stable["modified"] and stable["update_stamp"] != initial["update_stamp"], "no pattern change")
    diagnostics = result["diagnostics"] = _diagnose_features(document, 200)
    _check(diagnostics["healthy"] and not diagnostics["truncated"], "pattern diagnostics failed")
    result["verification"] = _disk(app, document, binding, binding.seed, target, result, binding.geometry)
    identities()
    _check(_guard(app, document, binding.state) == stable and _count(selection) == 0,
           "part or selection changed during pattern verification")
    guard(stable["update_stamp"])
