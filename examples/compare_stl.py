"""Compare a local STL to an already open part. See docs/verification/stl-deviation.md."""

import argparse
import json
from pathlib import Path

from swcli.sdk import Client
from swcli.sdk.stl_deviation import compare_stl
from swcli.stl_registration import StlRegistration


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def run(client, mesh, plan):
    faces = dict(plan["faces"])
    if not isinstance(plan["triangle_regions"], list):
        raise ValueError("triangle_regions requires a label array in STL file order")

    def face_plan(row):
        key = f"{row['body_index']}:{row['face_index']}"
        item = faces.pop(key)
        if item["surface_kind"] != row["face"]["surface_kind"]:
            raise ValueError(f"unexpected surface kind at {key}")
        return item["region"], item["probes_mm"]

    report = compare_stl(
        client, mesh, document_id=plan["document_id"], expected_update_stamp=plan["expected_update_stamp"],
        unit=plan["unit"], registration=StlRegistration(plan["rotation"], plan["translation_mm"]),
        triangle_regions=dict(enumerate(plan["triangle_regions"])), samples_per_region=plan["samples_per_region"],
        seed=plan["seed"], face_plan=face_plan, probe_limit_mm=plan["probe_limit_mm"],
        tolerance_mm=plan["tolerance_mm"], match_limit_mm=plan["match_limit_mm"],
    )
    if faces:
        raise ValueError("plan includes faces absent from the observed part")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mesh", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--session", required=True)
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text(encoding="utf-8"), object_pairs_hook=_unique_keys)
    if not isinstance(plan, dict) or any(not isinstance(plan.get(key), dict)
                                         for key in ("faces", "samples_per_region")):
        raise ValueError("plan, faces and samples_per_region must be JSON objects")
    client = Client(endpoint=args.endpoint, session_id=args.session)
    report = run(client, args.mesh, plan)
    print(json.dumps(report, allow_nan=False))
    return 0 if all(stats["all_samples_within"] for direction in ("mesh_to_brep", "brep_to_mesh")
                    for stats in report["summary"][direction].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
