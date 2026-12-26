"""Create disjoint loops in one fresh sketch and verify solved native membership."""

from copy import deepcopy

from ..sketch_loops import MAX_SEGMENTS, TOLERANCE_MM, match_sketch_loops, validate_sketch_loops
from .native_trace import native_call
from .windows import _com_value as read, _dispatch, _error
from .windows_contours import _create_segments, _read_contour_rows, _require
from .windows_feature_inspection import _same
from .windows_sketch_references import _key
from .windows_sketches import (
    STANDARD_PLANES, _create_profile_sketch_windows_with_handle, _create_without_inference,
)


_ACTION = "sketch.loops"


def _verify_contours(app, sketch, rows, segments, circles, matches):
    """Match whole closed native groups, allowing arbitrary COM enumeration order."""
    def key(segment):
        native = _key(app, sketch, segment)
        _require(type(native[0]) is int and native[0] in (0, 1), "invalid native segment type")
        return native

    edges = [key(s) for s in segments]
    holes = [key(s) for s in circles]
    _require(all(k[0] == row["kind"] for k, row in zip(edges, rows))
             and all(k[0] == 1 for k in holes), "native segment type changed")
    remaining = set(edges + holes)
    _require(len(remaining) == len(edges) + len(holes), "duplicate sketch-local segment key")

    # A requested exterior must occupy one exact native contour. Each full
    # circle must occupy a singleton contour, even when holes are interleaved.
    wanted = {frozenset(edges[i] for i in m.segment_indices) for m in matches}
    wanted.update(frozenset((holes[i],)) for m in matches for i in m.hole_indices)
    contours = read(sketch, "GetSketchContours")
    _require(isinstance(contours, (tuple, list)) and len(contours) == len(wanted)
             == len(matches) + len(holes), "wrong native contour count")
    for raw in contours:
        _require(raw is not None, "missing native contour")
        contour = _dispatch(raw)
        _require(read(contour, "IsClosed") is True, "open or unreadable native contour")
        members = read(contour, "GetSketchSegments")
        _require(isinstance(members, (tuple, list)) and 1 <= len(members) <= len(remaining)
                 and any(len(boundary) == len(members) for boundary in wanted),
                 "invalid native contour member count")
        group = set()
        for member in members:
            _require(member is not None, "missing native contour member")
            k = key(_dispatch(member))
            _require(k in remaining, "duplicate or foreign contour member")
            remaining.remove(k)
            group.add(k)
        boundary = frozenset(group)
        _require(boundary in wanted, "native contour does not match the requested boundary")
        wanted.remove(boundary)
    _require(not wanted and not remaining, "incomplete native contour membership")


def observe_sketch_loops(app, sketch, expected):
    """Observe solved sketch geometry and membership without issuing element IDs."""
    _require(1 <= expected.segment_count <= MAX_SEGMENTS, "invalid sketch segment count")
    status = read(sketch, "GetConstrainedStatus")
    _require(type(status) is int and status in (2, 3), "sketch is not in a solvable state")
    rows, circles, edges, holes = _read_contour_rows(sketch, expected.segment_count)
    matches = match_sketch_loops(rows, circles, expected)
    _verify_contours(app, sketch, rows, edges, holes, matches)
    return dict(passed=True, native_closed=True, absolute_tolerance_mm=TOLERANCE_MM,
                segments=rows, holes=circles,
                loops=[dict(segment_indices=list(m.segment_indices), hole_indices=list(m.hole_indices))
                       for m in matches])


def _create_all(manager, expected):
    created = []
    for i, loop in enumerate(expected.loops):
        def call(label, function, index=i):
            return native_call("sketch-loops", f"loop[{index}].{label}", function)

        created.extend(_create_segments(manager, loop, call))
    return created


def _writable(app, document):
    kind = read(document, "GetType")
    active = read(app, "ActiveDoc")
    return (type(kind) is int and kind == 1 and read(document, "IsOpenedReadOnly") is False
            and read(document, "IsOpenedViewOnly") is False
            and _same(app, document, active) and _same(app, active, document))


def _current(document, expected_stamp):
    stamp = read(document, "GetUpdateStamp")
    return type(stamp) is int and type(expected_stamp) is int and stamp >= 0 and stamp == expected_stamp


def create_loops_sketch_windows_with_handle(*, app, document, plane, loops, expected_stamp, check_target,
                                             support=None):
    """Use the normal profile lifecycle, retaining the exact feature even on partial failure."""
    try:
        _require((support is None and isinstance(plane, str) and plane in STANDARD_PLANES)
                 or (support is not None and support.kind == plane), "expected a bound or standard plane")
        _require(callable(check_target), "missing document and lease guard")
        expected = validate_sketch_loops(loops)
    except (ValueError, OverflowError, TypeError) as exc:
        return dict(ok=False, action=_ACTION, error=dict(type="InvalidArgument", message=str(exc))), None

    try:
        if not _writable(app, document):
            return dict(ok=False, action=_ACTION, error=dict(
                type="ContourDocumentUnavailable", message="expected an active writable part")), None
        if not _current(document, expected_stamp):
            return dict(ok=False, action=_ACTION, error=dict(
                type="DocumentUpdateConflict", message="part changed before sketch creation")), None
    except Exception as exc:
        return dict(ok=False, action=_ACTION, error=_error(exc)), None

    def guard():
        # The lifecycle checks twice, before selecting and again before entering.
        _require(check_target() is not False, "document or lease check failed")
        _require(_writable(app, document) and _current(document, expected_stamp)
                 and read(read(document, "SketchManager"), "ActiveSketch") is None,
                 "sketch target changed before creation")

    def verify(sketch):
        # The edit can legitimately advance the stamp. Bind the subsequent
        # segment and contour reads to a single post-solve document state.
        solved_stamp = read(document, "GetUpdateStamp")
        proof = observe_sketch_loops(app, sketch, expected)
        _require(_writable(app, document) and read(read(document, "SketchManager"), "ActiveSketch") is None
                 and _current(document, solved_stamp), "sketch target changed during verification")
        return proof

    warnings = []
    result, feature = _create_profile_sketch_windows_with_handle(
        app=app, document=document, plane=plane, action=_ACTION,
        dimensions=dict(unit="millimeter", loops=deepcopy(loops), area_mm2=expected.area_mm2,
                        perimeter_mm=expected.perimeter_mm),
        create_segments=lambda manager: _create_without_inference(
            manager, lambda: _create_all(manager, expected), warnings,
            native_method="CreateLine/CreateArc/CreateCircleByRadius", shape="sketch loops"),
        verify_sketch=verify, check_target=guard, **({"support": support} if support is not None else {}),
    )
    if result["ok"] and result["sketch"]["constraint_status"] not in (2, 3):
        result.update(ok=False, error=dict(type="SketchVerificationFailed",
                                           message="unsolvable sketch on closing the edit"))
    if warnings:
        result.setdefault("warnings", []).extend(warnings)
        if result["ok"]:
            result.update(ok=False, error=dict(type="SketchStateRestoreFailed",
                                               message="failed to restore AddToDB"))
    return result, feature
