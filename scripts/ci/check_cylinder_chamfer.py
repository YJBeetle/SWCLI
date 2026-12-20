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


def check_cone(faces, hits, x, y, r, z, sign):
    cone, = [f for f in faces["entities"] if f["surface_kind"] == "cone"
              and math.dist(f["surface_geometry"]["cone"]["axis_direction"], [0, 0, sign]) < 1e-9]
    g = cone["surface_geometry"]["cone"]
    require(math.dist(g["axis_direction"], [0, 0, sign]) < 1e-9
            and abs(g["half_angle_rad"]-math.pi/4) < 1e-9, "cone")
    points = [[x+(r-t)*a, y+(r-t)*d, z-sign*(2-t)] for t in (.25, 1, 1.75)
              for a, d in ((1, 0), (-1, 0), (0, 1), (0, -1))]
    require([c["face_id"] for c in hits["candidates"]] == [cone["entity_id"]]
            and [s["input_mm"] for s in hits["samples"]] == points
            and all(math.dist(s["point_mm"], s["input_mm"]) < 1e-6 for s in hits["samples"]), "samples")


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
        check_cone(faces, hits, x, y, r, z, sign)
        volume = math.pi*((r*r-b*b)*length-4*(r-2/3))
        require(measured["metrics"]["solid_body_count"] == 1
                and abs(measured["metrics"]["volume_mm3"]-volume) < 1e-5, "volume")

    return {e["name"]: e["closed"] for e in writer if "closed" in e}


def verify_pair(folder, sources):
    pid, calls, writer = stage(folder, "cylpair0501",
        "3231e93950f3c9f126e1ff9a598498c21932f2ce6584920ca80b7d353b3e7896")
    other, reads, reader = stage(folder, "cylpairread0501",
        "3ac26bde38aeda62889694b53e933bc11911e2ecfb0143106a63c2119dc23202")
    require(pid != other and len(calls) == 18 and len(reads) == 16, "independent sessions")
    require([e["unchanged"] for e in reader if "unchanged" in e] == ["disk", "tube"], "file changed")
    bad, = [e["refusal"]["result"] for e in writer if "refusal" in e]
    require(not bad["ok"] and not any(bad["mutation"].values())
            and "outer rim" in bad["error"]["message"], "inner rim refusal")
    for i, (name, r, b, length, x, y) in enumerate((("disk", 10, 0, 12, -4, 3), ("tube", 12.5, 4, 7, 5, -2))):
        file, = [e for e in writer if e.get("name") == name and "closed" in e]
        require(file["source"] == sources[name] != file["closed"], "single-end source changed")
        _, original, _, _, edit, first, save, _, _ = calls[i*9:i*9+9]
        _, opened, faces, lower, upper, last, _, _ = reads[i*8:i*8+8]
        require(edit["verification"]["target"] == "cylinder-second-outer-rim"
                and not original["open_mode"]["actual_read_only"] and not original["document"]["modified"]
                and save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
                and not save["document_after"]["modified"] and original["path"] == opened["path"], "edit")
        mode = opened["open_mode"]
        require(mode["actual"] == "resolved" and mode["actual_read_only"] and not mode["view_only"]
                and all(not a["document"]["modified"] for a in (opened, faces, lower, upper, last)), "read")
        require(len(faces["entities"]) == 5 + int(bool(b)), "face count")
        check_cone(faces, lower, x, y, r, 0, -1)
        check_cone(faces, upper, x, y, r, length, 1)
        volume = math.pi*((r*r-b*b)*length-8*(r-2/3))
        for state in (first, last):
            require(state["metrics"]["solid_body_count"] == 1
                    and abs(state["metrics"]["volume_mm3"]-volume) < 1e-5, "two-end volume")


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    sources = verify(directory)
    if "--pair" in sys.argv[2:]:
        verify_pair(directory, sources)
