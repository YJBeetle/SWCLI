"""Replay native temporary-body intersections against a separate section integral."""
import hashlib
import json
import math
from pathlib import Path
import sys
import zipfile

from check_parametric_diagnostics import require
from toothed_pair import overlap


def stage(folder, name, sha):
    archive = folder / (name + ".zip.evidence")
    require(hashlib.sha256(archive.read_bytes()).hexdigest() == sha, "archive mismatch")
    with zipfile.ZipFile(archive) as data:
        require(data.testzip() is None and int(data.read(name + "/task.exit")) == 0, "task")
        events = [json.loads(line) for line in data.read(name + "/status.jsonl").splitlines()]
    pid, = [e["owned"]["pid"] for e in events if "owned" in e]
    closed = ({"close_pid": pid, "count": 0} in events or
              any(e.get("worker") == 0 and e.get("stop", {}).get("success") for e in events))
    require({"exit_pid": pid, "code": 0} in events and closed
            and {"business": True} in events and events[-1] == {"complete": True}
            and not any(e.get("forced") for e in events), "lifecycle")
    return pid, events


def check(folder):
    writer, build = stage(folder, "teeth0511", "aa72a79a05ab840801b121649385fb9ae11ab0541250fa4ccaab5bbe46be7396")
    reader, scans = stage(folder, "teethscan0511", "06a256a843e4ba12741dceca5a698403fc190c7ab94e4afb324b56b8d84b6a5f")
    require(writer != reader and {"unchanged": True} in scans, "independent reader")
    parts = [e for e in build if "teeth" in e]
    require([p["teeth"] for p in parts] == [30, 20], "tooth counts")
    for part in parts:
        n = part["teeth"]
        volume = 2*n*(n/2+1)*(n/2-1.25)*math.sin(math.pi/n)
        require(part["faces"] == 2*n+2 and abs(part["volume"]-volume) < 1e-5, "prism geometry")
    reports = [e["scan"] for e in scans if "scan" in e]
    require(len(reports) == 3, "missing phase or reverse scan")
    errors = []
    for report, phase, angles in zip(reports, (3, 3, 6), (list(range(19)), [18, 9, 0], [0, 9, 18])):
        require(report["driver_angles_deg"] == angles and
                [s["angle_deg"] for s in report["samples"]] == angles, "driver angles")
        follower = [phase-2*a/3 for a in angles]
        require(math.dist(report["follower_angles_deg"], follower) < 1e-10, "follower angles")
        for row, angle, other in zip(report["samples"], angles, follower):
            delta = abs(row["overlap_mm3"] - overlap(angle, other))
            require(delta < 1e-5, "overlap")
            errors.append(delta)
    sdk_pid, sdk = stage(folder, "toothsdk0511", "b1cc01519e125af7311bd58e7321b771060ccd6262af4b984fda15029e955158")
    keys, = [e["keys"] for e in build if "keys" in e]
    require(sdk_pid not in (writer, reader) and {"unchanged": keys} in sdk, "SDK inputs")
    replies = [e["sdk"] for e in sdk if "sdk" in e]
    require(all(r["success"] and not r.get("replayed") for r in replies)
            and replies[-1]["result"]["count"] == 0, "SDK lifecycle")
    from swcli.result_schemas import validate_operation_result
    report, = [r["result"] for r in replies if r["result"]["action"] == "assembly.scan-solids"]
    validate_operation_result("assembly.scan-solids", report)
    require(report["driver_gear"]["teeth"] == 20 and report["follower_gear"]["teeth"] == 30
            and report["driver_angles_deg"] == [0, 4.5, 9, 13.5, 18]
            and report["follower_angles_deg"] == [3, 0, -3, -6, -9], "SDK motion")
    for row, other in zip(report["samples"], report["follower_angles_deg"]):
        delta = abs(row["overlap_mm3"] - overlap(row["angle_deg"], other))
        require(delta < 1e-5, "SDK overlap")
        errors.append(delta)
    return max(errors)


if __name__ == "__main__":
    print(check(Path(sys.argv[1])))
