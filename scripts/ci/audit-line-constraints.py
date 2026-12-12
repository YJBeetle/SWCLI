"""Replay the pinned private line-constraint experiment without extracting or running its code."""

import argparse
import hashlib
import io
import json
import math
from pathlib import Path
import zipfile


HEAD = "fd472ec9dd5cab9afb2f5e48947e85cb94b02e8a"
ARCHIVE = "6d865abbd9719192a12a992155b6dea93ff3a0edfc0cbcc0dfef634044024f77"
PACKET = "7d0a5669f1c20a252d67ec92cf4c7740f8d1f0f4585bef675e47b47601f2f22c"
WHEEL = "5934bef29b07726a7a12317ffb2355ad4ef30bceaaf0ad81d90f6275e8038e72"
PART = "792050d180e4a4133e353b9a2104ba82d01f132f01a47388e7732b87c0e60cf3"
ENTRY = "scripts/ci/verify-line-constraints.py"
OUTPUT = "receipt/output/"
ROLES = ("horizontal", "vertical")
SEEDS = {"horizontal": [[2, 3, 0], [12, 4, 0]], "vertical": [[22, 13, 0], [23, 24, 0]]}


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unpack(data, expected):
    require(digest(data) == expected, "archive SHA-256 mismatch")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = {name.replace("\\", "/"): archive.read(name) for name in archive.namelist()}
        require(len(files) == len(archive.namelist()), "duplicate archive member")
        return files


def verify_packet(packet, original, final):
    manifest = original["manifest.json"]
    require(packet.pop("manifest.json") == manifest and digest(manifest) == final["pin"], "manifest pin")
    info = json.loads(manifest)
    require(info["scenario"] == final["scenario"] == "constraints-generated-once"
            and info["head"] == final["head"] == HEAD and info["entry"] == ENTRY, "source identity")
    require(len(packet) == 477 and {k: digest(v) for k, v in packet.items()} == info["files"],
            "packet file digest")
    require(final["wheel"] == WHEEL, "executed wheel")
    wheel = unpack(packet[info["wheel"]], WHEEL)
    installed = {n: b for n, b in wheel.items() if n.startswith("swcli/")}
    require(len(installed) == 210 and installed == {n[4:]: b for n, b in packet.items()
                                                   if n.startswith("src/swcli/")}, "wheel sources")


def paired(rows, worker=None):
    stack, calls = [], []
    for row in rows:
        if worker is not None:
            require(row["worker_pid"] == worker and row["operation"] == "private.line-constraints"
                    and row["request_id"] == "line-constraints", "native request identity")
        key = row["call"], row.get("stage"), row.get("sequence")
        if row["phase"] == "begin":
            require(worker is None or row["sequence"] == len(calls), "native sequence")
            stack.append(key)
            calls.append(row["call"])
        else:
            require(row["phase"] == "end" and stack and stack.pop() == key, "unpaired call")
    require(not stack, "incomplete trace")
    return calls


def check_trace(trace, native, worker):
    require(paired(trace) == [
        "read-official-swconst", "acquire-owned-host", "wait-ready", "capture-owned-process",
        "constraint-enums", "part", "profile", "CreateLine-horizontal", "CreateLine-vertical",
        "AddRelation-horizontal", "AddRelation-vertical", "save", "close", "reopen", "close",
        "ExitApp", "WaitForOwnedProcess", "CloseProcessHandle", "CoUninitialize"], "trial order")
    calls = paired(native, worker)
    save, reopen = "IModelDocExtension.SaveAs3", "SldWorks.OpenDoc6"
    require(len(calls) == 1149 and calls.count(save) == calls.count(reopen) == 1
            and calls.index(save) < calls.index(reopen), "save/reopen calls")
    for member in ("GetRelationType", "GetEntitiesCount", "GetEntitiesType",
                   "GetEntities", "GetDefinitionEntities2"):
        require(calls.count(member) == 12 and calls[:calls.index(save)].count(member) == 10
                and calls[calls.index(reopen):].count(member) == 2, "relation observation " + member)


def verify_frame(frame, count):
    require(frame["passed"] is True and frame["constraint_status"] == 2
            and frame["counts"] == dict(swAll=count, swExternal=0, swOverDefining=0, swDangling=0)
            and sorted(frame["relations"]) == list(ROLES[:count]), "relation census")
    lines = frame["lines"]
    require(set(lines) == set(ROLES) and len({tuple(v["line_id"]) for v in lines.values()}) == 2
            and len({tuple(i) for v in lines.values() for i in v["point_ids"]}) == 4, "local identity")
    for index, role in enumerate(ROLES):
        expected = [p[:] for p in SEEDS[role]]
        start, end = expected
        if index < count:
            # This observed solve preserves the start point and length. Only this run is pinned.
            length = math.dist(start, end)
            end[1-index] = start[1-index]
            end[index] = start[index] + length
        actual = lines[role]["points_mm"]
        require(len(actual) == len(lines[role]["point_ids"]) == 2
                and all(math.dist(a, b) <= 1e-6 for a, b in zip(actual, expected)),
                "unexpected solved endpoints " + role)


def check_case(case, part):
    require(case["success"] is True and not case["warnings"] and case["part"]["created"] is True
            and case["part"]["document"]["path"] == "" and case["seeds_mm"] == SEEDS, "generated fixture")
    require(case["enums"] == dict(swUnderConstrained=2, swAll=0, swDangling=1, swOverDefining=2,
                                  swExternal=3, swConstraintType_HORIZONTAL=4, swConstraintType_VERTICAL=5),
            "installed enums")
    profile = case["profile"]
    require(profile["ok"] is True and profile["plane"] == "front" and profile["editing"] is False
            and profile["sketch"]["dimensions_created"] is False, "front sketch")
    for label, count in (("before_horizontal", 0), ("after_horizontal", 1),
                         ("before_vertical", 1), ("after_vertical", 2)):
        verify_frame(case[label], count)
        for role in ROLES:
            for field in ("line_id", "point_ids"):
                require(case[label]["lines"][role][field] == case["before_horizontal"]["lines"][role][field],
                        "identity changed in edit")
    verify_frame(profile["geometry_verification"], 2)
    for stage in (case["initial"], case["reopened"]):
        verify_frame(stage, 2)
        state = stage["before"]
        require(stage["after"] == state and state["editing"] is False
                and state["configuration"] == case["initial"]["before"]["configuration"]
                and stage["transform"] == profile["model_to_sketch_transform"]
                and stage["diagnostics"]["healthy"] is True and stage["diagnostics"]["truncated"] is False,
                "document state or health")
    require(len(part) == 44359 and digest(part) == PART == case["sha256"] ==
            case["writer_close_sha256"] == case["reader_close_sha256"], "part bytes")
    save, reader, opened = case["save"], case["reader"], case["open"]
    require(save["ok"] is True and save["api_saved"] is True and save["save_attempted"] is True
            and save["save_errors"] == save["save_warnings"] == 0 and not save.get("warnings")
            and save["artifact"]["size_bytes"] == len(part), "save result")
    require(opened["ok"] is True and opened["read_only"] is True
            and opened["api_errors"] == opened["api_warnings"] == 0
            and reader["GetPathName"] == opened["path"] == save["output"]
            and reader["IsOpenedReadOnly"] is True and reader["IsOpenedViewOnly"] is False
            and reader["GetSaveFlag"] is False, "actual read-only reopen")


def audit(original_path, packet_path):
    files = unpack(original_path.read_bytes(), ARCHIVE)
    packet = unpack(packet_path.read_bytes(), PACKET)

    def receipt(name):
        return json.loads(files["receipt/" + name + ".json"])

    final, report, exit_info = receipt("final"), receipt("output/report"), receipt("output/exit")
    verify_packet(packet, files, final)
    require(len(files) == 26 and report["success"] is True and not report.get("failure")
            and report["cleanup_errors"] == [] and report["full_acceptance_eligible"] is False
            and report["diagnostic_case"] == "line-constraints", "private scope or failure")
    worker, cad = final["worker_pid"], report["host"]["process_id"]
    launch, claim = receipt("worker-claim"), receipt("constraints-claim")
    require(launch == receipt("worker-grant") and claim == receipt("constraints-grant")
            and launch["nonce"] == claim["nonce"] and launch["installed"] == 210
            and launch["parent"] == final["launcher_pid"] and worker == launch["worker"] == claim["worker"]
            and cad == claim["pid"] and report["host"]["revision"] == "33.5.0", "process admission")
    admitted = receipt("output/admission")
    require(admitted["cad"] == exit_info["cad"] == claim["identity"] == receipt("output/identity")[
        "observed_identity"] == receipt("constraints-identity")["observed_identity"]
        and exit_info["cad"]["pid"] == cad and admitted["worker_pid"] == exit_info["worker_pid"] == worker
        and exit_info["worker_session"] == exit_info["cad_session"] == 1, "retained identity")
    for label, pid in (("actual-worker", worker), ("constraints", cad)):
        abi = receipt(label + "-abi")
        native, process = abi["wow64process2"], abi["process_machine_info"]
        require(abi["pid"] == pid and native["status"] == process["status"] == 1
                and native["native_machine"] == 0xAA64 and native["process_machine"] == 0
                and abi["image_pe"]["machine"] == process["process_machine"] == 0x8664, "VM ABI")
    exits = dict(task=int(files["task.exit"]), launcher=final["launcher_exit"],
                 worker=final["exits"]["worker"], supervisor_cad=final["exits"]["constraints"],
                 harness=exit_info["harness_exit"], cad=exit_info["cad_exit"])
    require(final["success"] is True and exit_info["success"] is True and final["forced"] == []
            and final["cleanup_errors"] == [] and all(type(v) is int and v == 0 for v in exits.values()),
            "lifecycle failure")
    check_trace(*([json.loads(row) for row in files[OUTPUT + name + ".jsonl"].splitlines()]
                  for name in ("trace", "native-call")), worker)
    case, = report["cases"]
    check_case(case, files[OUTPUT + "LineConstraints.SLDPRT"])
    return dict(private_only=True, head=HEAD, original_sha256=ARCHIVE, packet_sha256=PACKET,
                wheel_sha256=WHEEL, part_sha256=PART, host=report["host"], worker=worker,
                exits=exits, first_failure=report.get("failure"), counts=case["reopened"]["counts"],
                status=case["reopened"]["constraint_status"], lines=case["reopened"]["lines"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("packet", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.original, args.packet), sort_keys=True, indent=2))
