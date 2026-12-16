"""Bind an explicit lease, generated pair and one in-memory view ticket."""
import secrets
import time
from pathlib import Path

from .. import drawing_view as view
from ..hosts import windows_drawing_view as host
from ..hosts.drawing_geometry import require
from ..hosts.windows_drawings import _get, _source
from ..hosts.windows_feature_inspection import _same
from . import view_generation as generation
from .pose_generation import fingerprint


def run(ctx, p):
    from .operations import _with_document
    from ..result_schemas import validate_operation_result

    op, app, docs, entry = ctx.operation, ctx.app, ctx.documents, ctx.entry
    insert, edit = op == view.INSERT, op in view.EDITS
    cleanup_errors = []
    mutation = dict(attempted=False, may_have_changed=False, native_succeeded=False)
    try:
        require(entry is not None and docs is not None and entry.document_id != p["source_document_id"],
                "explicit drawing and source required")
        source_entry = docs.resolve(p["source_document_id"], session_id=ctx.session_id)
        drawing, part = entry.document, source_entry.document
        path = _get(drawing, "GetPathName")
        ro = _get(drawing, "IsOpenedReadOnly")
        require(type(ro) is bool and (not ro or op == view.POSITION), "read-only drawing cannot be edited")
        source = _source(part)
        sheet = _get(drawing, "GetCurrentSheet")
        params = app, drawing, part, sheet, source, path, ro
        files = [fingerprint(Path(source["path"]))]
        if not insert:
            files.append(fingerprint(Path(path)))
        recipe = docs.view_generation
        binding = (ctx.session_id, entry.document_id, source_entry.document_id, ctx.lease_id, ctx.expected_update_stamp)
        if not ro:
            require(recipe and not recipe.get("consumed") and recipe["step"] == (generation.BLANK if insert else generation.READY)
                    and recipe["session"] == ctx.session_id and recipe["source"] == source_entry.document_id
                    and recipe["drawing"] == entry.document_id and recipe["stamp"] == ctx.expected_update_stamp
                    and recipe["source_stamp"] == source["update_stamp"] and recipe["source_file"] == files[0]
                    and (insert or recipe["drawing_file"] == files[1]), "expected this session's generated pair")
        if edit:
            ticket = recipe.get("ticket")
            require(ticket and ticket[:2] == (p["snapshot_id"], binding)
                    and p["sheet"] == recipe["sheet"] and p["view"] == recipe["view"]
                    and time.monotonic() < ticket[2], "missing, expired or stale view ticket")
            recipe.pop("ticket")
        if not ro and op == view.POSITION:
            recipe.pop("ticket", None)

        def live():
            for identity in files:
                require(identity == fingerprint(identity[0]), "generated file changed")
            lease = docs.active_lease(source_entry)
            require(not lease or lease["session_id"] == ctx.session_id, "source leased by another session")
            drawing_lease = docs.require_lease(entry, session_id=ctx.session_id, lease_id=ctx.lease_id)
            require(drawing_lease and drawing_lease["expires_in_seconds"] > 0, "live drawing lease required")

        dirty = _get(drawing, "GetSaveFlag") if insert else False
        require(type(dirty) is bool, "invalid native save flag")

        def check():
            require(host.context(*params, dirty=dirty) == ctx.expected_update_stamp, "drawing stamp changed")
            live()

        check()
        if insert:
            try:
                created = host.insert(params, mutation, check)
            except Exception:
                if mutation["attempted"]:
                    docs.view_generation = None
                    try:
                        docs.refresh_key(entry)
                    except Exception as cleanup:
                        cleanup_errors.append(dict(type=type(cleanup).__name__, message=str(cleanup)))
                raise
            docs.refresh_key(entry)
            frame, handle = host.observe(params)
            require(_same(app, created, handle), "different created view")
            host.finish_insert(params, created, live)
            repeated, second = host.observe(params)
            require(frame == repeated and _same(app, created, second), "view changed while finishing insertion")
        else:
            frame, handle = host.observe(params)
            check()
            repeated, second = host.observe(params)
            require(frame == repeated and _same(app, handle, second), "view changed between observations")
            if not ro:
                row, = frame["views"]
                require(frame["sheet"]["name"] == recipe["sheet"] and row["name"] == recipe["view"]
                        and row["configuration"] == recipe["configuration"], "generated view differs")
            check()
            if edit:
                require(frame == ticket[3] and _same(app, ticket[4], handle) and _same(app, ticket[5], sheet)
                        and time.monotonic() < ticket[2], "stale native view or sheet")
                # Catch a late lock or revision change during native identity checks.
                require(_get(handle, "PositionLocked") is False, "view became locked")
                stamp = _get(drawing, "GetUpdateStamp")
                require(type(stamp) is int and stamp == ctx.expected_update_stamp, "drawing stamp changed")
                live()
                require(time.monotonic() < ticket[2], "expired view ticket")
                recipe["consumed"] = True
                if op == view.SCALE:
                    def recheck():
                        check()
                        require(time.monotonic() < ticket[2], "expired view ticket")
                    frame = host.scale(params, frame, handle, mutation, recheck)
                else:
                    frame = host.move(params, frame, handle, mutation)
        stamp = host.context(*params, dirty=op in view.WRITES)
        row, = frame["views"]
        result = dict(ok=True, action=op, scope=view.SCOPE, source_document_id=source_entry.document_id,
                      sheet=frame["sheet"]["name"], view=row["name"], configuration=row["configuration"],
                      position_m=row["position"], outline_m=row["outline"], transform=row["transform"],
                      scale_ratio=row["scale"], use_sheet_scale=view.near(row["scale"], [2, 1]),
                      use_parent_scale=False,
                      read_only=ro, update_stamp=stamp)
        if op in view.WRITES:
            result.update(mutation=mutation, cleanup_errors=cleanup_errors)
        if edit:
            result["snapshot_id"] = p["snapshot_id"]
        if op == view.POSITION:
            require(stamp == ctx.expected_update_stamp, "drawing stamp changed")
            if not ro:
                result["snapshot_id"] = "dv-" + secrets.token_hex(32)
        result = _with_document(result, docs, entry, session_id=ctx.session_id)
        validate_operation_result(op, result)
        live()
        if op == view.POSITION and not ro:
            recipe["ticket"] = (result["snapshot_id"], binding, time.monotonic()+120, frame, handle, sheet)
        return result
    except Exception as exc:
        if op == view.POSITION:
            raise
        return dict(ok=False, action=op, mutation=mutation, cleanup_errors=cleanup_errors,
                    error=dict(type=type(exc).__name__, message=str(exc)))
