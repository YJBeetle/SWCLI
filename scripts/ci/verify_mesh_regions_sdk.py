"""Check two regions of a synthetic chamfered disk with independent reverse probes."""
import math

from swcli.mesh_sample_errors import summarize_mesh_sample_errors
from swcli.stl_samples import StlMesh
from verify_hub_sdk import digest, require

DISK = "4c8d339774431578ee17479131e4ac4ebdd3f7cb9b13834c35597a222684bd99"


def point(r, z, sector):
    angle = sector * math.tau / 64
    return -4 + r*math.cos(angle), 3 + r*math.sin(angle), z


def fixture():
    triangles, labels = [], {}
    for region, lower, upper in (("wall", (10, 2), (10, 10)), ("bevel", (10, 10), (8, 12))):
        for i in range(64):
            a, b = point(*lower, i), point(*lower, i+1)
            c, d = point(*upper, i+1), point(*upper, i)
            for facet in ((a, b, c), (a, c, d)):
                labels[len(triangles)] = region
                triangles.append(facet)
    return StlMesh(tuple(triangles), "mm"), labels


def compare(query, regions):
    mesh, labels = fixture()
    indices = list(range(0, 256, 16))
    points = [[sum(v)/3 for v in zip(*mesh.triangles_mm[i])] for i in indices]
    probes = [list(point(r, z, i+.31)) for r, z in [(10, 7), (9, 11)] for i in range(3, 64, 8)]
    result = query(points + probes)
    ids = {r["face_index"]: r["face_id"] for r in result["candidates"]}
    rows = result["samples"]
    require(len(ids) == 2 and set(ids.values()) == set(regions) and len(rows) == 32, "missing candidates")
    forward, reverse = [], []
    for i, (src, hit) in enumerate(zip(points+probes, rows)):
        fid = ids[hit["face_index"]]
        dst = hit["point_mm"]
        require(hit["input_mm"] == src and hit["tied_faces"] == 1 and hit["body_index"] == 0, "bad hit")
        if i < len(indices):
            require(0 < hit["distance_mm"] < .02, "unexpected chord distance")
            forward.append(dict(source_triangle_id=indices[i], target_face_id=fid, status="within",
                                source_mm=src, target_mm=dst, distance_mm=hit["distance_mm"]))
        else:
            require(math.dist(src, dst) < 1e-6 and regions[fid] == ("wall" if i < 24 else "bevel"),
                    "source not on expected face")
            reverse.append(mesh.brep_sample(fid, dst, tolerance_mm=.02, match_limit_mm=.1))

    def summarize(mapping):
        return summarize_mesh_sample_errors(mesh_to_brep=forward, brep_to_mesh=reverse, triangle_regions=labels,
                                            face_regions=mapping, coordinate_system="part-model",
                                            require_same_region=True)

    report = summarize(regions)
    control = summarize({k: "wall" if v == "bevel" else "bevel" for k, v in regions.items()})
    for direction in ("mesh_to_brep", "brep_to_mesh"):
        for name in ("wall", "bevel"):
            row = report[direction][name]
            require(row["matched_count"] == row["sample_count"] == 8 and 0 < row["max_mm"] < .02, "missing match")
            require(control[direction][name]["unmatched_by_status"] == {"cross-region": 8}, "accepted wrong region")
    return report, control


def run_stage(client, path, record):
    def ok(reply):
        record(sdk=reply.raw)
        return reply.require_result()

    doc = client.document
    require(ok(doc.list())["count"] == 0 and digest(path) == DISK, "source or session changed")
    opened = ok(doc.open(path=str(path), read_only=True, mode="resolved"))
    mode, desc = opened["open_mode"], opened["document"]
    require(mode["actual"] == "resolved" and mode["actual_read_only"] and not mode["view_only"]
            and not desc["modified"], "wrong source mode")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])
    try:
        faces = ok(client.entity.list(kind="face", **ctx))["entities"]
        wall, = [f for f in faces if f["surface_kind"] == "cylinder"]
        bevel, = [f for f in faces if f["surface_kind"] == "cone" and
                  f["surface_geometry"]["cone"]["axis_direction"][2] == 1]
        regions = {wall["entity_id"]: "wall", bevel["entity_id"]: "bevel"}
        report, control = compare(lambda points: ok(client.entity.closest_points(
            points_mm=points, face_ids=list(regions), **ctx)), regions)
        record(matches=report, swapped=control)
    finally:
        require(ok(doc.close(**ctx))["closed"] and ok(doc.list())["count"] == 0 and digest(path) == DISK,
                "final session or disk state differs")
