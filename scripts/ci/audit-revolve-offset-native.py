"""Audit frozen private offset Windows evidence without opening SOLIDWORKS."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support.revolve_direction import durable, matches_plane_frame, points_match, require
from gate_support.revolve_offset import CASE, CONTROLS, PROFILE, verify_offset_artifacts

RAW_FOLDERS = ("setup", "execution", "evidence-offset-rectangle")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def idle(sample):
    return (sample["session"] == sample["active_console"] == 1
            and sample["processes"] == sample["workspace_ports"] == []
            and type(sample["free_bytes"]) is int and sample["free_bytes"] > 0)


def first_failure(root, native):
    candidates = (
        (native/"report.json", "failure"),
        (native/"native-timeout.json", None),
        (native/"group-timeout.json", None),
        (native/"supervisor-offset-failure.json", None),
        (root/"execution"/"driver-exit.json", None),
        (root/"execution"/"cleanup-inventory-error.json", None),
    )
    for path, field in candidates:
        try:
            if path.is_file():
                value = read(path)
                failure = value.get(field) if field else value
                if failure and not (path.name == "driver-exit.json" and failure.get("returncode") == 0):
                    return dict(path=path.relative_to(root).as_posix(), receipt=failure)
        except (OSError, ValueError, AttributeError):
            pass
    return None


def audit(root, head, wheel_sha256, wheel_filename):
    native = root/"evidence-offset-rectangle"
    execution = root/"execution"
    summary = dict(source_commit=head, wheel_sha256=wheel_sha256, success=False, public_acceptance=False)
    try:
        original = read(root/"original-file-sha256.json")
        files = {path.relative_to(root).as_posix():sha256(path)
                 for name in RAW_FOLDERS for path in (root/name).rglob("*") if path.is_file()}
        require(original == files and bool(files), "copied native original files differ from the collection manifest")
        summary["original_file_count"] = len(files)
        require(read(root/"setup"/"receipt.json") == dict(source_commit=head,wheel_sha256=wheel_sha256),
                "setup receipt does not match the exact source and wheel")
        code = read(execution/"driver-exit.json")["returncode"]
        summary["driver_exit"] = code
        require(type(code) is int and code == 0, "native offset driver did not exit zero")
        for edge in ("before","after"):
            sample = read(execution/f"processes-{edge}.json")
            summary[f"guest_{edge}"] = sample
            require(idle(sample), f"guest Console is not idle at {edge}")
        report = read(native/"report.json")
        proof = read(native/"source-proof.json")
        require(proof == read(native/"source-proof-parent.json")
                and head == proof["source_commit"] == report["source_commit"]
                and proof["wheel_sha256"] == wheel_sha256 and proof["wheel_filename"] == wheel_filename
                and proof["entrypoint"] == "local-windows"
                and proof["profile"] == PROFILE and proof["case"] == CASE
                and proof["planned_controls"] == list(CONTROLS)
                and type(proof["package_files_verified"]) is int and proof["package_files_verified"] > 0,
                "worker and supervisor package or phase provenance differs")
        host = report["host"]
        owned = read(native/"owned-host.json")
        require(report["success"] is True and report["owned_cleanup_completed"] is True
                and report["public_acceptance"] is False and report["full_acceptance_eligible"] is False
                and not report["cleanup_errors"] and not report["evidence_errors"]
                and host["owned"] is True and host["prior_pids"] == [] and host["revision"] == "33.5.0"
                and type(host["process_id"]) is int and host["process_id"] > 0
                and host["process_id"] == owned["identity"]["pid"]
                and owned["expected_image"] == proof["installation"]["executable"],
                "native profile or owned SOLIDWORKS lifecycle proof is incomplete")
        verify_offset_artifacts(native,report)
        for row in report["controls"]:
            sketch = row["fixture"]["sketch"]
            geometry = sketch["geometry_verification"]
            expected_axis = {"missing-axis":None,"misplaced-axis":((1,-5,0),(1,15,0)),
                             "coincident-plane":((0,-5,0),(0,15,0))}[row["name"]]
            same = int(row["name"] != "coincident-plane")
            require(matches_plane_frame(sketch["model_to_sketch_transform"],"front")
                    and row["fixture"]["fixture_plane_identity"] ==
                        dict(forward=dict(ok=True,value=same),reverse=dict(ok=True,value=same))
                    and (geometry["axis_points_mm"] is None if expected_axis is None
                         else points_match(geometry["axis_points_mm"],expected_axis)),
                    "control fixture does not prove its reported axis and plane identity")
        summary.update(success=True, host_pid=host["process_id"], host_revision=host["revision"],
                       package_files_verified=proof["package_files_verified"],
                       model_sha256=report["saved"]["file_sha256"],
                       reopen_mode=report["reopened"]["reopen"]["open_mode"],
                       reopened_metrics=report["reopened"]["measurement"]["metrics"],
                       refusals={row["name"]:row["receipt"]["error"]["type"] for row in report["controls"]})
    except Exception as error:
        summary.update(audit_error=dict(type=type(error).__name__,message=str(error)),
                       first_failure=first_failure(root,native))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collected", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    manifest = read(args.manifest)
    head, wheel = manifest["source_commit"], manifest["wheel"]
    if (manifest.get("profile") != PROFILE or re.fullmatch(r"[0-9a-f]{40}",head) is None
            or re.fullmatch(r"[0-9a-f]{64}",wheel["sha256"]) is None):
        parser.error("invalid frozen offset manifest")
    root = args.collected.resolve(strict=True)
    output = args.output.resolve()
    if root == output or root in output.parents:
        parser.error("write the derived audit outside the collected native originals")
    summary = audit(root,head,wheel["sha256"],wheel["file"])
    durable(output,summary)
    print(json.dumps(summary,ensure_ascii=False))
    return 0 if summary["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
