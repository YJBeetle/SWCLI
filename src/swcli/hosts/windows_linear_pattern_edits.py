"""A12 in-place edit: exactly one spacing setter and one original ModifyDefinition.

No CreateFeature/Delete/Undo/retry path exists here. Caller owns the one-shot
creation or reopen binding. An attempted/uncertain write consumes it permanently.
"""
from ..linear_pattern_edit import EDIT, INSPECT, MUTATION_KEYS, TARGET_PITCHES_MM, near, require
from .windows import _error
from .windows_linear_pattern_observation import (
    _null_dispatch, _state, call, definition, get, ready, reference_identity,
    release, same, snapshot,
)


def feature_error(pattern):
    import pythoncom
    from win32com.client import VARIANT
    warning = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BOOL, True)
    code = call("IFeature.GetErrorCode2", lambda: pattern.GetErrorCode2(warning))
    require(type(code) is int and code == 0 and warning.value is False, "pattern has native errors/warnings or unknown status")


def inspect_linear_pattern(*, app, document, pattern, references=None):
    result = dict(ok=False, action=INSPECT, cleanup_errors=[], modification_may_have_happened=False)
    initial = None
    try:
        initial = _state(app, document)[0]
        result["snapshot"], _, _ = snapshot(app, document, pattern, result["cleanup_errors"], references=references)
        result["ok"] = True
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if initial is not None:
            try:
                require(ready(app, document, pattern) == initial, "native state changed during inspection")
            except Exception as exc:
                result.update(ok=False, modification_may_have_happened=True)
                result.setdefault("error", _error(exc))
                result["cleanup_errors"].append(dict(stage="inspect-final-state", error=str(exc)))
        if result["cleanup_errors"]:
            result.update(ok=False, modification_may_have_happened=True)
    return result


def edit_linear_pattern(*, app, document, binding, pitch_mm, check_target, consume):
    result = dict(ok=False, action=EDIT, pitch_mm=pitch_mm, cleanup_errors=[],
                  mutation={**dict.fromkeys(MUTATION_KEYS, False), "setter_calls": 0, "modify_calls": 0})
    m = result["mutation"]
    initial = data = None
    access_attempted = False
    try:
        require(type(pitch_mm) in (float, int) and pitch_mm in TARGET_PITCHES_MM,
                "expected a pitch edit to 6, 10 or 12 mm")
        pattern = binding.pattern
        initial = ready(app, document, pattern, writing=True)
        require(initial["update_stamp"] == binding.update_stamp and initial["configuration"] == binding.configuration,
                "generated pattern stamp or configuration changed")
        if binding.saved_file is not None:
            require(initial["modified"] is False and binding.references is not None,
                    "prepared edit requires a clean part and original references")
        source = binding.source_pitch_mm
        require(source != pitch_mm and (source == 8 or
                (source in TARGET_PITCHES_MM and binding.references is not None and initial["modified"] is False)),
                "follow-up edit requires saved previous pitch and original references")
        check_target(initial["update_stamp"])
        bound = dict(pattern=pattern, seed=binding.seed, direction=binding.direction)
        before, objects, tree = snapshot(app, document, pattern, result["cleanup_errors"], pitch=source, bound=bound,
                                         references=binding.references,
                                         axis_check=check_target, audit=m, edit_state=initial)
        result["before"] = before
        restored = dict(initial, update_stamp=binding.update_stamp + 2)
        require(before["update_stamp"] == restored["update_stamp"]
                and ready(app, document, pattern, writing=True) == restored, "preflight changed native state")
        check_target(restored["update_stamp"])
        data = call("IFeature.GetDefinition", lambda: get(pattern, "GetDefinition"))
        require(data is not None, "fresh native pattern data unavailable")
        m["may_have_changed"] = True
        require(call("ILinearPatternFeatureData.AccessSelections", lambda: data.AccessSelections(document, _null_dispatch())) is True,
                "fresh selection access failed")
        access_attempted = True
        live = dict(initial, update_stamp=binding.update_stamp + 3)
        staged = definition(data, app, document, objects, source, before["definition"]["D1ReverseDirection"], before["references"])
        require(staged == before["definition"], "fresh pattern definition drifted")
        state, _, active = _state(app, document)
        same(app, document, active)
        require(state == live, "selection access changed stamp/configuration/edit state")
        check_target(live["update_stamp"])
        consume()  # Before the setter, including a setter that raises or leaves partial state.
        m.update(setter_attempted=True, setter_calls=1, may_have_changed=True)
        spacing_m = pitch_mm / 1000
        call("ILinearPatternFeatureData.D1Spacing.set", lambda: setattr(data, "D1Spacing", spacing_m))
        require(near(get(data, "D1Spacing"), spacing_m, 1e-12), "spacing staging readback differs")
        updated = definition(data, app, document, objects, pitch_mm, before["definition"]["D1ReverseDirection"], before["references"])
        require(dict(updated, D1Spacing=staged["D1Spacing"]) == staged, "staging changed non-spacing properties")
        state, _, active = _state(app, document)
        same(app, document, active)
        require(state == live, "live state changed before commit")
        check_target(live["update_stamp"])
        m.update(commit_attempted=True, modify_calls=1)
        committed = call("IFeature.ModifyDefinition", lambda: pattern.ModifyDefinition(data, document, _null_dispatch()))
        require(committed is True, "ModifyDefinition false/unknown; no retry or recreation")
        m["committed"] = True
        # Successful ModifyDefinition owns rollback restoration; no second release.
        access_attempted = False
        require(call("IModelDoc2.EditRebuild3", lambda: get(document, "EditRebuild3")) is True, "native rebuild failed")
        result["rebuilt"] = True
        feature_error(pattern)
        rebuilt = ready(app, document, pattern, writing=True)
        require(rebuilt["update_stamp"] > live["update_stamp"], "commit did not advance stamp")
        check_target(rebuilt["update_stamp"], postcommit=True)
        after, _, _ = snapshot(app, document, pattern, result["cleanup_errors"], pitch=pitch_mm,
                               references=before["references"], bound=objects, tree=tree,
                               axis_check=lambda stamp: check_target(stamp, postcommit=True), audit=m, edit_state=rebuilt)
        require(after["update_stamp"] == rebuilt["update_stamp"] + 2, "unexpected postflight stamp")
        result["after"] = after
        require(after["tree"] == before["tree"] and after["configuration"] == before["configuration"]
                and after["update_stamp"] != before["update_stamp"], "tree/configuration/stamp did not preserve edit contract")
        require(dict(after["definition"], D1Spacing=before["definition"]["D1Spacing"]) == before["definition"],
                "non-spacing definition changed after rebuild")
        reference_identity(app, document, objects, before["references"])
        result.update(ok=True, identity_preserved=True)
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if access_attempted:
            if not m["commit_attempted"]:
                release(data, result["cleanup_errors"])
            else:
                # False/exception does not tell us whether native code restored
                # rollback. Do not blindly release, retry or claim restoration.
                result["cleanup_errors"].append(dict(stage="ModifyDefinition-ownership-unknown",
                    error="selection access ownership is uncertain after attempted commit; no recovery write"))
        if initial is not None:
            try:
                final = ready(app, document, binding.pattern, writing=True)
                require(final["configuration"] == initial["configuration"], "final configuration changed")
                if result["ok"]:
                    require(all(final[key] == result["after"][key] for key in ("configuration", "update_stamp", "modified")),
                            "native state changed after postflight")
                if not m["setter_attempted"]:
                    require(final == initial, "preflight changed native state")
            except Exception as exc:
                m["may_have_changed"] = True
                result["cleanup_errors"].append(dict(stage="verify-restoration", error=str(exc)))
                result.setdefault("error", _error(exc))
        if result["cleanup_errors"]:
            result["ok"] = False
            m["may_have_changed"] = True
            result.setdefault("error", dict(type="PatternRestorationFailed", message="native cleanup/state restoration failed"))
    return result
