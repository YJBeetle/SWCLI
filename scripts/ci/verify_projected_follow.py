"""One private parent-only move, then an independent public SDK inspection.

The supervisor supplies separate empty owned hosts and a durable record(**event).
This module never starts or attaches to CAD, retries, discards or exits a host.
On failure leave partial results and open documents to that supervisor.
"""
from pathlib import Path
import shutil
import uuid

from swcli import projected_view as contract
from swcli.daemon.pose_generation import fingerprint
from swcli.hosts import windows_documents as files, windows_projected_view as host
from swcli.hosts.windows_drawing_view import _put
from swcli.hosts.windows_drawings import _source
from swcli.projected_view import need, near
from swcli.result_schemas import validate_operation_result
from swcli.sdk.runtime import ProtocolError

MODEL = "1cf33f6c8f083b9df1313db46f3f3bedeb9d994cf34b0d884b12d588f2db34fd"
DRAWING = "6ada3095eb4e3c35612a3e51cdeba0806f83b65885c042a6e1977c837dc6278f"
DX = .001
CONTEXT = ("sheet", "sheet_properties", "projection", "configuration", "parent_view", "state")


def check_translation(before, after, dx):
    """Compare BOTH views independently. Position and transform origins may differ."""
    for frame in (before, after):
        contract.check_frame(frame)
        need(frame["state"] == "projected", "expected an aligned front/top pair")
    need(all(before[k] == after[k] for k in CONTEXT), "sheet or source configuration changed")
    x, y = before["target_position_m"]
    need(near(after["target_position_m"], [x + dx, y]), "wrong projected target")
    for original, current in zip(before["views"], after["views"]):
        for key in ("name", "role", "type", "configuration", "alignment", "dependent_count",
                    "base_same", "source_same", "use_parent_scale", "use_sheet_scale", "scale_ratio"):
            need(current[key] == original[key], f"{original['role']} changed {key}")
        for key, indices in (("position_m", (0,)), ("outline_m", (0, 2)), ("transform", (9,))):
            expected = [v + (dx if i in indices else 0) for i, v in enumerate(original[key])]
            need(near(current[key], expected), f"{original['role']} wrong {key} displacement")


def _copies(source_model, source_drawing, base, drawing_sha):
    originals = tuple(fingerprint(Path(p)) for p in (source_model, source_drawing))
    need([v[-1] for v in originals] == [MODEL, drawing_sha], "unexpected input files")
    root = Path(base) / "v21-follow"
    need(root.is_absolute() and root.parent.resolve(strict=True) == root.parent, "invalid task root")
    root.mkdir()  # Exclusive. Never reuse an earlier stage or overwrite its evidence.
    model, drawing = root / "v21-seed.SLDPRT", root / "v21-front.SLDDRW"
    copies = []
    for src, dst in zip(originals, (model, drawing)):
        with src[0].open("rb") as stream, dst.open("xb") as output:
            shutil.copyfileobj(stream, output)
        copies.append(fingerprint(dst))
        need(copies[-1][-1] == src[-1], "copy differs from input")
    fixed = (*originals, copies[0])

    def unchanged(expected):
        need(all(fingerprint(f[0]) == f for f in fixed) and fingerprint(drawing) == expected,
             "original or stage file changed unexpectedly")

    return model, drawing, copies[1], unchanged


def _zero(value):
    return type(value) is int and value == 0


def _descriptor(doc, path, kind, dirty=False):
    need(Path(doc["path"]) == path and type(doc["type"]) is int and doc["type"] == kind
         and doc["modified"] is dirty and type(doc["update_stamp"]) is int
         and doc["update_stamp"] >= 0, "wrong document, state or stamp")


def _opened(result, path, kind, readonly):
    need(result["ok"] is True and Path(result["path"]) == path and _zero(result["api_errors"])
         and _zero(result["api_warnings"]), f"open failed for {path.name}")
    mode = result["open_mode"]
    need(mode["actual"] == mode["requested"] == "resolved" and mode["matches_request"] is True
         and mode["actual_read_only"] is readonly and mode["view_only"] is False
         and "observation_error" not in mode, "wrong actual open mode")
    if kind == 3:
        need(mode["detailing_mode"] is False and mode["resolved_count"] == 2
             and _zero(mode["unloaded_count"]) and _zero(mode["lightweight_count"]),
             "drawing references not fully resolved")
    doc = result["document"]
    _descriptor(doc, path, kind)
    return doc


def _cad(app, pid, count):
    host.integer(host.read(app, "GetProcessID"), pid, "CAD PID")
    host.integer(host.read(app, "GetDocumentCount"), count, "document count")
    need(host.read(app, "Visible") is False and host.read(app, "RevisionNumber") == "33.5.0",
         "expected an exclusive hidden 33.5.0 host")


def _close_native(app, pid, part, doc, source, drawing, record):
    def close(handle, path, kind):
        result = files.close_active_windows_document(app=app, document=handle, discard=False)
        record(native_close=result)
        need(result["ok"] is True and result["closed"] is True and result["discard"] is False,
             "document did not close cleanly")
        _descriptor(result["document"], path, kind)

    _cad(app, pid, 2)
    host.same(app, host.read(app, "ActiveDoc"), doc)
    close(doc, drawing, 3)
    # Closing a drawing may also release the referenced part. Never dereference a
    # stale part handle in that case, or close a different remaining document.
    remaining = host.read(app, "GetDocumentCount")
    need(type(remaining) is int and remaining in (0, 1), "unexpected remaining documents")
    if remaining:
        _cad(app, pid, 1)
        host.same(app, host.read(app, "ActiveDoc"), part)
        need(_source(part) == source and host.read(part, "IsOpenedReadOnly") is True,
             "remaining part state changed")
        close(part, Path(source["path"]), 1)
    _cad(app, pid, 0)


def run_stage(app, source_model, source_drawing, base, record):
    """Run on the supervisor's owned STA. Only the fresh drawing copy is writable."""
    pid = host.read(app, "GetProcessID")
    need(type(pid) is int and pid > 0, "invalid CAD PID")
    _cad(app, pid, 0)
    model, drawing, initial, unchanged = _copies(source_model, source_drawing, base, DRAWING)
    unchanged(initial)

    def opened(path, kind, readonly):
        result, handle = files.open_windows_document_with_handle(
            str(path), app=app, mode="resolved", read_only=readonly)
        record(native_open=result)
        _opened(result, path, kind, readonly)
        need(handle is not None, "missing native handle")
        return handle

    part = opened(model, 1, True)
    doc = opened(drawing, 3, False)
    source = _source(part)
    need(Path(source["path"]) == model, "wrong private model")
    params = app, doc, part, host.read(doc, "GetCurrentSheet"), source, str(drawing), False

    def observe(stage, dirty, identity, original=None):
        _cad(app, pid, 2)
        stamp = host.context(params, dirty=dirty)
        frame, handles = host.observe(params)
        paths = [host.read(v, "GetReferencedModelName") for v in handles]
        record(observation=stage, frame=frame, source=source, stamp=stamp, dirty=dirty, view_sources=paths)
        need(frame["state"] == "projected" and [Path(p) for p in paths] == [model, model],
             "missing projected view or wrong private reference")
        if original is not None:
            both = [host.same(app, prev, cur) for prev, cur in zip(original, handles)]
            record(identity=stage, front=both[0], top=both[1])
        need(host.context(params, dirty=dirty) == stamp, "stamp changed during observation")
        unchanged(identity)
        return frame, handles, stamp

    before, pair, stamp = observe("before", False, initial)
    x, y = before["views"][0]["position_m"]
    target = [x + DX, y]
    record(intent="front.Position.put", target_m=target, cad_pid=pid)
    again, _, current = observe("confirm", False, initial, pair)
    need(again == before and current == stamp, "baseline or stamp changed before move")
    host.call("front.Position.put", lambda: _put(pair[0], target))
    record(returned="front.Position.put")
    rebuilt = host.read(doc, "EditRebuild3")
    record(rebuilt=rebuilt)
    need(rebuilt is True, "drawing rebuild failed")
    moved, _, stamp = observe("moved", True, initial, pair)
    check_translation(before, moved, DX)

    record(intent="drawing.Save3")
    again, _, current = observe("confirm-moved", True, initial, pair)
    need(again == moved and current == stamp, "drawing or stamp changed before save")
    saved = files.save_active_windows_document(app=app, document=doc)
    record(native_save=saved)
    final = fingerprint(drawing)
    record(saved_sha256=final[-1])
    need(saved["ok"] is True and saved["api_saved"] is True and _zero(saved["save_errors"])
         and _zero(saved["save_warnings"]) and final[-1] != DRAWING, "drawing save failed")
    _descriptor(saved["document"], drawing, 3, dirty=True)
    _descriptor(saved["document_after"], drawing, 3)
    clean, _, final_stamp = observe("saved", False, final, pair)
    need(saved["document"]["update_stamp"] == stamp and saved["document_after"]["update_stamp"] == final_stamp,
         "save stamp mismatch")
    check_translation(moved, clean, 0)
    _close_native(app, pid, part, doc, source, drawing, record)
    unchanged(final)
    result = dict(stage="private-parent-move", cad_pid=pid, native_verified=False, original_sha256=DRAWING,
                  model_path=str(model), drawing_path=str(drawing), model_sha256=MODEL, drawing_sha256=final[-1],
                  before=before, moved=moved, saved=clean)
    record(writer=result)
    return result


def read_stage(client, source_model, source_drawing, base, writer, record):
    """Open a new pair of byte-identical copies via a different SDK-owned host."""
    need(writer["stage"] == "private-parent-move" and writer["native_verified"] is False
         and writer["model_sha256"] == MODEL and writer["original_sha256"] == DRAWING != writer["drawing_sha256"]
         and type(writer["cad_pid"]) is int and writer["cad_pid"] > 0, "missing writer evidence")
    check_translation(writer["before"], writer["moved"], DX)
    check_translation(writer["moved"], writer["saved"], 0)

    def call(method, **kwargs):
        request_id = str(uuid.uuid4())
        record(sdk_intent=method.__name__, request_id=request_id, parameters=kwargs)
        try:
            reply = method(request_id=request_id, **kwargs)
        except ProtocolError as exc:
            record(invalid_sdk=exc.raw)
            raise
        record(sdk=reply.raw)
        need(reply.request_id == request_id and not reply.replayed, "unrelated or replayed SDK result")
        return reply.require_result()

    runtime = call(client.daemon.runtime_status)
    pid = runtime["daemon_sw_pid"]
    need(runtime["daemon_state"] == "ready" and runtime["daemon_sw_owned"] is True
         and runtime["other_sw_running"] is False and runtime["daemon_sw_visible"] is False
         and type(pid) is int and pid > 0 and pid != writer["cad_pid"], "expected independent hidden host")
    docs = client.document
    need(_zero(call(docs.list)["count"]), "reader must start empty")
    model, drawing, final, unchanged = _copies(source_model, source_drawing, base, writer["drawing_sha256"])
    unchanged(final)

    def opened(path, kind):
        result = call(docs.open, path=str(path), read_only=True, mode="resolved")
        return _opened(result, path, kind, True)

    def context(doc):
        lease = call(docs.lease.acquire, document_id=doc["document_id"], ttl_seconds=240)["lease"]
        need(lease["session_id"] == client.session_id and lease["document_id"] == doc["document_id"],
             "wrong lease binding")
        return dict(document_id=doc["document_id"], expected_update_stamp=doc["update_stamp"],
                    lease_id=lease["lease_id"])

    def close(ctx):
        result = call(docs.close, discard=False, **ctx)
        need(result["closed"] is True and result["discard"] is False
             and result["document"]["document_id"] == ctx["document_id"]
             and result["document"]["modified"] is False, "reader close failed")

    part = opened(model, 1)
    doc = opened(drawing, 3)
    ctx = context(doc)
    observed = call(client.drawing.projected_view.inspect, source_document_id=part["document_id"], **ctx)
    validate_operation_result(contract.INSPECT, observed)
    need(observed["read_only"] is True and "snapshot_id" not in observed
         and observed["source_document_id"] == part["document_id"]
         and observed["document"]["document_id"] == doc["document_id"]
         and observed["update_stamp"] == doc["update_stamp"]
         and observed["session_id"] == client.session_id, "unbound reader inspection")
    _descriptor(observed["document"], drawing, 3)
    frame = {k: observed[k] for k in (*CONTEXT, "target_position_m", "views")}
    check_translation(writer["saved"], frame, 0)
    check_translation(writer["before"], frame, DX)
    unchanged(final)
    close(ctx)
    remaining = call(docs.list)["documents"]
    if remaining:
        need(len(remaining) == 1 and remaining[0]["document_id"] == part["document_id"],
             "unexpected remaining SDK document")
        _descriptor(remaining[0], model, 1)
        close(context(remaining[0]))
    need(_zero(call(docs.list)["count"]), "reader not empty")
    unchanged(final)
    result = dict(stage="sdk-projected-readback", cad_pid=pid, native_verified=False,
                  model_sha256=MODEL, drawing_sha256=final[-1], reopened=frame)
    record(reader=result)
    return result
