"""Extract and replay the owned SWCLI Windows notch calibration report offline."""

import argparse
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path

from swcli.topology_face_relations import (
    FaceRelationRejected, FaceScope, PlanarFace, prove_face_merge, prove_face_rebind,
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def grid_point(coordinates, plane_y):
    require(len(coordinates) == 3 and all(isfinite(v) and abs(v - round(v)) <= 1e-6
                                         for v in coordinates), "invalid integer-mm vertex")
    point = tuple(round(v) for v in coordinates)
    require(point[1] == plane_y, "trim vertex lies off the recorded plane")
    return point[0], point[2]


def extract_face(evidence, descriptor, scope, plane):
    reference = evidence["face_reference"]
    require(reference and reference == descriptor["identity"], "face identity differs from relation")
    edges = evidence["trimmed_edges"]
    require(len(edges) == 4 and all(edge["reference"] for edge in edges)
            and len({edge["reference"] for edge in edges}) == 4, "expected four distinct native edges")
    ordered = [frozenset(grid_point(edge[key], plane[1]) for key in ("start_mm", "end_mm"))
                for edge in edges]
    segments = set(ordered)
    native_loop = evidence.get("native_loop")
    if native_loop is not None:
        require(native_loop == {"count": 1, "outer": True, "edge_order": "ILoop2.GetEdges"}
                and all(len(segment & ordered[index - 1]) == 1
                        for index, segment in enumerate(ordered)), "invalid native loop order")
    left, low, right, high = descriptor["bounds"]
    loop = [(left, low), (right, low), (right, high), (left, high), (left, low)]
    require(left < right and low < high and segments == {
        frozenset((start, end)) for start, end in zip(loop, loop[1:])
    }, "trimmed edges do not form the recorded rectangle")
    require(abs(evidence["area_mm2"] - (right - left) * (high - low)) <= 1e-5,
            "native area differs from trimmed rectangle")
    return PlanarFace(reference, scope, plane, (left, low, right, high)), {
        "plane": plane, "bounds_xz_mm": descriptor["bounds"], "area_mm2": evidence["area_mm2"],
        "closed_loop_xz_mm": loop, "trimmed_edges": edges, "native_loop": native_loop,
    }


def replay(report):
    require(report["success"] is True and report["cleanup_errors"] == [], "native report failed")
    notch, = (case for case in report["cases"] if case["profile_kind"] == "notch")
    require(notch["success"] is True, "native notch case failed")
    evidence = notch["face_relations"]
    split, merge = evidence["split"], evidence["merge"]
    require(split["scope"] == merge["scope"] and split["scope"]["occurrence_path"] == [],
            "native report requires a common single-part scope")
    scope = FaceScope(**{**split["scope"], "occurrence_path": ()})
    plane = tuple(split["plane"])
    require(plane == ("y", 15, 1) and evidence["grid"] == "integer-mm", "unexpected fixture grid")
    original, original_trim = extract_face(evidence["original"], split["source"], scope, plane)
    require(len(evidence["descendants"]) == len(split["targets"]) == 2, "incomplete split evidence")
    descendants, descendant_trims = zip(*(extract_face(item, target, scope, plane)
        for item, target in zip(evidence["descendants"], split["targets"])))
    back, back_trim = extract_face(evidence["notch_back"], {
        "identity": evidence["notch_back"]["face_reference"], "bounds": split["removed_bounds"],
    }, scope, ("y", 9, 1))
    merged, merged_trim = extract_face(evidence["merged"], merge["target"], scope, plane)
    witness = tuple(split["witness"])
    split_call = lambda point: prove_face_rebind(original, descendants, point, removed_bounds=back.bounds)
    merge_call = lambda point: prove_face_merge(descendants, merged, point, restored_bounds=back.bounds)
    require(split_call(witness) == split and merge_call(witness) == merge,
            "replayed relations differ from native report")
    # The archived calibration reconstructed this boundary from the notch and
    # interior witness. Older reports did not serialize the boundary point itself.
    boundary = (back.bounds[0], witness[1])
    require(tuple(evidence.get("boundary_witness_xz_mm", boundary)) == boundary,
            "recorded boundary witness differs from trim")
    for label, prove in (("split", split_call), ("merge", merge_call)):
        try:
            prove(boundary)
        except FaceRelationRejected as exc:
            require(str(exc) == evidence[label + "_boundary_rejection"], "boundary rejection changed")
        else:
            raise ValueError("boundary was unexpectedly accepted")
    return {
        "host": report["host"], "original": original_trim, "descendants": descendant_trims,
        "notch_back": back_trim, "merged": merged_trim, "witness_xz_mm": witness,
        "reconstructed_boundary_xz_mm": boundary, "split": split, "merge": merge,
        "boundary_rejections": {label: evidence[label + "_boundary_rejection"]
                                for label in ("split", "merge")},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="original internal/report.json")
    args = parser.parse_args()
    raw = args.report.read_bytes()
    result = replay(json.loads(raw))
    result["source_report_sha256"] = sha256(raw).hexdigest()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
