"""Installed public CLI/daemon validation for the calibrated part-slot default."""

import hashlib
import importlib.util
import json
from pathlib import Path, PureWindowsPath
from shutil import copyfile
import socket
import time

from swcli import __version__
from swcli.document_detailing import DETAILING_FIELDS
from swcli.document_detailing_lines import DETAILING_LINE_SNAPSHOT_FIELDS
from swcli.document_detailing_part_slot import PART_SLOT_FIELD, PART_SLOT_GUARDS, PART_SLOT_SNAPSHOT_FIELDS
from swcli.host_processes import solidworks_process_ids
from swcli.hosts.windows_document_detailing import _native_windows
from swcli.hosts.windows_document_detailing_part_slot import READ, SET, REVISION
from swcli.mcp import DaemonBridge
from swcli.result_schemas import validate_operation_result
from swcli.sdk import Client


def load(filename):
    spec = importlib.util.spec_from_file_location(Path(filename).stem, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lines = load("verify-detailing-lines-public.py")
private = load("verify-detailing-part-slot-write.py")
legacy, gate_helpers, require = lines.legacy, lines.support, lines.require
PROFILE = "document-detailing-part-slot-public-v1"
WIDTH = len(PART_SLOT_SNAPSHOT_FIELDS)
LAYOUT_GETTER = "IModelDocExtension.GetUserPreferenceInteger"
FILES = ("public-part-slot-enabled.SLDDRW", "public-part-slot-disabled.SLDDRW")
OPEN_API = "SldWorks.OpenDoc7"


def check_inputs(args):
    return private.check_inputs(args)


def native_trace(path):
    rows = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            require('"swcli.native-call"' not in line, "malformed native call evidence")
            continue
        if isinstance(row, dict) and row.get("event") == "swcli.native-call":
            rows.append(row)
    return rows


def file_call(gate, trace, operation, api):
    request_id = gate.record["events"][-1]["result"]["request_id"]
    family = {"OpenDoc6", "OpenDoc7"} if operation == "document.open" else {"SaveAs", "SaveAs2", "SaveAs3"}
    rows = [row for row in native_trace(trace.path)
            if row["request_id"] == request_id and row["call"].rsplit(".", 1)[-1] in family]
    require(len(rows) == 2 and all(row["call"] == api and row["operation"] == operation
                                  and row["worker_pid"] == trace.worker for row in rows)
            and rows[0]["sequence"] == rows[1]["sequence"] and [row["phase"] for row in rows] == ["begin", "end"]
            and 0 <= rows[1]["monotonic_seconds"] - rows[0]["monotonic_seconds"] <= 600,
            f"did not prove one {api} call in the owned worker")
    return dict(request_id=request_id, operation=operation, api=api, worker_pid=trace.worker)


def verify_layout_trace(proof, count):
    require(proof["auxiliary_getters"] == {LAYOUT_GETTER: count}, "missing native GB drafting standard checks")


def read(gate, trace, document, expected, *, read_only=False):
    result = gate.command("document", "detailing-part-slot-options", document=document)
    validate_operation_result(READ, result)
    gate.background(result, document)
    part_slot_eligible = not read_only and all(expected[key] is value for key, value in PART_SLOT_GUARDS.items())
    verify_layout_trace(trace.cli(gate, getters=WIDTH, setters=0), int(part_slot_eligible))
    require(result["options"] == expected and result["write_enabled"] is part_slot_eligible,
            "eight-value read or bounded write eligibility differs")
    return result


def edit(gate, trace, document, before, value, *, error=None, options=None, stamp=None, lease=None,
         readonly=False, field=PART_SLOT_FIELD, operation=SET, refusal_reason=None):
    expected = before["options"] if options is None else options
    stamp = before["document"]["update_stamp"] if stamp is None else stamp
    lease = gate.leases[document] if lease is None else lease
    result = gate.command("document", operation.split(".", 1)[1], field, str(value).lower(),
                          "--if-options", json.dumps(expected), "--if-update-stamp", stamp, document=document,
                          lease=lease, expected_error=error)
    transport_error = error in ("DocumentLeaseConflict", "DocumentUpdateConflict")
    changed = error is None and before["options"][field] is not value
    blocked = transport_error or readonly
    proof = trace.cli(gate, getters=0 if blocked else WIDTH * (3 if changed else 1), setters=int(changed))
    verify_layout_trace(proof, 0 if blocked else 3 if changed else 1)
    if transport_error:
        return result
    validate_operation_result(operation, result)
    gate.background(result, document)
    require(result["mutation"] == dict(attempted=changed, may_have_changed=changed),
            "CLI mutation boundary differs from the native calls")
    if error is not None:
        detail = result["error"]["message"]
        reason = refusal_reason or ("not writable" if readonly else "complete expected_options")
        require(reason in detail,
                "CLI refusal reached an unexpected guard")
    else:
        require(result["before"] == before["options"] and result["options"] == {**expected, field: value}
                and result["changed"] is changed, "CLI writer did not preserve its seven guards")
        if not changed:
            require(result["document"] == before["document"], "same-value CLI call changed the drawing")
    return result


def check_open(opened, path, *, readonly):
    descriptor, mode = opened["document"], opened["open_mode"]
    require(all(type(opened[key]) is int and opened[key] == 0 for key in ("api_errors", "api_warnings"))
            and opened["read_only"] is readonly and mode["actual_read_only"] is readonly
            and mode["view_only"] is mode["detailing_mode"] is False and "observation_error" not in mode
            and mode["requested"] == "resolved" and mode["actual"] == "unknown" and mode["matches_request"] is None
            and all(type(mode[key]) is int and mode[key] == 0
                    for key in ("lightweight_count", "resolved_count", "unloaded_count"))
            and descriptor["type"] == 3 and descriptor["modified"] is False
            and PureWindowsPath(descriptor["path"]) == PureWindowsPath(path),
            "OpenDoc7 did not confirm the clean path, actual access or empty normal drawing mode")
    return descriptor


def open_background(gate, trace, path, *, readonly):
    opened = gate.command("document", "open", path, "--mode", "resolved", *(("--read-only",) if readonly else ()))
    proof = file_call(gate, trace, "document.open", OPEN_API)
    descriptor = check_open(opened, path, readonly=readonly)
    return opened, proof, descriptor["document_id"], gate.create()


def close_pair(gate, document, foreground):
    gate.close(document)
    retired = gate.command("document", "inspect", document=document, expected_error="DocumentNotFound")
    gate.close(foreground)
    gate.require_empty()
    return retired


def contracts(gate, trace, document, before, *, field=PART_SLOT_FIELD, operation=SET,
              writable=(PART_SLOT_FIELD,), sdk_set="detailing_part_slot_option_set"):
    context = dict(document_id=document, expected_update_stamp=before["document"]["update_stamp"])
    expected = before["options"]
    parameters = dict(field=field, value=expected[field], expected_options=expected)
    client = Client(endpoint=gate.endpoint, session_id=gate.session, timeout_seconds=600)
    bridge = DaemonBridge(endpoint=gate.endpoint, session_id=gate.session, timeout_seconds=600)
    evidence = gate.record["contracts"] = {}
    with gate.boundary("sdk.read"):
        reply = client.document.detailing_part_slot_options(**context)
        evidence["sdk_read"] = dict(reply.raw)
        require(reply.require_result() == before, "typed SDK observation differs from CLI")
        verify_layout_trace(trace.verify(reply.request_id, READ, getters=WIDTH, setters=0), 1)
    context["lease_id"] = gate.leases[document]
    with gate.boundary("sdk.same-value"):
        reply = getattr(client.document, sdk_set)(**context, **parameters)
        evidence["sdk_noop"] = dict(reply.raw)
        result = reply.require_result()
        require(result["changed"] is False and result["options"] == expected
                and result["document"] == before["document"], "typed SDK same-value call changed the drawing")
        verify_layout_trace(trace.verify(reply.request_id, operation, getters=WIDTH, setters=0), 1)
    with gate.boundary("mcp.capability"):
        capability = bridge.call("capabilities", {"operation": operation})
        evidence["mcp_capability"] = capability
        schema = capability["result"]["operation_schemas"][operation]
        require(capability["success"] and schema["x-swcli-context"] == dict.fromkeys(context, "required")
                and schema["properties"]["field"]["enum"] == list(writable)
                and set(schema["properties"]["expected_options"]["required"]) == set(PART_SLOT_SNAPSHOT_FIELDS),
                "MCP misstated the detailing write guards")
    with gate.boundary("mcp.same-value"):
        reply = bridge.call("execute", {"operation": operation, "parameters": parameters, **context})
        evidence["mcp_noop"] = reply
        require(reply["success"] and reply["result"] == result, "MCP same-value call differs from typed SDK")
        verify_layout_trace(trace.verify(reply["request_id"], operation, getters=WIDTH, setters=0), 1)


def verify_legacy_reads(gate, document, expected):
    for command, fields in (("detailing-options", DETAILING_FIELDS),
                            ("detailing-line-options", DETAILING_LINE_SNAPSHOT_FIELDS)):
        observed = gate.command("document", command, document=document)
        require(observed["options"] == {key: expected[key] for key in fields}, "released detailing snapshot changed shape or value")
        gate.background(observed, document)
        gate.record.setdefault("legacy_reads", {})[command] = observed


def acquire(gate, document):
    return gate.command("document", "lease", "acquire", "--ttl-seconds", 1800, document=document)["lease"]["lease_id"]


def prepare_host(gate):
    health = gate.health()
    host = gate.record["host"] = health["host"]
    require(health["server_version"] == __version__ and host["owned_by_daemon"] is True
            and host["shared_interactive"] is False and host["visible"] is False
            and host["platform"] == "windows" and host["revision"] == REVISION, "public gate requires its own hidden exact Windows host")
    pid = host["process_id"]
    gate.host_handle = gate.capture_process(pid)
    gate.record["native_during"] = solidworks_process_ids()
    require(gate.record["native_during"] == [pid], "native host count or identity differs")
    gate.require_empty()
    return host


def run(gate, trace, template):
    host = prepare_host(gate)
    made = gate.command("document", "create", "--type", "drawing", "--template", template, "--projection", "first-angle")
    require(made["created"] is True and made["document"]["type"] == 3 and made["views"] == []
            and made["sheet"]["projection"] == "first-angle", "CLI did not create the required empty drawing")
    document, foreground = made["document"]["document_id"], gate.create()
    expected = {**PART_SLOT_GUARDS, PART_SLOT_FIELD: False}
    verify_legacy_reads(gate, document, expected)
    used_ids = {document}
    for index, (name, value) in enumerate(zip(FILES, (True, False))):
        row = dict(name=name, field=PART_SLOT_FIELD, value=value)
        gate.record["writes"].append(row)
        if index:
            first = gate.record["writes"][0]["save"]
            seed = gate.directory / "part-slot-enabled-working-copy.SLDDRW"
            require(not seed.exists(), "reverse seed target already exists")
            copyfile(first["path"], seed)
            row["seed"] = dict(path=str(seed), sha256=lines.digest(seed))
            require(row["seed"]["sha256"] == first["sha256"], "reverse seed differs from the closed forward original")
            row["seed_open"], row["seed_open_call"], document, foreground = open_background(
                gate, trace, str(seed), readonly=False)
            require(document not in used_ids, "reverse working copy reused a retired drawing ID")
            used_ids.add(document)
        old_lease = acquire(gate, document)
        before = row["before"] = read(gate, trace, document, expected)
        if not index:
            contracts(gate, trace, document, before)
        row["foreground_before"] = lines.retained_foreground(gate, document, foreground)
        gate.command("document", "lease", "release", old_lease)
        new_lease = acquire(gate, document)
        require(new_lease != old_lease, "released lease identity was reused")
        row["lease_rotation"] = dict(retired=old_lease, current=new_lease)
        row["lease_refusal"] = edit(gate, trace, document, before, value, lease=old_lease, error="DocumentLeaseConflict")
        row["stamp_refusal"] = edit(gate, trace, document, before, value,
                                     stamp=before["document"]["update_stamp"] + 1, error="DocumentUpdateConflict")
        sentinel = "auto_center_marks.part_holes" if not index else "auto_center_marks.assembly_slots"
        stale = {**expected, sentinel: not expected[sentinel]}
        row["snapshot_refusal"] = edit(gate, trace, document, before, value, options=stale, error="ValueError")
        require(read(gate, trace, document, expected) == before, "scope refusals changed drawing state")
        changed = row["write"] = edit(gate, trace, document, before, value)
        row["same"] = edit(gate, trace, document, changed, value)
        expected = {**expected, PART_SLOT_FIELD: value}
        row["after_write"] = read(gate, trace, document, expected)
        require(row["after_write"]["document"] == changed["document"], "fresh read changed the native drawing state")
        row["foreground_after"] = lines.retained_foreground(gate, document, foreground)
        require(row["foreground_before"] == row["foreground_after"], "background write changed foreground part")
        row["save"] = gate_helpers.save_copy(gate, document, name, "SLDDRW")
        row["save_call"] = file_call(gate, trace, "document.save-as", private.SAVE_API)
        row["retired"] = close_pair(gate, document, foreground)
        row["open"], row["open_call"], document, foreground = open_background(
            gate, trace, row["save"]["host_path"], readonly=True)
        require(document not in used_ids, "read-only open reused a retired drawing ID")
        used_ids.add(document)
        acquire(gate, document)
        observed = row["readonly_read"] = read(gate, trace, document, expected, read_only=True)
        row["readonly_refusal"] = edit(gate, trace, document, observed, not value, error="ValueError", readonly=True)
        require(read(gate, trace, document, expected, read_only=True) == observed, "read-only refusal changed drawing state")
        row["readonly_retired"] = close_pair(gate, document, foreground)
        require(lines.digest(row["save"]["path"]) == row["save"]["sha256"], "read-only reopen changed the saved bytes")
        gate.checkpoint("part-slot-case-complete")
    require(len(used_ids) == 4 and all(lines.digest(row["save"]["path"]) == row["save"]["sha256"]
            for row in gate.record["writes"]), "native originals or their four fresh document IDs are unproven")
    require(lines.digest(row["seed"]["path"]) == gate.record["writes"][0]["save"]["sha256"],
            "reverse SaveAs3 modified the seed input")
    gate.record["host_after"] = gate.health()["host"]
    require(gate.record["host_after"] == host, "public gate replaced its owned host")
    gate.record.update(state="completed", success=True, elapsed_seconds=time.monotonic() - gate.group_started)


def verify_run(output, watchdog, args, *, profile, report_name):
    path = output / report_name
    report = json.loads(path.read_text(encoding="utf-8"))
    inputs = check_inputs(args)
    require(report["success"] is True and report["profile"] == profile and report["source_commit"] == args.source_head
            and report["full_acceptance_eligible"] is False and report["inputs_before"] == report["inputs_after"] == inputs
            and report["runtime"]["mode"] == "wheel" and report["runtime"]["wheel_sha256"] == args.wheel_sha256
            and report["runtime"]["installed_files"] and report["supervision"]["worker_pid"] == watchdog["process_id"]
            and report["supervision"] == json.loads((output / "supervision.json").read_text(encoding="utf-8"))
            and report["cleanup_errors"] == [] and report["owned_host_exit_confirmed"] is True
            and report["daemon_exit_code"] == 0 and report["native_before"] == report["native_after"] == []
            and report["native_during"] == [report["host"]["process_id"]] and report["host"] == report["host_after"],
            "candidate identity, public gate, or owned process teardown did not pass")
    trace_path = output / "trace.jsonl"
    trace = trace_path.read_bytes()
    prefix = report["trace_prefix"]
    require(hashlib.sha256(trace[:prefix["size_bytes"]]).hexdigest() == prefix["sha256"], "native trace changed after the group completed")
    rows = native_trace(trace_path)
    return path, report, trace_path, rows


def verify_report(output, watchdog, args):
    path, report, trace_path, rows = verify_run(
        output, watchdog, args, profile=PROFILE, report_name="public-detailing-part-slot.json")
    setters = [row for row in rows if row["phase"] == "begin" and row["call"] == private.gate.SETTER
               and row["operation"] == SET]
    require(len(setters) == 2 and len({row["worker_pid"] for row in setters}) == 1
            and len(report["writes"]) == 2, "expected two owned part-slot setters")
    file_requests = set()
    for (name, value), row in zip(zip(FILES, (True, False)), report["writes"]):
        expected = {**PART_SLOT_GUARDS, PART_SLOT_FIELD: value}
        require(row["name"] == name and row["value"] is value and row["write"]["options"] == expected
                and row["readonly_read"]["options"] == expected and row["open"]["read_only"] is True
                and row["readonly_refusal"]["write_enabled"] is False and row["write"]["native_return"] is True
                and lines.digest(output / name) == row["save"]["sha256"], "public toggle persistence evidence differs")
        check_open(row["open"], row["save"]["host_path"], readonly=True)
        if not value:
            check_open(row["seed_open"], row["seed"]["path"], readonly=False)
        for key in ("save_call", "open_call", *(("seed_open_call",) if not value else ())):
            proof = row[key]
            call = [item for item in rows if item["request_id"] == proof["request_id"] and item["call"] == proof["api"]]
            require(proof["request_id"] not in file_requests and len(call) == 2
                    and [item["phase"] for item in call] == ["begin", "end"]
                    and all(item["worker_pid"] == setters[0]["worker_pid"] == proof["worker_pid"]
                            and item["operation"] == proof["operation"] for item in call),
                    "public native file call proof differs")
            file_requests.add(proof["request_id"])
    watchdog.update(public_acceptance=True, worker_report_sha256=lines.digest(path), native_trace_sha256=lines.digest(trace_path))
    return report


def supervised_main(argv, *, description, profile, report_name, run_gate):
    args, output, supervision = lines.internal.supervised_worker(
        description, argv, require_wheel=True, configure_parser=private.readonly.bound_inputs)
    require(not args.supervision_probe and _native_windows(), "requires explicitly supervised public native Windows")
    head, runtime, inputs = private.readonly.runtime_inputs(args, check=check_inputs)
    native_before = solidworks_process_ids()
    require(native_before == [], "an existing SOLIDWORKS instance prevents public validation")
    lifecycle = load("verify-through-all-calibration.py")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        endpoint = f"127.0.0.1:{sock.getsockname()[1]}"
    gate = lines.PublicGate(directory=output, host_directory=str(output), endpoint=endpoint)
    gate.record_path = output / report_name
    gate.record.update(profile=profile, source_commit=head, runtime=runtime, supervision=supervision,
                       inputs_before=inputs, native_before=native_before, writes=[],
                       evidence_kind="installed-public-cli-daemon-gate", full_acceptance_eligible=False)
    gate.capture_process, gate.host_handle = lifecycle.capture_process, None

    def confirm_exit(gate, daemon):
        require(gate.host_handle is not None, "owned SOLIDWORKS process exit is unconfirmed")
        try:
            lifecycle.wait_process(gate.host_handle)
            gate.record["owned_host_exit_confirmed"] = True
            gate.record["native_after"] = solidworks_process_ids()
            gate.record["daemon_exit_code"] = None if daemon is None else daemon.returncode
            gate.record["inputs_after"] = check_inputs(args)
            require(gate.record["daemon_exit_code"] == 0 and gate.record["native_after"] == []
                    and gate.record["inputs_after"] == inputs, "owned teardown or immutable inputs did not pass")
        finally:
            gate.host_handle.Close()

    return legacy.run_owned_public(gate, str(args.drawing_template), run_gate=run_gate,
                                   snapshot_width=WIDTH, confirm_exit=confirm_exit, auxiliary_getters=(LAYOUT_GETTER,))


def main(argv=None):
    return supervised_main(argv, description=__doc__, profile=PROFILE,
                           report_name="public-detailing-part-slot.json", run_gate=run)


if __name__ == "__main__":
    raise SystemExit(main())
