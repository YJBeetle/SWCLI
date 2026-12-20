"""Verify the two SDK-only runs, including lifecycle, sketch links and sampling."""
import hashlib
import json
from pathlib import Path
import sys
import zipfile

from check_hub_cross import check_faces, check_samples
from check_parametric_diagnostics import require
from swcli.result_schemas import validate_operation_result
from verify_hub_sdk import end_face, outer_rim

WRITER = "55abfc967069008b14483b3d7922ce47d0ae7854375b3d74b83c13914bab99fb"
READER = "8d194149fb941bad2e0eb6db64e67214e5872321da3eb850d655371052b15f4d"
MODEL = "11f0e020cc60c71d9749e5ff9914d7870031c16786ecd53c5a70c76edf130133"


def stage(folder, name, sha, *, digest_event="closed", model=MODEL):
    path = folder / (name + ".zip.evidence")
    require(hashlib.sha256(path.read_bytes()).hexdigest() == sha, "archive changed")
    with zipfile.ZipFile(path) as data:
        require(data.testzip() is None and int(data.read(name + "/task.exit")) == 0, "archive or task")
        events = [json.loads(line) for line in data.read(name + "/status.jsonl").splitlines()]
    pid, = [e["owned"]["pid"] for e in events if "owned" in e]
    require({"exit_pid": pid, "code": 0} in events, "CAD exit")
    host, = [e["host"] for e in events if "host" in e]
    stop, = [e for e in events if "stop" in e]
    require(host["owned_by_daemon"] and host["process_id"] == pid and not host["shared_interactive"]
            and stop["worker"] == 0 and stop["stop"]["success"] and not any(e.get("forced") for e in events)
            and {digest_event: model} in events and {"business": True} in events
            and events[-1] == {"complete": True}, "incomplete lifecycle")
    receipts = [e["sdk"] for e in events if "sdk" in e]
    require(len({r["request_id"] for r in receipts}) == len(receipts), "duplicate request")
    results = []
    for reply in receipts:
        result = reply["result"]
        require(reply["success"] and not reply.get("replayed") and result["ok"], "failed operation")
        validate_operation_result(result["action"], result)
        results.append(result)
    require(len({r["session_id"] for r in results}) == 1 and
            len({r["document"]["document_id"] for r in results if "document" in r}) == 1, "binding")
    first, *ops, close, last = results
    require(first["action"] == last["action"] == "document.list" and first["count"] == last["count"] == 0
            and close["action"] == "document.close" and close["closed"] and not close["discard"], "close")
    return pid, ops


def geometry(rows):
    measure, faces, cone_hits, bore_hits = rows
    require([r["action"] for r in rows] == ["document.measure", "entity.list",
            "entity.closest-points", "entity.closest-points"], "geometry calls")
    require(len({r["document"]["update_stamp"] for r in rows}) == 1, "observation changed stamp")
    require(measure["metrics"]["solid_body_count"] == 1, "body count")
    check_faces([f for f in faces["entities"] if f["surface_kind"] != "cone"], 2)
    cone, = [f for f in faces["entities"] if f["surface_kind"] == "cone"]
    points = [[2+r*x, 1+r*y, 16-r] for r in (6.25, 7, 7.75)
              for x, y in ((1, 0), (0, 1), (-1, 0), (0, -1))]
    require([c["face_id"] for c in cone_hits["candidates"]] == [cone["entity_id"]]
            and [s["input_mm"] for s in cone_hits["samples"]] == points
            and max(s["distance_mm"] for s in cone_hits["samples"]) < 1e-6, "cone samples")
    check_samples(bore_hits["samples"])
    return measure["metrics"]["volume_mm3"], cone["surface_geometry"]


def verify(folder):
    writer, created = stage(folder, "hubsdk0501", WRITER)
    reader, reopened = stage(folder, "hubsdkread0501", READER)
    require(writer != reader and len(created) == 23 and len(reopened) == 5, "independent runs")
    require([r["action"] for r in created[:2]] == ["document.create", "document.lease.acquire"], "start")
    features = created[2:-5]
    sketches = [r for r in features if r["action"] in ("sketch.circle", "sketch.circle-on-face")]
    cuts = [r for r in features if r["action"] in ("feature.extrude", "feature.cut-extrude")]
    require(len(sketches) == len(cuts) == 6, "profile count")
    for sketch, cut in zip(sketches, cuts):
        require(sketch.get("sketch", sketch)["sketch_id"] == cut["sketch_id"]
                and cut["rebuilt"] and cut["diagnostics"]["healthy"], "profile linkage")
    require([(c.get("depth_mm"), c["reverse"]) for c in cuts[1:]] ==
            [(None, False), (2, True), (3, True), (None, False), (None, True)], "cut dimensions")
    top, bottom, edges = [r["entities"] for r in features if r["action"] == "entity.list"]
    require(end_face(top, 10, 1) == sketches[2]["entity_id"]
            and end_face(bottom, 0, -1) == sketches[3]["entity_id"]
            and outer_rim(edges) == features[-1]["entity_id"]
            and features[-1]["verification"]["target"] == "cross-drilled-hub-outer-rim", "references")
    save, opened = created[-1], reopened[0]
    require(save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document"]["modified"] and save["output"] == opened["path"], "save")
    mode = opened["open_mode"]
    require(mode["actual_read_only"] and not mode["view_only"] and mode["actual"] == "resolved"
            and all(not r["document"]["modified"] for r in reopened), "reopen")
    before, after = geometry(created[-5:-1]), geometry(reopened[1:])
    require(before == after and before[0] == features[-1]["after_volume_mm3"], "geometry drift")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
