"""Measure the five regions of the SOLIDWORKS-exported disk in part coordinates."""
import math
from verify_hub_sdk import digest, require
from swcli.mesh_sample_errors import summarize_mesh_sample_errors
from swcli.stl_registration import StlRegistration
from swcli.stl_region_samples import sample_stl_regions
from swcli.stl_samples import read_stl

SOURCE = "4c8d339774431578ee17479131e4ac4ebdd3f7cb9b13834c35597a222684bd99"
NAMES = {(0,): "bottom", (0, 2): "lower", (2, 10): "wall", (10, 12): "upper", (12,): "top"}


def prepare(path):
    mesh = StlRegistration(((1, 0, 0), (0, 1, 0), (0, 0, 1)), (-14, -7, 0)).transform_mesh(
        read_stl(path, unit="mm"))
    labels = {}
    for index, triangle in enumerate(mesh.triangles_mm):
        heights = tuple(sorted(set(v[2] for v in triangle)))
        require(heights in NAMES, "unexpected disk section")
        for x, y, z in triangle:
            radii = (0, 8) if len(heights) == 1 else (8,) if z in (0, 12) else (10,)
            require(min(abs(math.hypot(x+4, y-3)-r) for r in radii) < 1e-5, "unexpected disk radius")
        labels[index] = NAMES[heights]
    require(set(labels.values()) == set(NAMES.values()), "missing disk region")
    return mesh, labels


def face_region(face):
    geometry = face["surface_geometry"]
    if face["surface_kind"] == "cylinder":
        return "wall"
    if face["surface_kind"] == "cone":
        return "upper" if geometry["cone"]["axis_direction"][2] > 0 else "lower"
    require(face["surface_kind"] == "plane", "unexpected disk surface")
    return "top" if geometry["plane"]["point_mm"][2] > 6 else "bottom"


def compare(mesh, labels, regions, query):
    require(len(regions) == 5 and set(regions.values()) == set(NAMES.values()), "missing disk face")
    coverage = sample_stl_regions(mesh, triangle_regions=labels,
                                  samples_per_region={name: 24 for name in NAMES.values()}, seed=552)
    forward, reverse = [], []
    for name, region in coverage.items():
        samples = region.pop("samples")
        points = [s["source_mm"] for s in samples]
        radius, z = {"bottom": (5, 0), "lower": (9, 1), "wall": (10, 6),
                     "upper": (9, 11), "top": (5, 12)}[name]
        for i in range(8):
            angle = (i+.27)*math.pi/4
            points.append([-4+radius*math.cos(angle), 3+radius*math.sin(angle), z])
        result = query(points)
        ids = {row["face_index"]: row["face_id"] for row in result["candidates"]}
        require(set(ids.values()) == set(regions) and len(result["samples"]) == len(points), "incomplete query")
        for i, hit in enumerate(result["samples"]):
            fid = ids[hit["face_index"]]
            require(hit["body_index"] == 0 and hit["input_mm"] == points[i], "wrong sample")
            if i < len(samples):
                forward.append(dict(samples[i], target_face_id=fid, target_mm=hit["point_mm"],
                                    distance_mm=hit["distance_mm"], target_ties=hit["tied_faces"],
                                    status="within" if hit["distance_mm"] <= .02 else "exceeded"))
            else:
                require(regions[fid] == name and hit["distance_mm"] < 1e-6 and hit["tied_faces"] == 1,
                        "unexpected reference face")
                reverse.append(mesh.brep_sample(fid, hit["point_mm"], tolerance_mm=.02, match_limit_mm=.5))
    summary = summarize_mesh_sample_errors(mesh_to_brep=forward, brep_to_mesh=reverse,
                                          triangle_regions=labels, face_regions=regions,
                                          coordinate_system="part-model", require_same_region=True)
    return dict(summary=summary, coverage=coverage)


def check_report(summary):
    for direction, budget in (("mesh_to_brep", 24), ("brep_to_mesh", 8)):
        rows = summary[direction]
        require(set(rows) == set(NAMES.values()), "incomplete disk report")
        for row in rows.values():
            require(row["matched_count"] == row["sample_count"] == budget and row["max_mm"] <= .02,
                    "disk sample missing or outside tolerance")


def refine(mesh, labels, regions, query, deviations):
    from swcli.stl_adaptive_samples import refine_stl_regions

    require(len(regions) == 5 and set(regions.values()) == set(NAMES.values()), "missing disk face")
    rows = refine_stl_regions(mesh, triangle_regions=labels, deviations_mm=deviations,
                              samples_per_region={name: 12 for name in NAMES.values()}, seed=561)
    for name, region in rows.items():
        samples = region["samples"]
        result = query([s["source_mm"] for s in samples])
        ids = {row["face_index"]: row["face_id"] for row in result["candidates"]}
        require(set(ids.values()) == set(regions) and len(result["samples"]) == len(samples), "incomplete query")
        for sample, hit in zip(samples, result["samples"]):
            require(hit["body_index"] == 0 and hit["input_mm"] == sample["source_mm"]
                    and regions[ids[hit["face_index"]]] == name and hit["tied_faces"] == 1,
                    "unexpected refinement correspondence")
            sample["distance_mm"] = hit["distance_mm"]
        region["max_mm"] = max(s["distance_mm"] for s in samples)
    return rows


def run_stage(client, part, path, record, *, deviations=None):
    def ok(reply):
        record(sdk=reply.raw)
        return reply.require_result()

    original = digest(path)
    mesh, labels = prepare(path)
    doc = client.document
    require(digest(part) == SOURCE and ok(doc.list())["count"] == 0, "input or session changed")
    opened = ok(doc.open(path=str(part), mode="resolved", read_only=True))
    desc, mode = opened["document"], opened["open_mode"]
    require(mode["actual_read_only"] and mode["actual"] == "resolved" and not mode["view_only"]
            and not desc["modified"], "invalid open state")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])
    try:
        regions = {f["entity_id"]: face_region(f) for f in ok(client.entity.list(kind="face", **ctx))["entities"]}
        def query(points):
            return ok(client.entity.closest_points(points_mm=points, face_ids=list(regions), **ctx))

        if deviations is not None:
            refined = refine(mesh, labels, regions, query, deviations)
            record(mesh=original, refined=refined)
            require(all(row["max_mm"] <= .02 for row in refined.values()), "refinement outside tolerance")
            return
        result = compare(mesh, labels, regions, query)
        record(mesh=original, **result)
        check_report(result["summary"])
    finally:
        require(ok(doc.close(**ctx))["closed"] and ok(doc.list())["count"] == 0
                and digest(part) == SOURCE and digest(path) == original, "final session or file changed")
