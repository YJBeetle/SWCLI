"""Owner-STA G19 candidate. Unknown shapes fail closed; no solver fallback/retry."""
import math

from ..perpendicular_lines import (
    CREATE, INSPECT, SEEDS, KIND, FILTERS, TOL_MM, COS_TOL, MAX_MOVE_MM,
    classify, points_match, require, residual,
)
from .native_trace import native_call
from .windows_entity_references import _reference_bytes, resolve_verified_reference
from .windows import _com_value as read, _dispatch, _error
from .windows_dimension_discovery import _state
from .windows_dimensions import _same, _variant
from .windows_line_constraints import _ready, _front_profile, _check_observation
from .windows_rectangle_center import _collection, _integer, _line, _point
from .windows_revolves import _sketch_has_plane
from .windows_sketches import _standard_plane, _sketch_feature
from .windows_weldments import _require_empty_part, _top_features, _STANDARD_FEATURES

STAGE = "perpendicular-lines"


def _native_amd64():
    import ctypes
    import sys
    if sys.platform != "win32":
        return False
    try:
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        current = kernel.GetCurrentProcess
        current.argtypes, current.restype = [], wintypes.HANDLE
        query = kernel.IsWow64Process2
        query.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.WORD)]
        query.restype = wintypes.BOOL
        process, native = wintypes.WORD(), wintypes.WORD()
        return bool(query(current(), ctypes.byref(process), ctypes.byref(native))) and (process.value, native.value) == (0, 0x8664)
    except Exception:
        return False


def _no_annotations(document):
    # Unlike GetFirstDisplayDimension, GetFirstAnnotation2 includes hidden,
    # suppressed and dangling dimensions. This candidate rejects ALL annotations.
    require(read(document, "GetFirstAnnotation2") is None, "annotations/dimensions are unsupported")
    require(_integer(read(document, "GetEquationMgr"), "GetCount") == 0, "equations are unsupported")
    require(read(document.Extension, "HasDesignTable") is False, "design table is unsupported")


def _support(app, document, sketch):
    front = _standard_plane(document, "front", primary_only=True)
    require(front is not None and _sketch_has_plane(app, sketch, front, trace_scope=STAGE),
            "expected exact standard Front support, not coordinate coincidence")
    transform = read(read(sketch, "ModelToSketchTransform"), "ArrayData")
    expected = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)
    require(isinstance(transform, (list, tuple)) and len(transform) == 16
            and all(type(x) in (int, float) and math.isfinite(x) for x in transform)
            and math.dist(transform, expected) <= 1e-9, "unexpected Front transform")


def _identity_pair(app, first, second):
    """Return both exact native equality codes; unknown is never a zero."""
    forward = native_call(STAGE, "Relation.IsSame.forward", lambda: app.IsSame(first, second))
    reverse = native_call(STAGE, "Relation.IsSame.reverse", lambda: app.IsSame(second, first))
    require(type(forward) is int and type(reverse) is int and forward in (0, 1) and reverse in (0, 1),
            "unreadable native relation identity")
    return forward, reverse


def _persist_resolved(extension, entity):
    raw = native_call(STAGE, "Relation.GetPersistReference3", lambda: extension.GetPersistReference3(entity))
    reference = _reference_bytes(raw)
    return resolve_verified_reference(extension, reference)


def _strict_relation_fallback(app, sketch, entity, role, objects):
    """Bounded same-sketch reference proof; never use reference bytes as identity."""
    require(role in SEEDS and set(objects) == set(SEEDS), "unexpected relation roles")
    original = objects[role]
    other = objects[next(name for name in SEEDS if name != role)]
    require(_identity_pair(app, original, other) == (0, 0), "original lines are not uniquely distinct")
    for line in (entity, original):
        owner = read(line, "GetSketch")
        require(owner is not None and _identity_pair(app, owner, sketch) == (1, 1)
                and _integer(line, "GetType") == 0, "wrong owning sketch or line type")
    actual = [read(entity, name) for name in ("GetStartPoint2", "GetEndPoint2")]
    expected = [read(original, name) for name in ("GetStartPoint2", "GetEndPoint2")]
    require(all(point is not None for point in actual + expected), "line endpoint unavailable")
    require(_identity_pair(app, expected[0], expected[1]) == (0, 0)
            and _identity_pair(app, actual[0], actual[1]) == (0, 0), "line endpoints are not unique")
    for i in range(2):
        for j in range(2):
            require(_identity_pair(app, actual[i], expected[j]) == ((1, 1) if i == j else (0, 0)),
                    "line endpoints differ from the exact ordered pair")
    document = read(app, "ActiveDoc")
    require(document is not None, "active document unavailable")
    extension = read(document, "Extension")
    require(extension is not None, "document extension unavailable")
    for line in (original, entity):
        resolved = _persist_resolved(extension, line)
        require(resolved is not None and _identity_pair(app, resolved, original) == (1, 1)
                and _identity_pair(app, resolved, other) == (0, 0),
                "persistent reference did not resolve to the unique original line")


def _canonical_inspection_lines(app, sketch, lines, enumerated):
    """Anchor both fresh enumeration wrappers to uniquely resolved native lines.

    This is only used for independent inspection, which has no creation-time
    handles.  A local ID or geometry match selects a candidate; it never proves
    its identity.  Every enumerated wrapper and canonical object must round
    trip independently and preserve the exact ordered endpoint identities.
    """
    require(set(lines) == set(enumerated) == set(SEEDS), "unexpected inspection line roles")
    document = read(app, "ActiveDoc")
    require(document is not None, "active document unavailable")
    extension = read(document, "Extension")
    require(extension is not None, "document extension unavailable")
    canonical = {role: _persist_resolved(extension, enumerated[role]) for role in SEEDS}
    require(all(value is not None for value in canonical.values()), "canonical line unavailable")
    a, b = (canonical[role] for role in SEEDS)
    require(_identity_pair(app, a, b) == (0, 0), "canonical lines are not uniquely distinct")
    for role in SEEDS:
        require(_line(app, sketch, canonical[role]) == lines[role], "canonical line snapshot changed")
        _strict_relation_fallback(app, sketch, enumerated[role], role, canonical)
    # A complete two-line graph has four distinct native endpoints, including
    # cross-line pairs.  IDs and equal coordinates cannot substitute for this.
    endpoints = [[read(canonical[role], member) for member in ("GetStartPoint2", "GetEndPoint2")]
                 for role in SEEDS]
    for first in endpoints[0]:
        for second in endpoints[1]:
            require(_identity_pair(app, first, second) == (0, 0), "cross-line endpoint identity changed")
    return canonical


def relation_pair(app, sketch, relation, lines, objects, *, prove_refs=False):
    require(_integer(relation, "GetRelationType") == KIND
            and read(relation, "Suppressed") is False
            and _integer(relation, "GetEntitiesCount") == 2, "expected one unsuppressed binary perpendicular")
    types = _collection(relation, "GetEntitiesType")
    require(types == (3, 3) and all(type(x) is int for x in types), "expected two line entity types")
    for member in ("GetEntities", "GetDefinitionEntities2"):
        group = _collection(relation, member)
        require(len(group) == 2, "unreadable binary relation array")
        roles = []
        for index, raw in enumerate(group):
            entity = _dispatch(raw)
            snapshot = _line(app, sketch, entity)
            matches = [role for role in SEEDS if snapshot == lines[role]]
            require(len(matches) == 1,
                    f"relation array does not bind the exact native line pair: {member}[{index}] snapshot mismatch")
            role = matches[0]
            direct = _identity_pair(app, entity, objects[role])
            require(direct[0] == direct[1], "asymmetric native relation identity")
            if direct == (0, 0) or prove_refs:
                try:
                    _strict_relation_fallback(app, sketch, entity, role, objects)
                except Exception as exc:
                    raise ValueError(f"relation array does not bind the exact native line pair: {member}[{index}] IsSame rejected; reference proof failed: {exc}") from exc
            roles.append(role)
        require(set(roles) == set(SEEDS), "duplicate line in relation array")


def _check_original_line(app, role, line, obj, original, phase, *, sketch=None):
    previous, old = original[role]
    before = (previous[0], tuple(k for k, _ in previous[2]))
    current = (line[0], tuple(k for k, _ in line[2]))
    codes = _identity_pair(app, obj, old)
    if current == before and codes == (1, 1):
        return
    if (phase in ("after-sketch-exit", "part-observation") and sketch is not None
            and current == before and codes == (0, 0)):
        # Closed-sketch enumeration can return fresh proxies. Both references
        # must independently resolve to the original, not the new proxy.
        originals = {name: pair[1] for name, pair in original.items()}
        _strict_relation_fallback(app, sketch, obj, role, originals)
        require(_line(app, sketch, old) == line, "resolved line snapshot changed after sketch exit")
        return
    # Read-only diagnostic after rejection. Do not treat stale wrappers or
    # matching persistent references as permission to resume the write.
    details = {}
    for label, target in (("previous", old), ("current", obj)):
        try:
            ext = read(read(app, "ActiveDoc"), "Extension")
            resolved = _persist_resolved(ext, target)
            details[label] = {name: _identity_pair(app, resolved, value)
                              for name, value in (("current", obj), ("previous", old))}
        except Exception as exc:
            details[label] = type(exc).__name__
    raise ValueError(f"native line/endpoint identity changed: {phase} {role} "
                     f"keys={before!r}->{current!r} direct={codes!r} resolved={details!r}")


def observe(app, sketch, solved, evidence, *, original=None, reference=None, returned=None,
            phase="active-sketch"):
    """Bounded graph census. GetID is only sketch-local, never a public write ID."""
    require(read(sketch, "Is3D") is False and read(sketch, "IsDerived") is False,
            "expected an independent 2D sketch")
    require(read(sketch, "GetAutomaticSolve") is True, "automatic solve must already be enabled")
    for member in ("GetSketchBlockInstanceCount", "GetSketchPictureCount", "GetSketchPathCount"):
        require(_integer(sketch, member) == 0, "extra sketch objects are unsupported")
    require(_integer(sketch, "GetConstrainedStatus") == 2, "expected underconstrained autosolved state")
    evidence["constraint_status"] = 2
    lines, objects, rows = {}, {}, {}
    evidence["lines"] = rows
    for raw in _collection(sketch, "GetSketchSegments"):
        obj = _dispatch(raw)
        line = _line(app, sketch, obj)
        key, construction, ends = line
        points = [p for _, p in ends]
        role = classify(points, solved=solved)
        require(not construction and role not in lines, "construction or duplicate line")
        if original is not None:
            previous = original[role][0]
            _check_original_line(app, role, line, obj, original, phase,
                                 sketch=sketch if solved and reference is not None else None)
            obj = original[role][1]
            require(all(math.dist(p, q) <= MAX_MOVE_MM for (_, p), (_, q) in zip(ends, previous[2])),
                    "per-endpoint solver displacement exceeded candidate envelope")
        if reference is not None:
            require(points_match(points, reference[role]["points_mm"]), "solved geometry drift")
        lines[role], objects[role] = line, obj
        rows[role] = dict(line_id=list(key), point_ids=[list(k) for k, _ in ends], points_mm=points)
    require(set(lines) == set(SEEDS) and len({v[0] for v in lines.values()}) == 2,
            "expected exactly two distinct lines")
    endpoints = {k: p for _, _, ends in lines.values() for k, p in ends}
    require(len(endpoints) == 4, "shared or duplicate endpoints")
    points = [_point(app, sketch, _dispatch(p)) for p in _collection(sketch, "GetSketchPoints2")]
    require(len(points) == 4 and len(dict(points)) == 4 and dict(points) == endpoints,
            "point census differs from four exact endpoints")
    manager = read(sketch, "RelationManager")
    counts = evidence["counts"] = {key: manager.GetRelationsCount(code) for key, code in FILTERS.items()}
    expected_count = 1 if solved else 0
    require(all(type(n) is int for n in counts.values())
            and counts == dict(swAll=expected_count, swDangling=0, swOverDefining=0, swExternal=0),
            "existing, duplicate, missing or unhealthy relation graph")
    relations = manager.GetRelations(0)
    if relations is None and expected_count == 0:
        relations = ()
    require(isinstance(relations, (tuple, list)) and len(relations) == expected_count
            and all(r is not None for r in relations), "relation census is incomplete")
    value = evidence["perpendicular_residual"] = residual([rows[role]["points_mm"] for role in SEEDS])
    if solved:
        relation = _dispatch(relations[0])
        prove_refs = False
        require(value <= COS_TOL, "binary relation did not solve perpendicular geometry")
        if original is None and phase == "part-observation":
            objects = _canonical_inspection_lines(app, sketch, lines, objects)
            # Both relation arrays, including direct IsSame=1, must each carry
            # independently resolvable references to the same unique lines.
            prove_refs = True
        if returned is not None:
            codes = (
                native_call(STAGE, "ReturnedRelation.IsSame.forward", lambda: app.IsSame(returned, relation)),
                native_call(STAGE, "ReturnedRelation.IsSame.reverse", lambda: app.IsSame(relation, returned)),
            )
            require(all(type(code) is int for code in codes) and codes in ((1, 1), (2, 2)),
                    "returned relation differs from unique census relation")
            if codes == (2, 2):
                # Unsupported wrapper comparison. Prove both bindings in the
                # bounded 0 -> 1 graph without claiming COM object equality.
                require(original is not None, "missing original lines for graph proof")
                prove_refs = True
                relation_pair(app, sketch, returned, lines, objects, prove_refs=True)
        relation_pair(app, sketch, relation, lines, objects, prove_refs=prove_refs)
    else:
        require(value >= 1e-3, "fixed seed unexpectedly already perpendicular")
    evidence["passed"] = True
    return {role: (lines[role], objects[role]) for role in SEEDS}


def create_pair(app, document, manager, call, case):
    """Only used inside the new sketch owned by this operation; no H/V calls."""
    sketch = read(manager, "ActiveSketch")
    require(sketch is not None and read(manager, "AddToDB") is False, "unexpected edit or direct mode")
    _support(app, document, sketch)
    _no_annotations(document)
    empty = read(sketch, "GetSketchSegments")
    require(empty is None or (isinstance(empty, (tuple, list)) and len(empty) == 0),
            "new sketch is not empty")
    objects = {}
    try:
        call("AddToDB.True", lambda: setattr(manager, "AddToDB", True))
        require(read(manager, "AddToDB") is True, "direct creation was not enabled")
        for role, seed in SEEDS.items():
            require(_same(app, sketch, read(manager, "ActiveSketch")), "lost owned sketch edit")
            coords = tuple(x / 1000 for p in seed for x in p)
            obj = call("CreateLine." + role, lambda coords=coords: manager.CreateLine(*coords))
            require(obj is not None, "line creation returned NULL")
            objects[role] = obj
    finally:
        try:
            # Restoration is attempted once, even if a write's return was uncertain.
            require(_same(app, document, read(app, "ActiveDoc"))
                    and _same(app, sketch, read(manager, "ActiveSketch")),
                    "lost owned document/edit; direct-mode restoration retained for coordinator")
            native_call(STAGE, "AddToDB.Restore", lambda: setattr(manager, "AddToDB", False))
            require(read(manager, "AddToDB") is False, "direct creation mode was not restored")
        except Exception as exc:
            case.setdefault("cleanup_errors", []).append(dict(stage="restore-add-to-db", error=str(exc)))
    require(not case.get("cleanup_errors"), "direct creation mode restoration failed")
    original = {role: (_line(app, sketch, obj), obj) for role, obj in objects.items()}
    observe(app, sketch, False, case.setdefault("before", {}), original=original)
    _support(app, document, sketch)
    _no_annotations(document)
    require(_same(app, sketch, read(manager, "ActiveSketch")) and read(manager, "AddToDB") is False,
            "lost edit or solver bypass remains active")
    entities = _variant("dispatch-array", tuple(objects[role] for role in SEEDS))
    relation = call("AddRelation.PERPENDICULAR", lambda: read(sketch, "RelationManager").AddRelation(entities, KIND))
    require(relation is not None, "AddRelation returned NULL; no retry or coordinate repair")
    require(_same(app, sketch, read(manager, "ActiveSketch")), "lost owned edit after relation call")
    observe(app, sketch, True, case.setdefault("after", {}), original=original, returned=relation)
    _no_annotations(document)
    return sketch, original, relation


def _receipt(action):
    return dict(action=action, ok=False, modification_may_have_happened=False,
                native_verified=False, full_acceptance_eligible=False, cleanup_errors=[])


def _observe_part(app, document, profile, *, original=None, reference=None, returned=None):
    require(_native_amd64(), "native AMD64 Windows Python required")
    before = _ready(app, document)
    require(read(read(document, "SketchManager"), "AddToDB") is False, "direct creation mode active")
    dirty = read(document, "GetSaveFlag")
    _no_annotations(document)
    for feature, kind in _top_features(document):
        require(kind in _STANDARD_FEATURES or (kind == "ProfileFeature" and _same(app, feature, profile)),
                "unexpected non-target feature")
    sketch = _front_profile(app, document, profile)
    _support(app, document, sketch)
    frame = {}
    observe(app, sketch, True, frame, original=original, reference=reference, returned=returned,
            phase="part-observation")
    _check_observation(app, document, before, dirty)
    result = dict(plane="front", constraint_status=2, relation_count=1, relation_type=KIND,
                  relation_entity_count=2, dimension_count=0, point_count=4,
                  perpendicular_residual=frame["perpendicular_residual"], update_stamp=before["update_stamp"])
    for role in SEEDS:
        a, b = sorted(frame["lines"][role]["points_mm"])
        result[role] = dict(start_mm=dict(zip("xyz", a)), end_mm=dict(zip("xyz", b)))
    return result


def inspect_perpendicular(app, document, profile):
    result = _receipt(INSPECT)
    try:
        result.update(_observe_part(app, document, profile), ok=True)
    except Exception as exc:
        result["error"] = _error(exc)
    return result


def create_perpendicular(app, document, expected_stamp, check_target):
    result, profile, sketch = _receipt(CREATE), None, None
    case = {"cleanup_errors": result["cleanup_errors"]}
    manager = None
    entered = False
    configuration = None

    def writable(stamp):
        current, _ = _state(document)
        require(current["configuration"] == configuration and current["update_stamp"] == stamp,
                "configuration or update stamp changed before native write")
        require(read(document, "IsOpenedReadOnly") is False and read(document, "IsOpenedViewOnly") is False
                and _same(app, document, read(app, "ActiveDoc")), "active writable part required")
        check_target(stamp)

    def call(label, fn):
        writable(_integer(document, "GetUpdateStamp"))
        return native_call(STAGE, label, fn)

    try:
        require(_native_amd64(), "native AMD64 Windows Python required")
        before = _ready(app, document)
        configuration = before["configuration"]
        require(before["update_stamp"] == expected_stamp, "initial update stamp differs")
        writable(expected_stamp)
        dirty = read(document, "GetSaveFlag")
        _require_empty_part(document)
        _no_annotations(document)
        _check_observation(app, document, before, dirty)
        selection = read(document, "SelectionManager").GetSelectedObjectCount2(-1)
        require(type(selection) is int and selection == 0, "selection is not owned")
        manager = read(document, "SketchManager")
        require(read(manager, "AddToDB") is False, "direct creation mode already active")
        front = _standard_plane(document, "front", primary_only=True)
        require(front is not None, "standard Front support unavailable")
        writable(expected_stamp)
        result["modification_may_have_happened"] = True
        require(call("Front.Select2", lambda: front.Select2(False, 0)) is True, "Front selection failed")
        call("InsertSketch.Enter", lambda: manager.InsertSketch(True))
        entered = True
        sketch = read(manager, "ActiveSketch")
        require(sketch is not None, "new sketch is unavailable")
        profile = _sketch_feature(app, document, sketch)
        require(profile is not None, "exact new profile unavailable")
        _, original, relation = create_pair(app, document, manager, call, case)
        require(_same(app, sketch, read(manager, "ActiveSketch")), "lost owned edit before close")
        call("InsertSketch.Exit", lambda: manager.InsertSketch(True))
        require(read(manager, "ActiveSketch") is None, "sketch edit remained active")
        entered = False
        call("ClearSelection2", lambda: document.ClearSelection2(True))
        observe(app, sketch, True, {}, original=original, reference=case["after"]["lines"], returned=relation,
                phase="after-sketch-exit")
        require(call("EditRebuild3", lambda: read(document, "EditRebuild3")) is True, "rebuild failed")
        observed = _observe_part(app, document, profile, original=original,
                                 reference=case["after"]["lines"], returned=relation)
        writable(observed["update_stamp"])
        require(observed["update_stamp"] != expected_stamp, "creation did not advance update stamp")
        require(_state(document)[0]["configuration"] == before["configuration"], "configuration changed")
        result.update(observed, rebuilt=True, ok=True)
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if result["modification_may_have_happened"] and manager is not None:
            try:
                require(_same(app, document, read(app, "ActiveDoc")), "active document changed; edit retained")
                active = read(manager, "ActiveSketch")
                if active is not None:
                    require(entered and sketch is not None and _same(app, active, sketch),
                            "foreign/unknown sketch edit retained; not closed")
                    native_call(STAGE, "Cleanup.ExitOwnedSketch", lambda: manager.InsertSketch(True))
                    require(read(manager, "ActiveSketch") is None, "owned edit cleanup failed")
                require(_same(app, document, read(app, "ActiveDoc")), "active document changed; selection retained")
                native_call(STAGE, "Cleanup.ClearSelection2", lambda: document.ClearSelection2(True))
                count = read(document, "SelectionManager").GetSelectedObjectCount2(-1)
                require(type(count) is int and count == 0, "selection cleanup incomplete")
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="owned-edit", error=str(exc)))
        if result["cleanup_errors"]:
            result["ok"] = False
            result.setdefault("error", dict(type="PerpendicularCleanupFailed", message="owned state restoration failed"))
    return result, profile
