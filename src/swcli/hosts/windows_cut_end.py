"""Bind the end of a circular through cut to the verified back face of its stock."""
import base64
from contextlib import contextmanager
import math
import sys

from .. import cut_end as contract
from .native_trace import native_call
from .windows import _com_value as read
from .windows_cut_end_geometry import observe_cut_geometry
from .windows_entity_observation import _identical, _single_body
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_feature_depth import _controls, _empty_variant, _running_command
from .windows_feature_depth_profiles import _profile
from .windows_feature_inspection import _FeatureError, _integer, _read_exact_extrusion, _state, _types
from .windows_feature_selections import _healthy, _null_dispatch, _selection_scope
from .windows_fillets import _supported_chamfer_host
from .windows_part_template import _TEMPLATE, check_controls
from .windows_sketch_inspection import _feature_id, _list_features

_FRONT = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)


def _call(name, fn):
    return native_call("cut-end", name, fn)


def _require(condition, message, code="CutEndDefinitionMismatch"):
    if not condition:
        raise _FeatureError(code, message)


def _same(app, first, second, role):
    _require(_identical(app, first, second) and _identical(app, second, first),
             "native identity differs for " + role, "CutEndIdentityMismatch")


def _selection_count(document):
    return _integer(read(document, "SelectionManager").GetSelectedObjectCount2(-1), "selection count")


def _ready(app, document, cut, *, writing):
    _require(_supported_chamfer_host(app) and _integer(read(document, "GetType"), "type") == 1,
             "native Windows SOLIDWORKS 33.5.0 part required", "UnsupportedCutEndHost")
    state, _, active = _state(app, document)
    _same(app, active, document, "active document")
    _require(not state["editing"] and _selection_count(document) == 0,
             "finish edits and clear the existing selection first")
    controls = _controls(app, document, cut)
    _require(controls["configurations"] == [state["configuration"]] and not controls["equation_count"]
             and not controls["command"]["ui_active"] and (not writing or not controls["read_only"])
             and not any(controls[k] for k in ("view_only", "suppressed", "frozen", "rolled_back", "has_design_table")),
             "unsupported cut state, configuration, parameter controls or access", "UnsupportedCutEndScope")
    _healthy(document)
    return state


def _stock(app, document, cut, *, through, offset, mode=contract.DEFAULT_END):
    entries = [(f, _types(f)[1]) for f in _list_features(app, document)]
    _require(tuple(kind for _, kind in entries) == _TEMPLATE + ("ProfileFeature", "Extrusion", "ProfileFeature", "Cut"),
             "expected a single rectangular extrusion and a final circular cut", "UnsupportedCutEndScope")
    check_controls(app, document, entries, read=read, require=_require, identical=_identical)
    _same(app, entries[-1][0], cut, "final cut")
    boss = entries[-3][0]
    profiles = [_profile(app, document, item) for item in (boss, cut)]
    for profile, sketch, kind in zip(profiles, (entries[-4][0], entries[-2][0]), ("rectangle", "circle")):
        _require(profile["geometry"]["kind"] == kind and profile["native_profile_id"] == _feature_id(sketch)
                 and math.dist(profile["model_to_sketch_transform"], _FRONT) < 1e-9,
                 "expected separate front-plane rectangle and circle profiles")
    base = _read_exact_extrusion(app, document, boss)[0]["definition"]
    observed, data = _read_exact_extrusion(app, document, cut)
    end = observed["definition"]
    for definition in (base, end):
        _require(not any(definition[k] for k in ("both_directions", "thin", "from_type", "forward_draft", "reverse_draft")),
                 "unsupported extrusion options")
    _require(base["merge"] and not base["reverse_direction"] and base["end_condition"] == 0
             and end["reverse_direction"] and not end["feature_scope"], "unsupported stock or cut direction")
    _require(end["end_condition"] == (contract.THROUGH_ALL if through else contract.ENDS[mode])
             and abs(end["depth_mm"] - (0 if through else offset)) < 1e-8, "unexpected cut termination or offset")
    _require(base["depth_mm"] - offset > contract.LENGTH_EPS_MM,
             "offset must leave a positive resolved cut depth", "InvalidCutEndOffset")
    return (profiles, base), data


def _check_profile(stock, geometry):
    profiles, base = stock
    rectangle, circle = [item["geometry"] for item in profiles]
    x, y = geometry["center_mm"]
    _require(math.dist([rectangle["center_mm"][k] for k in "xyz"], (0, 0, 0)) <= 1e-5
             and math.dist([circle["center_mm"][k] for k in "xyz"], (x, y, 0)) <= 1e-5
             and abs(rectangle["width_mm"] - geometry["width_mm"]) <= 1e-5
             and abs(rectangle["height_mm"] - geometry["height_mm"]) <= 1e-5
             and abs(circle["radius_mm"] - geometry["radius_mm"]) <= 1e-5
             and abs(base["depth_mm"] - geometry["thickness_mm"]) <= 1e-5,
             "profile or stock differs from the solid", "CutEndGeometryMismatch")


def _check_repeated_geometry(before, after):
    """Both snapshots have independently passed the full native topology checks."""
    message = "selection access changed the verified geometry"
    lengths = ("width_mm", "height_mm", "thickness_mm", "radius_mm", "depth_mm")
    metrics = ("volume_mm3", "surface_area_mm2")
    _require(before.keys() == after.keys() == {*lengths, *metrics, "center_mm", "face_count"},
             message + " (fields)")
    for field in before:
        left, right = before[field], after[field]
        if field == "face_count":
            same = type(left) is type(right) is int and left == right
        elif field == "center_mm":
            same = len(left) == len(right) == 2 and math.dist(left, right) <= 1e-9
        else:
            # Allow only rounding noise from repeated native reads. Relative
            # tolerance applies to the integrated area and volume alone.
            same = (math.isfinite(left) and math.isfinite(right)
                    and math.isclose(left, right, abs_tol=1e-9, rel_tol=1e-12 if field in metrics else 0))
        _require(same, f"{message} ({field}: {left!r} -> {right!r})")


def _get_reference(data):
    import pythoncom
    from win32com.client import VARIANT
    kind = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, -2147483648)
    face = _call("GetEndConditionReference", lambda: data.GetEndConditionReference(True, kind))
    return _integer(kind.value, "end condition reference type"), face


def _definition(app, document, data, face, *, through, offset, mode=contract.DEFAULT_END):
    scope = _selection_scope(app, document, data, "cut-extrude")
    _require(scope["affected_scope"] == "all-rollback-solids" and scope["auto_select"] is False,
             "cut body scope changed")
    end = _integer(_call("GetEndCondition", lambda: data.GetEndCondition(True)), "end condition")
    distance = _call("GetDepth", lambda: data.GetDepth(True))
    _require(type(distance) in (float, int) and math.isfinite(distance)
             and end == (contract.THROUGH_ALL if through else contract.ENDS[mode])
             and abs(distance * 1000 - (0 if through else offset)) < 1e-8
             and _call("GetReverseOffset", lambda: data.GetReverseOffset(True)) is False
             and _call("GetTranslateSurface", lambda: data.GetTranslateSurface(True)) is False,
             "native end condition, inward offset or surface option differs")
    kind, target = _get_reference(data)
    if through:
        _require(kind == -1 and target is None, "unexpected existing end reference")
    else:
        _require(kind == contract.FACE_REFERENCE, "end condition did not retain a face")
        _same(app, target, face, "end condition face")


@contextmanager
def _access(data, document, result, *, writing):
    mutation = result["mutation"]
    mutation.update(selection_access_attempted=True, may_have_changed=True)
    result["selection_released"] = False
    entered = _call("AccessSelections", lambda: data.AccessSelections(document, _null_dispatch()))
    _require(entered is True, "selection access was not confirmed", "CutEndAccessFailed")
    try:
        yield
    finally:
        if writing and mutation["commit_attempted"]:
            # ModifyDefinition consumes selection access. Even on exception, do not
            # risk releasing a handle which SOLIDWORKS may have already consumed.
            result["selection_released"] = mutation["committed"]
        else:
            primary = sys.exc_info()[1]
            try:
                _call("ReleaseSelectionAccess", lambda: read(data, "ReleaseSelectionAccess"))
                result["selection_released"] = True
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="ReleaseSelectionAccess", error=str(exc)))
                if primary is None:
                    raise


def _clear_returned_cut(app, document, cut):
    count = _selection_count(document)
    if not count:
        return
    manager = read(document, "SelectionManager")
    _require(count == 1 and _integer(manager.GetSelectedObjectType3(1, -1), "selection type") == 22
             and _integer(manager.GetSelectedObjectMark(1), "selection mark") == 0,
             "unexpected selection after commit, leaving it intact")
    _same(app, manager.GetSelectedObject6(1, -1), cut, "selected cut")
    _call("ClearSelection2", lambda: document.ClearSelection2(True))
    _require(_selection_count(document) == 0, "could not clear the returned cut")


def _commit(app, document, cut, data, face, offset, result, guard, *, mode=contract.DEFAULT_END, reedit=False):
    mutation = result["mutation"]
    guard()
    mutation["setter_attempted"] = True
    if not reedit:
        _require(_call("SetEndCondition", lambda: data.SetEndCondition(True, contract.ENDS[mode])) is None,
                 "unexpected SetEndCondition result")
        _require(_call("SetEndConditionReference", lambda: data.SetEndConditionReference(True, face)) is None,
                 "unexpected SetEndConditionReference result")
    if mode == contract.DEFAULT_END:
        _require(_call("SetDepth", lambda: data.SetDepth(True, offset / 1000)) is None,
                 "unexpected SetDepth result")
    _require(_call("SetChangeToConfigurations", lambda: data.SetChangeToConfigurations(1, _empty_variant())) is True,
             "current configuration could not be selected")
    _definition(app, document, data, face, through=False, offset=offset, mode=mode)
    guard()
    mutation["commit_attempted"] = True
    returned = _call("ModifyDefinition", lambda: cut.ModifyDefinition(data, document, _null_dispatch()))
    mutation["committed"] = returned is True
    _require(returned is True, "commit uncertain, do not retry", "CutEndCommitUncertain")


def apply(app, document, cut, binding, *, offset, references, result, check_target,
          mode=contract.DEFAULT_END, previous=None):
    """One edit or one leased verification. The daemon owns the registry and lease."""
    writing = result["action"] == contract.EDIT
    initial = _ready(app, document, cut, writing=writing)
    path = read(document, "GetPathName")
    readonly = read(document, "IsOpenedReadOnly")
    _require(isinstance(path, str) and path.lower().endswith(".sldprt") and not initial["modified"]
             and initial["update_stamp"] == result["initial_update_stamp"],
             "expected clean saved part at the supplied update stamp", "DocumentUpdateConflict")
    check_target(initial["update_stamp"])
    extension = read(document, "Extension")
    through = writing and previous is None
    before_offset = (0 if through else previous) if writing else offset
    before_mode = contract.DEFAULT_END if writing else mode
    if through:
        raw = dict(cut=capture_verified_reference(app, extension, cut), face=binding.reference)
        references = {k: base64.b64encode(v).decode("ascii") for k, v in raw.items()}
    else:
        raw = contract.decode_references(references)

    def targets():
        _same(app, resolve_verified_reference(extension, raw["cut"]), cut, "original cut")
        face = resolve_verified_reference(extension, raw["face"])
        _same(app, face, binding.face, "original back face")
        return face

    def guard(expected, *, allow_selection=False):
        state, _, active = _state(app, document)
        _same(app, active, document, "active document")
        _require(state == expected and read(document, "GetPathName") == path
                 and read(document, "IsOpenedReadOnly") is readonly
                 and not _running_command(app)["ui_active"]
                 and (allow_selection or _selection_count(document) == 0),
                 "cut target, edit state or selection changed", "DocumentUpdateConflict")
        check_target(state["update_stamp"])

    def rollback_face():
        face = targets()
        _same(app, read(face, "GetBody"), _single_body(document), "rollback solid")
        return face

    stock, data = _stock(app, document, cut, through=through, offset=before_offset, mode=before_mode)
    _require(stock[1]["depth_mm"] - offset > contract.LENGTH_EPS_MM,
             "offset must leave a positive resolved cut depth", "InvalidCutEndOffset")
    _same(app, binding.body, _single_body(document), "bound solid")
    geometry = observe_cut_geometry(app, document, targets(), offset_mm=before_offset)
    _check_profile(stock, geometry)
    guard(initial)
    rebuilt = initial
    if writing:
        result.update(before_geometry=geometry, previous_end_condition="through-all" if through else before_mode)
        if not through:
            result["previous_offset_mm"] = previous
        live = dict(initial, update_stamp=initial["update_stamp"] + 1)
        with _access(data, document, result, writing=True):
            guard(live)
            face = rollback_face()
            _definition(app, document, data, face, through=through, offset=before_offset, mode=before_mode)
            _commit(app, document, cut, data, face, offset, result, lambda: guard(live),
                    mode=mode, reedit=not through)

        committed = _state(app, document)[0]
        _require(committed["update_stamp"] > live["update_stamp"] and committed["modified"],
                 "commit did not change the expected part")
        guard(dict(initial, modified=True, update_stamp=committed["update_stamp"]), allow_selection=True)
        _clear_returned_cut(app, document, cut)
        guard(committed)
        result["rebuilt"] = _call("EditRebuild3", lambda: read(document, "EditRebuild3")) is True
        _require(result["rebuilt"], "edited cut did not rebuild", "ModelInvalid")
        rebuilt = _ready(app, document, cut, writing=True)
        _require(rebuilt["update_stamp"] >= committed["update_stamp"]
                 and rebuilt == dict(committed, update_stamp=rebuilt["update_stamp"]),
                 "unexpected document state after rebuild", "DocumentUpdateConflict")
        current, data = _stock(app, document, cut, through=False, offset=offset, mode=mode)
        _require(current == stock, "stock, parent references or absorbed profiles changed")
        guard(rebuilt)

    inspecting = dict(rebuilt, update_stamp=rebuilt["update_stamp"] + 1)
    restored = dict(rebuilt, update_stamp=rebuilt["update_stamp"] + 2)
    with _access(data, document, result, writing=False):
        guard(inspecting)
        _definition(app, document, data, rollback_face(), through=False, offset=offset, mode=mode)
        guard(inspecting)
    guard(restored)
    _healthy(document)
    final = observe_cut_geometry(app, document, targets(), offset_mm=offset)
    _check_profile(stock, final)
    if not writing:
        _check_repeated_geometry(geometry, final)
    guard(restored)
    result.update(ok=True, identity_verified=True, end_condition=mode,
                  reference_type=contract.FACE_REFERENCE, native_end_condition=contract.ENDS[mode],
                  references=references, geometry=final, final_update_stamp=restored["update_stamp"])
