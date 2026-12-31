"""Temporary copies live only for this operation on the owning worker."""
import math
from itertools import combinations

from ..assembly_pose_profiles import rigid
from ..volume_diff import OP, check_order, totals, transform_point
from .native_trace import native_call
from .windows import _com_value, _dispatch, _error
from .windows_dimensions import _variant
from .windows_entity_observation import _identical, _integer, _sequence
from .windows_feature_inspection import _same, _state
from .windows_multibody_references import (
    confirm_census, confirm_volume_census, observe_census, observe_volume_census,
)


def _mass(body, temporary):
    if _com_value(body, "IsTemporaryBody") is not temporary:
        raise ValueError("unexpected source or temporary body")
    raw = native_call("volume-diff", "GetMassProperties", lambda: body.GetMassProperties(1.))
    if (not isinstance(raw, (list, tuple)) or len(raw) != 12
            or not all(type(v) in (float, int) and math.isfinite(v) for v in raw[:4]) or raw[3] <= 0):
        raise ValueError("invalid solid mass properties")
    return dict(centroid_mm=[v*1000 for v in raw[:3]], volume_mm3=raw[3]*1e9)


def _verify(actual, expected, params=None):
    center = expected["centroid_mm"]
    if params is not None:
        center = transform_point(params, center)
    if (not math.isclose(actual["volume_mm3"], expected["volume_mm3"], rel_tol=1e-9)
            or math.dist(actual["centroid_mm"], center) > 1e-6):
        raise ValueError("unexpected volume or center of mass")


def _transform(app, params):
    utility = _com_value(app, "GetMathUtility")
    utility._FlagAsMethod("CreateTransform")
    # SOLIDWORKS stores the images of the three basis vectors as rows.
    origin = transform_point(params, [0., 0., 0.])
    pure = dict(params, pivot_mm=[0., 0., 0.], translation_mm=[0., 0., 0.])
    rotation = [v for i in range(3) for v in transform_point(pure, [int(j == i) for j in range(3)])]
    matrix = [*rotation, *(v/1000 for v in origin), 1., 0., 0., 0.]
    rigid(matrix)
    transform = utility.CreateTransform(_variant("double-array", matrix))
    actual = _com_value(transform, "ArrayData")
    rigid(actual)
    if max(abs(a-b) for a, b in zip(actual, matrix)) > 1e-10:
        raise ValueError("native transform differs from requested motion")
    return transform


def _copies(census, masses, transform, params):
    bodies, results = [], []
    for row, mass in zip(census, masses):
        body = _com_value(row.body, "Copy")
        observed = _mass(body, True)
        _verify(observed, mass)
        if transform is not None:
            body._FlagAsMethod("ApplyTransform")
            if native_call("volume-diff", "ApplyTransform", lambda: body.ApplyTransform(transform)) is not True:
                raise ValueError("temporary body transform failed")
            observed = _mass(body, True)
            _verify(observed, mass, params)
        bodies.append(body)
        results.append(observed)
    return bodies, results


def _outputs():
    import pythoncom
    from win32com.client import VARIANT
    return [VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None) for _ in range(3)]


def _intersections(modeler, a, b, *, details=None, observe_face=None, check_piece=None,
                   diagnose_empty_hit=None):
    out = _outputs()
    hit = native_call("volume-diff", "CheckInterferenceBetweenTwoBodies",
                      lambda: modeler.CheckInterferenceBetweenTwoBodies(a, b, False, *out))
    pieces = _sequence(out[2].value, "intersection bodies")
    if hit is not bool(pieces) or (not hit and any(_sequence(v.value, "interfering faces") for v in out[:2])):
        counts = tuple(len(_sequence(v.value, "interfering faces")) for v in out[:2])
        flag = str(hit) if type(hit) is bool else type(hit).__name__
        message = f"inconsistent interference response: hit={flag}, faces={counts}, bodies={len(pieces)}"
        if hit is True and not pieces and counts == (0, 0) and diagnose_empty_hit is not None:
            message += diagnose_empty_hit()
        raise ValueError(message)
    if len(pieces) > 256:
        raise ValueError("too many intersections")
    masses = []
    for raw in pieces:
        piece = _dispatch(raw)
        if check_piece is not None:
            check_piece(piece)
        masses.append(_mass(piece, True))
    if details is not None:
        details["pieces"] = masses
        for i, side in enumerate(("fixed", "moving")):
            faces = _sequence(out[i].value, "interfering faces")
            details[side + "_face_count"] = len(faces)
            if observe_face is not None:
                if len(faces) > 128:
                    raise ValueError("too many interfering faces")
                details[side + "_faces"] = [observe_face(i, _dispatch(face)) for face in faces]
    return masses


def _source(app, doc, stamp, *, large_parts=False):
    before, edit, active = _state(app, doc)
    if (before["editing"] or before["update_stamp"] != stamp
            or _integer(_com_value(doc, "GetType"), "GetType") != 1):
        raise ValueError("an unchanged part outside sketch edit is required")
    # Preview and apply paths retain the original scope, including for dirty copies.
    def observe():
        return observe_volume_census(app, doc) if large_parts else observe_census(app, doc, faces_only=True)

    confirm = confirm_volume_census if large_parts else confirm_census
    census = observe()
    masses = [_mass(row.body, False) for row in census]

    def check():
        confirm(app, census, observe())
        for row, mass in zip(census, masses):
            _verify(_mass(row.body, False), mass)
        state, current, foreground = _state(app, doc)
        if state != before or not _same(app, edit, current) or not _same(app, active, foreground):
            raise ValueError("source or active document changed during analysis")

    return before["configuration"], census, masses, check


def _pair_intersections(app, modeler, source, other, *, reverse=False):
    # Keep a separate census of native result bodies for each argument order.
    # Equal volumes and centroids alone cannot identify a duplicate.
    seen = []

    def check_piece(piece):
        if len(seen) >= 256:
            raise ValueError("too many intersections")
        for previous in seen:
            if piece is previous or _identical(app, piece, previous) or _identical(app, previous, piece):
                raise ValueError("duplicate or asymmetric intersection body identity")
        seen.append(piece)

    pieces = []
    for i, first in enumerate(source):
        for j, second in enumerate(other):
            operands = (second, first) if reverse else (first, second)
            for mass in _intersections(modeler, *operands, check_piece=check_piece):
                pieces.append(dict(mass, body_index=i, other_body_index=j))
    return pieces


def compare(context, params, *, large_parts=False):
    app = context.app
    checks = []
    excesses = []
    reverse_pieces = None
    result = dict(action=OP, ok=False)
    try:
        other = context.documents.resolve(params["other_document_id"], session_id=context.session_id)
        if _same(app, context.entry.document, other.document):
            raise ValueError("distinct documents required")
        left, source, masses, check = _source(
            app, context.entry.document, context.expected_update_stamp, large_parts=large_parts)
        checks.append(check)
        right, target, other_masses, check = _source(
            app, other.document, params["other_update_stamp"], large_parts=large_parts)
        checks.append(check)
        moving = any(params["translation_mm"]) or bool(params.get("angle_deg"))
        transform = _transform(app, params) if moving else None
        if moving and transform is None:
            raise ValueError("missing translation")
        a, first = _copies(source, masses, None, None)
        b, second = _copies(target, other_masses, transform, params)
        modeler = _com_value(app, "GetModeler")
        modeler._FlagAsMethod("CheckInterferenceBetweenTwoBodies")
        for group in (a, b):
            for x, y in combinations(group, 2):
                if _intersections(modeler, x, y):
                    raise ValueError("overlapping bodies within a part would double count volume")
        pieces = _pair_intersections(app, modeler, a, b)
        metrics = totals(first, second, pieces, excesses=excesses if large_parts else None)
        if large_parts and "max_order_delta_mm3" in params:
            reverse_pieces = _pair_intersections(app, modeler, a, b, reverse=True)
            totals(first, second, reverse_pieces, excesses=excesses)
            check_order(pieces, reverse_pieces, params["max_order_delta_mm3"])
    except Exception as exc:
        result["error"] = _error(exc)
        for row in excesses:
            original = masses if row["side"] == "source" else other_masses
            result.setdefault("warnings", []).append(dict(
                code="volume-diff-excess", message="IBody2.GetMassProperties overlap exceeds copy volume",
                original_mm3=original[row["body_index"]]["volume_mm3"], **row))
    finally:
        for check in reversed(checks):
            try:
                check()
            except Exception as exc:
                if "error" in result:
                    result.setdefault("warnings", []).append(dict(code="volume-diff-state", message=str(exc)))
                else:
                    result["error"] = _error(exc)
    if "error" not in result:
        result.update(params, ok=True, coordinate_system="part-model", configuration=left,
                      other_configuration=right, bodies=first, translated_bodies=second,
                      intersections=pieces, **metrics)
        if reverse_pieces is not None:
            result["reverse_intersections"] = reverse_pieces
    return result
