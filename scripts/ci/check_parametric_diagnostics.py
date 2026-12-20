"""Replay the shared two-configuration part observations, including the failed reader."""
import hashlib
import json
from pathlib import Path
import sys
import zipfile

from jsonschema import Draft202012Validator
from swcli.result_schemas import _PARAMETRIC


def require(condition, message):
    if not condition:
        raise ValueError(message)


def records(folder, name, expected, exit_code):
    path = folder / (name + ".zip.evidence")
    require(hashlib.sha256(path.read_bytes()).hexdigest() == expected, "archive changed")
    with zipfile.ZipFile(path) as data:
        require(data.testzip() is None, "corrupt archive")
        require(int(data.read(name + "/task.exit")) == exit_code, "task result")
        events = [json.loads(line) for line in data.read(name + "/status.jsonl").splitlines()]
    pid, = [e["owned"]["pid"] for e in events if "owned" in e]
    require({"exit_pid": pid, "code": 0} in events and {"close_pid": pid, "count": 0} in events,
            "CAD did not exit cleanly")
    return pid, events


def verify(folder):
    writer, events = records(folder, "edit01",
        "5dc9344850b30eda99ebb6fe4f87d8a9b248ff28c33aeba2e792cdd249d742bf", 0)
    reader, opened = records(folder, "read01",
        "6aa28519a82c72127dd13590b553a7b87b5d2e8163d663a54e61a71eb928938a", 1)
    require(writer != reader and events[-1] == {"complete": True}
            and "AssertionError" in opened[-1]["error"], "unexpected run status")
    frames = {e["tag"]: e["frame"] for e in events if "tag" in e}
    result, = [e["result"] for e in opened if "result" in e]
    reopened = result["parametric"]
    for frame in [*frames.values(), reopened]:
        Draft202012Validator(_PARAMETRIC).validate(frame)
    rolled = frames["rolled"]
    last = rolled["features"][-1]
    require(rolled["scope"] == "rolled_back" and rolled["first_rolled_back_index"] == last["index"]
            and last["rolled_back"] and not last["suppressed"] and "equation_curves" not in last,
            "wrong rollback boundary")
    require(frames["start"]["features"] == frames["restored"]["features"], "restore failed")
    require({"ordinary": True} in events and next(e["needs"] for e in events
            if e.get("tag") == "ordinary") == 0, "ordinary rebuild result")
    for tag, x, z in [("start", .012, .003), ("ordinary", .012, .003),
                      ("force", .016, .003), ("edited", .016, .005)]:
        frame = frames[tag]
        require(frame["scope"] == "tree_end" and frame["equations"][0]["value"] ==
                (12 if tag == "start" else 16), "equation or scope")
        curves = [f["equation_curves"][0] for f in frame["features"] if f.get("equation_curves")]
        require([c["endpoints_m"][1] for c in curves] == [[x, .002, .003], [x, .003, z]], tag)
    save, = [e["save"] for e in events if "save" in e]
    require(save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and save["document_after"]["modified"] is False, "save")
    model, = [e["closed"] for e in events if "closed" in e]
    require({"closed": model, "source": model} in opened and result["ok"]
            and not result["document"]["modified"] and any(e.get("opened", {}).get("read_only")
            for e in opened), "reader state")
    # A single known spelling change in this fixture. Never normalize user expressions for writes.
    expected = frames["edited"]
    row, = expected["equations"]
    require(row["expression"] == '"span" = 16', "unexpected source expression")
    require(reopened == dict(expected, equations=[dict(row, expression='"span"= 16')]),
            "additional drift on reopen")
    print("Observation replay passed. Original reader task exit remains 1.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
