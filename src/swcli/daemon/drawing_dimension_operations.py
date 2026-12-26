"""D9 live preflight and one-shot horizontal dimension creation."""
from pathlib import Path
from contextlib import contextmanager
from contextvars import ContextVar

from .. import drawing_dimension as contract
from ..hosts import windows_drawing_dimension as host
from ..hosts.drawing_geometry import require
from ..hosts.windows_feature_inspection import _same
from .pose_generation import fingerprint


_OWNER = ContextVar("dimension_owner", default=None)


@contextmanager
def dimension_host(app, *, isolated):
    token = _OWNER.set(app if isolated else None)
    try:
        yield
    finally:
        _OWNER.reset(token)


def run(ctx, p):
    writing = ctx.operation == contract.CREATE
    result = contract.base_result(ctx.operation)
    if writing and (ctx.app is None or _OWNER.get() is not ctx.app):
        result["error"] = dict(type=contract.GATE_ERROR, message=contract.GATE_MESSAGE)
        return result
    try:
        from .operations import _with_document
        from ..result_schemas import validate_operation_result

        docs, entry = ctx.documents, ctx.entry
        if writing:
            entry = docs.resolve(ctx.document_id, session_id=ctx.session_id)
        require(docs is not None and entry is not None, "explicit registered drawing required")
        source_entry = docs.resolve(p["source_document_id"], session_id=ctx.session_id)
        require(source_entry is not entry, "drawing cannot be its own source")
        drawing, part = entry.document, source_entry.document

        def live():
            lease = docs.require_lease(entry, session_id=ctx.session_id, lease_id=ctx.lease_id)
            require(lease and lease["expires_in_seconds"] > 0, "live explicit drawing lease required")
            source_lease = docs.active_lease(source_entry)
            require(not source_lease or source_lease["session_id"] == ctx.session_id, "source leased by another session")

        def context():
            live()
            return host.context(ctx.app, drawing, part, p, ctx.expected_update_stamp)

        before, sheet, view = context()
        files = [fingerprint(Path(before["source"]["path"])), fingerprint(Path(before["path"]))]
        points = host.target(ctx.app, part, source_entry.entities, p, view)
        projected, prompt = host.projection_context(ctx.app, view, points)
        after, sheet_after, view_after = context()
        require(after == before and _same(ctx.app, sheet, sheet_after) and _same(ctx.app, view, view_after),
                "D9 context/native identity changed during observation")
        require(points == host.target(ctx.app, part, source_entry.entities, p, view_after), "D9 target changed during observation")
        require((projected, prompt) == host.projection_context(ctx.app, view_after, points),
                "D9 projection or dimension prompt changed during observation")
        row, = before["frame"]["views"]
        observation = dict(
            **{key: p[key] for key in ("source_document_id", "source_update_stamp", "entity_id", "configuration", "sheet", "view")},
            update_stamp=ctx.expected_update_stamp, drawing_read_only=before["read_only"], source_read_only=True,
            source_sha256=files[0][-1], drawing_sha256=files[1][-1],
            insertion_point_sheet_m=[p["x_mm"]/1000, p["y_mm"]/1000, 0.],
            view_position_m=row["position"], view_scale_ratio=row["scale"],
            sheet_scale_ratio=before["frame"]["sheet"]["properties"][2:4],
            raw_model_to_view_transform=row["transform"], transform_interpretation="uninterpreted-native-array",
            target_parameter_points_m=points, target_coordinate_system="part-model",
            target_view_points_m=projected, dimension_input_prompt_enabled=prompt,
            visibility_verified=True, state_unchanged=True)
        candidate = _with_document(dict(contract.base_result(contract.PREFLIGHT), ok=True, observation=observation), docs, entry, session_id=ctx.session_id)
        validate_operation_result(contract.PREFLIGHT, candidate)
        require(files == [fingerprint(item[0]) for item in files], "D9 file identity/content changed")
        final, last_sheet, last_view = context()
        require(final == before and _same(ctx.app, sheet, last_sheet) and _same(ctx.app, view, last_view),
                "D9 context changed during final checks")
        live()  # Read-only, but do not publish after lease expiry during COM reads.
        if not writing:
            return candidate
        length = contract.validate_placement(observation)
        edge = source_entry.entities.resolve(p["entity_id"], kind="edge", configuration=p["configuration"],
                                             update_stamp=p["source_update_stamp"]).binding.edge

        def recheck():
            live()
            check = {}
            current, = host._observe(drawing, check)
            require(check == before["frame"] and _same(ctx.app, current, last_view)
                    and _same(ctx.app, last_view, current), "view changed before creation")
            require(host.projection_context(ctx.app, current, points)[0] == projected,
                    "projected edge moved before creation")
            host._visible_model_edge(ctx.app, part, current, edge)
            host._integer(host._get(drawing, "GetUpdateStamp"), ctx.expected_update_stamp, "drawing stamp")
            host._integer(host._get(part, "GetUpdateStamp"), p["source_update_stamp"], "source stamp")
            require(host._get(drawing, "GetSaveFlag") is False and host._get(part, "GetSaveFlag") is False,
                    "documents changed during selection")

            live()

        value, origin, restored = host.write_dimension(
            ctx.app, drawing, part, last_view, edge, prompt, recheck, result,
            insertion=observation["insertion_point_sheet_m"], length=length)
        live()
        require(host._get(part, "GetSaveFlag") is False and host._get(part, "GetUpdateStamp") == p["source_update_stamp"],
                "source changed during write")
        require(files == [fingerprint(item[0]) for item in files], "files changed during write")
        written = _with_document(dict(result, ok=True, observation=observation, attached=True, value_m=value,
                                      annotation_origin_m=origin, dimension_input_prompt_after=restored,
                                      override=False, prompt_restored=True), docs, entry, session_id=ctx.session_id)
        validate_operation_result(ctx.operation, written)
        return written
    except Exception as exc:
        result["error"] = dict(type=type(exc).__name__, message=str(exc))
        return result  # No partial observation, dimensions, tickets or repair.
