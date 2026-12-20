"""Explicit selection and readback of closed native sketch contours on one STA."""

from contextlib import contextmanager

from .native_trace import native_call
from .windows import _com_value as read, _dispatch
from .windows_feature_inspection import _integer, _same
from .windows_sketch_inspection import _segment
from .windows_sketch_references import _key

_MARK = 4
_CONTOUR = 96  # swSelSKETCHCONTOURS
_BODY_FEATURE = 22  # swSelBODYFEATURES


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _both(app, a, b):
    return a is not None and b is not None and _same(app, a, b) and _same(app, b, a)


def _counts(manager, expected):
    for mark in (-1, _MARK):
        _require(_integer(manager.GetSelectedObjectCount2(mark), "selection count") == expected,
                 "selection count or mark changed")


def _identity(app, selected, originals):
    # Require positive bidirectional identity to exactly one contour and
    # negatives to all others, including all unrequested outlines.
    matches = []
    for key, original in originals.items():
        same = _same(app, selected, original)
        _require(_same(app, original, selected) is same, "asymmetric native contour identity")
        if same:
            matches.append(key)
    _require(len(matches) == 1, "ambiguous or foreign selected contour")
    return matches[0]


def _members(app, sketch, contour, expected, *, measure):
    _require(_both(app, read(contour, "Sketch"), sketch) and read(contour, "IsClosed") is True,
             "foreign or open selected contour")
    raw = read(contour, "GetSketchSegments")
    _require(isinstance(raw, (list, tuple)) and len(raw) == len(expected)
             == _integer(read(contour, "GetSketchSegmentsCount"), "member count"),
             "selected contour size changed")
    remaining = expected.copy()
    for item in raw:
        _require(item is not None, "null contour member")
        member = _dispatch(item)
        key = _key(app, sketch, member)
        _require(type(key[0]) is int and key in remaining, "duplicate or foreign contour member")
        row, original = remaining.pop(key)
        _require(_both(app, member, original), "native contour member changed")
        if measure:
            live = _segment(member, row["index"], profile=True)
            _require(live == {k: v for k, v in row.items() if k != "references"},
                     "solved geometry changed during selection")


def _selected(app, manager, contours, index, mark):
    kind = _integer(manager.GetSelectedObjectType3(index, mark), "selected type")
    _require(kind == _CONTOUR, "expected a selected sketch contour")
    if mark == -1:
        _require(_integer(manager.GetSelectedObjectMark(index), "mark") == _MARK, "wrong selection mark")
    raw = manager.GetSelectedObject6(index, mark)
    _require(raw is not None, "missing selected contour")
    actual = _dispatch(raw)
    return _identity(app, actual, contours), actual


def _cleanup_selection(app, manager, contours, owned, feature):
    # The native write can consume the selection. Do not clear a replacement
    # selection or rely on stale member geometry after a rebuild.
    count = _integer(manager.GetSelectedObjectCount2(-1), "selection count")
    _require(0 <= count <= len(owned), "unexpected selection during cleanup")
    if (feature is not None and count == 1
            and _integer(manager.GetSelectedObjectType3(1, -1), "selected type") == _BODY_FEATURE):
        # SW 2025 can replace the contours with the returned boss. Never treat
        # an arbitrary feature with the same name or type as our selection.
        _require(_integer(manager.GetSelectedObjectMark(1), "mark") == 0
                 and _integer(manager.GetSelectedObjectCount2(0), "unmarked selection count") == 1
                 and _integer(manager.GetSelectedObjectCount2(_MARK), "contour count") == 0,
                 "unexpected mark on created feature")
        for mark in (-1, 0):
            raw = manager.GetSelectedObject6(1, mark)
            _require(raw is not None and _both(app, _dispatch(raw), feature),
                     "selected feature is not the returned boss")
        return (_BODY_FEATURE,)
    remaining = set(owned)
    order = []
    _counts(manager, count)
    for index in range(1, count + 1):
        key, _ = _selected(app, manager, contours, index, -1)
        _require(key in remaining, "unowned selection during cleanup")
        remaining.remove(key)
        order.append(key)
    return tuple(order)


def _clear_owned(app, document, manager, contours, owned, feature):
    original = _cleanup_selection(app, manager, contours, owned, feature)
    if original:
        _require(_both(app, read(app, "ActiveDoc"), document), "original document no longer active")
        _require(read(read(document, "SketchManager"), "ActiveSketch") is None,
                 "sketch edit started before cleanup")
        # A document or sketch check can yield to the UI. Count and stamp
        # cannot distinguish a same-size replacement from our selection.
        _require(_cleanup_selection(app, manager, contours, owned, feature) == original,
                 "selection changed before cleanup")
        document.ClearSelection2(True)
        _counts(manager, 0)


def _validate(app, manager, bindings, targets):
    _counts(manager, len(targets))
    grouped = {target: {} for target in targets}
    for (key, row), segment in zip(bindings["members"].items(), bindings["segments"]):
        contour = row["references"]["contour"]
        if contour in grouped:
            grouped[contour][key] = (row, segment)
    order = []
    for mark in (-1, _MARK):
        remaining = set(targets)
        for index in range(1, len(targets) + 1):
            key, actual = _selected(app, manager, bindings["contours"], index, mark)
            _require(key in remaining and grouped[key], "duplicate or unintended contour selected")
            remaining.remove(key)
            _members(app, bindings["sketch"], actual, grouped[key], measure=mark == -1)
            if mark == -1:
                order.append(key)
    return order


@contextmanager
def selected_profile(app, document, bindings, profile, checkpoint, receipt, *, before_write, returned_feature):
    """No selection by coordinates, implicit whole-sketch fallback or retry."""
    targets = (profile.outer_contour_id, *profile.hole_contour_ids)
    _require(len(set(targets)) == len(targets) and set(targets) <= bindings["contours"].keys(),
             "profile contains missing or repeated contours")
    checkpoint()
    manager = read(document, "SelectionManager")
    _counts(manager, 0)
    original = read(manager, "EnableContourSelection")
    _require(type(original) is bool, "unknown contour selection setting")
    owned = []
    try:
        if not original:
            manager.EnableContourSelection = True
        for prior, target in enumerate(targets):
            data = read(manager, "CreateSelectData")
            data.Mark = _MARK
            _require(_integer(read(data, "Mark"), "selection data") == _MARK
                     and read(manager, "EnableContourSelection") is True, "contour selection unavailable")
            checkpoint()
            _counts(manager, prior)
            obj = bindings["contours"][target]
            receipt["selection_attempted"] = True
            selected = native_call("profile-selection", "ISketchContour.Select2", lambda: obj.Select2(True, data))
            _require(selected is True, "native contour selection failed")
            owned.append(target)
            _counts(manager, prior + 1)
        checkpoint()
        order = _validate(app, manager, bindings, targets)
        before_write()
        # A selection swap need not change the stamp. Recheck only the
        # validated identities, not the geometry or the member census.
        _require(read(manager, "EnableContourSelection") is True, "selection mode changed")
        _counts(manager, len(targets))
        for index, key in enumerate(order, 1):
            _selected(app, manager, {key: bindings["contours"][key]}, index, -1)
        _counts(manager, len(targets))
        receipt.update(selection_verified=True, selected_contour_count=len(targets))
        yield
    finally:
        if receipt["selection_attempted"]:
            try:
                _require(_both(app, read(app, "ActiveDoc"), document), "original document no longer active")
                _clear_owned(app, document, manager, bindings["contours"], owned, returned_feature())
            except Exception as exc:
                receipt["cleanup_errors"].append("clear selection: " + str(exc))
        try:
            if not original or read(manager, "EnableContourSelection") is not original:
                manager.EnableContourSelection = original
            _require(read(manager, "EnableContourSelection") is original, "contour setting not restored")
        except Exception as exc:
            receipt["cleanup_errors"].append("selection mode: " + str(exc))
