"""Read-only public SDK sampling of the saved R15 flange chamfer."""
import argparse
import math
from pathlib import Path

from swcli.sdk import Client

from verify_flanged_hub_sdk import check_faces, disk
from verify_hub_pitch_sdk import read
from verify_hub_sdk import require, run_part_stage

SHA = "0cd4ca745a9345d30e50eade2f7f02d003981567bbaf61b50c87631c4231fdb6"
EPS = 1e-6


def sections():
    bilateral, limits, removed = [], [], []
    for i in range(8):
        angle = i*math.pi/4
        x, y = math.cos(angle), math.sin(angle)

        def point(r, z):
            return [20+r*x, 20+r*y, z]

        normal = [v/math.sqrt(2) for v in (x, y, 1)]
        for z in (4.5, 5.5):
            hit = point(19-z, z)
            for delta in (-.25, .25):
                bilateral.append(([p+delta*n for p, n in zip(hit, normal)], hit, normal, delta))
        # Extrapolations of the analytic cone must clamp to its actual rims.
        for z in (3.75, 4, 6, 6.25):
            bound = min(6, max(4, z))
            limits.append((point(19-z, z), point(19-bound, bound), None, None))
        # Whole-body probes at the old corner and on the two removed strips.
        for r, z in ((15, 6), (14.5, 6), (15, 5.5)):
            offset = (r+z-19)/2
            removed.append((point(r, z), point(r-offset, z-offset), None, None))
    return bilateral, limits, removed


def query(fetch, probes, cone_id=None, normals=False):
    points = [p[0] for p in probes]
    options = dict(face_ids=[cone_id]) if cone_id else {}
    if normals:
        options["normals"] = True
    result = fetch(points_mm=points, **options)
    require(result["coordinate_system"] == "part-model" and result["distance_kind"] == "unsigned"
            and result["body_count"] == 1 and result["observation"]["unchanged"] is True,
            "unexpected sampling context")
    if cone_id:
        candidate, = result["candidates"]
        require(candidate["face_id"] == cone_id, "wrong candidate face")
    else:
        require(not result.get("candidates"), "restricted whole-body query")
    require(len(result["samples"]) == len(probes), "incomplete section")
    for i, (sample, (point, hit, normal, delta)) in enumerate(zip(result["samples"], probes)):
        require(sample["input_mm"] == point and sample["body_index"] == 0 and sample["tied_faces"] == 1
                and (not cone_id or sample["face_index"] == candidate["face_index"])
                and math.dist(sample["point_mm"], hit) < EPS
                and abs(sample["distance_mm"]-math.dist(point, hit)) < EPS,
                f"section {i} at {point} has wrong nearest point or distance")
        if normals:
            require(math.dist(sample["outward_normal"], normal) < EPS
                    and abs(sample["normal_projection_mm"]-delta) < EPS, f"section {i} normal or projection")


def check_geometry(rows):
    cone, = [row for row in rows if row["surface_kind"] == "cone"]
    shape = cone["surface_geometry"]
    c = shape["cone"]
    require(shape["face_normal_opposes_surface"] is False and math.dist(c["axis_point_mm"], (20, 20, 6)) < EPS
            and math.dist(c["axis_direction"], (0, 0, 1)) < EPS and abs(c["radius_mm"]-13) < EPS
            and abs(c["half_angle_rad"]-math.pi/4) < EPS
            and abs(cone["area_mm2"]-56*math.sqrt(2)*math.pi) < 1e-4, "unexpected cone")
    check_faces([row for row in rows if row is not cone], 10, 3, chamfered=True)
    return cone["entity_id"]


def verify(client, ctx, receive):
    def inspect(method, **params):
        result = read(ctx, receive, method, **params)
        require(result["document"]["modified"] is False, "dirty document")
        return result

    def fetch(**params):
        return inspect(client.entity.closest_points, **params)

    metrics = inspect(client.document.measure)["metrics"]
    require(metrics["solid_body_count"] == 1 and abs(metrics["volume_mm3"]-4157.027332) < 1e-4,
            "saved flange volume")
    cone = check_geometry(inspect(client.entity.list, kind="face")["entities"])
    bilateral, limits, removed = sections()
    query(fetch, bilateral, cone, normals=True)
    query(fetch, limits, cone)
    query(fetch, removed)
    points = [[x, y, z] for x, y in disk.centers(10) for z in (.25, 3, 5.75)]
    for t in (17.25, 22.75):
        points.extend([[t, 20, 11], [t, 20.75, 11], [20, t, 11], [20.75, t, 11]])
    bores = fetch(points_mm=points)
    require(bores["observation"]["unchanged"] and not bores.get("candidates")
            and [s["input_mm"] for s in bores["samples"]] == points
            and math.dist([s["distance_mm"] for s in bores["samples"]], [1.5]*12+[.75, 0]*4) < EPS,
            "bore clearance")
    diag = inspect(client.document.diagnose)
    require(diag["diagnostics"]["healthy"] and not diag["diagnostics"]["truncated"]
            and diag["needs_rebuild"] == 0, "unhealthy flange")


def run_stage(client, path, expected_digest=SHA, record=None):
    require(expected_digest == SHA, "only the saved flange0571 reader is supported")
    return run_part_stage(client, Path(path), SHA, record, None, verify)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    print(run_stage(Client(endpoint=args.endpoint), args.path))
