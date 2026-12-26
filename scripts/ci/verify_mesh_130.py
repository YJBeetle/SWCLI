"""Public SDK mesh acceptance on two empty, independently supervised SW hosts."""
from hashlib import sha256
import math
from pathlib import Path
from uuid import uuid4

from swcli.sdk import Client


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    require(path.is_file() and not path.is_symlink(), "expected a regular fixture")
    return sha256(path.read_bytes()).hexdigest()


def check_faces(pairs):
    # A displaced prism distinguishes part coordinates from the local profile.
    # Both end faces have just 0.006 mm². Inspect every triangle of every face.
    bounds = ((1.94, 2.06), (-1.025, -.975), (0., 1.25))
    seen = set()
    for index, (row, mesh) in enumerate(pairs):
        require((row["body_index"], row["face_index"]) == (0, index)
                and (mesh["body_index"], mesh["face_index"]) == (0, index)
                and mesh["status"] == "complete"
                and len(mesh["triangles_mm"]) == mesh["native_triangle_count"] > 0, "incomplete mapped face")
        face = row["face"]
        require(face["surface_kind"] == "plane", "unexpected curved face")
        plane = face["surface_geometry"]["plane"]
        normal = plane["outward_normal"]
        axis = max(range(3), key=lambda i: abs(normal[i]))
        sign = 1 if normal[axis] > 0 else -1
        position = bounds[axis][int(sign > 0)]
        require(abs(normal[axis]-sign) < 1e-9 and abs(plane["point_mm"][axis]-position) < 1e-6
                and (axis, sign) not in seen, "invalid or duplicate prism face")
        seen.add((axis, sign))
        area = math.prod(hi-lo for i, (lo, hi) in enumerate(bounds) if i != axis)
        require(abs(face["area_mm2"]-area) < 1e-7 and abs(mesh["mesh_area_mm2"]-area) < 1e-6,
                "triangle area differs from synthetic planar area")
        vertices = [v for triangle in mesh["triangles_mm"] for v in triangle]
        for v in vertices:
            require(abs(v[axis]-position) < 1e-6 and all(
                lo-1e-6 <= x <= hi+1e-6 for x, (lo, hi) in zip(v, bounds)), "wrong source face or unit")
        for i, (lo, hi) in enumerate(bounds):
            if i != axis:
                require(abs(min(v[i] for v in vertices)-lo) < 1e-6
                        and abs(max(v[i] for v in vertices)-hi) < 1e-6, "trimmed face extent differs")
    require(len(seen) == 6, "incomplete prism")


def run(mode, endpoint, base, record):
    require(mode in ("write", "read") and base.is_absolute() and base.is_dir(), "invalid mesh stage")
    part = base / "mesh-prism.SLDPRT"
    reader = mode == "read"
    original = digest(part) if reader else None
    require(reader or not any(base.iterdir()), "writer requires an empty directory")
    client = Client(endpoint=endpoint)
    doc = client.document

    def call(method, **params):
        request_id = str(uuid4())
        record(request=dict(method=method.__qualname__, session_id=client.session_id,
                            request_id=request_id, parameters=params))
        reply = method(request_id=request_id, **params)
        record(response=reply.raw)
        require(reply.request_id == request_id and not reply.replayed, "wrong or replayed response")
        return reply.require_result()

    require(call(doc.list)["count"] == 0, "host must be empty")
    if reader:
        opened = call(doc.open, path=str(part), read_only=True, mode="resolved", configuration="")
        state = opened["document"]
        info = opened["open_mode"]
        require(info["actual_read_only"] and not info["view_only"] and info["actual"] == "resolved"
                and not state["modified"] and Path(state["path"]) == part, "wrong open state")
    else:
        state = call(doc.create, type="part")["document"]
    require(state["active"] and state["type"] == 1, "expected active part")
    ctx = dict(document_id=state["document_id"], expected_update_stamp=state["update_stamp"])
    lease = {}
    if not reader:
        held = call(doc.lease.acquire, document_id=ctx["document_id"], ttl_seconds=240)["lease"]
        require(held["session_id"] == client.session_id and held["document_id"] == ctx["document_id"],
                "lease mismatch")
        lease["lease_id"] = held["lease_id"]

        def write(method, **params):
            result = call(method, **params, **ctx, **lease)
            current = result["document"]
            require(current["document_id"] == ctx["document_id"] and current["active"], "target changed")
            ctx["expected_update_stamp"] = current["update_stamp"]
            return result

        profile = write(client.sketch.rectangle, plane="front", width_mm=.12, height_mm=.05,
                        center_x_mm=2., center_y_mm=-1.)
        boss = write(client.feature.extrude, sketch_id=profile["sketch"]["sketch_id"],
                     depth_mm=1.25, reverse=False, merge=True)
        require(boss["rebuilt"] and boss["diagnostics"]["healthy"], "unhealthy prism")
        require(not part.exists(), "output appeared during creation")
        saved = write(doc.save_as, output=str(part))
        state = saved["document"]
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not state["modified"] and Path(state["path"]) == part, "prism save failed")
        original = digest(part)
    record(stage=mode, input_sha256=original)
    pairs, cursor = [], {}
    for offset in (0, 2, 4):
        page = call(client.entity.surface_page, **ctx, **cursor, page_size=2, tessellation=True)
        mesh = page["tessellation"]
        require(page["document"] == state and page["observation"]["unchanged"]
                and page["offset"] == offset and page["body_face_counts"] == [6]
                and page["has_more"] == (offset < 4) and mesh["page_complete"]
                and mesh["omitted_face_count"] == 0, "mesh page incomplete or state changed")
        pairs.extend(zip(page["faces"], mesh["faces"]))
        if offset < 4:
            cursor = {"cursor": page["next_cursor"]}
    check_faces(pairs)
    require(call(doc.close, **ctx, **lease)["closed"], "close failed")
    require(call(doc.list)["count"] == 0 and digest(part) == original, "final state differs")
    record(stage=mode, sha256=original, triangle_count=sum(len(m["triangles_mm"]) for _, m in pairs),
           mapped_faces=len(pairs), smallest_area_mm2=min(r["face"]["area_mm2"] for r, _ in pairs))
    return original
