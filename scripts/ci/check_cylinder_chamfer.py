"""Recheck SDK disk and tube receipts against independent analytic geometry."""
import hashlib
import json
import math
from pathlib import Path
import sys
import zipfile

from check_parametric_diagnostics import require
from swcli.result_schemas import validate_operation_result


def stage(folder, name, sha):
    archive = folder / (name + ".zip.evidence")
    require(hashlib.sha256(archive.read_bytes()).hexdigest() == sha, "changed archive")
    with zipfile.ZipFile(archive) as data:
        require(data.testzip() is None and int(data.read(name + "/task.exit")) == 0, "task")
        events = [json.loads(line) for line in data.read(name + "/status.jsonl").splitlines()]
    pid, = [e["owned"]["pid"] for e in events if "owned" in e]
    stop, = [e for e in events if "stop" in e]
    require(stop["stop"]["success"] and stop["worker"] == 0 and {"exit_pid": pid, "code": 0} in events
            and not any(e.get("forced") for e in events) and events[-1] == {"complete": True}, "lifecycle")
    results = []
    for event in events:
        if "sdk" in event:
            reply = event["sdk"]
            r = reply["result"]
            require(reply["success"] and r["ok"] and not reply.get("replayed"), "SDK request")
            validate_operation_result(r["action"], r)
            results.append(r)
    require(all(r["closed"] and not r["discard"] for r in results if r["action"] == "document.close")
            and results[-1]["count"] == 0, "close")
    return pid, results, events


def verify(folder):
    pid, calls, writer = stage(folder, "cylsdk0501",
        "811fd2b3ff69aaefbb24d03045753326c74cf18dcb66ca050a3c16b8ba02d856")
    other, reads, reader = stage(folder, "cylsdkread0501",
        "d49c8edfc77f9c571b74b3eb62c1b0d093884b403a0729c07485b95e47ce429f")
    require(pid != other and [e["unchanged"] for e in reader if "unchanged" in e] == ["disk", "tube"],
            "independent readback")
    bad, = [e["refusal"]["result"] for e in writer if "refusal" in e]
    require(bad["action"] == "feature.chamfer" and not bad["ok"] and not any(bad["mutation"].values())
            and "outer rim" in bad["error"]["message"], "inner rim refusal")
    edits = [r for r in calls if r["action"] == "feature.chamfer"]
    saves = [r for r in calls if r["action"] == "document.save-as"]
    require(len(edits) == len(saves) == 2 and len(reads) == 14, "two parts")
    for i, (r, b, length, x, y, z, sign) in enumerate(((10, 0, 12, -4, 3, 12, 1), (12.5, 4, 7, 5, -2, 0, -1))):
        proof = edits[i]["verification"]
        require(proof["target"] == "cylinder-outer-rim" and math.dist(
            [proof[k] for k in ("outer_radius_mm", "bore_radius_mm", "length_mm")], [r, b, length]) < 1e-6,
            "source dimensions")
        _, opened, faces, hits, measured, close, _ = reads[7*i:7*i+7]
        mode = opened["open_mode"]
        save = saves[i]
        require(save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
                and save["output"] == opened["path"] and mode["actual"] == "resolved"
                and mode["actual_read_only"] and not mode["view_only"] and close["closed"], "reopen")
        require(all(not row["document"]["modified"] for row in (opened, faces, hits, measured)), "dirty")
        cone, = [f for f in faces["entities"] if f["surface_kind"] == "cone"]
        g = cone["surface_geometry"]["cone"]
        require(math.dist(g["axis_direction"], [0, 0, sign]) < 1e-9
                and abs(g["half_angle_rad"]-math.pi/4) < 1e-9, "cone")
        points = [[x+(r-t)*a, y+(r-t)*d, z-sign*(2-t)] for t in (.25, 1, 1.75)
                  for a, d in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        require([c["face_id"] for c in hits["candidates"]] == [cone["entity_id"]]
                and [s["input_mm"] for s in hits["samples"]] == points
                and all(math.dist(s["point_mm"], s["input_mm"]) < 1e-6 for s in hits["samples"]), "samples")
        volume = math.pi*((r*r-b*b)*length-4*(r-2/3))
        require(measured["metrics"]["solid_body_count"] == 1
                and abs(measured["metrics"]["volume_mm3"]-volume) < 1e-5, "volume")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
