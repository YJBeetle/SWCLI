"""Verify the installed drawing hole-table contract through the real daemon."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import time

from swcli import __version__
from swcli.document_table_profiles import HOLE_TABLE_PROFILES
from swcli.document_tables import HOLE_TABLE_FIELDS, HOLE_TABLE_SNAPSHOT_FIELDS
from swcli.mcp import DaemonBridge
from swcli.result_schemas import validate_operation_result
from swcli.sdk import Client

spec = importlib.util.spec_from_file_location("_table_public_gate", Path(__file__).with_name("verify-table-defaults-public.py"))
tables = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tables)
require = tables.require

READ = "document.hole-table-options"
WRITE = "document.hole-table-option-set"
REVISION = "33.5.0"
DRAWING = 3
IDLE = dict(attempted=False, may_have_changed=False)
PRIVATE_HEAD = "398587850982876065e122866ffd71419f9f86cd"
PRIVATE_FILES = {
    "native/calibration/report.json": "be3ec2deb2693af8f948a464c3131c86d4c7f5b47b0fd35d5ddb1f44f5e7fbf4",
    "native/calibration/trace.jsonl": "5a14bced02bb122b4b6047db1fe024dc81e9b0a7c387de1f4f2452afd0797ace",
    "native/worker.native.stderr.jsonl": "178e68349b0c336570cda435de83eb98ed803e42c94596fff530fd49c2bacac7",
    "native/wrapper-result.json": "c56a059a1bb5ff09ff85c03e0f90645c7c06ac07cfcdabc0a6d8df8a9017b625",
    "native/calibration/hole-source.SLDDRW": "8fdd7857960f2aae817dd8cb16665e12c6cf0bde7f0b7a25cf4378faf011f1af",
    "native/calibration/hole-peer.SLDDRW": "718cfdac8beca7e055b7b966c794b4aa60215859a890fd55b9bba050c88de033",
    "native/calibration/hole-edited.SLDDRW": "fb9cce08df70d5b0c7d90482da39551283049f25c42c037aaa9825b3a6105318",
    "setup-receipt.json": "79e25adae8f0a30372bf0a58a921cfd8f0ee708800c04b21fe5567a0844b49eb",
    "native-finish.json": "19cec8c2b8ae6e9113ff8e42a654705cfbd24f3e5a12465410a9846cc0230a8c",
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_private(directory):
    for path, expected in PRIVATE_FILES.items():
        require(digest(directory / path) == expected, "private original digest mismatch: " + path)
    setup = json.loads((directory / "setup-receipt.json").read_text(encoding="utf-8-sig"))
    report = json.loads((directory / "native/calibration/report.json").read_text(encoding="utf-8-sig"))
    require(setup["head"] == PRIVATE_HEAD and report["host"]["revision"] == REVISION
            and report["success"] is True and report["full_acceptance_eligible"] is False
            and report["cleanup_errors"] == [], "private proof is not the owned drawing calibration")
    initial, = report["cases"]
    require(initial["success"] is True and initial["document_type"] == DRAWING
            and [row["field"] for row in initial["writes"]] == list(HOLE_TABLE_FIELDS),
            "private proof does not cover both hole fields")
    profile = {}
    for write in initial["writes"]:
        field = write["field"]
        before = write["before"][field]["native_value"]
        after = write["options"][field]["native_value"]
        profile[field] = [(before, after), (after, after)]
    require(HOLE_TABLE_PROFILES == {(REVISION, DRAWING): profile}, "hole runtime admits transitions outside the proof")
    return initial


def file_call(gate, trace, operation, expected, family):
    request = gate.record["events"][-1]["result"]["request_id"]
    rows = []
    for line in trace.path.read_text(encoding="utf-8-sig").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            require('"swcli.native-call"' not in line, "malformed file call evidence")
            continue
        if isinstance(row, dict) and row.get("event") == "swcli.native-call" and row.get("request_id") == request:
            if row["call"].rsplit(".", 1)[-1] in family:
                rows.append(row)
    require(len(rows) == 2 and all(row["call"] == expected and row["operation"] == operation for row in rows)
            and [row["phase"] for row in rows] == ["begin", "end"]
            and rows[0]["sequence"] == rows[1]["sequence"]
            and type(rows[0]["worker_pid"]) is int and rows[0]["worker_pid"] > 0
            and rows[0]["worker_pid"] == rows[1]["worker_pid"] and trace.worker in (None, rows[0]["worker_pid"])
            and 0 <= rows[1]["monotonic_seconds"] - rows[0]["monotonic_seconds"] <= 600,
            "did not observe one " + expected + " call on the owned worker")
    trace.worker = rows[0]["worker_pid"]
    gate.record.setdefault("file_call_proofs", []).append(
        dict(request_id=request, operation=operation, api=expected, worker_pid=trace.worker))


def open_drawing(gate, trace, path, *, read_only=False):
    result = gate.command("document", "open", str(path), "--mode", "resolved", *(("--read-only",) if read_only else ()))
    validate_operation_result("document.open", result)
    descriptor, mode = result["document"], result["open_mode"]
    require(all(type(result[key]) is int and result[key] == 0 for key in ("api_errors", "api_warnings"))
            and result["read_only"] is read_only and mode["actual_read_only"] is read_only
            and mode["view_only"] is mode["detailing_mode"] is False and "observation_error" not in mode
            and mode["requested"] == "resolved" and mode["actual"] == "unknown" and mode["matches_request"] is None
            and all(type(mode[key]) is int and mode[key] == 0
                    for key in ("lightweight_count", "resolved_count", "unloaded_count"))
            and descriptor["type"] == DRAWING and descriptor["modified"] is False
            and PureWindowsPath(descriptor["path"]) == PureWindowsPath(path),
            "OpenDoc7 did not confirm clean path, actual access or empty normal drawing mode")
    file_call(gate, trace, "document.open", "SldWorks.OpenDoc7", {"OpenDoc6", "OpenDoc7"})
    return result, descriptor["document_id"]


def verify_clients(gate, trace, target, current):
    context = dict(document_id=target, expected_update_stamp=current["document"]["update_stamp"])
    client = Client(endpoint=gate.endpoint, session_id=gate.session, timeout_seconds=600)
    bridge = DaemonBridge(endpoint=gate.endpoint, session_id=gate.session, timeout_seconds=600)

    def check(operation, envelope):
        gate.record.setdefault("client_receipts", []).append(dict(channel=channel, operation=operation, response=envelope))
        require(envelope["success"] is True, channel + " request failed")
        result = envelope["result"]
        validate_operation_result(operation, result)
        require(result["ok"] and result["options"] == current["options"] and result["document"] == current["document"],
                channel + " observation changed document state")
        if operation == WRITE:
            require(result["changed"] is False and result["mutation"] == IDLE, channel + " same-value request mutated")
        trace.verify(gate, operation=operation, result=result, request_id=envelope["request_id"], kind=DRAWING)
        gate.checkpoint(channel + ":" + operation)

    channel = "sdk"
    check(READ, dict(client.document.hole_table_options(**context).raw))
    channel = "mcp"
    check(READ, bridge.call("execute", dict(operation=READ, parameters={}, **context)))
    lease = gate.renew(target)
    for field in HOLE_TABLE_FIELDS:
        values = dict(field=field, value="normal", expected_options=current["options"])
        channel = "sdk"
        check(WRITE, dict(client.document.hole_table_option_set(**values, **context, lease_id=lease).raw))
        channel = "mcp"
        check(WRITE, bridge.call("execute", dict(operation=WRITE, parameters=values, **context, lease_id=lease)))


def run(gate, trace, originals, private):
    gate.record.update(profile="drawing-hole-table-defaults", evidence_kind="installed-public-cli-sdk-mcp-gate",
                       internal_head=PRIVATE_HEAD, internal_files=PRIVATE_FILES, covers_full_modeling_suite=False)
    health = gate.health()
    host = gate.record["host"] = health["host"]
    require(host["revision"] == REVISION and host["platform"] == "windows"
            and host["owned_by_daemon"] is True and host["visible"] is False and host["shared_interactive"] is False
            and health["server_version"] == __version__,
            "public run requires the calibrated owned Windows host")
    gate.require_empty()
    fixture_paths = {name: originals / "native/calibration" / (name + ".SLDDRW") for name in ("hole-source", "hole-peer")}
    copies = {name: gate.directory / ("public-" + path.name) for name, path in fixture_paths.items()}
    for name, path in fixture_paths.items():
        shutil.copyfile(path, copies[name])
        require(digest(copies[name]) == PRIVATE_FILES["native/calibration/" + path.name], "copied fixture differs from proof")
    case = gate.record["case"] = dict(writes=[], noops=[], refusals=[], peer_observations=[])
    case["open"], target = open_drawing(gate, trace, copies["hole-source"])
    case["peer_open"], peer = open_drawing(gate, trace, copies["hole-peer"])
    require(target != peer, "source and foreground drawing reused the same ID")
    gate.command("document", "lease", "acquire", "--ttl-seconds", 1800, document=target)

    def observed(document, *, background=True):
        return tables.observed(gate, trace, document, DRAWING, hole=True, background=background)

    def observe_peer():
        result = observed(peer, background=False)
        require(result["document"]["active"] is True and result["document"]["document_id"] == peer
                and result["document"]["modified"] is False, "foreground peer became inactive or dirty")
        case["peer_observations"].append(result)
        return result

    current = case["initial"] = observed(target)
    peer_initial = observe_peer()
    require(current["options"] == private["initial"]["options"]
            and peer_initial["options"] == private["peer_observations"][0]["options"], "public fixtures differ from private baselines")

    def change(document, current, field, value, **kwargs):
        return tables.change(gate, trace, document, DRAWING, current, field, value, hole=True, **kwargs)

    def refuse(document, state, field, value, **expectation):
        result = change(document, state, field, value, **expectation)
        case["refusals"].append(result)

    field = next(iter(HOLE_TABLE_FIELDS))
    refuse(target, current, field, "normal", error="DocumentLeaseConflict", contender=True)
    refuse(target, current, field, "normal", error="DocumentUpdateConflict", stamp=current["document"]["update_stamp"] + 1)
    for field in HOLE_TABLE_FIELDS:
        previous = current
        refuse(target, previous, field, "thin", error="DocumentTableCalibrationRequired")
        current = change(target, previous, field, "normal")
        case["writes"].append(current)
        require(previous["options"][field]["native_value"] == 0 and current["options"][field]["native_value"] == 1
                and current["changed"] and current["native_returned"] is True
                and current["document"] == {**case["initial"]["document"], "modified": True},
                "unproven transition or drawing identity drift")
        case["noops"].append(change(target, current, field, "normal"))
        refuse(target, current, field, "normal", expected=previous["options"], error="DocumentTableConflict")
        unrelated = dict(current["options"])
        nearby = "bom.box_border"
        unrelated[nearby] = dict(value="normal", native_value=1) if unrelated[nearby]["native_value"] != 1 else dict(value="thin", native_value=0)
        refuse(target, current, field, "normal", expected=unrelated, error="DocumentTableConflict")
        for rejected in ("thin", "thick"):
            refuse(target, current, field, rejected, error="DocumentTableCalibrationRequired")
        after = observed(target)
        require(after["options"] == current["options"] and after["document"] == current["document"],
                "negative control changed source options or state")
        require(observe_peer() == peer_initial, "hole table setter changed peer drawing")
    verify_clients(gate, trace, target, current)
    case["saved"] = tables.helpers.save_copy(gate, target, "public-hole-edited.SLDDRW", "SLDDRW")
    file_call(gate, trace, "document.save-as", "IModelDocExtension.SaveAs3", {"SaveAs", "SaveAs2", "SaveAs3"})
    gate.close(target)
    # Reopening a target activates it. Keep the peer as a separate controlled
    # drawing, and reactivate it by reopening only its unchanged working copy.
    require(observe_peer() == peer_initial, "save changed the independent drawing")
    gate.close(peer)
    case["reopen"], fresh = open_drawing(gate, trace, case["saved"]["path"], read_only=True)
    _, peer = open_drawing(gate, trace, copies["hole-peer"])
    require(fresh != target and fresh != peer, "fresh read-only target reused an old identity")
    gate.command("document", "lease", "acquire", "--ttl-seconds", 1800, document=fresh)
    persisted = case["persisted"] = observed(fresh)
    require(persisted["options"] == current["options"] == private["final_options"]
            and persisted["document"]["modified"] is False, "fresh read-only drawing did not preserve the two writes")
    refuse(fresh, persisted, field, "normal", error="ValueError")
    require(observed(fresh) == persisted, "read-only refusal changed saved state")
    require(observe_peer()["options"] == peer_initial["options"], "reopened peer defaults changed")
    gate.close(fresh)
    gate.close(peer)
    gate.require_empty(after_case="hole-table-drawing")
    for name, path in fixture_paths.items():
        require(digest(path) == digest(copies[name]) == PRIVATE_FILES["native/calibration/" + path.name],
                "original or working fixture changed")
    require(digest(Path(case["saved"]["path"])) == case["saved"]["sha256"], "saved drawing bytes changed after reopening")
    require(not gate.owned and gate.health()["host"] == host, "public gate lost owned host or documents")
    proofs = gate.record["native_call_proofs"]
    require(sum(row["native_setter_calls"] for row in proofs) == len(HOLE_TABLE_FIELDS),
            "public gate did not observe exactly two preference setters")
    gate.record.update(state="completed", success=True, elapsed_seconds=time.monotonic() - gate.group_started)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-dir", type=Path, required=True)
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--native-trace", type=Path)
    parser.add_argument("--endpoint", default=os.environ.get("SWCLI_ENDPOINT", tables.modeling.DEFAULT_ENDPOINT))
    args = parser.parse_args(argv)
    private = check_private(args.fixture_dir)
    if args.preflight_only:
        print(json.dumps(dict(success=True, private_head=PRIVATE_HEAD, revision=REVISION)))
        return
    if args.output_dir is None or args.native_trace is None:
        parser.error("--output-dir and --native-trace are required unless --preflight-only")
    args.output_dir = args.output_dir.resolve()
    args.output_dir.mkdir()
    gate = tables.TableSmoke(directory=args.output_dir, host_directory=str(args.output_dir), endpoint=args.endpoint)
    gate.record_path = args.output_dir / "hole-table-defaults-public.json"
    trace = tables.NativeTrace(args.native_trace, fields=HOLE_TABLE_SNAPSHOT_FIELDS)
    with gate.record_path.open("x", encoding="utf-8") as stream:
        json.dump(gate.record, stream)
    try:
        gate.checkpoint("hole-table-public-start")
        run(gate, trace, args.fixture_dir, private)
    except BaseException as error:
        gate.record.update(state="failed", success=False, error=dict(type=type(error).__name__, message=str(error)))
        raise
    finally:
        gate.cleanup()
        if gate.record["cleanup_errors"] or gate.checkpoint_error is not None:
            gate.record.update(state="failed", success=False)
        try:
            gate.record["native_trace_snapshot"] = trace.snapshot()
        except Exception as error:
            gate.record["cleanup_errors"].append(dict(stage="native-trace-snapshot", type=type(error).__name__, message=str(error)))
            gate.record.update(state="failed", success=False)
        gate.checkpoint("hole-table-public-final")
    require(not gate.record["cleanup_errors"] and gate.checkpoint_error is None, "hole-table public evidence/cleanup failed")


if __name__ == "__main__":
    main()
