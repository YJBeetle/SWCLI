"""Run the private fixture generation and independent import stages in order."""

import argparse
import hashlib
import importlib.util
import json
import re
import struct
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
VERIFIER = ROOT / "scripts/ci/verify-custom-drafting-standard.py"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def verify_checkout(expected_head):
    require(re.fullmatch(r"[a-f0-9]{40}", expected_head), "explicit 40-character revision required")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    require(head == expected_head, "expected revision differs from checkout")
    status = subprocess.check_output(
        ["git", "status", "--porcelain", "--", "src", "scripts/ci", "scripts/dev"], cwd=ROOT, text=True,
    )
    require(not status.strip(), "calibration checkout has modified or untracked source")
    return head


def digest(path):
    with path.open("rb") as handle:
        checksum = hashlib.sha256()
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def generation_inputs(folder, expected_head):
    """Bind stage B to a successful stage A and the actual bytes handed off."""
    manifest = read_json(folder / "manifest.json")
    parent = read_json(folder / "report.json")
    require(manifest["source_head"] == expected_head and manifest["mode"] == "generate"
            and manifest["full_acceptance_eligible"] is False, "generation manifest source or scope differs")
    require(parent["success"] is True and parent["cleanup_errors"] == []
            and parent["diagnostic_case"] == "standards-custom-generate", "generation host cleanup was not confirmed")
    receipt = read_json(folder / "fixture-receipt.json")
    fixture = receipt["fixture"]
    name = receipt["native_name"]
    path = Path(fixture["path"])
    require(re.fullmatch(r"SWCLI_Custom_GB_[a-f0-9]{12}", name)
            and path == folder / "custom" / (name + ".sldstd") and not path.is_symlink(),
            "generated fixture path or native name differs")
    require(path.is_file() and digest(path) == fixture["sha256"] and path.stat().st_size == fixture["size"],
            "generated fixture no longer matches its receipt")
    for checked_path in (folder / "fixture-receipt.json", path):
        matches = [row for row in manifest["files"] if row["path"] == checked_path.relative_to(folder).as_posix()]
        require(len(matches) == 1 and matches[0]["sha256"] == digest(checked_path)
                and matches[0]["size"] == checked_path.stat().st_size, "generation manifest file differs")
    return receipt


def verify_import(folder, expected_head, generated):
    manifest = read_json(folder / "manifest.json")
    parent = read_json(folder / "report.json")
    require(manifest["source_head"] == expected_head and manifest["mode"] == "import"
            and manifest["full_acceptance_eligible"] is False, "import manifest source or scope differs")
    require(parent["success"] is True and parent["cleanup_errors"] == []
            and parent["diagnostic_case"] == "standards-custom", "import host cleanup was not confirmed")
    child_file = folder / "custom/report.json"
    rows = [row for row in manifest["files"] if row["path"] == "custom/report.json"]
    require(len(rows) == 1 and rows[0]["sha256"] == digest(child_file)
            and rows[0]["size"] == child_file.stat().st_size, "import child report differs from manifest")
    child = read_json(child_file)
    require(child["success"] is True and child["stage"] == "standards-custom" and len(child["cases"]) == 2,
            "independent import did not complete both drawing cases")
    row = child["cases"][0]["custom"]
    require(row["input"]["sha256"] == generated["fixture"]["sha256"] and row["name"] == generated["native_name"],
            "independent import used a different fixture")
    expected_profile = json.dumps(generated["profile"], sort_keys=True, allow_nan=False)
    require(all(json.dumps(case["custom"]["readonly_profile"], sort_keys=True, allow_nan=False) == expected_profile
                for case in child["cases"]), "independent readonly profile differs from the generated profile")


def first_stage_failure(folder):
    """Show the producer's recorded error without modifying its evidence."""
    candidates = (
        ("custom/report.json", ("failure", "first_call_failure")),
        ("custom-driver/driver.json", ("child_failure", "failure", "child_cleanup_errors")),
        ("custom/report.json", ("cleanup_errors",)),
        ("report.json", ("failure", "cleanup_errors")),
        ("startup-failure.json", ("message",)),
    )
    for relative, keys in candidates:
        try:
            report = read_json(folder / relative)
            for key in keys:
                if report.get(key):
                    return {"record": relative, "field": key, "detail": report[key]}
        except (OSError, ValueError, AttributeError):
            continue
    return {"detail": "No structured cause was recorded. Retain the stage stdout/stderr and return code."}


def run_stages(output, expected_head, swconst, drawing_template):
    output.mkdir(exist_ok=False)
    journal = {"source_head": expected_head, "full_acceptance_eligible": False, "success": False, "stages": []}
    evidence = output / "stages.json"
    common = [sys.executable, "-I", str(VERIFIER), "--expected-head", expected_head,
              "--swconst", str(swconst), "--drawing-template", str(drawing_template)]
    generated = None
    for stage in ("generate", "import"):
        folder = output / stage
        row = {"stage": stage, "output": str(folder), "status": "running"}
        journal["stages"].append(row)
        write_json(evidence, journal)
        try:
            if stage == "generate":
                options = ["--generate-fixture"]
            else:
                fixture = generated["fixture"]
                options = ["--fixture", fixture["path"], "--fixture-sha256", fixture["sha256"],
                           "--expected-name", generated["native_name"]]
            stdout_path = output / (stage + ".stdout.log")
            stderr_path = output / (stage + ".stderr.log")
            with stdout_path.open("xb") as stdout, stderr_path.open("xb") as stderr:
                result = subprocess.run(common + ["--output-dir", str(folder)] + options,
                                        cwd=ROOT, stdout=stdout, stderr=stderr, check=False)
            row["returncode"] = result.returncode
            if result.returncode != 0:
                row["first_failure"] = first_stage_failure(folder)
                raise RuntimeError(f"{stage} verifier returned exit code {result.returncode}")
            if stage == "generate":
                generated = generation_inputs(folder, expected_head)
                row["fixture"] = generated["fixture"]
            else:
                verify_import(folder, expected_head, generated)
                require(generation_inputs(output / "generate", expected_head) == generated,
                        "generation receipt changed during independent import")
            row["status"] = "passed"
            write_json(evidence, journal)
        except Exception as error:
            row["status"] = "failed"
            row.setdefault("first_failure", {"type": type(error).__name__, "detail": str(error)})
            print(f"{stage} failed: {row['first_failure']!r}", file=sys.stderr)
            write_json(evidence, journal)
            return 1
    journal["success"] = True
    write_json(evidence, journal)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--check-source", action="store_true", help="Portable revision and clean-source check only")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--swconst", type=Path)
    parser.add_argument("--drawing-template", type=Path)
    args = parser.parse_args(argv)
    head = verify_checkout(args.expected_head)
    if args.check_source:
        print(json.dumps({"source_head": head, "source_check": "passed", "native_executed": False}))
        return 0
    require(sys.platform == "win32" and 8 * struct.calcsize("P") == 64, "scheduled native Windows x64 Python required")
    require(all((args.output_dir, args.swconst, args.drawing_template)), "explicit output, TLB and drawing template required")
    require(int(version("pywin32").split(".", 1)[0]) >= 312, "pywin32 312 or newer required in this interpreter")
    spec = importlib.util.spec_from_file_location("_custom_stage_path_guard", VERIFIER)
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    verifier.validate_output_path(args.output_dir, Path(r"C:\Workspace"))
    return run_stages(args.output_dir, head, args.swconst, args.drawing_template)


if __name__ == "__main__":
    raise SystemExit(main())
