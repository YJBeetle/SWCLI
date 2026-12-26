"""SDK guided-loft write and independent read on copies. One owned host per run."""
import hashlib
import math
from pathlib import Path

from swcli.guided_loft import require
from swcli.sdk import Client


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_volume(kind, items):
    require(len(items) == (2 if kind == "cut" else 1), "wrong body count")
    if kind == "cut":
        control, = [row for row in items if abs(row["centroid_mm"]["x"]-30.) < 1e-6]
        require(abs(control["volume_mm3"]-60*math.pi) < 1e-5
                and abs(control["surface_area_mm2"]-68*math.pi) < 1e-5, "control changed")
        target, = [row for row in items if row is not control]
        delta = 750*math.pi - target["volume_mm3"]
    else:
        target, = items
        delta = target["volume_mm3"]
    # Constant 1.4 x .9 sections, displaced together along X. Detect missing,
    # split or grossly distorted lofts independently of the creation receipt.
    require(abs(delta - 1.4*.9*30) < .2, "loft volume outside fixture envelope")
    return target["volume_mm3"]


def target_index(snapshot):
    require(len(snapshot["bodies"]) == 2, "expected two bodies")
    roles = []
    for body in snapshot["bodies"]:
        circles = [e["curve_geometry"]["circle"] for e in body["edges"] if e["curve_kind"] == "circle"]
        require(len(circles) == 2, "expected two ends")
        role, = [i for i, (x, radius) in enumerate(((0., 5.), (30., 2.))) if all(
            abs(c["center_mm"][0]-x) < 1e-6 and abs(c["radius_mm"]-radius) < 1e-6 for c in circles)]
        roles.append(role)
    require(sorted(roles) == [0, 1], "ambiguous target")
    return roles.index(0)


def run(mode, endpoint, base, record):
    require(mode in ("writecut", "writeboss", "readcut", "readboss"), "unknown mode")
    reader = mode.startswith("read")
    kind = mode[4:] if reader else mode[5:]
    path = Path(base)/(kind+".SLDPRT")
    require(path.is_absolute() and path.is_file() and not path.is_symlink(), "expected isolated copy")
    key = digest(path)
    record(mode=mode, initial_sha256=key)
    client = Client(endpoint=endpoint, timeout_seconds=180)
    doc, seen = client.document, set()

    def receive(response):
        record(sdk=response.raw)
        require(not response.replayed and response.request_id not in seen, "duplicate response")
        seen.add(response.request_id)
        return response.require_result()

    require(receive(doc.list())["count"] == 0, "empty host required")
    opened = receive(doc.open(path=str(path), mode="resolved", read_only=reader))
    desc, actual = opened["document"], opened["open_mode"]
    require(actual["actual_read_only"] is reader and not actual["view_only"] and actual["actual"] == "resolved"
            and Path(desc["path"]) == path and desc["active"] and desc["type"] == 1
            and not desc["modified"], "wrong copy state")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])
    write = {}

    def inspect():
        result = receive(doc.diagnose(parametric=True, **ctx))
        require(result["diagnostics"]["healthy"] and not result["diagnostics"]["truncated"]
                and result["needs_rebuild"] == 0 and result["parametric"]["scope"] == "tree_end",
                "unhealthy tree")
        return result["parametric"]

    receipt = None
    if not reader:
        lease = receive(doc.lease.acquire(document_id=ctx["document_id"], ttl_seconds=240))
        write["lease_id"] = lease["lease"]["lease_id"]
        frame = inspect()
        profiles = [f["name"] for f in frame["features"] if f["kind"] == "ProfileFeature"]
        guides = [f["name"] for f in frame["features"] if f["kind"] == "3DProfileFeature"]
        require(len(profiles) == (5 if kind == "cut" else 3) and len(guides) == 2, "wrong source features")
        plan = dict(kind=kind, configuration=frame["configuration"], profiles=profiles[-3:], guides=guides)
        if kind == "cut":
            snapshot = receive(client.entity.reference_snapshot(**ctx))
            plan.update(target_reference=snapshot["reference"], target_body_index=target_index(snapshot))
        record(operation="feature.guided-loft", parameters=plan, context=ctx)
        receipt = receive(client.feature.guided_loft(**plan, **ctx, **write))
        require(receipt["released"] and receipt["definition_verified"] and not receipt["cleanup_errors"]
                and receipt["controls_verified"] == int(kind == "cut"), "incomplete definition proof")
        if kind == "cut":
            proof = receipt["target_identity"]
            require([item["phase"] for item in proof] == ["rebuilt", "released"] and all(
                item["cut_faces"] > 0 and item["control_faces"] == [3] and item["control_edges"] == [2] and
                sorted(item["order"]) == [0, 1] for item in proof), "incomplete control identity")
        ctx["expected_update_stamp"] = receipt["stamp_after"]
    frame = inspect()
    feature, = [f for f in frame["features"] if f["kind"] == ("BlendCut" if kind == "cut" else "Blend")]
    require(not feature["rolled_back"] and not feature["suppressed"], "inactive loft")
    measured = receive(doc.measure(**ctx))
    volume = check_volume(kind, measured["bodies"])
    require(digest(path) == key, "copy changed unexpectedly")
    if not reader:
        require(receipt["feature_name"] == feature["name"] and abs(receipt["volume_after_mm3"]-volume) < 1e-5,
                "feature or volume differs")
        saved = receive(doc.save(**ctx, **write))
        final = saved["document_after"]
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and Path(final["path"]) == path and not final["modified"], "save failed")
        ctx["expected_update_stamp"] = final["update_stamp"]
        require(digest(path) != key, "file did not change")
        key = digest(path)
    else:
        require(not measured["document"]["modified"], "read modified document")
    require(receive(doc.close(**ctx, **write))["closed"] and receive(doc.list())["count"] == 0, "close")
    require(digest(path) == key, "file drift")
    record(sha256=key, verified_volume_mm3=volume, reader=reader)
    return key
