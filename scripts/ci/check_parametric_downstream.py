"""Offline checks for configuration switching, downstream geometry and repair."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


ARCHIVES = {
    "cross01": "1fd5f912e3360a0abd718ed4127c89fb60b151eee06c2feeb4e191e2c12556c1",
    "downstream01": "b950e3260bf849b145a606b74ec0e646c0b4531c879467e7eaef54b255776452",
    "failure01": "14f6ad783c1443d86fc5a0d0be542a5ddebf9b88ce8049600ef25c467cb57232",
    "recover01": "fc31eba18c402d300fb19df8caeaa48b04568b698438ed2b06497bfc1c4801e9",
    "persist01": "52bb90cb5f1a104aed9403c81431f9a6918eb7224b3e8e75b4ffac87e5411197",
    "readback01": "ae60833c86aeb5d356eb6ee30fae517fe578ee11302ec6c4dec70e82a8a2841c",
}


def edits(events):
    results = [e["raw"] for e in events if "raw" in e]
    for r in results:
        validate_operation_result("document.set-variables", r)
        require(not r["cleanup_errors"], "cleanup failure")
    return results


def verify(folder):
    runs = {}
    for name, digest in ARCHIVES.items():
        failed = name == "failure01"
        pid, events = records(folder, name, digest, int(failed))
        if failed:
            require("AssertionError" in events[-1]["error"], "missing initial fixture failure")
        else:
            require(events[-1] == {"complete": True} and {"business": True} in events, name)
        files = [e for e in events if "closed" in e]
        require(files and all((e["source"] != e["closed"]) == (name == "persist01")
                              for e in files), "unexpected file change")
        runs[name] = pid, events

    cross = runs["cross01"][1]
    wrong, correct = edits(cross)
    require(not wrong["ok"] and not wrong["attempted"] and correct["ok"], "configuration guard")
    frames = [e for e in cross if "conf" in e]
    require([(f["conf"], f["eq"][0]["value"]) for f in frames] ==
            [("P0B", 20), ("默认", 20), ("P0B", 20), ("P0B", 24), ("默认", 24), ("P0B", 24)],
            "configuration sequence")
    for frame in frames:
        x = frame["eq"][0]["value"] / 1000
        a, b = frame["pts"]
        require(math.dist(a, [x, .002, .007]) <= 1e-9 and math.dist(b, [x, .003, .008]) <= 1e-9,
                "stale endpoints")

    downstream = runs["downstream01"][1]
    require([r["ok"] for r in edits(downstream)] == [True, True], "edit failed")
    original, pattern, short, long = [e for e in downstream if "part" in e]
    require(original["x"] == [0, 8, 16] and pattern["x"] == [0, 10, 20]
            and abs(original["volume"] - pattern["volume"]) < 1e-5, "pattern geometry")
    require(short["dim"] == .03 and long["dim"] == .036
            and math.isclose(long["volume"] / short["volume"], 1.2), "loft volume")

    first, = edits(runs["failure01"][1])
    warning, stale, repaired = edits(runs["recover01"][1])
    for r in (first, warning):
        issue, = r["diagnostics"]["issues"]
        require(not r["ok"] and r["attempted"] and r["may_have_changed"]
                and r["completed"] == ["drive", "ForceRebuild3"]
                and (issue["type"], issue["severity"], issue["code"]) == ("LPattern", "warning", 1),
                "missing post-write warning")
    recovery = runs["recover01"][1]
    require([e["checked"][0]["value"] for e in recovery if "checked" in e] == [40]
            and not stale["ok"] and not stale["attempted"] and repaired["ok"]
            and repaired["diagnostics"]["healthy"] and repaired["needs_rebuild"] == 0
            and [e["x"] for e in recovery if "part" in e] == [[0, 8, 16], [0, 10, 20]], "repair")

    writer, written = runs["persist01"]
    reader, opened = runs["readback01"]
    require(writer != reader and [r["ok"] for r in edits(written)] == [True, True], "writer")
    hashes = [e["closed"] for e in written if "closed" in e]
    require(len(hashes) == 2 and hashes == [e["source"] for e in opened if "closed" in e], "reader inputs")
    for tag, target in (("pattern", 9), ("loft", 33)):
        save, = [e["saved"] for e in written if e.get("tag") == tag]
        require(save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
                and not save["document_after"]["modified"], "save")
        diag, = [e["diag"] for e in opened if e.get("tag") == tag]
        variable, linked = diag["parametric"]["equations"]
        require(diag["diagnostics"]["healthy"] and not diag["document"]["modified"]
                and diag["needs_rebuild"] == 0 and variable["global_variable"]
                and not linked["global_variable"] and variable["value"] == linked["value"] == target,
                "reopened equations")
        before, after = [e for e in written if e.get("part") == tag]
        observed, = [e for e in opened if e.get("part") == tag]
        require(after["dim"] == observed["dim"] == target / 1000
                and abs(after["volume"] - observed["volume"]) < 1e-5, "reopened geometry")
        if tag == "pattern":
            require(observed["x"] == [0, 9, 18], "reopened centers")
        else:
            require(math.isclose(observed["volume"] / before["volume"], 1.1), "reopened loft")
    modes = [e["opened"]["open_mode"] for e in opened if "opened" in e]
    require(len(modes) == 2 and all(m["actual"] == "resolved" and m["actual_read_only"]
                                   and not m["view_only"] for m in modes), "reader mode")
    print("Downstream replay passed. Original failure01 task exit remains 1.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
