"""Paired SDK runs against an isolated daemon. Never open an existing user part."""

import hashlib
import math
from pathlib import Path

from swcli.sdk import Client


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size, "invalid fixture")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(mode, endpoint, base, record):
    require(mode in ("write", "read"), "expected write or read")
    path = base / "lifecycle.SLDPRT"
    c = Client(endpoint=endpoint, timeout_seconds=150)
    doc = c.document

    def call(method, *, refusal=None, **kw):
        record(begin=method.__qualname__, sdk_input=kw)
        response = method(**kw)
        record(sdk=response.raw)
        require(not response.replayed, "unexpected replay")
        if refusal == "not registered":
            require(not response.ok and response.raw["error"]["code"] == "FeatureNotFound"
                    and refusal in response.raw["error"]["message"] and "result" not in response.raw,
                    "expected stale ID rejection before dispatch")
            return
        if refusal:
            result = response.raw["result"]
            require(not response.ok and not result["ok"] and not any(result["mutation"].values())
                    and result["document"]["document_id"] == kw["document_id"]
                    and result["document"]["update_stamp"] == kw["expected_update_stamp"]
                    and result["session_id"] == c.session_id and not result["cleanup_errors"]
                    and refusal in result["error"]["message"], "unexpected lifecycle refusal")
            return result
        result = response.require_result()
        require(result.get("ok", True) and result.get("session_id", c.session_id) == c.session_id, "wrong session")
        return result

    status = call(c.daemon.runtime_status)
    require(status["daemon_sw_owned"] and status["daemon_sw_pid"] > 0 and status["other_sw_running"] is False
            and call(doc.list)["count"] == 0, "isolated host required")
    if mode == "write":
        require(not path.exists() and not path.is_symlink(), "output exists")
        part = call(doc.create, type="part")["document"]
        require(not part["path"], "expected untitled part")
    else:
        original = digest(path)
        opened = call(doc.open, path=str(path), read_only=True, mode="resolved")
        part, flags = opened["document"], opened["open_mode"]
        require(not part["modified"] and path.samefile(part["path"]) and flags["actual"] == "resolved"
                and flags["actual_read_only"] and not flags["view_only"]
                and opened["api_errors"] == opened["api_warnings"] == 0, "wrong read-only fixture")
    did = part["document_id"]
    require(part["active"] and part["type"] == 1, "active part required")
    ctx = dict(document_id=did, expected_update_stamp=part["update_stamp"])
    lease = call(doc.lease.acquire, document_id=did, ttl_seconds=420)["lease"]
    require(lease["session_id"] == c.session_id and lease["document_id"] == did, "lease mismatch")

    def write(method, **kw):
        result = call(method, **ctx, lease_id=lease["lease_id"], **kw)
        state = result["document"]
        require(state["document_id"] == did and state["active"] and state["type"] == 1, "wrong target")
        ctx["expected_update_stamp"] = state["update_stamp"]
        return result

    def measure(expected):
        metrics = call(doc.measure, **ctx)["metrics"]
        require(metrics["solid_body_count"] == 1 and abs(metrics["volume_mm3"] - expected) < 1e-5,
                "volume or body count drift")

    def feature(**flags):
        result = call(c.feature.list, **ctx, **flags)
        require(result["observation"]["unchanged"] and result["count"] == 1, "wrong feature inventory")
        row, = result["features"]
        return dict(feature_id=row["feature_id"], expected_name=row["name"], expected_type=row["native_type"])

    if mode == "write":
        rectangle = write(c.sketch.rectangle, plane="front", width_mm=40, height_mm=30)
        write(c.feature.extrude, sketch_id=rectangle["sketch"]["sketch_id"], depth_mm=10)
        edges = call(c.entity.list, kind="edge", **ctx)["entities"]
        require(len(edges) == 12, "unexpected stock")

        def corner(edge):
            points = edge["parameter_data"]
            a, b = sorted((points["start_point_mm"], points["end_point_mm"]), key=lambda p: p[2])
            return math.dist(a, [20, 15, 0]) < 1e-6 and math.dist(b, [20, 15, 10]) < 1e-6

        edge, = [item for item in edges if item["curve_kind"] == "line" and corner(item)]
        made = write(c.feature.fillet, entity_id=edge["entity_id"], radius_mm=2)
        require(made["verification"]["passed"] and made["rebuilt"], "fillet creation failed")
        rounded = 12000 - (1 - math.pi / 4) * 40
        measure(rounded)
        fillet = feature(fillets=True)
        require(fillet["feature_id"] == made["feature"]["feature_id"], "wrong fillet")
        denied = write(c.feature.lifecycle, **feature(), change="suppress", refusal="dependent features")
        require(fillet["expected_name"] in denied["dependent_names"], "missing dependent")
        used = set()
        for change, expected, volume in (("suppress", "suppressed", 12000), ("unsuppress", "active", rounded),
                                         ("delete", "deleted", 12000)):
            require(fillet["feature_id"] not in used, "retired ID reused")
            used.add(fillet["feature_id"])
            result = write(c.feature.lifecycle, **fillet, change=change,
                           **({"confirm_delete": True} if change == "delete" else {}))
            require(result["after_state"] == expected and all(result["mutation"].values())
                    and not result["cleanup_errors"], "wrong feature transition")
            measure(volume)
            if change != "delete":
                opposite = "unsuppress" if change == "suppress" else "suppress"
                call(c.feature.lifecycle, **ctx, lease_id=lease["lease_id"], **fillet,
                     change=opposite, refusal="not registered")
                fillet = feature(fillets=True)
        saved = write(doc.save_as, output=str(path))
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not saved["document"]["modified"] and Path(saved["document"]["path"]) == path, "bad save")
        original = digest(path)

    require(call(c.feature.list, fillets=True, **ctx)["count"] == 0 and
            feature()["expected_type"] in ("Boss", "Extrusion", "BaseBody"), "wrong final tree")
    measure(12000)
    require(call(doc.close, **ctx, lease_id=lease["lease_id"], discard=False)["closed"]
            and call(doc.list)["count"] == 0 and digest(path) == original, "close or hash mismatch")
    record(proof=True, mode=mode, sha=original, pid=status["daemon_sw_pid"])
