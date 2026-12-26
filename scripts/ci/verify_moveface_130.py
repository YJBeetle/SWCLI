"""SDK only, supervised fresh writer and independent read-only verification.

Run write then read on copies of all three parts and matching JSON records.
For isolated diagnostics use writeoffset/readoffset, writetranslate/readtranslate
or writerotate/readrotate, always with unused roots and new writer parts.
"""
import hashlib
import json
import math
from pathlib import Path

from swcli.sdk import Client


def need(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(path):
    need(path.is_file() and not path.is_symlink() and path.stat().st_size > 0, "missing input")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(mode, endpoint, base, record):
    kinds = ("offset", "translate", "rotate")
    stages = {stage+suffix: (stage == "write", (suffix,) if suffix else kinds)
              for stage in ("write", "read") for suffix in ("", *kinds)}
    writing, selected = stages[mode]
    client = Client(endpoint=endpoint, timeout_seconds=150)
    doc = client.document

    def call(method, **kw):
        record(begin=method.__qualname__, sdk_input=kw)
        response = method(**kw)
        record(sdk=response.raw)
        need(not response.replayed, "replayed request")
        result = response.require_result()
        need(result.get("ok", True) is True and result.get("session_id", client.session_id) == client.session_id,
             "failed operation or session mismatch")
        return result

    runtime = call(client.daemon.runtime_status)
    need(runtime["daemon_sw_owned"] and not runtime["other_sw_running"] and call(doc.list)["count"] == 0,
         "isolated empty host required")
    for kind in selected:
        path = base/("move-"+kind+".SLDPRT")
        meta = path.with_suffix(".json")
        if writing:
            need(all(not p.exists() and not p.is_symlink() for p in (path, meta)), "output exists")
            part = call(doc.create, type="part")["document"]
            need(not part["path"], "expected a new part")
        else:
            receipt = json.loads(meta.read_text(encoding="utf-8"))
            need(receipt["mode"] == kind and sha(path) == receipt["sha256"], "unverified input")
            record(reader_input=receipt, receipt_sha256=sha(meta))
            opened = call(doc.open, path=str(path), read_only=True, mode="resolved")
            part = opened["document"]
            flags = opened["open_mode"]
            need(opened["api_errors"] == opened["api_warnings"] == 0 and flags["actual"] == "resolved"
                 and flags["actual_read_only"] and flags["view_only"] is False and flags["matches_request"]
                 and not part["modified"] and path.samefile(part["path"]), "reader open mismatch")
        need(part["active"] and part["type"] == 1, "wrong part")
        did = part["document_id"]
        lease = call(doc.lease.acquire, document_id=did, ttl_seconds=420)["lease"]
        need(lease["document_id"] == did and lease["session_id"] == client.session_id, "wrong lease")
        ctx = dict(document_id=did, expected_update_stamp=part["update_stamp"])

        def operate(method, **kw):
            result = call(method, **ctx, lease_id=lease["lease_id"], **kw)
            d = result["document"]
            need(d["document_id"] == did and d["active"] and d["type"] == 1, "binding changed")
            ctx["expected_update_stamp"] = d["update_stamp"]
            return result

        def entities(role):
            response = call(client.entity.list, kind=role, **ctx)
            rows = response["entities"]
            need(len(rows) == (6 if role == "face" else 12) and response["observation"]["unchanged"]
                 and response["document"]["document_id"] == did
                 and response["document"]["update_stamp"] == ctx["expected_update_stamp"], "incomplete discovery")
            return rows

        def check(reply, amount):
            expected = (40*30*30*math.tan(math.radians(amount))/2 if kind == "rotate" else 40*30*amount)
            need(reply["face_count"] == 6 and reply["identity_verified"] and reply["selection_released"]
                 and abs(abs(reply["volume_mm3"]-12000)-expected) < 1e-4
                 and abs(reply["measured_amount"]-amount) < 1e-5, "box geometry mismatch")

        first, final = (3., 5.) if kind == "rotate" else (1., 2.)
        options = dict(move_type=kind, reverse=False)
        if writing:
            sketch = operate(client.sketch.rectangle, plane="front", width_mm=40, height_mm=30)
            operate(client.feature.extrude, sketch_id=sketch["sketch"]["sketch_id"], depth_mm=10)
            face, = [f["entity_id"] for f in entities("face") if f["surface_kind"] == "plane"
                     and math.dist(f["surface_geometry"]["plane"]["outward_normal"], (0,0,1)) < 1e-8]
            ids = dict(face_id=face)
            if kind != "offset":
                end = (20,15,0) if kind == "translate" else (-20,15,10)
                def matches(edge):
                    row = edge["parameter_data"]
                    a, b = row["start_point_mm"], row["end_point_mm"]
                    return any(math.dist(x,(20,15,10)) < 1e-6 and math.dist(y,end) < 1e-6
                               for x, y in ((a,b),(b,a)))
                ids["direction_id"], = [e["entity_id"] for e in entities("edge") if e["curve_kind"] == "line" and matches(e)]
            made = operate(client.feature.move_face, **options, amount=first, **ids)
            check(made, first)
            edited = operate(client.feature.set_move_face, **options, references=made["references"],
                             expected_amount=first, amount=final)
            check(edited, final)
            need(edited["feature_name"] == made["feature_name"] and edited["references"] == made["references"]
                 and (edited["volume_mm3"]-12000)*(made["volume_mm3"]-12000) > 0
                 and not path.exists() and not path.is_symlink(), "move identity or side changed")
            saved = operate(doc.save_as, output=str(path))
            need(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                 and not saved["document"]["modified"] and Path(saved["document"]["path"]) == path, "save failed")
            receipt = dict(mode=kind, references=made["references"], sha256=sha(path),
                           feature_name=made["feature_name"], volume=edited["volume_mm3"])
        else:
            verified = operate(client.feature.verify_move_face, **options, amount=final, references=receipt["references"])
            check(verified, final)
            need(not verified["document"]["modified"] and verified["feature_name"] == receipt["feature_name"]
                 and abs(verified["volume_mm3"]-receipt["volume"]) < 1e-5, "reopen mismatch")
        need(sha(path) == receipt["sha256"] and call(doc.close, **ctx, lease_id=lease["lease_id"], discard=False)["closed"]
             and call(doc.list)["count"] == 0 and sha(path) == receipt["sha256"], "close or hash drift")
        if writing:
            with meta.open("x", encoding="utf-8") as stream:
                json.dump(receipt, stream, ensure_ascii=False)
        record(move_verified=kind, sha256=receipt["sha256"], receipt_sha256=sha(meta))
