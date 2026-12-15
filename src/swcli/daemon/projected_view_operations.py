"""V21 lease/stamp/file/object-bound, short-lived single-use tickets."""
import secrets
import time
from pathlib import Path

from .. import projected_view as contract
from ..projected_view import need
from ..hosts import windows_projected_view as host
from ..hosts.windows_drawings import _source
from .pose_generation import fingerprint


def run(ctx, p):
    from .operations import _with_document
    from ..result_schemas import validate_operation_result

    create = ctx.operation == contract.CREATE
    receipt = dict(ok=False, action=ctx.operation)
    if create:
        receipt.update(mutation=dict(attempted=False, may_have_changed=False, native_succeeded=False),
                       selection_attempted=False, cleanup_errors=[])
    try:
        docs, entry = ctx.documents, ctx.entry
        need(docs is not None and entry is not None and entry.document_id != p["source_document_id"],
             "explicit drawing and source document required")
        state = entry.projected_view_state
        # A new inspection invalidates the previous ticket, including a failed inspection.
        if not create:
            state.pop("ticket", None)
        source_entry = docs.resolve(p["source_document_id"], session_id=ctx.session_id)
        drawing, part, app = entry.document, source_entry.document, ctx.app
        source = _source(part)
        path = host.read(drawing, "GetPathName")
        ro = host.read(drawing, "IsOpenedReadOnly")
        need(type(ro) is bool and (not create or not ro), "read-only drawing cannot create a view")
        sheet = host.read(drawing, "GetCurrentSheet")
        params = app, drawing, part, sheet, source, path, ro
        files = (fingerprint(Path(source["path"])), fingerprint(Path(path)))
        binding = (ctx.session_id, entry.document_id, source_entry.document_id,
                   ctx.lease_id, ctx.expected_update_stamp)
        ticket = state.get("ticket") if create else None
        if create:
            need(ticket is not None and ticket["id"] == p["snapshot_id"] and ticket["binding"] == binding,
                 "missing or stale projected-view ticket")
            state.pop("ticket")  # Never retry this ticket, including preflight failures.
            need(not state.get("attempted") and ticket["files"] == files and ticket["source"] == source and
                 ticket["frame"]["sheet"] == p["sheet"] and ticket["frame"]["parent_view"] == p["parent_view"],
                 "projected ticket source, file or identity changed")
            host.same(app, ticket["drawing"], drawing)
            host.same(app, ticket["part"], part)
            host.same(app, ticket["sheet"], sheet)

        def live():
            for identity in files:
                need(fingerprint(identity[0]) == identity, "source or drawing file changed")
            source_lease = docs.active_lease(source_entry)
            need(not source_lease or source_lease["session_id"] == ctx.session_id, "source leased by another session")
            lease = docs.require_lease(entry, session_id=ctx.session_id, lease_id=ctx.lease_id)
            need(lease and lease["expires_in_seconds"] > 0, "live drawing lease required")
            if ticket is not None:
                need(time.monotonic() < ticket["expires"], "projected-view ticket expired")

        def check(*, selected=False):
            need(host.context(params, selected=selected) == ctx.expected_update_stamp, "drawing update stamp changed")
            live()

        check()
        before, handles = host.observe(params)
        check()
        repeated, again = host.observe(params)
        need(before == repeated, "projected view observation changed")
        for a, b in zip(handles, again):
            host.same(app, a, b)
        check()
        if create:
            need(before["state"] == "front-only" and before == ticket["frame"], "projected target changed")
            host.same(app, ticket["parent"], handles[0])
            try:
                frame, created_child = host.create(params, before, handles[0], receipt, check, live)
            finally:
                if receipt["selection_attempted"]:
                    # Even a failed selection closes this entry's create path. New inspection cannot rearm it.
                    state["attempted"] = True
            stamp = host.context(params, dirty=True)
            after, final_handles = host.observe(params)
            need(after == frame, "projected result changed during selection cleanup")
            host.same(app, handles[0], final_handles[0])
            host.same(app, created_child, final_handles[1])
            need(host.context(params, dirty=True) == stamp, "post-create stamp changed")
        else:
            frame, stamp = before, ctx.expected_update_stamp
            if not ro and frame["state"] == "front-only":
                need(not state.get("attempted"), "previous projected attempt requires independent review; not rearmed")
        live()
        result = dict(receipt, ok=True, scope=contract.SCOPE, native_verified=False,
                      source_document_id=source_entry.document_id, read_only=ro, update_stamp=stamp, **frame)
        if create:
            result["snapshot_id"] = p["snapshot_id"]
        elif not ro and frame["state"] == "front-only":
            result["snapshot_id"] = "pv-" + secrets.token_hex(32)
        result = _with_document(result, docs, entry, session_id=ctx.session_id)
        validate_operation_result(ctx.operation, result)
        live()
        if not create and "snapshot_id" in result:
            state["ticket"] = dict(id=result["snapshot_id"], binding=binding, expires=time.monotonic()+120,
                files=files, source=source, frame=frame, parent=handles[0], sheet=sheet, drawing=drawing, part=part)
        return result
    except Exception as exc:
        receipt["error"] = dict(type=type(exc).__name__, message=str(exc))
        return receipt
