"""Public SDK only. Run write then read in separate empty hosts with the saved part."""
import hashlib
import math
from pathlib import Path

from swcli.sdk import Client


def require(test, message):
    if not test:
        raise RuntimeError(message)


def inspect_geometry(snapshot):
    """Independent of segment enumeration order and native arc representation."""
    rows = snapshot["segments"]
    require(snapshot["segment_references"] and snapshot["geometry_complete"]
            and not snapshot["editing"] and snapshot["segment_count"] == len(rows) == 3
            and snapshot["profile_segment_count"] == 2, "expected 3 segments including one construction")
    line, = [r for r in rows if r["type_code"] == 0]
    arc, = [r for r in rows if r.get("rotation")]
    circle, = [r for r in rows if r["geometry"].get("complete_circle")]

    def at(row, role, x, y):
        p = row["geometry"][role + "_mm"]
        return math.dist((x, y, 0), [p[k] for k in "xyz"]) <= 1e-6

    require(not circle["construction"] and at(circle, "center", -10, -5)
            and abs(circle["geometry"]["radius_mm"] - 2.5) <= 1e-6, "original circle changed")
    require(line["construction"] and at(line, "start", -3, 2) and at(line, "end", 5, 7)
            and abs(line["length_mm"] - math.sqrt(89)) <= 1e-6, "construction line changed")
    first, last = ("start", "end") if arc["rotation"] == 1 else ("end", "start")
    require(not arc["construction"] and at(arc, "center", 12, 3)
            and at(arc, first, 15, 3) and at(arc, last, 12, 6)
            and abs(arc["geometry"]["radius_mm"] - 3) <= 1e-6
            and abs(arc["length_mm"] - 1.5 * math.pi) <= 1e-6, "arc trim changed")


def run(mode, endpoint, base, record):
    path = base / "sketchedit.SLDPRT"
    reader = mode == "read"
    require(mode in ("write", "read") and path.exists() == reader, "unexpected input")

    def digest():
        return hashlib.sha256(path.read_bytes()).hexdigest()

    client = Client(endpoint=endpoint)
    doc, sketch = client.document, client.sketch
    seq = 0

    def call(method, *, stale=False, **params):
        nonlocal seq
        seq += 1
        params["request_id"] = f"sketchedit-{mode}-{seq}"
        record(method=method.__name__, sdk_input=params)
        try:
            response = method(**params)
        except Exception as exc:
            record(sdk_error=str(exc), raw=getattr(exc, "raw", None),
                   outcome_unknown=getattr(exc, "outcome_unknown", None))
            raise
        record(sdk=response.raw)
        require(not response.replayed and response.raw["request_id"] == params["request_id"], "request mismatch")
        if stale:
            require(not response.success and response.error and response.error.code == "SketchElementStale",
                    "old ID was not rejected")
            return
        return response.require_result()

    require(call(doc.list)["count"] == 0, "empty host required")
    lease = {}
    if reader:
        sha = digest()
        opened = call(doc.open, path=str(path), read_only=True, mode="resolved", configuration="")
        desc, state = opened["document"], opened["open_mode"]
        require(state["actual_read_only"] and not state["view_only"] and state["actual"] == "resolved"
                and not desc["modified"] and Path(desc["path"]) == path, "read-only part required")
    else:
        desc = call(doc.create, type="part")["document"]
    require(desc["type"] == 1 and desc["active"], "wrong part")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])

    def observe(method, **params):
        res = call(method, **ctx, **params)
        state = res["document"]
        require(state["document_id"] == ctx["document_id"] and state["active"]
                and state["update_stamp"] == ctx["expected_update_stamp"] and state["modified"] == desc["modified"],
                "observation changed document")
        return res

    if not reader:
        held = call(doc.lease.acquire, document_id=ctx["document_id"], ttl_seconds=240)["lease"]
        require(held["session_id"] == client.session_id and held["document_id"] == ctx["document_id"],
                "wrong lease")
        lease.update(lease_id=held["lease_id"])
        created = call(sketch.circle, plane="front", radius_mm=2.5, center_x_mm=-10., center_y_mm=-5.,
                       **ctx, **lease)
        desc = created["document"]
        require(desc["modified"] and desc["document_id"] == ctx["document_id"] and not created["editing"]
                and not created.get("warnings"), "unexpected creation result")
        ctx.update(expected_update_stamp=desc["update_stamp"])
        sid = created["sketch"]["sketch_id"]
        original, = observe(sketch.inspect, sketch_id=sid, segment_references=True)["segments"]
        old = original["references"]["segment"]

        def edit(action, **params):
            result = call(sketch.edit_segment, sketch_id=sid, mode=action, **params, **ctx, **lease)
            require(result["rebuilt"] and result["write_returned"] and not result["cleanup_errors"],
                    "unconfirmed edit")
            ctx.update(expected_update_stamp=result["final_update_stamp"])
            return result.get("new_segment_id")

        line = edit("add-line", start_mm=[-3., 2.], end_mm=[5., 7.], construction=True)
        call(sketch.inspect, sketch_id=sid, segment_references=True, element_id=old, stale=True, **ctx)
        line = edit("set-construction", segment_id=line, construction=False)
        edit("set-construction", segment_id=line, construction=True)
        edit("add-arc", center_mm=[12., 3.], start_mm=[15., 3.], end_mm=[12., 6.], rotation=1)
        temporary = edit("add-circle", center_mm=[8., -6.], radius_mm=1.5)
        edit("delete", segment_id=temporary)
        inspect_geometry(observe(sketch.inspect, sketch_id=sid, segment_references=True))
        require(not path.exists(), "output already exists")
        saved = call(doc.save_as, output=str(path), **ctx, **lease)
        desc = saved["document"]
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and desc["document_id"] == ctx["document_id"] and not desc["modified"]
                and Path(desc["path"]) == path and path.stat().st_size > 0, "save failed")
        ctx.update(expected_update_stamp=desc["update_stamp"])
        sha = digest()
        record(saved_sha256=sha)
    item, = observe(sketch.list)["sketches"]
    require(not item["absorbed"] and item["type"] == "ProfileFeature" and item["constraint_status"] in (2, 3),
            "unhealthy sketch")
    inspect_geometry(observe(sketch.inspect, sketch_id=item["sketch_id"], segment_references=True))
    require(call(doc.close, **ctx, **lease)["closed"] and call(doc.list)["count"] == 0 and digest() == sha,
            "final state changed")
    record(verified_sha256=sha, mode=mode)
    return sha
