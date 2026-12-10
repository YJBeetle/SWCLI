#!/usr/bin/env python3
"""Replay the three archived peer-suppression tickets without running CAD."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

WRITER = ("16908c87457c188caf16650800625024148c0c64",
          "1033b1894625184dc1c364db1f1a0491a29da5e96a1ea5ca3f7f8217862aefe0", 1)
DEFAULT = ("cb5ef0d44ad1d9424e61d5ccbd73a85707085be8",
           "e5f5429157c5f9bc7aba5e9d5090f00ab1c889de26a53718d8c1c2dc561da737", 1)
PEER = ("04c918efcb7e7307993e216211eb329d26f95691",
        "11912001cd03fce4f99994c599399146a47174794a033d9c188037d28ee671eb", 0)
PARENT = "output/parent/"
SAVED = "3ebdf256a5fbc1c4fa31971e5af54c56b3fa089a98b9fbeef21fa0e075201bdf"
BASELINE = "3406d8ce5fe9c447663bbf39a4a0f07104b21eed556900b9ad19a264db4cb4a9"
SOURCE = "7a2867363b3e6022916cf039c0ddfab9f60df4dcf2e18064dac9a66dd8f629d8"
CONFIGURATIONS = {"默认": 0, "SWCLI-Isolation-Peer": 1}
MUTATION = ("attempted", "native_succeeded", "may_have_changed")
NEGATIVES = {
    "wrong-stamp": "DocumentUpdateConflict",
    "stale-snapshot": "AssemblyMateStale",
    "wrong-mate": "AssemblyMateNotFound",
    "wrong-configuration-id": "AssemblyMateTargetMismatch",
    "active-configuration": "AssemblyMateTargetMismatch",
    "wrong-lease": "DocumentLeaseConflict",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def audit_ticket(path, ticket, *, default=False, peer=False):
    commit, archive_sha, expected_exit = ticket
    def digest(data):
        return sha256(data).hexdigest()
    require(digest(path.read_bytes()) == archive_sha, f"{path}: original archive SHA-256 differs")
    with ZipFile(path) as archive:
        files = {item.filename.replace("\\", "/"): item for item in archive.infolist()}
        require(len(files) == len(archive.infolist()), "duplicate archive member")

        def read(name):
            return archive.read(files[name])

        def load(name):
            return json.loads(read(name))

        report = load(PARENT + "parent-report.json")
        supervisor = load("output/supervisor-report.json")
        bootstrap = load("bootstrap-exit.json")
        exits = {"bootstrap": bootstrap["exit"], "supervisor": load("supervisor-exit.json")["exit"],
                 "parent": supervisor["parent_exit"], "daemon": report["daemon_exit"], "cad": report["held_cad_exit"]}
        require(report["source_commit"] == commit and bootstrap["supervisor_exit"] == expected_exit
                and list(exits.values()) == [expected_exit] * 3 + [0, 0]
                and report["success"] is (expected_exit == 0) and supervisor["success"] is report["success"]
                and not report["native_before"] and not report["native_after"]
                and not report["cleanup_errors"], "ticket identity, held-process exit or cleanup differs")
        if expected_exit:
            error = report["first_error"]
            require(error == supervisor["first_error"] and error["type"] == "FileExistsError"
                    and "[WinError 183]" in error["message"], "original first failure differs")
        else:
            require(report["first_error"] is None and supervisor["first_error"] is None, "unexpected ticket failure")

        require(digest(read("fixtures/coincident-aligned-component.SLDPRT")) == SOURCE
                and digest(read("fixtures/configuration-baseline.SLDASM")) == (SAVED if default or peer else BASELINE)
                and digest(read(PARENT + "work/mate-result.SLDASM")) == SAVED, "source, fixture or saved assembly differs")

        def reply(label, operation, success=True):
            request_id = report["requests"][label]
            prefix = f"{PARENT}wire/{request_id}/"
            witness = load(prefix + "receipt.json")
            request = read(prefix + "request.bin")
            response = read(prefix + "response.bin")
            require(witness["request_id"] == request_id and witness["operation"] == operation
                    and witness["forward_attempts"] == 1 and witness["request_sha256"] == digest(request)
                    and witness["response_sha256"] == digest(response) and witness["success"] is success,
                    f"{label}: wire receipt differs")
            request, response = json.loads(request), json.loads(response)
            require(request["request_id"] == response["request_id"] == request_id
                    and request["operation"] == operation and response["success"] is success,
                    f"{label}: original request or response differs")
            return response

        writes = {"SetSuppression2", "EditRebuild3", "ModelDoc2.Save3", "IModelDocExtension.SaveAs3",
                  "ShowConfiguration2", "CreateMate", "CreateMateData"}
        starts, ends = Counter(), Counter()
        with archive.open(files[PARENT + "daemon.stderr"]) as stream:
            for line in stream:
                if not line.startswith(b'{"event": "swcli.native-call"'):
                    continue
                event = json.loads(line)
                if event["call"] in writes:
                    key = (event["call"], event["request_id"], event["sequence"])
                    require(event["phase"] in ("begin", "end"), "unexpected native write exception")
                    boundaries = starts if event["phase"] == "begin" else ends
                    boundaries[key] += 1
        require(starts == ends, "native write call boundaries do not pair")
        calls = Counter((call, request_id) for call, request_id, _ in starts.elements())
        phase = {"source_commit": commit, "archive_sha256": archive_sha, "exits": exits,
                 "first_error": report["first_error"],
                 "cad_pid": report["host"]["pid"], "cad_created": report["host"]["creation_timestamp"]}

        if default or peer:
            label = "peer" if peer else "target"
            configuration = "SWCLI-Isolation-Peer" if peer else "默认"
            require(not calls, "read-only ticket made a native write")
            opened = reply(f"readonly-{label}", "document.open")["result"]
            closed = reply(f"close-readonly-{label}", "document.close")["result"]
            native = load(PARENT + f"configuration-reopen-{label}.json")
            row = native["observations"][f"{label}_reopened"]
            document = opened["document"]
            require(opened["configuration"] == row["active"] == configuration and opened["read_only"] is True
                    and row["flags"] == {"readonly": True, "view_only": False, "modified": peer}
                    and document["modified"] is peer
                    and row["configuration_ids"] == CONFIGURATIONS
                    and row["mates"] == [{"name": "平行1", "type": "MateParallel", "suppressed": peer}]
                    and closed["document"]["update_stamp"] == document["update_stamp"]
                    and closed["closed"] is True and closed["discard"] is peer
                    and closed["document"]["document_id"] == document["document_id"]
                    and native["before"] == SAVED and native["source"] == SOURCE,
                    f"{label}: independent native reopen differs")
            if peer:
                mode = opened["open_mode"]
                require(mode["requested"] == mode["actual"] == "resolved" and mode["matches_request"] is True
                        and mode["actual_read_only"] is True and mode["view_only"] is False
                        and row["stamp_before"] == row["stamp_after"] == document["update_stamp"],
                        "peer reopen did not prove resolved read-only")
            phase.update(reopened=row, instances=row["instances"])
        else:
            for label, code in NEGATIVES.items():
                rejected = reply(label, "assembly.mates.suppress", False)
                require(rejected["error"]["code"] == code
                        and rejected["result"]["mutation"] == dict.fromkeys(MUTATION, False),
                        f"{label}: expected zero-write rejection")
            changed = reply("suppress-peer", "assembly.mates.suppress")["result"]
            saved = reply("save-suppression", "document.save")["result"]
            noop = reply("already-suppressed", "assembly.mates.suppress")["result"]
            require(changed["changed"] is True and changed["mutation"] == dict.fromkeys(MUTATION, True)
                    and noop["changed"] is False and noop["mutation"] == dict.fromkeys(MUTATION, False)
                    and noop["document"]["modified"] is False
                    and saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
                    and saved["document_after"]["modified"] is False, "write, save or no-op receipt differs")
            expected = [{"name": name, "configuration_id": index, "suppressed": index == 1}
                        for name, index in CONFIGURATIONS.items()]
            require(changed["configurations"] == noop["configurations"] == expected, "configuration matrix differs")
            ids = report["requests"]
            require(calls == Counter({("SetSuppression2", ids["suppress-peer"]): 1,
                                      ("EditRebuild3", ids["suppress-peer"]): 2,
                                      ("ModelDoc2.Save3", ids["save-suppression"]): 1}),
                    "native suppression, rebuild and save cardinality differs")
            baseline = load(PARENT + "configuration-public-baseline.json")["observations"]["public_baseline"]
            phase.update(rejection_count=len(NEGATIVES), suppression_attempts=1, saves=1,
                         instances=baseline["instances"])
    return phase


def audit(writer, default, peer):
    phases = {"writer": audit_ticket(writer, WRITER), "default": audit_ticket(default, DEFAULT, default=True),
              "peer": audit_ticket(peer, PEER, peer=True)}
    identities = {(phase["cad_pid"], phase["cad_created"]) for phase in phases.values()}
    require(len(identities) == 3, "writer and reopens do not have independent CAD identities")
    poses = [phase.pop("instances") for phase in phases.values()]
    require(len(poses[0]) == 2 and all(pose == poses[0] for pose in poses), "occurrence poses or associations differ")
    return {"saved_sha256": SAVED, "source_sha256": SOURCE, "phases": phases}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for phase in ("writer", "default", "peer"):
        parser.add_argument("--" + phase, type=Path, required=True, help="original ticket ZIP")
    args = parser.parse_args(argv)
    print(json.dumps(audit(args.writer, args.default, args.peer), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
