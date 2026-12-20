"""Compare a synthetic STL sidewall with the chamfered disk through the public SDK."""
import hashlib
import math
import struct
import tempfile
from pathlib import Path

from swcli.mesh_sample_errors import summarize_mesh_sample_errors
from swcli.stl_samples import read_stl


def require(condition, message):
    if not condition:
        raise ValueError(message)


def wall(count, offset):
    radius = 10 + offset
    data = bytearray(struct.pack("<80sI", b"wall", 2 * count))
    for i in range(count):
        a, b = (math.tau * j / count for j in (i, i + 1))
        x, y = -4 + radius * math.cos(a), 3 + radius * math.sin(a)
        u, v = -4 + radius * math.cos(b), 3 + radius * math.sin(b)
        for triangle in [(x, y, 2, u, v, 2, u, v, 10), (x, y, 2, u, v, 10, x, y, 10)]:
            data.extend(struct.pack("<12fH", math.cos((a+b)/2), math.sin((a+b)/2), 0, *triangle, 0))
    with tempfile.TemporaryDirectory() as root:
        path = Path(root) / "wall.stl"
        path.write_bytes(data)
        return read_stl(path, unit="mm")


def compare(closest, face_id, count, offset):
    mesh = wall(count, offset)
    indices = list(range(1, count * 2, count // 6))
    points = []
    for index in indices:
        a, b, c = mesh.triangles_mm[index]
        points.append([.5*x + .35*y + .15*z for x, y, z in zip(a, b, c)])
    hits = closest(points)
    require(len(hits) == len(points) == 12, "missing samples")
    forward, reverse = [], []
    for index, point, hit in zip(indices, points, hits):
        x, y, z = point
        r = math.hypot(x+4, y-3)
        native = hit["point_mm"]
        expected = [-4 + 10*(x+4)/r, 3 + 10*(y-3)/r, z]
        require(hit["input_mm"] == point and hit["tied_faces"] == 1 and math.dist(native, expected) < 1e-6
                and abs(hit["distance_mm"] - abs(r-10)) < 1e-6, "cylinder projection mismatch")
        forward.append(dict(source_triangle_id=index, target_face_id=face_id, source_mm=point,
                            target_mm=native, distance_mm=hit["distance_mm"],
                            status="within" if hit["distance_mm"] <= .01 else "exceeded"))
        row = mesh.brep_sample(face_id, native, tolerance_mm=.01, match_limit_mm=.5)
        theta = math.pi * index / count
        chord = (10+offset)*math.cos(math.pi/count)
        signed = (native[0]+4)*math.cos(theta) + (native[1]-3)*math.sin(theta) - chord
        projected = [native[0]-signed*math.cos(theta), native[1]-signed*math.sin(theta), z]
        require(row["target_triangle_id"] == index and row["target_ties"] == 1
                and math.dist(row["target_mm"], projected) < 2e-6
                and abs(row["distance_mm"] - abs(signed)) < 2e-6, "triangle projection mismatch")
        reverse.append(row)
    return summarize_mesh_sample_errors(
        mesh_to_brep=forward, brep_to_mesh=reverse, coordinate_system="part-model",
        triangle_regions={i: "wall" for i in range(2*count)}, face_regions={face_id: "wall"})


def run_stage(client, path, expected_digest, record):
    def ok(response):
        record(sdk=response.raw)
        return response.require_result()

    def check_closed():
        require(ok(client.document.list())["count"] == 0 and
                hashlib.sha256(path.read_bytes()).hexdigest() == expected_digest, "disk or session changed")

    check_closed()
    result = ok(client.document.open(path=str(path), mode="resolved", read_only=True))
    doc, mode = result["document"], result["open_mode"]
    require(mode["actual"] == "resolved" and mode["actual_read_only"] and not mode["view_only"]
            and not doc["modified"], "expected a clean read-only part")
    ctx = dict(document_id=doc["document_id"], expected_update_stamp=doc["update_stamp"])
    try:
        faces = ok(client.entity.list(kind="face", **ctx))["entities"]
        face, = [f for f in faces if f["surface_kind"] == "cylinder"]
        fid = face["entity_id"]

        def closest(points):
            return ok(client.entity.closest_points(points_mm=points, face_ids=[fid], **ctx))["samples"]

        reports = [compare(closest, fid, n, delta) for n, delta in [(24, 0), (96, 0), (96, .1)]]
        record(comparisons=reports)
        for direction in ("mesh_to_brep", "brep_to_mesh"):
            rows = [report[direction]["wall"] for report in reports]
            require(all(row["matched_count"] == 12 for row in rows), "missing match")
            coarse, fine, shifted = [row["rms_mm"] for row in rows]
            require(fine < .01 < coarse < shifted and coarse > 15*fine, "resolution or offset control failed")
    finally:
        require(ok(client.document.close(**ctx))["closed"], "close failed")
        check_closed()
