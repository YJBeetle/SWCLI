"""Public SDK only. Use independent supervised writer and read-only reader hosts."""

from hashlib import sha256
import json
import time
from pathlib import Path
from uuid import uuid4

from swcli.sdk import Client, ProtocolError


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1, "invalid fixture")
    return sha256(path.read_bytes()).hexdigest()


def run(mode, endpoint, base, record):
    require(mode in ("write", "read", "baseline") and base.is_absolute(), "invalid phase or path")
    reader = mode != "write"
    source, work = base / "tabs.reorder.SLDDRW", base / "tabs.reorder.copy.SLDDRW"
    manifest = base / "tabs.json"
    if mode == "read":
        expected = json.loads(manifest.read_text(encoding="utf-8"))
        require(digest(work) == expected["sha256"], "input differs from saved copy")
    else:
        require(not manifest.exists() and not manifest.is_symlink(), "occupied receipt path")
        original = digest(source)
        with work.open("xb") as stream:
            stream.write(source.read_bytes())
        require(original == digest(work) == digest(source), "fixture copy mismatch")
    before = digest(work)
    session = "tabs-" + uuid4().hex
    client = Client(endpoint=endpoint, session_id=session)

    def call(op, method, **args):
        rid = uuid4().hex
        record(stage="request", operation=op, request_id=rid, session_id=session, arguments=args)
        try:
            response = method(request_id=rid, **args)
        except ProtocolError as error:
            record(stage="protocol-error", operation=op, response=error.raw)
            raise
        raw = dict(response.raw)
        record(stage="response", operation=op, response=raw)
        require(raw["request_id"] == rid and raw["success"] is True and not response.replayed, "SDK refusal or mismatched request")
        result = response.require_result()
        require(result["ok"] is True and result["action"] == op, "unexpected operation receipt")
        return result

    require(call("document.list", client.document.list)["documents"] == [], "host already occupied")
    opened = call("document.open", client.document.open, path=str(work), mode="resolved", read_only=reader)
    doc, state = opened["document"], opened["open_mode"]
    require(opened["api_errors"] == opened["api_warnings"] == 0 and state["actual"] == "unknown"
            and state["actual_read_only"] is reader and state["view_only"] is state["detailing_mode"] is False
            and state["lightweight_count"] == state["resolved_count"] == state["unloaded_count"] == 0
            and not state.get("observation_error") and doc["type"] == 3 and doc["active"] is doc["current"] is True
            and Path(doc["path"]).samefile(work) and digest(work) == before, "unexpected blank drawing open")
    ctx = dict(document_id=doc["document_id"], expected_update_stamp=doc["update_stamp"])
    sheet = client.drawing.sheet

    def inspect():
        frame = call("drawing.sheet.edit-inspect", sheet.edit_inspect, **ctx,
                     **({"allow_modified_read_only": True} if reader else {}))
        require(frame["read_only"] is reader and frame["document"]["modified"] is doc["modified"]
                and work.samefile(frame["document"]["path"]), "observation drift")
        return frame

    observed = inspect()
    rows, active = observed["sheets"], observed["current_sheet_id"]
    if mode != "read":
        names = [row["name"] for row in rows]
        record(stage="source-inventory", mode=mode, sha256=before, sheets=rows,
               current_sheet_id=active, modified=doc["modified"])
        require((len(rows) == 3 and rows[1]["id"] == active and names[1:] == ["中间-2", "Review-3"])
                or (len(rows) == 2 and rows[0]["id"] == active and names[1:] == ["Sheet2"]), "unexpected fixture")
    if mode == "baseline":
        # This is a control. No reordering, saving or claim of persistence.
        expected = dict(sha256=original, sheets=rows, current_sheet_id=active)
        observed = inspect()
    if not reader:
        require(doc["modified"] is False, "source already modified")
        lease = call("document.lease.acquire", client.document.lease.acquire,
                     document_id=ctx["document_id"], ttl_seconds=120)["lease"]["lease_id"]
        args = dict(ctx, expected_sheets=rows, expected_current_sheet_id=active, lease_id=lease)
        order = [row["id"] for row in rows]
        same = call("drawing.sheet.reorder", sheet.reorder, **args, order=order)
        require(same["changed"] is False and not any(same["mutation"].values()), "no-op mutated")
        result = call("drawing.sheet.reorder", sheet.reorder, **args, order=order[::-1],
                      source_sha256=original, rebuild_sheets=True)
        require(result["changed"] is result["api_reordered"] is True and result["mutation"] == dict(attempted=True, may_have_changed=True)
                and result["scope"] == "blank-sheet-reorder-copy-v1" and result["source_sha256"] == original
                and result["rebuilt_sheet_ids"] == [sid for sid in reversed(order) if sid != active] + [active]
                and result["previous_sheets"] == rows and result["sheets"] == rows[::-1]
                and result["current_sheet_id"] == active and result["document"]["modified"] is True
                and result["persistence_verified"] is False and result["native_write_available"] is True
                and work.samefile(result["document"]["path"]) and digest(work) == digest(source) == original,
                "invalid in-memory reorder")
        ctx["expected_update_stamp"] = result["update_stamp"]
        saved = call("document.save", client.document.save, lease_id=lease, **ctx)
        after = saved["document_after"]
        require(saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
                and saved["document"]["document_id"] == ctx["document_id"]
                and saved["document"]["modified"] is True and work.samefile(saved["document"]["path"])
                and after["modified"] is False and after["type"] == 3
                and work.samefile(after["path"]) and digest(work) != original and digest(source) == original,
                "save not confirmed")
        ctx["expected_update_stamp"] = after["update_stamp"]
        expected = dict(sha256=digest(work), sheets=rows[::-1], current_sheet_id=active)
        observed = inspect()
    rows, wanted = observed["sheets"], expected["sheets"]
    checks = dict(name_order=[r["name"] for r in rows] == [r["name"] for r in wanted],
                  id_order=[r["id"] for r in rows] == [r["id"] for r in wanted],
                  active_id=observed["current_sheet_id"] == expected["current_sheet_id"],
                  clean=observed["document"]["modified"] is False, sha256=digest(work) == expected["sha256"])
    record(stage={"baseline": "baseline", "read": "reopened", "write": "saved"}[mode],
           checks=checks, expected=expected, modified=observed["document"]["modified"])
    require(all(checks.values()), "page or file mismatch, or drawing modified on open")
    closed = call("document.close", client.document.close, **ctx, **({} if reader else {"lease_id": lease}))
    require(closed["closed"] is True and call("document.list", client.document.list)["documents"] == []
            and digest(work) == expected["sha256"], "close or final hash mismatch")
    # Give the owned application time to finish deferred drawing teardown.
    # The supervisor still records the process exit code independently.
    time.sleep(2)
    require(call("document.list", client.document.list)["documents"] == []
            and digest(work) == expected["sha256"], "catalogue or bytes changed during quiet period")
    if mode == "baseline":
        require(digest(source) == original, "baseline source changed")
    if not reader:
        require(digest(source) == original, "source changed")
        with manifest.open("x", encoding="utf-8") as stream:
            json.dump(expected, stream, ensure_ascii=False)
    record(stage="closed", mode=mode, sha256=expected["sha256"])
