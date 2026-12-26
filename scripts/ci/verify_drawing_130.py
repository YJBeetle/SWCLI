"""Isolated SDK seed, preflight, and unsaved dimensions on initial/moved drawings."""
import hashlib
import json
import math
from pathlib import Path
from uuid import uuid4

from swcli.sdk import Client


def require(flag, message):
    if not flag:
        raise RuntimeError(message)


def digest(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1, "ordinary isolated file required")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def edge_id(rows, z):
    matches = []
    for row in rows:
        data = row["parameter_data"]
        a, b = sorted([data["start_point_mm"], data["end_point_mm"]])
        if math.dist(a, [-9., -4., z]) < 1e-6 and math.dist(b, [9., -4., z]) < 1e-6:
            matches.append(row["entity_id"])
    require(len(matches) == 1, "unique model edge required")
    return matches[0]


def run(mode, endpoint, base, record):
    require(mode in ("seed", "initial", "moved", "read"), "unknown drawing stage")
    session = "drawing130-" + uuid4().hex[:10]
    client = Client(endpoint=endpoint, session_id=session)
    doc = client.document

    def call(method, *, occluded=False, **kwargs):
        kwargs["request_id"] = uuid4().hex
        record(session=session, method=method.__qualname__, sdk_input=kwargs)
        reply = method(**kwargs)
        record(sdk=reply.raw)
        require(not reply.replayed, "unexpected replay")
        if occluded:
            result = reply.raw["result"]
            require(not reply.ok and not any(result["mutation"].values())
                    and result["error"]["message"] in ("target has no unique visible edge", "target has no corresponding view edge"),
                    "hidden edge did not receive an identity/visibility refusal")
            return
        return reply.require_result()

    def context(d):
        return dict(document_id=d["document_id"], expected_update_stamp=d["update_stamp"])

    def leased(d):
        lease = call(doc.lease.acquire, document_id=d["document_id"], ttl_seconds=300)
        return dict(context(d), lease_id=lease["lease"]["lease_id"])

    def opened(path, readonly):
        result = call(doc.open, path=str(path), mode="resolved", read_only=readonly)
        d = result["document"]
        require(result["open_mode"]["actual"] == "resolved"
                and result["open_mode"]["actual_read_only"] is readonly and not d["modified"]
                and Path(d["path"]).resolve() == path.resolve(), "open mismatch")
        return d

    require(not call(doc.list)["count"], "fresh SDK host required")
    part = base/"anchor130.SLDPRT"
    if mode == "seed":
        require(not part.exists(), "new seed required")
        ctx = leased(call(doc.create, type="part")["document"])
        sketch = call(client.sketch.rectangle, **ctx, plane="front", width_mm=18., height_mm=8.,
                      center_x_mm=0., center_y_mm=0.)
        ctx.update(context(sketch["document"]))
        boss = call(client.feature.extrude, **ctx, sketch_id=sketch["sketch"]["sketch_id"], depth_mm=4., merge=True)
        ctx.update(context(boss["document"]))
        saved = call(doc.save_as, **ctx, output=str(part))
        require(saved["api_saved"] and not saved["save_errors"] and not saved["save_warnings"]
                and not saved["document"]["modified"], "seed not clean")
        ctx.update(context(saved["document"]))
        sha = digest(part)
        require(call(doc.close, **ctx)["closed"] and not call(doc.list)["count"] and digest(part) == sha,
                "seed close failed")
        with (base/"seed130.json").open("x", encoding="utf-8") as stream:
            json.dump(dict(part=sha), stream)
        record(seed=sha)
        return

    manifest = json.loads((base/"views130.json").read_text(encoding="utf-8"))
    label = "initial" if mode == "initial" else "moved"
    frame = manifest["frames"][label]
    drawing = base/(label+"130.SLDDRW")
    require(digest(part) == manifest["part"] and digest(drawing) == frame["sha"], "fixture digest changed")
    src = opened(part, True)
    edges = call(client.entity.list, kind="edge", **context(src))["entities"]
    require(len(edges) == 12, "unexpected edge count")
    front, rear = edge_id(edges, 4.), edge_id(edges, 0.)
    require(front != rear, "duplicate edge handles")
    ctx = leased(opened(drawing, mode == "read"))
    params = dict(ctx, source_document_id=src["document_id"], source_update_stamp=src["update_stamp"],
                  sheet=frame["sheet"], view=frame["view"], configuration=frame["configuration"],
                  x_mm=frame["position"][0]*1000, y_mm=frame["position"][1]*1000-40.)
    dim = client.drawing.dimension
    call(dim.preflight, **params, entity_id=rear, occluded=True)
    obs = call(dim.preflight, **params, entity_id=front)["observation"]
    require(obs["source_sha256"] == manifest["part"] and obs["drawing_sha256"] == frame["sha"]
            and math.dist(obs["view_position_m"], frame["position"]) < 1e-8
            and all(math.dist(a,b) < 1e-8 for a,b in zip(sorted(obs["target_view_points_m"]), sorted(frame["points"]))),
            "projection after reopen differs")
    if mode != "read":
        result = call(dim.create, **params, entity_id=front)
        require(result["observation"] == obs and result["attached"] and not result["override"]
                and result["dimension_input_prompt_after"] is obs["dimension_input_prompt_enabled"]
                and abs(result["value_m"]-.018)<1e-9, "dimension readback differs")
        ctx.update(context(result["document"]))
        origin = result["annotation_origin_m"]
        record(origin=origin, inserted=obs["insertion_point_sheet_m"], restored=result["dimension_input_prompt_after"])
        if mode == "moved":
            baseline = json.loads((base/"initial130.json").read_text(encoding="utf-8"))
            require(baseline["manifest"] == manifest and math.dist(
                [origin[i]-baseline["origin"][i] for i in (0,1)], [.007,-.004]) < 1e-7,
                "annotation shift differs")
    require(call(doc.close, **ctx, discard=mode != "read")["closed"], "drawing close failed")
    left = call(doc.list)["documents"]
    if left:
        require(len(left) == 1 and left[0]["document_id"] == src["document_id"]
                and not left[0]["modified"], "remaining document changed")
        require(call(doc.close, **context(left[0]))["closed"], "source close failed")
    require(not call(doc.list)["count"] and digest(part) == manifest["part"] and digest(drawing) == frame["sha"],
            "file or document state changed")
    if mode == "initial":
        with (base/"initial130.json").open("x", encoding="utf-8") as stream:
            json.dump(dict(manifest=manifest, origin=origin), stream)
    record(verified=mode, saved_dimension=False)
