"""Audit one frozen drawing font-field probe, retaining its first failure."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support import drawing_font_field_probe as probe


require = probe.require
CONTROLS = {"legacy_cas": "Conflict", "scope_cas": "Conflict", "stale_stamp": "Conflict",
            "same_value": "same_value", "same_target": "same_value", "read_only": "ReadOnly"}


def audit(directory, exit_code):
    result = {"ok": False, "exit_code": exit_code, "failure": None}
    try:
        report = json.loads((directory / "report.json").read_bytes())
        result["failure"] = report["failure"]
        result["cleanup_errors"] = report["cleanup_errors"]
        require(type(exit_code) is int and exit_code == 0 and report["success"] is True
                and report["failure"] is None and not report["cleanup_errors"], "The probe did not complete successfully")
        scope, field, value = report["scope"], report["field"], report["value"]
        require(probe.exact(value, probe.FIELDS[field]) and report["preference"] == list(probe.PAIRS[scope]),
                "Field target or native scope binding differs")
        calls = report["calls"]
        require(all(type(calls[key]) is int and calls[key] == 1 for key in ("assignment", "setter", "save"))
                and type(calls["save_flag"]) is int and calls["save_flag"] in (0, 1), "Unexpected native call count")
        require(calls["save_flag"] == int(report["setter_state"]["modified"] is False)
                and report["pre_save_state"]["modified"] is True, "Dirty lifecycle evidence differs")
        require(probe.exact(report["controls"], {name: {"result": reason, "mutation_calls": 0}
                                               for name, reason in CONTROLS.items()}), "Zero-write controls differ")
        writer, reader = (report["hosts"][role] for role in ("writer", "reader"))
        require(all(host["owned"] is True and host["exit_confirmed"] is True and host["revision"] == "33.5.0"
                    and host["visible"] is False and type(host["pid"]) is int and host["pid"] > 0
                    for host in (writer, reader)) and writer["pid"] != reader["pid"],
                "Owned native host exit or independent reopen was not proved")
        for phase, read_only in (("writer", False), ("reader", True)):
            access = report["open"][phase]
            state = report["open_state"][phase]
            require(access["ok"] is True and access["read_only"] is read_only
                    and type(access["api_errors"]) is int and access["api_errors"] == 0
                    and type(access["api_warnings"]) is int and access["api_warnings"] in ((0, 2) if read_only else (0,))
                    and state["read_only"] is read_only and state["modified"] is False
                    and state["active"] is True and state["view_only"] is False and state["detailing"] is False,
                    f"Actual {phase} open access or state differs")
        require(report["save"]["api_saved"] is True and report["save"]["save_attempted"] is True
                and all(type(report["save"][key]) is int and report["save"][key] == 0
                        for key in ("save_errors", "save_warnings")), "SaveAs3 native receipt differs")
        expected_seed = probe.SEED_SHA256[scope]
        require(report["seed"]["sha256"] == probe.digest(directory / (scope + "-work.SLDDRW")) == expected_seed,
                "Working drawing bytes differ from the frozen source")
        output_sha = probe.digest(directory / (scope + "-saved.SLDDRW"))
        require(report["saved"] == {"sha256": output_sha, "read_only": True} and output_sha != expected_seed,
                "Saved bytes differ from the native receipt")
        frames = report["frames"]
        before = frames["baseline"]
        require(probe.exact(before, frames["before_assignment"]) and probe.exact(before, frames["after_buffer"]),
                "The detached buffer changed the live fixture")
        for key in ("after_setter", "pre_save", "reopened_read_only"):
            probe.transition(scope, field, value, before, frames[key])
        require(probe.exact(frames["after_setter"], frames["reopened_read_only"])
                and probe.exact(frames["pre_save"], frames["reopened_read_only"]), "The saved witness differs")
        result.update(ok=True, scope=scope, field=field, value=value, saved_sha256=output_sha,
                      calls=calls, writer=writer["pid"], reader=reader["pid"])
    except (RuntimeError, ValueError, KeyError, OSError, TypeError) as error:
        result["audit_error"] = str(error)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--worker-exit", type=int, required=True)
    args = parser.parse_args()
    result = audit(args.output, args.worker_exit)
    print(json.dumps(result, indent=2))
    return int(not result["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
