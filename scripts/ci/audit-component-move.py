"""Offline business and owned-process checks. Packet identity is checked separately."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path, PureWindowsPath
import zipfile


def require(condition, message):
    if not condition:
        raise ValueError(message)


def vector(actual, expected):
    require(len(actual) == len(expected) and all(
        type(a) in (float, int) and math.isfinite(a) and abs(a-b) <= 1e-10
        for a, b in zip(actual, expected)), "pose or basis differs")


def points(actual, pose):
    require(len(actual) == 4, "missing point")
    vector(actual[0], pose[9:12])
    for i in range(3):
        vector(actual[i+1], [pose[9+j] + .01*pose[3*i+j] for j in range(3)])


def check_plate(plate, turned):
    # Analytic check in mm. The plate and bore retain their common mid-plane.
    hole = math.pi * 9
    area = 1200 - hole
    axis = plate["cylinder_m"]
    require(len(axis) == 7 and all(type(n) in (float, int) and math.isfinite(n) for n in axis),
            "invalid bore")
    vector([axis[0], axis[1], *axis[3:5], abs(axis[5]), axis[6]], [.004, .005, 0, 0, 1, .003])
    vector(plate["centroid_m"], [-.004*hole/area, -.005*hole/area, .005])
    vector([plate["volume_m3"]], [area * 1e-8])
    fixed, floating = plate["world_bores_m"]
    vector(fixed, [.004, .005, 0])
    vector(floating, [.035, -.008, .030] if turned else [.044, -.007, .030])


def check_motion(preview, move, *, asymmetric=False):
    require(all(move[k] is True for k in ("success", "attempted", "returned", "rebuild"))
            and move["public_acceptance"] is False, "incomplete move")
    require(move["writer"]["fixed"] == "fixed target" and move["writer"]["stale"] == "stale writer stamp",
            "missing writer controls")
    fixed, moving = preview["components"]
    require(fixed["name"] != moving["name"] == preview["target"] == move["target"]
            and fixed["fixed"] is True and moving["fixed"] is False, "wrong target")
    # Independent analytic control for the generated 10 mm extrusion centered
    # at 0 and 30 mm. Compare all three basis rows, including rotation sign.
    anchor = [1,0,0,0,1,0,0,0,1,0,0,-.005,1,0,0,0]
    start = [*anchor[:11],.025,1,0,0,0]
    end = [0,1,0,-1,0,0,0,0,1,.005,-.002,.026,1,0,0,0]
    if asymmetric:
        start[9:11] = [.040, -.012]
        end[9:12] = start[9:12]
        vector(preview["root_translation_mm"], [0, 0, 0])
        require(preview["root_z_deg_about_instance_origin"] == 90 and preview["mates"] == 0
                and preview["write_authorized"] is False, "wrong preview request")
        points(preview["current_points_m"], start)
        points(preview["proposed_points_m"], end)
    vector(fixed["pose"], anchor)
    vector(moving["pose"], start)
    for pose in (preview["proposed_transform"], move["expected"], move["immediate"]):
        vector(pose, end)
    points(move["candidate_points_m"], end)
    require(move["before"]["assembly"] == move["commit"]["assembly"], "writer drift")
    for phase in ("before", "commit", "rebuilt", "saved", "reopen"):
        row = move[phase]
        state = row["assembly"]
        require(state["readonly"] is (phase == "reopen") and state["view_only"] is False
                and (phase == "rebuilt" or state["modified"] is False)
                and state["configuration"] == preview["assembly"]["configuration"], "bad assembly state")
        expected_path = PureWindowsPath(preview["assembly"]["path"])
        if phase in ("saved", "reopen"):
            expected_path = expected_path.with_name("moved.SLDASM")
        require(PureWindowsPath(state["path"]) == expected_path, "wrong assembly file")
        require(len(row["refs_sha256"]) == len(set(row["refs_sha256"])) == 2
                and row["previous_resolved"] is (phase != "saved"), "missing instance proof")
        left, right = row["components"]
        for item, initial in ((left, fixed), (right, moving)):
            src = item["state"]
            require(item["name"] == initial["name"] and item["fixed"] is initial["fixed"]
                    and item["suppression"] in (2, 3) and item["path"] == initial["path"]
                    and src["path"] == initial["state"]["path"]
                    and src["configuration"] == initial["state"]["configuration"]
                    and src["readonly"] is True and src["modified"] is False
                    and src["view_only"] is False, "component drift")
        goal = start if phase in ("before", "commit") else end
        vector(left["pose"], anchor)
        vector(right["pose"], goal)
        points(row["points_m"], goal)
        if asymmetric:
            check_plate(row["plate"], phase not in ("before", "commit"))


def check_trace(lines, pid, *, asymmetric=False, reopened=False):
    require(not (asymmetric and reopened), "conflicting studies")
    label = "reopened-pose" if reopened else "asymmetric-move" if asymmetric else "component-transform"
    stack, calls = [], []
    for line in lines:
        row = json.loads(line)
        require(row["worker_pid"] == pid and row["request_id"] == label
                and row["operation"] == "private." + label and row["event"] == "swcli.native-call",
                "unexpected trace context")
        token = row["sequence"], row["stage"], row["call"]
        if row["phase"] == "begin":
            require(row["sequence"] == len(calls), "trace sequence")
            calls.append(row["call"])
            stack.append(token)
        else:
            require(row["phase"] == "end" and stack and stack.pop() == token, "trace boundaries")
            if asymmetric and row["call"].startswith("plate-witness."):
                geometry = calls[row["sequence"]+1:]
                require(geometry.count("GetMassProperties") == 1 and "CylinderParams" in geometry
                        and geometry.count("MultiplyTransform") == 2, "missing native plate geometry")
    require(not stack, "incomplete trace")
    save, opened, setter = "IModelDocExtension.SaveAs3", "SldWorks.OpenDoc7", "IComponent2.Transform2.set"
    events = [c for c in calls if c in (save, opened, "detached-preview") or
              "SetTransform" in c or "Transform2.set" in c]
    previews = [save, opened, save, opened, opened, "detached-preview", opened, opened, "detached-preview"]
    control = [] if reopened else [opened, save] + [opened]*4
    require(events == previews + control + [opened, opened, setter, save, opened, opened],
            "unexpected write, open or save sequence")
    if reopened:
        require(calls.count("consume-reopened-ticket") == 1 and calls[calls.index(setter)-1] == "consume-reopened-ticket"
                and "CreateMate" not in calls, "missing ticket or unexpected mate")
    between = calls[calls.index(setter):calls.index(save, calls.index(setter))]
    require(between.count("EditRebuild3") == 1 and calls.count("MultiplyTransform") == (50 if asymmetric else 40)
            and calls.count("CreateTransform") == 3, "rebuild or native point count")
    if asymmetric:
        timeline = [c for c in calls if c.startswith("plate-witness.") or c in (setter, save, opened)]
        require(timeline == [c for c in events[:-4] if c != "detached-preview"] + [
            "plate-witness.before", "plate-witness.commit", setter, "plate-witness.rebuilt",
            save, "plate-witness.saved", opened, opened, "plate-witness.reopen"], "plate sequence")
        require(calls[calls.index(setter):].count("EditRebuild3") == 1, "plate rebuild count")
    return len(calls)


def audit(read, *, asymmetric=False, reopened=False):
    source = "plate.SLDPRT" if asymmetric else "cylinder.SLDPRT"

    def data(name):
        return json.loads(read(name + ".json"))

    report, status = data("report"), data("exit")
    require(report["success"] is True and not report["cleanup_errors"] and status["success"] is True
            and report["host"]["process_id"] == status["cad"]["pid"]
            and status["cad_session"] == status["worker_session"]
            and report["host"]["revision"] == "33.5.0"
            and all(type(status[k]) is int and status[k] == 0 for k in ("cad_exit", "harness_exit")),
            "lifecycle not successful")
    case, = report["cases"]
    move = data("move")
    require(case["success"] is True and move == case["move"], "move report mismatch")
    files = {}
    outputs = [(case, source), (case["free"], "free.SLDASM"), (move, "moved.SLDASM")]
    if not reopened:
        outputs.append((case["mated"], "mated.SLDASM"))
    for frame, name in outputs:
        raw = read(name)
        files[name] = sha256(raw).hexdigest()
        save = frame["save"]
        require(save["ok"] is True and save["save_attempted"] is True and save["api_saved"] is True
                and save["save_errors"] == save["save_warnings"] == 0
                and PureWindowsPath(save["artifact"]["path"]).name == name
                and save["artifact"]["size_bytes"] == len(raw) >= 512, "unverified save")
    require(move["moved_sha256"] == files["moved.SLDASM"] and len(set(files.values())) == len(outputs),
            "saved bytes differ")
    for label, asm, readonly in (("writer", "free.SLDASM", False), ("reader", "moved.SLDASM", True)):
        for name in (source, asm):
            entry = move[label][name]
            mode = entry["open_mode"]
            require(entry["ok"] is True and entry["api_errors"] == 0 and mode["actual"] == "resolved"
                    and mode["actual_read_only"] is (readonly or name != asm)
                    and mode["view_only"] is False and entry["document"]["modified"] is False
                    and PureWindowsPath(entry["document"]["path"]).name == name, "bad open evidence")
    for phase in ("initial", "reopen"):
        for label in (("free",) if reopened else ("free", "mated")):
            row = data(label + "-" + phase)
            require(row == case[label][phase], "control report mismatch")
            if label == "mated":
                require(row["result"]["refused"] is True and row["mated"] == "mated assembly", "mate control")
            else:
                preview = row["result"]
                require(row["stale"] == "stale update stamp" and row["fixed"] == "fixed target"
                        and row["swapped"] == "expected fixed and floating instances in that order"
                        and preview["prior_references_checked"] is (phase == "reopen")
                        and preview["assembly_sha256"] == files["free.SLDASM"]
                        and preview["source_sha256"] == files[source], "preview controls")
                check_motion(preview, move, asymmetric=asymmetric)
    count = check_trace(read("native-call.jsonl").splitlines(), status["worker_pid"], asymmetric=asymmetric, reopened=reopened)
    return dict(models=files, worker_pid=status["worker_pid"], native_calls=count,
                moves=1, read_only_reopen=True, public_acceptance=False)


def verify(path, *, asymmetric=False):
    if path.is_dir():
        return audit(lambda name: (path / name).read_bytes(), asymmetric=asymmetric)
    with zipfile.ZipFile(path) as z:
        members = {name.replace(chr(92), "/"): name for name in z.namelist()}
        require(len(members) == len(z.namelist()) and z.testzip() is None, "archive members")
        return audit(lambda name: z.read(members["receipt/output/" + name]), asymmetric=asymmetric)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="native output directory or original VM receipt ZIP")
    parser.add_argument("--asymmetric", action="store_true")
    args = parser.parse_args()
    print(json.dumps(verify(args.path, asymmetric=args.asymmetric), indent=2))
