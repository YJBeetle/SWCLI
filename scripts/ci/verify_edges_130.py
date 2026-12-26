"""Public SDK only. One exclusive empty host per stage. No mutation retries."""

import hashlib
import math
from pathlib import Path
from uuid import uuid4

from swcli.sdk import Client


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def near(a, b):
    return abs(a - b) <= 1e-5


def check_plate(rows, small, short, *, local=False):
    """Compare measured edges, both neighbours, and page diagnostics to analytic values."""
    rim = math.tau * .6
    cap, wall = 24 * 12 - math.pi * .6**2, rim * .5
    expected = [(24, 12, cap), (12, 6, cap), (24, 12, cap), (12, 6, cap), (rim, wall, cap)]
    if not local:
        expected = expected * 2 + [(.5, 6, 12)] * 4
        if len(rows) == 15:
            expected.append((.5, wall, wall))
    require(len(rows) == len(expected), "incomplete edge census")
    for index, row in enumerate(rows):
        length = row["length_mm"]
        a, b = sorted(row["adjacent_areas_mm2"])
        matches = [item for item in expected if all(near(x, y) for x, y in zip(item, (length, a, b)))]
        require(matches, f"edge or adjacency differs at {index}")
        expected.remove(matches[0])
        require((index in short) == near(length, .5) and (index in small) == near(a, wall),
                "threshold classification differs")
        require(row["edge"]["curve_kind"] == ("circle" if near(length, rim) else "line"), "wrong curve")


def run(mode, endpoint, base, record):
    """Pass edges.SLDPRT and edges.sha256 to read. Large uses one separate synthetic copy."""
    require(mode in ("write", "read", "large") and base.is_absolute() and base.is_dir(), "invalid stage")
    path, manifest = base / "edges.SLDPRT", base / "edges.sha256"
    if mode == "large":
        path, = [p for p in base.iterdir() if p.suffix.lower() == ".sldprt"]
    if mode == "write":
        require(not path.exists() and not manifest.exists(), "existing output")
    else:
        key = digest(path)
        if mode == "read":
            require(manifest.read_text(encoding="utf-8").strip() == key, "saved copy differs")
        record(input_sha256=key)
    client = Client(endpoint=endpoint, session_id="edges-" + uuid4().hex)

    def call(operation, method, *, conflict=False, **params):
        request_id = str(uuid4())
        record(request=dict(operation=operation, request_id=request_id, session_id=client.session_id, **params))
        try:
            reply = method(request_id=request_id, **params)
        except Exception as exc:
            record(error=str(exc), response=getattr(exc, "raw", None))
            raise
        record(response=reply.raw)
        require(reply.request_id == request_id and not reply.replayed and not reply.raw.get("outcome_unknown"),
                "correlation or replay failure")
        if conflict:
            require(not reply.success and reply.error and reply.error.code == "DocumentUpdateConflict"
                    and "edges" not in (reply.result or {}), "expected stale stamp refusal")
            return
        return reply.require_result()

    doc, entity = client.document, client.entity
    require(call("document.list", doc.list)["count"] == 0, "expected empty host")
    lease = {}
    if mode == "write":
        desc = call("document.create", doc.create, type="part")["document"]
        require(desc["active"] and desc["type"] == 1 and not desc["path"], "expected new active part")
        lease["lease_id"] = call("document.lease.acquire", doc.lease.acquire, document_id=desc["document_id"],
                                 ttl_seconds=300)["lease"]["lease_id"]

        def write(op, method, **params):
            nonlocal desc
            result = call(op, method, document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"],
                          **lease, **params)
            after = result["document"]
            require(after["document_id"] == desc["document_id"] and after["active"], "target changed")
            desc = after
            return result

        outline = write("sketch.rectangle", client.sketch.rectangle, plane="front", width_mm=24, height_mm=12)
        boss = write("feature.extrude", client.feature.extrude, sketch_id=outline["sketch"]["sketch_id"],
                     depth_mm=.5, reverse=False, merge=True)
        require(boss["rebuilt"] and boss["diagnostics"]["healthy"], "unhealthy extrusion")
        hole = write("sketch.circle", client.sketch.circle, plane="front", center_x_mm=3, center_y_mm=-1,
                     radius_mm=.6)
        cut = write("feature.cut-extrude", client.feature.cut_extrude, sketch_id=hole["sketch"]["sketch_id"],
                    end_condition="through-all")
        require(cut["rebuilt"] and cut["diagnostics"]["healthy"], "unhealthy hole")
        require(not path.exists(), "output appeared")
        saved = write("document.save-as", doc.save_as, output=str(path))
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0, "failed save")
        key = digest(path)
        record(saved_sha256=key)
    else:
        opened = call("document.open", doc.open, path=str(path), mode="resolved", read_only=True, configuration="")
        desc, actual = opened["document"], opened["open_mode"]
        require(actual["actual"] == "resolved" and actual["actual_read_only"] and not actual["view_only"],
                "wrong open mode")
    require(desc["active"] and desc["type"] == 1 and not desc["modified"] and Path(desc["path"]) == path,
            "expected clean saved part")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])

    def read(op, method, **params):
        result = call(op, method, **ctx, **params)
        require(result["document"] == desc, "read changed part")
        return result

    counts = read("entity.counts", entity.counts)
    call("entity.edge-page", entity.edge_page, conflict=True, document_id=desc["document_id"],
         expected_update_stamp=desc["update_stamp"]+1)
    large = mode == "large"
    require(counts["edge_count"] > 64 if large else counts["face_count"] == 7, "unexpected part size")
    page_size = 64 if large else 3

    def edges(face_id=None):
        options = dict(short_edge_mm=.55, small_face_mm2=2., page_size=page_size)
        expected = [b["edge_count"] for b in counts["bodies"]]
        if face_id:
            options["face_id"], expected = face_id, [5]
        rows, short, small, seen = [], set(), set(), set()
        while len(rows) < sum(expected):
            result = read("entity.edge-page", entity.edge_page, **options)
            require(result["edge_counts"] == expected and result["offset"] == len(rows)
                    and result.get("face_id") == face_id and result["short_edge_mm"] == .55
                    and result["small_face_mm2"] == 2. and result["page_size"] == page_size,
                    "edge walk changed")
            short.update(len(rows)+i for i in result["short_edge_offsets"])
            small.update(len(rows)+i for i in result["small_face_offsets"])
            rows.extend(result["edges"])
            if not result["has_more"]:
                break
            token = result["next_cursor"]
            require(token not in seen, "repeated cursor")
            seen.add(token)
            options = dict(cursor=token)
        require(len(rows) == sum(expected), "missing edges")
        if not large:
            check_plate(rows, small, short, local=bool(face_id))
        record(scope=face_id or "solids", edges=len(rows), short_edges=len(short), small_face_edges=len(small))

    edges()
    offset, small, tokens = 0, [], set()
    options = dict(page_size=page_size)
    mesh_mode = {} if large else {"tessellation": True}
    triangles = 0
    while offset < counts["face_count"]:
        page = read("entity.surface-page", entity.surface_page, small_face_mm2=2., **mesh_mode, **options)
        require(page["offset"] == offset and page["body_face_counts"] == [b["face_count"] for b in counts["bodies"]],
                "face walk changed")
        if not large:
            mesh = page["tessellation"]
            require(mesh["page_complete"] and mesh["omitted_face_count"] == 0
                    and len(mesh["faces"]) == len(page["faces"]), "incomplete synthetic plate mesh")
            for i, (descriptor, report) in enumerate(zip(page["faces"], mesh["faces"])):
                require(report["status"] == "complete" and report["triangles_mm"]
                        and (descriptor["body_index"], descriptor["face_index"])
                        == (report["body_index"], report["face_index"]) == (0, offset+i),
                        "mesh does not identify its source")
                face = descriptor["face"]
                require((i in page["small_face_offsets"]) == (face["surface_kind"] == "cylinder"),
                        "unexpected small face in plate mesh")
                if face["surface_kind"] == "cylinder":
                    for triangle in report["triangles_mm"]:
                        for x, y, z in triangle:
                            require(near(math.hypot(x-3, y+1), .6) and -1e-5 <= z <= .50001,
                                    "triangle vertex misses through-hole wall")
            triangles += mesh["triangle_count"]
        small.extend(page["faces"][i]["face"] for i in page["small_face_offsets"])
        offset += page["visited_count"]
        if not page["has_more"]:
            break
        token = page["next_cursor"]
        require(token not in tokens, "repeated surface cursor")
        tokens.add(token)
        options = dict(cursor=token)
    require(offset == counts["face_count"], "missing faces")
    record(faces=offset, small_faces=len(small), triangles=None if large else triangles)
    if not large:
        require(len(small) == 1 and small[0]["surface_kind"] == "cylinder"
                and near(small[0]["area_mm2"], math.tau * .6 * .5), "missing small cylindrical face")
        faces = read("entity.list", entity.list, kind="face")["entities"]
        cap, = [r for r in faces if r["surface_kind"] == "plane"
                and r["surface_geometry"]["plane"]["outward_normal"][2] > .99999]
        edges(cap["entity_id"])
    require(digest(path) == key and call("document.close", doc.close, **ctx, **lease)["closed"], "close failed")
    require(call("document.list", doc.list)["count"] == 0 and digest(path) == key, "host or file changed")
    if mode == "write":
        with manifest.open("x", encoding="utf-8") as output:
            output.write(key)
    record(stage=mode, sha256=key, closed=True)
    return key
