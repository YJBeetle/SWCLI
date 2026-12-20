"""Offline replay of the pinned 0571 SDK responses. No CAD or host imports."""
import argparse
import hashlib
import io
import json
import math
from pathlib import Path
from zipfile import ZipFile

PINS = {
    "quartic0571": "9c837b37c8099df2c25369c8d9c613c828e774363d89fcb6c47caeaff336bfc2",
    "quarticread0571": "5ce8adfb63bd22329b7d3fd9ef67050418620d784858d80aeac957d15977857b",
}
CLOSED = "03394437c5dd659e28ab3a8f7f5006802cd811ce8e8098ef231949331e540464"
OLD = '2.7+"bulge"*t*(1-t)*(1-t*(1-t))'
NEW = '2.7+"bulge"*t*(1-t)*(1-0.03*(4*t*(1-t))^5)'


def check(condition, label):
    if not condition:
        raise ValueError(label)


def load(path, name):
    raw = Path(path).read_bytes()
    check(hashlib.sha256(raw).hexdigest() == PINS[name], "archive SHA256")
    with ZipFile(io.BytesIO(raw)) as archive:
        check(sorted(archive.namelist()) == [name+"/status.jsonl", name+"/task.exit"]
              and archive.testzip() is None, "archive members or CRC")
        check(archive.read(name+"/task.exit").strip() == b"0", "task exit")
        return [json.loads(line) for line in archive.read(name+"/status.jsonl").splitlines()]


def radius(t, edited):
    q = t*(1-t)
    return 2.7 + 2*q*(1 - (0.03*(4*q)**5 if edited else q))


def frame(reply, edited):
    data, diag = reply["parametric"], reply["diagnostics"]
    tree = data["features"]
    check(diag["healthy"] is True and diag["truncated"] is False and diag["issues"] == []
          and diag["issue_count"] == reply["needs_rebuild"] == 0
          and diag["scanned_feature_count"] == len(tree) == 29, "health")
    check(data["scope"] == "tree_end" and data["first_rolled_back_index"] is None
          and data["configuration"] == "默认" and data["update_stamp"] == reply["document"]["update_stamp"]
          and all(f["rolled_back"] is False and f["suppressed"] is False for f in tree[-4:])
          and [f["kind"] for f in tree[-4:]] == ["3DProfileFeature", "BlendCut", "3DProfileFeature", "CirPattern"],
          "tree")
    check(data["equations"] == [dict(index=0, expression='"bulge"= 2', value=2,
                                     global_variable=True, configuration_option=2)], "bulge")
    curve, = [c for f in tree for c in f.get("equation_curves", [])]
    check(tree[-4]["equation_curves"] == [curve] and curve["segment_id"] == [1, 2]
          and curve["xyz"] == [NEW if edited else OLD, "30*t", "0*t"]
          and curve["parameter_range"] == [0, 1] and curve["angle_range"] is False
          and curve["rotation_and_offsets"] == [0]*3 and curve["locked"] == [False, False], "curve")
    ends, samples = curve["endpoints_m"], curve["domain_quartiles_m"]
    check(len(ends) == 2 and len(samples) == 3, "curve sample count")
    for i, point in enumerate([ends[0], *samples, ends[1]]):
        t = point[1]/.03 if 0 < i < 4 else i/4
        tol = 5e-7 if edited and 0 < i < 4 else 1e-9
        check(abs(t-i/4) < .001 and math.dist(point, (radius(t, edited)/1000, .03*t, 0)) <= tol,
              "curve sample or endpoint")
    return [(f["index"], f["name"], f["kind"], f["rolled_back"], f["suppressed"]) for f in tree], curve["length_m"]


def samples(batches, dirty):
    check(len(batches) == 6, "batch count")
    mapping, hits, controls = {}, [], []
    for batch, result in enumerate(batches):
        t, target = (1+batch//2)/4, batch % 2 == 0
        obs = result["observation"]
        check(obs["unchanged"] is True and obs["before"] == obs["after"]
              and obs["before"] == dict(configuration="默认", update_stamp=283, modified=dirty,
                                        editing=False, foreground_present=True), "observation")
        body, = result["bodies"]
        check(result["body_count"] == 1 and result["face_count"] == len(body["faces"]) == 23
              and result["coordinate_system"] == "part-model" and result["distance_kind"] == "unsigned"
              and len(result["samples"]) == 20, "sample coverage")
        for i, s in enumerate(result["samples"]):
            angle, r = math.pi*i/10, radius(t, target)
            expected = (r*math.cos(angle), 30*t, r*math.sin(angle))
            idx = s["face_index"]
            check(type(idx) is int and 0 <= idx < 23 and body["faces"][idx]["surface_kind"] == "unclassified"
                  and s["body_index"] == 0 and s["tied_faces"] == 1 and mapping.setdefault(i, idx) == idx,
                  "local face assignment")
            dist = math.dist(s["input_mm"], s["point_mm"])
            check(math.dist(expected, s["input_mm"]) < 1e-9 and abs(dist-s["distance_mm"]) < 1e-9,
                  "coordinates or distance")
            check(dist < .01 if target else dist > .05, "target or quartic control")
            (hits if target else controls).append(dist)
    check(len(set(mapping.values())) == 20, "distinct faces")
    return dict(target_count=len(hits), control_count=len(controls), max_target_mm=max(hits),
                min_control_mm=min(controls))


def phase(rows, reader):
    host, owned = rows[0]["host"], rows[0]["owned"]
    pid = owned["pid"]
    check(host["owned_by_daemon"] is True and host["shared_interactive"] is False
          and host["process_id"] == pid > 0 and host["revision"] == "33.5.0", "owned CAD")
    closed, business, stop, exited, done = rows[-5:]
    check(closed == {"closed": CLOSED} and business == {"business": True}
          and stop["stop"]["success"] is True and stop["stop"]["result"]["stopping"] is True
          and stop["worker"] == 0 and exited == dict(exit_pid=pid, code=0) and done == {"complete": True}, "exit")
    replies = [row["sdk"] for row in rows[1:-5]]
    results = [x["result"] for x in replies]
    actions = ["document.list", "document.open", "document.diagnose"]
    if not reader:
        actions += ["document.lease.acquire", "document.set-curve"]
    actions += ["entity.closest-points"]*6 + ([] if reader else ["document.save"])
    actions += ["document.close", "document.list"]
    check([x["action"] for x in results] == actions, "SDK sequence")
    session = results[0]["session_id"]
    check(session and len(set(x["request_id"] for x in replies)) == len(actions)
          and all(x["success"] is True for x in replies)
          and all(x["ok"] is True and x["session_id"] == session for x in results), "SDK responses")
    for listing in [results[0], results[-1]]:
        check(listing["documents"] == [] and listing["count"] == 0 and listing["current_document_id"] is None,
              "empty host")
    opened, close = results[1], results[-2]
    mode, doc = opened["open_mode"], opened["document"]
    check(opened["read_only"] is reader and mode["actual_read_only"] is reader and mode["view_only"] is False
          and mode["actual"] == "resolved" and opened["api_errors"] == opened["api_warnings"] == 0
          and close["closed"] is True and close["discard"] is False, "open/close")
    for i, result in enumerate(results[1:-1], 1):
        d = result["document"]
        check(d["document_id"] == doc["document_id"] and d["type"] == 1 and d["path"] == opened["path"]
              and d["modified"] is (not reader and 4 <= i <= 11)
              and d["update_stamp"] == (254 if not reader and i < 4 else 283), "document state")
    tree, length = frame(results[2], reader)
    if not reader:
        lease, edit, save = results[3]["lease"], results[4], results[-3]
        check(lease["lease_id"] and lease["session_id"] == session and lease["document_id"] == doc["document_id"],
              "lease")
        check(edit["attempted"] is True and edit["may_have_changed"] is True and edit["cleanup_errors"] == []
              and edit["completed"] == ["SetEquationParameters2", "ForceRebuild3"], "edit")
        after_tree, after_length = frame(edit, True)
        check(tree == after_tree and after_length > length > 0, "transition")
        length = after_length
        after = save["document_after"]
        check(save["api_saved"] is True and save["save_errors"] == save["save_warnings"] == 0
              and after["modified"] is False and after["path"] == doc["path"] and after["update_stamp"] == 283,
              "save")
    stats = samples([x for x in results if x["action"] == "entity.closest-points"], not reader)
    return pid, owned["creation_filetime"], session, doc["path"], tree, length, stats


def review(writer, reader):
    w, r = phase(writer, False), phase(reader, True)
    check(w[0] != r[0] and w[1] < r[1] and w[2] != r[2] and w[3] != r[3], "independent reader")
    check(w[4] == r[4] and abs(w[5]-r[5]) < 1e-9, "reopened curve")
    return dict(writer_pid=w[0], reader_pid=r[0], writer=w[6], reader=r[6],
                reported_closed_sha256=CLOSED, source_bytes_verified=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("writer")
    parser.add_argument("reader")
    args = parser.parse_args()
    print(json.dumps(review(load(args.writer, "quartic0571"), load(args.reader, "quarticread0571")), indent=2))
