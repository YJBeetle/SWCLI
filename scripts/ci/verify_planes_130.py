"""Exercise a signed plane edit and bisector on a new part, then reopen its copy."""
from hashlib import sha256
import json
import math
from pathlib import Path

from swcli.sdk import Client


def require(value, message):
    if not value:
        raise ValueError(message)


def run(mode, endpoint, base, record):
    path, receipt = base / "planes.SLDPRT", base / "planes.json"
    require(mode in ("write", "read") and base.is_absolute(), "invalid stage")
    client = Client(endpoint=endpoint, timeout_seconds=120)
    doc, plane = client.document, client.plane

    def call(method, *, refusal=None, **values):
        record(begin=method.__qualname__, inputs=values)
        try:
            response = method(**values)
        except ValueError as exc:
            record(raw_failure=getattr(exc, 'raw', None))
            raise
        record(sdk=response.raw)
        require(not response.replayed, "unexpected replay")
        if refusal:
            result = response.raw["result"]
            require(not response.ok and not result["ok"] and refusal in result["error"]["message"]
                    and not any(result["mutation"].values()) and not result["cleanup_errors"],
                    "wrong rejection or mutation")
            return result
        return response.require_result()

    status = call(client.daemon.runtime_status)
    require(status["daemon_sw_owned"] and not status["other_sw_running"] and call(doc.list)["count"] == 0,
            "expected an isolated empty SOLIDWORKS instance")
    if mode == "write":
        require(not any(p.exists() or p.is_symlink() for p in (path, receipt)), "fresh path required")
        part = call(doc.create, type="part")["document"]
        require(not part["path"], "expected an untitled part")
    else:
        saved = json.loads(receipt.read_text(encoding="utf8"))
        require(sha256(path.read_bytes()).hexdigest() == saved["sha256"], "source SHA differs")
        opened = call(doc.open, path=str(path), mode="resolved", read_only=True)
        part, flags = opened["document"], opened["open_mode"]
        require(not part["modified"] and path.samefile(part["path"]) and flags["actual"] == "resolved"
                and flags["actual_read_only"] and not flags["view_only"]
                and opened["api_errors"] == opened["api_warnings"] == 0, "wrong reopen")
    did = part["document_id"]
    require(part["active"] and part["type"] == 1, "active part required")
    ctx = dict(document_id=did, expected_update_stamp=part["update_stamp"])
    lease = call(doc.lease.acquire, document_id=did, ttl_seconds=360)["lease"]
    require(lease["document_id"] == did and lease["session_id"] == client.session_id, "lease differs")

    def write(method, **kwargs):
        result = call(method, lease_id=lease["lease_id"], **ctx, **kwargs)
        current = result["document"]
        require(current["document_id"] == did and current["active"] and current["type"] == 1, "target changed")
        ctx["expected_update_stamp"] = current["update_stamp"]
        return result

    def listing():
        result = call(plane.list, **ctx, lease_id=lease["lease_id"])
        require(result["read_only"] is (mode == "read") and not any(result["mutation"].values())
                and result["update_stamp"] == ctx["expected_update_stamp"], "unsafe datum list")
        return result["planes"]

    if mode == "write":
        rows = listing()
        require(len(rows) == 3, "unexpected template")
        ids = {r["primary"]: r["feature_id"] for r in rows}
        right = ids["right"]
        write(plane.create, base_id=right, second_id=ids["front"], refusal="parallel")
        first = write(plane.create, base_id=right, signed_offset_mm=-17)
        handle = first["plane"]["feature_id"]
        require(first["constraints"] == [264, 0, 0] and abs(first["signed_offset_mm"] + 17) < 1e-6,
                "wrong flipped offset")
        edit = dict(feature_id=handle, base_id=right, signed_offset_mm=23)
        write(plane.set_offset, **edit, expected_offset_mm=-19, refusal="stale expected plane offset")
        changed = write(plane.set_offset, **edit, expected_offset_mm=-17)
        require(changed["constraints"] == [8, 0, 0] and changed["plane"]["feature_id"] == handle
                and abs(changed["signed_offset_mm"] - 23) < 1e-6, "offset edit differs")
        middle = write(plane.create, base_id=right, second_id=handle)
        require(middle["constraints"] == [128, 128, 0] and abs(middle["signed_offset_mm"]-11.5) < 1e-6,
                "wrong mid-plane")
        write(plane.set_offset, feature_id=handle, base_id=right, expected_offset_mm=23, signed_offset_mm=25,
              refusal="downstream features")
        output = write(doc.save_as, output=str(path))
        require(output["api_saved"] and output["save_errors"] == output["save_warnings"] == 0
                and not output["document"]["modified"] and path.samefile(output["document"]["path"]), "save failed")

    rows = listing()
    observed = sorted([row for row in rows if row["primary"] == "custom"], key=lambda r: r["plane_to_model"][9])
    require(len(rows) == 5 and len(observed) == 2, "wrong saved plane count")
    for row, expected in zip(observed, (0.0115, 0.023)):
        m = row["plane_to_model"]
        require(math.dist(m[6:9], (1, 0, 0)) < 1e-9 and math.dist(m[9:12], (expected, 0, 0)) < 1e-9,
                "wrong datum frame")
    proof = dict(sha256=sha256(path.read_bytes()).hexdigest(),
                 planes=[dict(name=r["name"], frame=r["plane_to_model"]) for r in observed])
    if mode == "write":
        with receipt.open("x", encoding="utf8") as f:
            json.dump(proof, f, allow_nan=False)
    else:
        require(proof == saved, "saved datum frames or file bytes changed")
    require(call(doc.close, **ctx, lease_id=lease["lease_id"], discard=False)["closed"]
            and call(doc.list)["count"] == 0 and sha256(path.read_bytes()).hexdigest() == proof["sha256"],
            "document or disk drift")
    record(verified=proof, pid=status["daemon_sw_pid"], mode=mode)
