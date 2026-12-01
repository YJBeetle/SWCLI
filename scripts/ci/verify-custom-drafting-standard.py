"""Manually scheduled Windows generation or calibration of one authentic .sldstd fixture."""

import argparse
import hashlib
import json
import re
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[2]
OWNED_RUNNER = "scripts/ci/verify-document-properties-calibration.py"
CANDIDATE_SOURCES = (
    "src/swcli/_drafting_standard_calibration.py",
    "src/swcli/hosts/windows_document_drafting_standard.py",
    "scripts/ci/verify-custom-drafting-standard.py",
    "scripts/ci/run-custom-drafting-standard-stages.py",
    OWNED_RUNNER,
    "scripts/ci/verify-through-all-calibration.py",
    "scripts/dev/calibrate-document-properties.py",
    "scripts/dev/run-document-properties-calibration.py",
)


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def same_profile(*values):
    return len({json.dumps(value, sort_keys=True, allow_nan=False) for value in values}) == 1


def verify_custom_report(report, expected_name, expected_sha256):
    cases = report.get("cases", [])
    check(len(cases) == 2, "expected import and exported-fixture replay")
    first, replay = (case["custom"] for case in cases)
    for case, row in zip(cases, (first, replay)):
        check(case["kind"] == "drawing" and case["success"] is True and row["success"] is True
              and type(row["load_calls"]) is int and row["load_calls"] == 1 and row["load_return"] is True,
              "incomplete drawing import")
        check(row["name"] == expected_name and row["mutation"] == {"attempted": True, "may_have_changed": True},
              "custom identity or mutation receipt differs")
        check(same_profile(row["saved_profile"], row["readonly_profile"], row["final"], row["after"]),
              "fixed profile failed persistence")
        prefix = "custom-input" if row is first else "custom-export-replay"
        for suffix in ("after", "saved-profile", "readonly-profile"):
            check(row[f"{prefix}.{suffix}"]["name"] == expected_name, "native name failed persistence")
    check(first["input"]["sha256"] == expected_sha256 and first["export_calls"] == 1
          and first["export_return"] is True and replay["export_calls"] == 0
          and first["export"]["sha256"] == replay["input"]["sha256"]
          and same_profile(first["after"], replay["after"]), "custom export replay lineage differs")


def generated_fixture_receipt(report, expected_name, child_output):
    from swcli._drafting_standard_calibration import GENERATION_FIELD, file_info

    cases = report.get("cases", [])
    check(len(cases) == 1 and cases[0]["kind"] == "drawing" and cases[0]["success"] is True,
          "expected one successful owned generation drawing")
    case = cases[0]
    row = case["fixture_generation"]
    check(row["success"] is True and row["baseline_unchanged"] is True and row["expected_name"] == expected_name,
          "generation receipt incomplete")
    methods = ("SetUserPreferenceToggle", "CopyDraftingStandard", "SaveDraftingStandard")
    check(set(row["steps"]) == set(methods) and all(row["steps"][method]["native_return"] is True for method in methods),
          "generation did not finish the three expected native calls")
    check(row["before"]["profile"]["standard"] == {"value": "gb", "native_value": 7}
          and row["copied"]["identity"]["name"] == expected_name
          and same_profile(row["copied"], row["after_export"]), "generation identity or export readback differs")
    before, after = (row[key]["profile"]["observed_defaults"]["annotations"][GENERATION_FIELD]
                     for key in ("before", "after_export"))
    check(type(before["value"]) is bool and after["value"] is (not before["value"])
          and after["value"] is after["native_value"], "generated toggle evidence differs")
    path = child_output / (expected_name + ".sldstd")
    exported = file_info(path)[0]
    fixture = row["fixture"]
    check(Path(fixture["path"]) == path and {key: fixture[key] for key in ("sha256", "size")} == exported,
          "generated fixture bytes differ from child receipt")
    baseline = case["baseline"]
    baseline_path = Path(baseline["path"])
    check(baseline_path.parent == child_output and baseline_path.suffix.casefold() == ".slddrw"
          and file_info(baseline_path)[0] == {"sha256": baseline["sha256"], "size": baseline["size"]},
          "closed generation source drawing bytes differ")
    return {"fixture": row["fixture"], "native_name": expected_name, "profile": row["after_export"]["profile"],
            "toggle": row["toggle"], "source_drawing": {"path": baseline["path"], "sha256": baseline["sha256"],
            "size": baseline["size"], "unchanged_after_close": True}, "revision": report["revision"],
            "full_acceptance_eligible": False}


def run(args, output):
    import pythoncom
    from swcli.hosts.windows import _com_value
    from swcli.hosts.windows_document_preferences_guard import require_native_windows
    import importlib.util

    spec = importlib.util.spec_from_file_location("_owned_standards", ROOT / OWNED_RUNNER)
    owner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(owner)
    harness = owner.load_script("_custom_owned_harness", "scripts/ci/verify-through-all-calibration.py")
    driver = owner.load_script("_custom_watchdog", "scripts/dev/run-document-properties-calibration.py")
    child_output = output / "custom"
    stage = "standards-custom-generate" if args.generate_fixture else "standards-custom"
    generation = None
    require_native_windows()
    calibrator = owner.load_script("_custom_fixture_worker", "scripts/dev/calibrate-document-properties.py")
    check(calibrator.process_ids() == [], "exclusive scheduled run requires no preexisting SLDWORKS process")

    def case_runner(app, directory, constants, plane, reverse, call, case, report, live, *, profile_kind):
        nonlocal generation
        pid = report["host"]["process_id"]
        call("owned-host-user-control", lambda: setattr(app, "UserControl", True))
        check(_com_value(app, "UserControl") is True and _com_value(app, "GetProcessID") == pid,
              "owned host ownership setup failed")
        binding = case["owned_interface"] = {}
        with owner.owned_interface_packet(pythoncom, app, binding, call) as packet:
            worker = SimpleNamespace(output=str(child_output), source_root=str(ROOT),
                script=str(ROOT / "scripts/dev/calibrate-document-properties.py"),
                python=driver.default_python(), attach_pid=pid, stage=stage,
                swconst=str(args.swconst), drawing_template=str(args.drawing_template), font_typeface=None,
                custom_fixture=None if args.generate_fixture else str(args.fixture),
                custom_sha256=args.fixture_sha256, custom_name=args.expected_name,
                isolated_host=True, owned_interface_data=packet)
            code = call("custom-hardened-driver", lambda: owner.run_driver_with_pump(driver, worker, pythoncom.PumpWaitingMessages))
            child_report = child_output / "report.json"
            receipt = json.loads((output / "custom-driver/driver.json").read_text(encoding="utf-8"))
            case["driver"] = receipt
            native = json.loads(child_report.read_text(encoding="utf-8")) if child_report.exists() else {}
            if code != 0:
                failure = native.get("failure") or native.get("first_call_failure") or receipt.get("failure")
                case["first_failure"] = failure
                raise RuntimeError(f"custom calibration failed: {failure!r}")
            owner.verify_group_report(native, receipt, pid, stage)
            if args.generate_fixture:
                generation = generated_fixture_receipt(native, args.expected_name, child_output)
            else:
                verify_custom_report(native, args.expected_name, args.fixture_sha256)
        case["success"] = True

    code = harness.run(output, args.swconst, True, case_runner=case_runner,
                       case_plan=[("custom-sldstd", "front", False)], diagnostic_case=stage)
    if code == 0 and args.generate_fixture:
        check(generation is not None, "owned generation completed without its fixture receipt")
        (output / "fixture-receipt.json").write_text(json.dumps(generation, indent=2) + "\n", encoding="utf-8")
    return code


def validate_output_path(output, workspace):
    check(output.is_absolute() and workspace in output.parents and ".." not in output.parts
          and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", output.name),
          "output must be a new directory beneath the local workspace")
    for parent in output.parents:
        check(parent.exists() or parent.is_symlink(), "output parents must already exist")
        info = parent.lstat()
        check(stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400,
              "output parent cannot be a symlink or reparse point")
        if parent == workspace:
            break
    check(not output.exists() and not output.is_symlink(), "output directory must be unused")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--swconst", type=Path, required=True)
    parser.add_argument("--drawing-template", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--generate-fixture", action="store_true")
    mode.add_argument("--fixture", type=Path)
    parser.add_argument("--fixture-sha256")
    parser.add_argument("--expected-name")
    args = parser.parse_args(argv)
    if args.generate_fixture:
        if args.fixture_sha256 is not None or args.expected_name is not None:
            parser.error("--generate-fixture chooses its own unique name and hashes its native output")
        args.expected_name = "SWCLI_Custom_GB_" + uuid4().hex[:12]
    elif not args.fixture_sha256 or not args.expected_name:
        parser.error("--fixture requires --fixture-sha256 and --expected-name")
    check(sys.platform == "win32", "native execution requires a scheduled Windows window")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    check(re.fullmatch("[a-f0-9]{40}", args.expected_head) and head == args.expected_head,
          "expected head must match this checkout")
    check(not subprocess.check_output(["git", "status", "--porcelain", "--", "src", "scripts/ci", "scripts/dev"],
                                     cwd=ROOT, text=True).strip(), "calibration source tree must be clean")
    sys.path.insert(0, str(ROOT / "src"))
    from swcli._drafting_standard_calibration import fixture_input

    workspace = Path(r"C:\Workspace")
    output = args.output_dir
    validate_output_path(output, workspace)
    for path, suffix in ((args.swconst, ".tlb"), (args.drawing_template, ".drwdot")):
        info = path.lstat()
        check(path.is_absolute() and path.suffix.casefold() == suffix and stat.S_ISREG(info.st_mode)
              and not getattr(info, "st_file_attributes", 0) & 0x400, "invalid installed native input")
    source = None
    if not args.generate_fixture:
        source, _ = fixture_input(args.fixture, args.fixture_sha256, args.expected_name, workspace)
    output.mkdir(exist_ok=False)
    context = {"source_head": head, "mode": "generate" if args.generate_fixture else "import",
               "native_timeout_seconds": 600, "group_timeout_seconds": 1800,
               "full_acceptance_eligible": False, "fixture": source, "expected_native_name": args.expected_name,
               "source_sha256": {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in CANDIDATE_SOURCES}}
    (output / "context.json").write_text(json.dumps(context, indent=2) + "\n", encoding="utf-8")
    try:
        code = run(args, output)
    except Exception as error:
        code = 1
        (output / "startup-failure.json").write_text(json.dumps({"type": type(error).__name__,
            "message": str(error)}, indent=2) + "\n", encoding="utf-8")
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
    files = [{"path": file.relative_to(output).as_posix(), "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
              "size": file.stat().st_size} for file in sorted(output.rglob("*")) if file.is_file()]
    (output / "manifest.json").write_text(json.dumps({**context, "files": files}, indent=2) + "\n", encoding="utf-8")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
