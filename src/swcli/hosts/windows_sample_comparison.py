"""Observe two live parts without switching, saving or registering new faces."""
from ..sample_comparison import OP, classify, coverage, pair_report, summarize, verdict
from .windows import _com_value, _error
from .windows_closest_points import sample_faces
from .windows_feature_inspection import _same, _state
from .windows_multibody_references import _selected_faces, confirm_census, observe_census


def _region(app, entry, ids, stamp):
    doc = entry.document
    state, edit, foreground = _state(app, doc)
    if state["editing"] or state["update_stamp"] != stamp or _com_value(doc, "GetType") != 1:
        raise ValueError("expected an unchanged part outside sketch edit")
    census = observe_census(app, doc, faces_only=True)
    selected = _selected_faces(app, census, entry.entities, ids, state)

    def check():
        confirm_census(app, census, observe_census(app, doc, faces_only=True))
        after, current_edit, active = _state(app, doc)
        if (state != after or not _same(app, edit, current_edit) or not _same(app, foreground, active)):
            raise ValueError("part or foreground changed during comparison")

    by_id = {token: index for index, token in selected.items()}

    def sample(points, face_id=None):
        subset = selected if face_id is None else {by_id[face_id]}
        rows = sample_faces(census, points, selected=subset)
        if [row["input_mm"] for row in rows] != points:
            raise ValueError("comparison samples differ from requested points")
        return [(selected[r["face_index"]], r) for r in rows]

    return state["configuration"], sample, check


def _direction(source, target, ids, targets, points, params):
    origins = source(points)
    if params.get("pair_by_index"):
        # Preserve source ambiguity. Only restrict the target search after
        # locating the sample, and bind each paired face once per direction.
        pairs = dict(zip(ids, targets))
        groups = {}
        for i, (token, _) in enumerate(origins):
            groups.setdefault(pairs[token], []).append(i)
        ordered = {}
        for token, indices in groups.items():
            group = target([origins[i][1]["point_mm"] for i in indices], token)
            ordered.update(zip(indices, group))
        hits = [ordered[i] for i in range(len(origins))]
    else:
        hits = target([hit["point_mm"] for _, hit in origins])
    rows = []
    for (a, start), (b, end) in zip(origins, hits):
        row = dict(input_mm=start["input_mm"], source_mm=start["point_mm"], target_mm=end["point_mm"],
                   source_face_id=a, target_face_id=b, source_ties=start["tied_faces"],
                   target_ties=end["tied_faces"], distance_mm=end["distance_mm"])
        row["status"] = classify(row, params["tolerance_mm"], params["match_limit_mm"])
        rows.append(row)
    return dict(samples=rows, **summarize(rows, ids))


def compare(context, params):
    app = context.app
    result = dict(action=OP, ok=False)
    checks = []
    try:
        other = context.documents.resolve(params["other_document_id"], session_id=context.session_id)
        if _same(app, context.entry.document, other.document):
            raise ValueError("distinct parts required")
        left, a, check = _region(app, context.entry, params["face_ids"], context.expected_update_stamp)
        checks.append(check)
        right, b, check = _region(app, other, params["other_face_ids"], params["other_update_stamp"])
        checks.append(check)
        forward = _direction(a, b, params["face_ids"], params["other_face_ids"], params["points_mm"], params)
        reverse = _direction(b, a, params["other_face_ids"], params["face_ids"], params["other_points_mm"], params)
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        for check in reversed(checks):
            try:
                check()
            except Exception as exc:
                if "error" in result:
                    result.setdefault("warnings", []).append(dict(code="comparison-state", message=str(exc)))
                else:
                    result["error"] = _error(exc)
    if "error" not in result:
        result.update({k: v for k, v in params.items() if k not in ("points_mm", "other_points_mm")})
        result.update(ok=True, configuration=left, other_configuration=right, coordinate_system="part-model",
                      forward=forward, reverse=reverse, status=verdict(forward, reverse))
        if params.get("report_pairs"):
            result["pairs"] = pair_report(forward, reverse, params["face_ids"], params["other_face_ids"])
        if params.get("analyze_coverage"):
            result["coverage"] = coverage(forward, reverse, params["face_ids"], params["other_face_ids"])
    return result
