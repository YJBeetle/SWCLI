"""Owner-STA creation and observation of the fixed front two-line specimen."""
import math

from ..line_constraints import CREATE, INSPECT, FILTERS, KINDS, SEEDS, TOL, check_lines
from .native_trace import native_call
from .windows import _com_value as read, _dispatch, _error
from .windows_dimension_discovery import _state
from .windows_dimensions import _same, _variant
from .windows_document_detailing import _native_windows
from .windows_documents import _diagnose_features
from .windows_feature_depth import _running_command
from .windows_feature_depth_profiles import _profile_transform
from .windows_rectangle_center import _collection, _integer, _line
from .windows_sketches import (
    _create_profile_sketch_windows_with_handle, _create_without_inference, _features,
)
from .windows_weldments import _EmptyPartConflict, _require_empty_part


def checked(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def points_match(points, reference, tolerance):
    return any(all(math.dist(a, b) <= tolerance for a, b in zip(points, order))
               for order in (reference, reference[::-1]))


def classify(points, solved):
    checked(len(points) == 2 and all(len(p) == 3 and all(math.isfinite(x) for x in p)
                                     and abs(p[2]) <= TOL for p in points)
            and math.dist(*points) > TOL, "degenerate or invalid line")
    roles = [role for role, seed in SEEDS.items()
             if points_match(points, seed, 2. if role in solved else TOL)]
    checked(len(roles) == 1, "unexpected endpoint displacement")
    role = roles[0]
    if role in solved:
        axis = 1 if role == "horizontal" else 0
        checked(abs(points[0][axis] - points[1][axis]) <= TOL, "relation did not solve")
    return role


def relation_role(app, sketch, relation, lines):
    checked(_integer(relation, "GetEntitiesCount") == 1
            and read(relation, "Suppressed") is False, "suppressed or non-unary relation")
    types = _collection(relation, "GetEntitiesType")
    checked(types == (3,) and type(types[0]) is int, "expected line relation")
    kind = _integer(relation, "GetRelationType")
    roles = [role for role, code in KINDS.items() if code == kind]
    checked(len(roles) == 1, "unexpected relation type")
    role = roles[0]
    for member in ("GetEntities", "GetDefinitionEntities2"):
        group = _collection(relation, member)
        checked(len(group) == 1 and _line(app, sketch, _dispatch(group[0])) == lines[role],
                "relation attached to wrong entity")
    return role


def _census(app, sketch, solved, evidence, expected_count, *, original=None, reference=None):
    checked(read(sketch, "Is3D") is False, "not planar")
    status = evidence["constraint_status"] = _integer(sketch, "GetConstrainedStatus")
    checked(status == 2, "expected underconstrained, autosolved sketch")
    manager = read(sketch, "RelationManager")
    counts = evidence["counts"] = {key: manager.GetRelationsCount(value)
                                    for key, value in FILTERS.items()}
    checked(all(type(n) is int for n in counts.values())
            and counts == dict(swAll=expected_count, swExternal=0, swDangling=0, swOverDefining=0),
            "duplicate, missing, external, dangling or overdefining relation")
    lines, rows = {}, {}
    evidence["lines"] = rows
    for raw in _collection(sketch, "GetSketchSegments"):
        line = _line(app, sketch, _dispatch(raw))
        key, construction, ends = line
        points = [p for _, p in ends]
        role = classify(points, solved)
        checked(not construction and role not in lines, "unexpected or duplicate line")
        if original is not None:
            checked(key == original[role][0] and [k for k, _ in ends] ==
                    [k for k, _ in original[role][2]], "entity identity changed in edit")
        if reference is not None:
            checked(points_match(points, reference[role]["points_mm"], TOL), "solved geometry drift")
        rows[role] = dict(line_id=key, point_ids=[k for k, _ in ends], points_mm=points)
        lines[role] = line
    checked(set(lines) == set(KINDS) and len({line[0] for line in lines.values()}) == 2
            and len({k for _, _, ends in lines.values() for k, _ in ends}) == 4,
            "expected two independent lines and four distinct endpoints")
    relations = manager.GetRelations(FILTERS["swAll"])
    if relations is None and not expected_count:
        relations = ()
    checked(isinstance(relations, (tuple, list)) and len(relations) == expected_count
            and all(r is not None for r in relations), "relation count mismatch")
    return lines, relations


def observe(app, sketch, solved, evidence, *, original=None, reference=None):
    lines, relations = _census(app, sketch, solved, evidence, len(solved),
                               original=original, reference=reference)
    evidence["relations"] = [relation_role(app, sketch, _dispatch(r), lines) for r in relations]
    checked(sorted(evidence["relations"]) == sorted(solved), "wrong or duplicate direction")
    evidence["passed"] = True
    return lines


def create(app, manager, call, case):
    sketch = read(manager, "ActiveSketch")
    warnings = case["warnings"] = []

    def draw():
        segments = {}
        for role, seed in SEEDS.items():
            checked(_same(app, sketch, read(manager, "ActiveSketch")), "lost sketch edit")
            coords = tuple(value / 1000 for point in seed for value in point)
            line = call("CreateLine-" + role, lambda: manager.CreateLine(*coords))
            checked(line is not None, f"no {role} line returned")
            segments[role] = line
        return segments

    checked(read(manager, "AddToDB") is False, "unexpected direct creation mode")
    segments = _create_without_inference(manager, draw, warnings,
                                         native_method="CreateLine", shape="independent lines")
    checked(not warnings, "direct creation mode was not restored")
    original = {role: _line(app, sketch, line) for role, line in segments.items()}
    solved = []
    for role, line in segments.items():
        checked(_same(app, sketch, read(manager, "ActiveSketch")), "lost sketch edit")
        observe(app, sketch, solved, case.setdefault("before_" + role, {}), original=original)
        relations = read(sketch, "RelationManager")
        entities = _variant("dispatch-array", (line,))
        relation = call("AddRelation-" + role, lambda: relations.AddRelation(entities, KINDS[role]))
        checked(relation is not None and _same(app, sketch, read(manager, "ActiveSketch")),
                "missing relation or lost edit")
        solved.append(role)
        current = observe(app, sketch, solved, case.setdefault("after_" + role, {}), original=original)
        checked(relation_role(app, sketch, relation, current) == role, "wrong returned relation")
    return list(segments.values())


def _ready(app, document):
    checked(_native_windows() and read(app, "RevisionNumber") == "33.5.0",
            "requires native Windows SOLIDWORKS 2025 SP5")
    checked(_integer(document, "GetType") == 1 and _same(app, document, read(app, "ActiveDoc"))
            and read(document, "IsOpenedViewOnly") is False and not _running_command(app)["ui_active"],
            "expected idle active part")
    state, edit = _state(document)
    checked(edit is None, "finish active sketch edit first")
    return state


def _front_profile(app, document, profile):
    profiles = [f for f in _features(document) if read(f, "GetTypeName2") == "ProfileFeature"]
    bodies = document.GetBodies2(-1, False)
    checked(len(profiles) == 1 and _same(app, profiles[0], profile)
            and read(profile, "GetOwnerFeature") is None
            and (bodies is None or (isinstance(bodies, (tuple, list)) and not bodies))
            and _integer(document, "GetConfigurationCount") == 1,
            "expected a single free sketch and no bodies")
    sketch = read(profile, "GetSpecificFeature2")
    front = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]
    checked(math.dist(_profile_transform(sketch), front) <= 1e-9, "unsupported sketch transform")
    return sketch


def _line_result(frame, before):
    result = dict(plane="front", constraint_status=frame["constraint_status"],
                  relation_count=frame["counts"]["swAll"], update_stamp=before["update_stamp"])
    for role in KINDS:
        a, b = sorted(frame["lines"][role]["points_mm"], key=lambda p: p[1 if role == "vertical" else 0])
        result[role] = dict(start_mm=dict(zip("xyz", a)), end_mm=dict(zip("xyz", b)))
    return result


def _check_observation(app, document, before, dirty):
    diagnostic = _diagnose_features(document, 500)
    checked(diagnostic["healthy"] and not diagnostic["truncated"]
            and _integer(document.Extension, "NeedsRebuild2") == 0, "unhealthy or pending rebuild")
    checked(before == _ready(app, document) and type(dirty) is bool and read(document, "GetSaveFlag") is dirty,
            "document changed during constraint observation")


def _observe_part(app, document, profile):
    before = _ready(app, document)
    dirty = read(document, "GetSaveFlag")
    sketch = _front_profile(app, document, profile)
    frame = {}
    observe(app, sketch, KINDS, frame)
    result = _line_result(frame, before)
    check_lines(result)
    _check_observation(app, document, before, dirty)
    return result


def inspect_constraints(app, document, profile):
    result = dict(action=INSPECT, ok=False, modification_may_have_happened=False)
    try:
        result.update(_observe_part(app, document, profile), ok=True)
    except Exception as exc:
        result["error"] = _error(exc)
    return result


def create_constraints(app, document, expected_stamp, check_target):
    result = dict(action=CREATE, ok=False, modification_may_have_happened=False)
    profile = None
    case = {}

    def writable(stamp):
        checked(read(document, "IsOpenedReadOnly") is False and read(document, "IsOpenedViewOnly") is False
                and _same(app, document, read(app, "ActiveDoc")), "active writable part required")
        check_target(stamp)

    def call(label, fn):
        # Own edits advance the stamp. Recheck the target and live lease before each mutation.
        writable(_integer(document, "GetUpdateStamp"))
        return native_call("line-constraints", label, fn)

    def verify(sketch):
        frame = {}
        observe(app, sketch, KINDS, frame, reference=case["after_vertical"]["lines"])
        return frame

    try:
        state = _ready(app, document)
        checked(state["update_stamp"] == expected_stamp, "initial update stamp differs")
        writable(expected_stamp)
        try:
            _require_empty_part(document)
        except _EmptyPartConflict as exc:
            raise ValueError(f"expected a blank unsaved part ({exc.stage})") from exc
        checked(read(document, "SelectionManager").GetSelectedObjectCount2(-1) == 0,
                "existing selection is not owned")
        result["modification_may_have_happened"] = True
        made, profile = _create_profile_sketch_windows_with_handle(
            app=app, document=document, plane="front", action=CREATE, dimensions=SEEDS,
            check_target=lambda: writable(expected_stamp),
            create_segments=lambda manager: create(app, manager, call, case), verify_sketch=verify)
        warnings = case.get("warnings", []) + made.get("warnings", [])
        if warnings:
            result["warnings"] = warnings
        if not made["ok"] or profile is None or warnings:
            result["error"] = made.get("error", dict(type="ConstraintCreationFailed",
                                                     message="sketch creation or restoration failed"))
            return result, profile
        observed = _observe_part(app, document, profile)
        writable(observed["update_stamp"])
        checked(_state(document)[0]["configuration"] == state["configuration"], "configuration changed")
        result.update(observed, ok=True)
    except Exception as exc:
        result["error"] = _error(exc)
    return result, profile
