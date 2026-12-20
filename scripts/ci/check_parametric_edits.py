"""Replay synthetic P0 evidence without launching CAD or executing archive contents."""
import json
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


def endpoints(points, expected):
    require(len(points) == len(expected) and all(
        math.dist(point, target) <= 1e-9 for point, target in zip(points, expected)
    ), "endpoint mismatch in metres")


def transport(folder, name, digest):
    import hashlib
    import zipfile

    path = folder / (name + ".zip.evidence")
    require(hashlib.sha256(path.read_bytes()).hexdigest() == digest, "archive changed")
    with zipfile.ZipFile(path) as data:
        require(data.testzip() is None and int(data.read(name + "/task.exit")) == 0, "archive or exit")
        events = [json.loads(line) for line in data.read(name + "/status.jsonl").splitlines()]
    pid, = [e["owned"]["pid"] for e in events if "owned" in e]
    require({"exit_pid": pid, "code": 0} in events and {"business": True} in events and
            any(e.get("worker") == 0 and e["stop"]["success"] for e in events) and
            events[-1] == {"complete": True}, "transport lifecycle")
    replies = [e[k] for e in events for k in ("sdk", "mcp") if k in e]
    require(all(r["success"] and r["result"]["ok"] for r in replies), "client refusal")
    return pid, events, [r["result"] for r in replies]


def verify(folder):
    _, flags = records(folder, "flag02", "d9afb926d6eb66ee2f298a231d2d0b9dd07b46e07ace6e1fc857079c9fbf1c3b", 0)
    require([e["disabled"] for e in flags if "flags" in e] == [0, 1], "disabled count")
    refusal, = [e["raw"] for e in flags if "raw" in e]
    require(not refusal["ok"] and not refusal["attempted"] and
            "disabled equations" in refusal["error"]["message"], "disabled guard")

    _, batch = records(folder, "batch03", "a6d20885a054a3472115d68e59d4d002275a2ba0113c7cab797a49e99f9e530f", 1)
    failed, normal, stale, edited = [e["raw"] for e in batch if "raw" in e]
    for result in (failed, normal, stale, edited):
        validate_operation_result(result["action"], result)
        require(not result["cleanup_errors"], "cleanup")
    require(not failed["ok"] and failed["error"]["message"] == "injected pre-rebuild failure"
            and normal["ok"] and failed["restored"] and normal["restored"], "rollback")
    require(not stale["ok"] and not stale["attempted"] and not stale["completed"], "stale second row")
    require(edited["ok"] and edited["completed"] == ["span", "高度", "ForceRebuild3"], "batch")
    ends, = [e["ends"] for e in batch if "ends" in e]
    endpoints(ends, [[.018, .002, .006], [.018, .003, .006]])
    require("AssertionError" in batch[-1]["error"], "retain original fixture failure")

    writer, events, results = transport(folder, "clients02", "2ac8a91c14bdebb3aa92a11fd391556d358c02a5642fa232a437f58ed9189182")
    cli, = [e for e in events if "cli" in e]
    changed = json.loads(cli["out"])
    require(cli["cli"] == 0 and changed["ok"] and changed["action"] == "document.set-variables"
            and changed["completed"] == ["span", "ForceRebuild3"], "CLI edit")
    require([k for e in events for k in ("sdk", "mcp") if k in e and
             e[k]["result"]["action"] == "document.set-curve"] == ["sdk", "mcp"], "curve routes")
    save, = [r for r in results if r["action"] == "document.save"]
    require(save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document_after"]["modified"], "save")
    key, = [e["closed"] for e in events if "closed" in e]
    reader, events, results = transport(folder, "verify02", "9456e7ea2996023a25ff6c1f9cd86cab6515c63bee2668e4e488c0dc33b3b6b0")
    opened, checked, closed = results
    mode = opened["open_mode"]
    require(writer != reader and mode["actual_read_only"] and not mode["view_only"]
            and mode["actual"] == "resolved" and not opened["document"]["modified"], "independent reader")
    frame = checked["parametric"]
    require(frame["configuration"] == "P0B" and frame["equations"][0]["value"] == 20
            and checked["diagnostics"]["healthy"] and checked["needs_rebuild"] == 0, "reader state")
    curves = [c for f in frame["features"] for c in f.get("equation_curves", [])]
    require([c["xyz"][2] for c in curves] == ["7*t", "8*t"], "reader equations")
    endpoints([c["endpoints_m"][1] for c in curves], [[.020, .002, .007], [.020, .003, .008]])
    require(closed["action"] == "document.close" and {"closed": key, "source": key} in events, "file changed")
    print("P0 replay OK. batch03 retains task exit 1. Independent reader verified", key)


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
