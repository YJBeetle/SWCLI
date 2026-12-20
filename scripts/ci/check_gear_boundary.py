"""Offline comparison of the two pinned SDK traces and ideal prism geometry."""
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import zipfile

from toothed_pair import _width, overlap, profile

PINS = {
    "toothsdk0572": "3e741916992cb00c14eeed89dc795451f11e0262d33e9d5cd8482606bf6547d8",
    "toothsdk0573": "0ed0e18248df84439f9c2854fb10c2231a540f1bd8ca127fe5fdfc9b6fc21b02",
}
LIMITS = (10.99, 12.99)
BOUND = math.degrees(math.acos(LIMITS[0]/11))


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def section(angle):
    """Extreme x gap is attained if the prism edges share a z interval."""
    require(-9 <= angle <= 9, "outside one pitch")
    x, y = max(profile(20, angle))
    width = _width(profile(30, angle*2/3), (14.2, 16.2), y)
    require(width > 0, "no common axial section")
    return LIMITS[0] - x, width, overlap(angle, -angle*2/3, LIMITS)


def read(folder, name, code):
    path = folder / (name + ".zip.evidence")
    require(hashlib.sha256(path.read_bytes()).hexdigest() == PINS[name], "archive hash")
    with zipfile.ZipFile(path) as data:
        require(data.testzip() is None and int(data.read(name + "/task.exit")) == code, "task exit")
        events = [json.loads(line) for line in data.read(name + "/status.jsonl").splitlines()]
    pid, = [e["owned"]["pid"] for e in events if "owned" in e]
    require({"exit_pid": pid, "code": 0} in events and not any(e.get("forced") for e in events)
            and any(e.get("worker") == 0 and e["stop"]["success"] for e in events), "cleanup")
    require(("error" in events[-1]) if code else (events[-1] == {"complete": True}), "terminal event")
    keys, = [e["unchanged"] for e in events if "unchanged" in e]
    replies = [e["sdk"] for e in events if "sdk" in e]
    require(len(keys) == 3 and replies[-1]["result"]["count"] == 0, "sources or closure")
    scan, = [r for r in replies if r["result"]["action"] == "assembly.scan-solids"]
    require(not scan.get("replayed") and scan["success"] is (code == 0)
            and scan["result"]["ok"] is (code == 0), "response status")
    return scan, keys


def verify_success(result):
    require(result["adaptive_depth"] == 6 and result["angles_deg"] == [-9, 9]
            and result["follower_offset_mm"] == 1.79 and result["continuous_clearance_verified"] is False,
            "wrong depth or fixture")
    angles = sorted([0] + [s*a for s in (-1, 1) for a in (9, 4.5, 2.25, 3.375, 2.8125, 2.53125, 2.390625)])
    require([row["angle_deg"] for row in result["samples"]] == result["driver_angles_deg"] == angles
            and result["follower_angles_deg"] == [-a*2/3 for a in angles], "grid")
    run, = result["hit_runs"]
    require(run["entry_deg"] == [-2.53125, -2.390625] and run["exit_deg"] == [2.390625, 2.53125]
            and run["entry_deg"][0] < -BOUND < run["entry_deg"][1]
            and run["exit_deg"][0] < BOUND < run["exit_deg"][1], "brackets")
    errors = []
    for row in result["samples"]:
        a = row["angle_deg"]
        volume = overlap(a, -a*2/3, LIMITS)
        error = abs(volume-row["overlap_mm3"])
        require(error < 1e-8 and bool(row["piece_count"]) == (volume > 0) == (abs(a) < BOUND), "volume")
        errors.append(error)
    return max(errors)


def diagnose(reply):
    result = reply["result"]
    require(not reply["success"] and not result["ok"] and "samples" not in result
            and result["error"]["message"] == reply["error"]["message"], "expected rejection")
    match = re.fullmatch(r"inconsistent interference response: hit=True, faces=\(0, 0\), bodies=0 "
                         r"\(travel_deg=([-.0-9]+), driver_deg=([-.0-9]+), follower_deg=([-.0-9]+)\)",
                         reply["error"]["message"])
    require(match, "unexpected native error")
    travel, driver, follower = map(float, match.groups())
    require(travel == driver < -BOUND and follower == -driver*2/3, "reported angles")
    gap, width, volume = section(driver)
    require(gap > 0 and volume == 0, "expected ideal separation")
    level = (abs(driver)/9).as_integer_ratio()[1].bit_length()-1
    require(level == 9, "unexpected bisection level")
    return dict(native_status="rejected", task_exit=1, travel_deg=travel, failed_level=level,
                outside_deg=abs(driver)-BOUND, ideal_gap_mm=gap, shared_z_mm=width,
                target_width_deg=9/1024, target_reached=False)


def check(folder):
    good, keys = read(folder, "toothsdk0572", 0)
    bad, other = read(folder, "toothsdk0573", 1)
    require(keys == other, "source hashes differ")
    return dict(ideal_boundary_abs_deg=BOUND, depth6_max_error_mm3=verify_success(good["result"]),
                depth6_width_deg=9/64, depth10=diagnose(bad))


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1])), indent=2))
