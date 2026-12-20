"""Compare fixed STL disk samples before and after a known simulated translation."""

import argparse
import json
import math
from pathlib import Path

from swcli.mesh_sample_change import compare_mesh_sample_rounds
from swcli.sdk import Client
from swcli.stl_registration import StlRegistration
from swcli.stl_region_samples import sample_stl_regions
from verify_disk_mesh_sdk import NAMES, SOURCE, face_region, prepare
from verify_hub_sdk import digest, require

IDENTITY = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
STL_SHA256 = "ed65ef868971b700ddd0963ea6d6cb49bd11814d31d8bf026e0b41d1d4dd0d9b"
PROTECTED = {"bottom": 0.02, "top": 0.02}
TRANSLATION_MM = (0, 0, 0.1)
BUDGET = 12


class WrongRegion(ValueError):
    def __init__(self, expected, observed):
        super().__init__(f"protected sample in {expected} matched {observed}")
        self.expected = expected
        self.observed = observed


def interior_samples(mesh, labels):
    rows = sample_stl_regions(mesh, triangle_regions=labels,
                              samples_per_region={name: 64 for name in NAMES.values()}, seed=597)
    samples = {}
    for region in PROTECTED:
        points = [sample for sample in rows[region]["samples"]
                  if math.hypot(sample["source_mm"][0] + 4, sample["source_mm"][1] - 3) <= 7]
        require(len(points) >= BUDGET, f"insufficient interior samples in {region}")
        samples[region] = points[:BUDGET]
    return samples


def measure(samples, region, registration, regions, query):
    points = [list(registration.to_model_mm(sample["source_mm"])) for sample in samples]
    result = query(points)
    ids = {entry["face_index"]: entry["face_id"] for entry in result["candidates"]}
    require(len(ids) == len(result["candidates"]) == len(regions) and set(ids.values()) == set(regions)
            and len(result["samples"]) == len(points), "incomplete protected query")
    measured = []
    for sample, point, hit in zip(samples, points, result["samples"]):
        require(hit["input_mm"] == point and hit["body_index"] == 0
                and type(hit["tied_faces"]) is int and hit["tied_faces"] == 1
                and hit["face_index"] in ids, "invalid protected query correspondence")
        observed = regions[ids[hit["face_index"]]]
        if observed != region:
            raise WrongRegion(region, observed)
        target = hit["point_mm"]
        distance = hit["distance_mm"]
        require(type(distance) in (float, int) and math.isfinite(distance) and distance >= 0
                and math.isclose(distance, math.dist(point, target), abs_tol=1e-8, rel_tol=1e-8),
                "inconsistent protected distance")
        measured.append(dict(sample, query_mm=point, target_mm=target,
                             target_face_id=ids[hit["face_index"]], distance_mm=distance,
                             status="within" if distance <= PROTECTED[region] else "exceeded"))
    return measured


def compare(samples, labels, regions, query):
    require(set(samples) == set(PROTECTED) and all(len(rows) == BUDGET for rows in samples.values()),
            "unexpected protected sample budget")
    require(len(regions) == 5 and set(regions.values()) == set(NAMES.values()), "missing disk face")
    require(all(labels[sample["source_triangle_id"]] == region
                for region, rows in samples.items() for sample in rows), "sample region assignment changed")
    fixed = StlRegistration(IDENTITY, (0, 0, 0))
    shifted = StlRegistration(IDENTITY, TRANSLATION_MM)
    baseline, current = [], []
    for region, rows in samples.items():
        baseline.extend(measure(rows, region, fixed, regions, query))
        current.extend(measure(rows, region, shifted, regions, query))
    require(all(row["distance_mm"] <= 1e-6 for row in baseline), "baseline no longer on the disk")
    require(all(math.isclose(row["distance_mm"], TRANSLATION_MM[2], abs_tol=1e-6, rel_tol=0)
                for row in current), "translated points do not show the known offset")
    report = compare_mesh_sample_rounds(
        baseline=baseline, current=current, triangle_regions=labels,
        protected_tolerances_mm=PROTECTED, deterioration_mm=0.02,
    )
    require(all(row["status"] == "failed" and row["comparable_count"] == BUDGET
                and len(row["newly_exceeded"]) == len(row["deteriorated"]) == BUDGET
                and not (row["added"] or row["disappeared"] or row["unmatched"]) for row in report.values()),
            "fixed samples did not detect the known offset")

    negative_shift = StlRegistration(IDENTITY, (0, 0, -12))
    try:
        measure(samples["top"][:1], "top", negative_shift, regions, query)
    except WrongRegion as error:
        require(error.observed == "bottom", "negative control landed on an unexpected face")
        rejected = dict(expected_region=error.expected, actual_region=error.observed, classification="cross-region")
    else:
        raise ValueError("cross-region negative control was accepted")
    return dict(translation_mm=TRANSLATION_MM, baseline=baseline, current=current,
                protection=report, rejected=rejected)


def run_stage(client, part, path, record, *, expected_stl_sha256=STL_SHA256):
    def ok(reply):
        record(sdk=reply.raw)
        return reply.require_result()

    original = digest(path)
    require(original == expected_stl_sha256, "unexpected STL bytes")
    mesh, labels = prepare(path)
    samples = interior_samples(mesh, labels)
    doc = client.document
    require(digest(part) == SOURCE and ok(doc.list())["count"] == 0, "input or session changed")
    opened = ok(doc.open(path=str(part), mode="resolved", read_only=True))
    desc, mode = opened["document"], opened["open_mode"]
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])
    try:
        require(mode["actual_read_only"] and mode["actual"] == "resolved" and not mode["view_only"]
                and not desc["modified"], "invalid open state")
        entities = ok(client.entity.list(kind="face", **ctx))["entities"]
        regions = {face["entity_id"]: face_region(face) for face in entities}
        require(len(entities) == len(regions), "duplicate face ID")

        def query(points):
            return ok(client.entity.closest_points(points_mm=points, face_ids=list(regions), **ctx))

        result = compare(samples, labels, regions, query)
        record(stl_sha256=original, part_sha256=SOURCE, **result)
    finally:
        require(ok(doc.close(**ctx))["closed"] and ok(doc.list())["count"] == 0
                and digest(part) == SOURCE and digest(path) == original, "final session or file changed")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("part", type=Path)
    parser.add_argument("stl", type=Path)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--stl-sha256", default=STL_SHA256)
    args = parser.parse_args()
    run_stage(Client(endpoint=args.endpoint), args.part, args.stl,
              lambda **event: print(json.dumps(event, ensure_ascii=True)), expected_stl_sha256=args.stl_sha256)


if __name__ == "__main__":
    main()
