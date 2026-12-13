"""One generated front profile, one driving length and a read-only observer.

The registry supplies the original, session-bound profile and creation stamp
for writing. A rediscovered profile after reopen is only used for inspection.
"""
from ..line_constraints import KINDS, SOLVED, TOL, check_lines
from ..line_length import CREATE, INITIAL_MM, INSPECT, LENGTH_MM, check_length
from .native_trace import native_call
from .windows import _com_value as read, _dispatch, _error
from .windows_circle_positions import _guard
from .windows_dimensions import (
    _CURRENT_CONFIGURATION, _annotation_location, _configuration, _same, _same_dimension, _variant,
)
from .windows_line_constraints import (
    _census, _check_observation, _front_profile, _line_result, _observe_part, _ready,
    checked, observe, relation_role,
)
from .windows_rectangle_center import _collection, _integer, _line, _point
from .windows_rectangle_dimensions import _linear_descriptor, _prompt


class DimensionPromptEnabled(RuntimeError):
    """The caller's existing prompt setting disallows unattended creation."""


def _prompt_off(app):
    if native_call("line-length", "GetUserPreferenceToggle.swInputDimValOnCreate", lambda: _prompt(app)):
        raise DimensionPromptEnabled("dimension input prompt enabled; preferences will not be changed")


def _parameter(app, document, profile, display, configuration, expected):
    checked(display is not None, "missing dimension display")
    dimension = display.GetDimension2(0)
    checked(dimension is not None, "missing horizontal parameter")
    facts = _linear_descriptor(app, document, profile, display, dimension, "width", configuration,
                               post_mutation=False)
    checked(abs(facts["value"] - expected) <= TOL, "unexpected horizontal parameter length")
    return dimension, facts["value"]


def _distance(app, sketch, relation, horizontal, dimension):
    # Hosted SW 33.5.0 run 49087913418 exposed two sketch points in both
    # arrays. An edge-only reference was never observed on this specimen.
    types = _collection(relation, "GetEntitiesType")
    checked(read(relation, "Suppressed") is False and _integer(relation, "GetEntitiesCount") == 2
            and types == (2, 2) and all(type(t) is int for t in types),
            "expected an unsuppressed distance between two sketch points")
    raw = read(relation, "GetDisplayDimension")
    checked(raw is not None, "distance display unavailable")
    display = _dispatch(raw)
    native = display.GetDimension2(0)
    checked(_integer(display, "Type2") == 11 and native is not None and _same_dimension(app, native, dimension),
            "distance refers to another dimension")
    for member in ("GetEntities", "GetDefinitionEntities2"):
        entities = _collection(relation, member)
        checked(len(entities) == 2, "expected exactly two distance endpoints")
        ends = tuple(sorted(_point(app, sketch, _dispatch(e)) for e in entities))
        checked(ends == horizontal[2],
                "distance is not attached to both horizontal endpoints")


def _snapshot(app, document, profile, *, bound=None, configuration=None, initial=False):
    before = _ready(app, document)
    dirty = read(document, "GetSaveFlag")
    readonly = read(document, "IsOpenedReadOnly")
    checked(type(readonly) is bool and (bound is None or not readonly), "unexpected part access mode")
    checked(configuration is None or configuration == before["configuration"], "configuration changed")
    checked(_guard(app, document, readonly=readonly) == before, "part changed before observation")
    sketch = _front_profile(app, document, profile)
    display = read(profile, "GetFirstDisplayDimension")
    dimension, value = _parameter(app, document, profile, display, before["configuration"],
                                  INITIAL_MM if initial else LENGTH_MM)
    checked(profile.GetNextDisplayDimension(display) is None, "extra or cyclic dimension display")
    checked(bound is None or _same_dimension(app, dimension, bound), "stale dimension binding")
    frame = {}
    lines, raw = _census(app, sketch, KINDS, frame, 3)
    roles = []
    for item in raw:
        relation = _dispatch(item)
        if _integer(relation, "GetRelationType") == 1:
            _distance(app, sketch, relation, lines["horizontal"], dimension)
            roles.append("distance")
        else:
            roles.append(relation_role(app, sketch, relation, lines))
    checked(sorted(roles) == ["distance", "horizontal", "vertical"], "wrong dimensioned relations")
    result = _line_result(frame, before)
    result.update(length_mm=value, driving=True)
    if initial:
        check_lines(result)
    else:
        check_length(result)
    _check_observation(app, document, before, dirty)
    checked(_guard(app, document, readonly=readonly) == before, "part access changed during observation")
    return result


def inspect_line_length(app, document, profile):
    result = dict(action=INSPECT, ok=False, modification_may_have_happened=False)
    try:
        result.update(_snapshot(app, document, profile), ok=True)
    except Exception as exc:
        result["error"] = _error(exc)
    return result


def _add(app, document, profile, config, writable, result):
    manager = read(document, "SketchManager")
    sketch = read(profile, "GetSpecificFeature2")
    checked(read(profile, "GetFirstDisplayDimension") is None, "already dimensioned")
    exit_attempted = False
    try:
        result["modification_may_have_happened"] = True
        checked(profile.Select2(False, 0) is True, "profile selection failed")
        writable()
        native_call("line-length", "ModelDoc2.EditSketch", lambda: read(document, "EditSketch"))
        checked(_same(app, read(manager, "ActiveSketch"), sketch), "wrong active sketch")
        reference = {role: {"points_mm": coords} for role, coords in SOLVED.items()}
        horizontal = observe(app, sketch, KINDS, {}, reference=reference)["horizontal"]
        segments = [_dispatch(s) for s in _collection(sketch, "GetSketchSegments")]
        edge, = [s for s in segments if _line(app, sketch, s) == horizontal]
        document.ClearSelection2(True)
        checked(edge.Select4(False, _variant("dispatch", None)) is True, "line selection failed")
        selection = read(document, "SelectionManager")
        count = selection.GetSelectedObjectCount2(-1)
        checked(type(count) is int and count == 1
                and _line(app, sketch, selection.GetSelectedObject6(1, -1)) == horizontal,
                "selection does not identify the horizontal line")
        location = _annotation_location(app, sketch, (2 + INITIAL_MM / 2) / 1000, -.003)
        writable()
        checked(_same(app, read(manager, "ActiveSketch"), sketch), "lost active profile")
        _prompt_off(app)
        display = native_call("line-length", "ModelDoc2.AddHorizontalDimension2",
                              lambda: document.AddHorizontalDimension2(*location))
        dimension, _ = _parameter(app, document, profile, display, config, INITIAL_MM)
        writable()
        checked(_same(app, read(manager, "ActiveSketch"), sketch), "lost edit after dimension creation")
        exit_attempted = True
        native_call("line-length", "SketchManager.InsertSketch(exit)", lambda: manager.InsertSketch(True))
        document.ClearSelection2(True)
        return dimension
    except Exception:
        try:
            checked(_same(app, document, read(app, "ActiveDoc")), "refusing cleanup on a different part")
            active = read(manager, "ActiveSketch")
            if active is not None:
                checked(_same(app, active, sketch) and not exit_attempted, "cannot safely end the edit")
                native_call("line-length", "SketchManager.InsertSketch(cleanup)", lambda: manager.InsertSketch(True))
                checked(read(manager, "ActiveSketch") is None, "edit remained active")
            document.ClearSelection2(True)
        except Exception as error:
            result["warnings"] = [dict(code="line-length-cleanup", message=str(error))]
        raise


def drive_line_length(app, document, profile, expected_stamp, check_target):
    result = dict(action=CREATE, ok=False, modification_may_have_happened=False)
    try:
        before = _ready(app, document)
        checked(_guard(app, document, readonly=False) == before, "part changed during preflight")
        checked(type(expected_stamp) is int and expected_stamp == before["update_stamp"], "stale creation stamp")
        config = before["configuration"]

        def writable(stamp=None):
            checked(_same(app, read(app, "ActiveDoc"), document) and read(document, "GetPathName") == ""
                    and read(document, "IsOpenedReadOnly") is False and read(document, "IsOpenedViewOnly") is False
                    and _configuration(document) == config and read(document, "GetSaveFlag") is True,
                    "expected the same active unsaved generated part")
            live = _integer(document, "GetUpdateStamp")
            checked(stamp is None or stamp == live, "stale dimension target")
            check_target(live)

        writable(expected_stamp)
        _observe_part(app, document, profile)
        _prompt_off(app)
        checked(_guard(app, document, readonly=False) == before, "part changed before edit")
        writable(expected_stamp)
        dimension = _add(app, document, profile, config, writable, result)
        created = _snapshot(app, document, profile, bound=dimension, configuration=config, initial=True)
        _prompt_off(app)
        _guard(app, document, readonly=False)
        writable(created["update_stamp"])
        status = native_call("line-length", "Dimension.SetSystemValue3",
                             lambda: dimension.SetSystemValue3(LENGTH_MM / 1000, _CURRENT_CONFIGURATION,
                                                               _variant("empty", None)))
        checked(type(status) is int and status == 0, "length setter rejected or unreadable")
        writable()
        checked(read(document, "EditRebuild3") is True, "length rebuild failed")
        final = _snapshot(app, document, profile, bound=dimension, configuration=config)
        writable(final["update_stamp"])
        result.update(final, ok=True, initial_length_mm=created["length_mm"], setter_status=status, rebuilt=True)
    except Exception as exc:
        result["error"] = _error(exc)
    return result
