"""SDK-only, fresh isolated host per phase. Transfer both parts, assembly and manifest together."""
import hashlib
import json
import math
from pathlib import Path

from swcli.sdk import Client

FILES = ("TraceFixed.SLDPRT", "TraceMoving.SLDPRT", "TracePair.SLDASM")
SIZES = ((20., 18., 10.), (16., 12., 8.))


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def digest(path):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size > 0, "missing regular model")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_scan(report, manifest):
    placements = report["placements"]
    starts, ends = [], []
    for placement, (w, h, depth) in zip(placements, SIZES):
        matrix = placement["transform"]
        require(math.dist(matrix[:9], [1,0,0,0,1,0,0,0,1]) < 1e-8, "unexpected model orientation")
        x, y, z = [1000*v for v in matrix[9:12]]
        starts.append([x-w/2, y-h/2, z])
        ends.append([x+w/2, y+h/2, z+depth])
    overlap, separated = report["samples"]
    expected = math.prod(max(0., min(b)-max(a)) for a,b in zip(zip(*starts), zip(*ends)))
    require(expected > 0 and abs(overlap["overlap_mm3"]-expected) < 1e-4
            and separated["overlap_mm3"] == 0, "wrong intersection volumes")
    for index, side in enumerate(("fixed", "moving")):
        faces = overlap["interference"][side+"_faces"]
        require(faces and not separated["interference"][side+"_faces"], "missing positive or negative control")
        w, h, depth = SIZES[index]
        for face in faces:
            trace = face["source_trace"]
            require(trace["status"] == "source_witness" and trace["feature_name"] == manifest["owners"][index]
                    and trace["underlying_type"] == "Extrusion" and trace["face_index"] < 6
                    and trace["component"] == manifest["components"][index]
                    and trace["configuration"] == trace["source_configuration"] == placements[index]["configuration"]
                    and trace["component_reference_sha256"] == placements[index]["reference_sha256"],
                    "unverified source feature or component")
            x, y, z = trace["source_point_mm"]
            matches = [area for d,area in ((abs(x)-w/2, h*depth), (abs(y)-h/2, w*depth),
                                            (min(abs(z),abs(z-depth)), w*h)) if abs(d) < 1e-5]
            require(len(matches) == 1 and abs(matches[0]-face["area_mm2"]) < 1e-4
                    and abs(x) <= w/2+1e-5 and abs(y) <= h/2+1e-5 and -1e-5 <= z <= depth+1e-5,
                    "source witness disagrees with block dimensions")


def run(mode, endpoint, base, record):
    require(mode in ("write", "read") and base.is_absolute(), "wrong phase or root")
    client = Client(endpoint=endpoint, timeout_seconds=180)
    doc = client.document
    paths = [base/f for f in FILES]
    receipt = base/"tracefaces.json"

    def call(method, **params):
        record(operation=method.__qualname__, parameters=params)
        response = method(**params)
        record(response=response.raw)
        require(not response.replayed, "unexpected replay")
        return response.require_result()

    def create(kind):
        state = call(doc.create, type=kind)["document"]
        did = state["document_id"]
        lease = call(doc.lease.acquire, document_id=did, ttl_seconds=420)["lease"]
        require(lease["document_id"] == did and lease["session_id"] == client.session_id, "wrong lease")
        return dict(document_id=did, expected_update_stamp=state["update_stamp"], lease_id=lease["lease_id"])

    def edit(ctx, method, **params):
        result = call(method, **ctx, **params)
        state = result["document"]
        require(state["document_id"] == ctx["document_id"] and state["active"], "unexpected edit target")
        ctx["expected_update_stamp"] = state["update_stamp"]
        return result

    def save(ctx, path):
        require(not path.exists() and not path.is_symlink(), "output collision")
        r = edit(ctx, doc.save_as, output=str(path))
        require(r["api_saved"] and r["save_errors"] == r["save_warnings"] == 0
                and Path(r["document"]["path"]) == path and not r["document"]["modified"], "save failed")
        return digest(path)

    def opened(path, kind):
        r = call(doc.open, path=str(path), read_only=True, mode="resolved", configuration="")
        flags, d = r["open_mode"], r["document"]
        require(r["api_errors"] == 0 and flags["actual_read_only"] is True and flags["actual"] == "resolved"
                and flags["view_only"] is False and d["active"] and not d["modified"]
                and d["type"] == kind and Path(d["path"]) == path, "unexpected readonly open")
        return d

    def close(ctx):
        require(call(doc.close, discard=False, **ctx)["closed"], "close failed")

    def clear(parts):
        allowed = {d["document_id"]: d for d in parts}
        for _ in parts:
            live = call(doc.list)["documents"]
            if not live:
                break
            require(all(d["document_id"] in allowed and not d["modified"]
                        and d["path"] == allowed[d["document_id"]]["path"] for d in live), "unexpected document")
            active, = [d for d in live if d["active"]]
            close(dict(document_id=active["document_id"], expected_update_stamp=active["update_stamp"]))
        require(call(doc.list)["count"] == 0, "nonempty host")

    runtime = call(client.daemon.runtime_status)
    require(runtime["daemon_sw_owned"] and runtime["other_sw_running"] is False and call(doc.list)["count"] == 0,
            "exclusive owned host required")
    if mode == "write":
        require(all(not p.exists() and not p.is_symlink() for p in (*paths,receipt)), "existing output")
        hashes, owners, components = [], [], []
        for path, (w,h,depth) in zip(paths,SIZES):
            ctx = create("part")
            sketch = edit(ctx, client.sketch.rectangle, plane="front", width_mm=w, height_mm=h,
                          center_x_mm=0., center_y_mm=0.)["sketch"]
            boss = edit(ctx, client.feature.extrude, sketch_id=sketch["sketch_id"], depth_mm=depth,
                        merge=True, reverse=False)
            owners.append(boss["feature"]["name"])
            hashes.append(save(ctx,path))
            close(ctx)
        parts = [opened(path,1) for path in paths[:2]]
        ctx = create("assembly")
        for path,(x,y,z) in zip(paths, ((0,0,0),(9,6,4))):
            inserted = edit(ctx, client.assembly.add_component, path=str(path), configuration="",x_mm=x,y_mm=y,z_mm=z)
            components.append(inserted["component"]["name"])
        hashes.append(save(ctx,paths[2]))
        close(ctx)
        clear(parts)
        require(hashes == list(map(digest, paths)), "file drift after close")
        manifest = dict(hashes=hashes, components=components, owners=owners)
        with receipt.open("x", encoding="utf8") as f:
            json.dump(manifest,f,ensure_ascii=False)
        record(manifest=manifest, receipt_sha256=digest(receipt))
        return

    receipt_sha = digest(receipt)
    manifest = json.loads(receipt.read_text(encoding="utf8"))
    record(manifest=manifest, receipt_sha256=receipt_sha)
    require(manifest["hashes"] == list(map(digest,paths)), "input hashes")
    parts = [opened(path,1) for path in paths[:2]]
    assembly = opened(paths[2],2)
    before = call(doc.list)["documents"]
    require(len(before) == 3 and all(not d["modified"] for d in before), "unexpected loaded documents")
    a, b = parts
    report = call(client.assembly.scan_solids, document_id=assembly["document_id"],
                  expected_update_stamp=assembly["update_stamp"], part_document_id=a["document_id"],
                  part_update_stamp=a["update_stamp"], moving_part_document_id=b["document_id"],
                  moving_part_update_stamp=b["update_stamp"], fixed_component=manifest["components"][0],
                  moving_component=manifest["components"][1], angles_deg=[0.,0.], rotation_axis=[0,0,1],
                  pivot_mm=[0,0,0], moving_translation_schedule_mm=[[0,0,0],[60,0,0]],
                  interference_details=True, interference_faces=True, trace_interference_faces=True)
    require(call(doc.list)["documents"] == before, "documents changed")
    check_scan(report,manifest)
    close(dict(document_id=assembly["document_id"], expected_update_stamp=assembly["update_stamp"]))
    clear(parts)
    require(manifest["hashes"] == list(map(digest,paths)) and digest(receipt) == receipt_sha, "file drift")
    record(verified=True, unchanged=manifest["hashes"])
