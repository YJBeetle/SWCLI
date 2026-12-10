"""Check the existing property fixture receipts without inferring native provenance."""

import argparse
import hashlib
import json
import math
from pathlib import Path, PureWindowsPath
import re


FIXTURE = {
    "Chinese Name": (30, "测试零件"),
    "English Name": (30, "Property fixture"),
    "Drawing No": (30, ""),
    "Quantity": (3, "42"),
    "Approved": (11, "Yes"),
}
CASES = (("part", 1, "SLDPRT"), ("assembly", 2, "SLDASM"))
CASE_CALLS = (
    ["create-properties-fixture", "document-property-manager", "read-template-document-properties",
     "read-template-configuration-properties"]
    + ["seed-document-property-" + name for name in FIXTURE]
    + ["seed-configuration-shadow", "create-foreground", "list-properties"]
    + ["lookup-" + name for name in FIXTURE]
    + ["lookup-missing", "close-foreground", "save-properties", "close-properties-fixture",
       "prove-fixture-closed", "reopen-properties-readonly", "observe-reopened-native-state",
       "read-reopened-properties", "close-reopened-properties", "prove-fixture-cleanup"]
)
PLAN = (["read-official-swconst", "acquire-owned-host", "wait-ready", "capture-owned-process"]
        + CASE_CALLS * len(CASES) + ["ExitApp", "WaitForOwnedProcess", "CloseProcessHandle", "CoUninitialize"])


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_trace(path, result):
    begins = []
    active = None
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            require(line.endswith("\n"), f"truncated trace line {number}")
            row = json.loads(line)
            call, phase = row["call"], row["phase"]
            require(isinstance(call, str) and bool(call), f"invalid trace call at line {number}")
            if phase == "error" and result["first_failure"] is None:
                result["first_failure"] = row
            if phase == "begin":
                require(active is None, f"overlapping trace begin at line {number}")
                begins.append(call)
                active = call, row["time"]
            else:
                require(phase in ("end", "error") and active is not None and active[0] == call,
                        f"unpaired trace terminal at line {number}")
                if phase == "end":
                    elapsed = row["time"] - active[1]
                    require(math.isfinite(elapsed) and 0 <= elapsed <= 600,
                            f"invalid call duration at line {number}")
                active = None
    require(active is None, "unfinished trace call")
    require(begins == PLAN, "missing or out-of-order preparation, reopen or owned-exit trace boundaries")
    require(result["first_failure"] is None, "trace or report records a failure")


def verify_case(root, case, kind, native_type, suffix):
    path = root / ("properties." + suffix)
    require(case["kind"] == kind and case["success"] is True, "fixture plan failed or differs: " + kind)
    require(case["template_document_properties"] == case["template_configuration_properties"] == [],
            "empty template property baselines missing: " + kind)
    if "template_input" in case:
        template = case["template_input"]
        require(template["path"] == case["creation"]["template"]["path"]
                and re.fullmatch(r"[0-9a-f]{64}", template["sha256"])
                and template["sha256"] == case["template_final_sha256"],
                "explicit fixture template receipt differs: " + kind)
    require(path.is_file() and not path.is_symlink(), "saved copy missing or linked: " + kind)
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    require(len(raw) >= 512 and case["file_sha256"] == case["reopened_file_sha256"] == digest,
            "saved copy SHA-256 differs: " + kind)
    save, reopen = case["save"], case["reopen"]
    save_path = PureWindowsPath(save["document"]["path"])
    require(save["ok"] is True and save["api_saved"] is True
            and save["save_errors"] == save["save_warnings"] == 0
            and save_path.is_absolute() and save_path.name.lower() == path.name.lower()
            and save["artifact"]["size_bytes"] == len(raw), "invalid save receipt: " + kind)
    require(type(case["closed_document_count"]) is int and case["closed_document_count"] == 0,
            "source still open before reopen: " + kind)
    state = case["reopened_native_state"]
    require(reopen["ok"] is True and reopen["read_only"] is True
            and reopen["api_errors"] == reopen["api_warnings"] == 0
            and PureWindowsPath(reopen["document"]["path"]) == PureWindowsPath(state["path"]) == save_path
            and state["type"] == native_type and state["read_only"] is True and state["modified"] is False,
            "independent native read-only reopen not recorded: " + kind)
    listing, reopened = case["listing"], case["reopened_properties"]
    before, after = listing["document"], reopened["document"]
    require(all(re.fullmatch(r"d-[0-9a-hjkmnp-tv-z]{6}", doc["document_id"]) for doc in (before, after))
            and before["document_id"] != after["document_id"], "missing fresh registration: " + kind)
    require(before["active"] is False and before["current"] is False
            and case["state_before"] == case["state_after"], "background state changed: " + kind)
    rows = listing["properties"]
    require(listing["ok"] is True and reopened["ok"] is True and len(rows) == len(FIXTURE)
            and {row["name"]: (row["type_code"], row["raw_value"]) for row in rows} == FIXTURE
            and rows == reopened["properties"], "fixture properties or reopened values differ: " + kind)
    require(type(case["final_document_count"]) is int and case["final_document_count"] == 0,
            "fixture did not clear the owned document catalog: " + kind)


def audit(root):
    """Return structural completeness and preserve the producer's first failure."""
    root = Path(root)
    result = dict(scope="evidence-structure-only", structure_complete=False,
                  source_provenance_verified=False, native_acceptance_verified=False,
                  full_acceptance_eligible=False,
                  owned_process_wait_recorded=False, process_exit_code_measured=False,
                  first_failure=None, errors=[])
    report = {}
    try:
        report = json.loads((root / "report.json").read_text(encoding="utf-8"))
        require(isinstance(report, dict), "invalid property report object")
        result["first_failure"] = report.get("failure")
    except (OSError, ValueError) as error:
        result["errors"].append(str(error))
    try:
        verify_trace(root / "trace.jsonl", result)
        result["owned_process_wait_recorded"] = True
    except (OSError, ValueError, KeyError, TypeError) as error:
        result["errors"].append(str(error))
    if not result["errors"]:
        try:
            require(report["diagnostic_case"] == "document-properties-calibration"
                    and report["full_acceptance_eligible"] is False and report["success"] is True
                    and report["cleanup_errors"] == [], "property calibration or cleanup failed")
            host = report["host"]
            require(type(host["process_id"]) is int and host["process_id"] > 0
                    and isinstance(host["revision"], str) and bool(host["revision"])
                    and host["visible"] is False, "owned hidden host receipt missing")
            cases = report["cases"]
            require(len(cases) == len(CASES), "property fixture plan differs")
            for case, spec in zip(cases, CASES):
                verify_case(root, case, *spec)
        except (OSError, ValueError, KeyError, TypeError) as error:
            result["errors"].append(str(error))
    result["structure_complete"] = not result["errors"]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    result = audit(parser.parse_args().evidence)
    print(json.dumps(result, ensure_ascii=True))
    raise SystemExit(0 if result["structure_complete"] else 1)
