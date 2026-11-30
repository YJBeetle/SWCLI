"""Installed public CLI/daemon gate for all six assembly center-mark write edges."""

import importlib.util
from pathlib import Path, PureWindowsPath
from shutil import copyfile
import time

from swcli.document_detailing_assembly import ASSEMBLY_CENTER_MARK_FIELDS
from swcli.hosts.windows_document_detailing_part_slot import ASSEMBLY_SET as SET
from swcli.result_schemas import validate_operation_result


_path = Path(__file__).with_name("verify-detailing-part-slot-public.py")
_spec = importlib.util.spec_from_file_location(_path.stem, _path)
part = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(part)
require, check_inputs = part.require, part.check_inputs

PROFILE = "document-detailing-assembly-public-v1"
REPORT = "public-detailing-assembly.json"
SOURCE = "public-assembly-defaults-source.SLDDRW"
BASELINE = part.private.BASELINE
SENTINEL = "auto_center_marks.part_holes"
NO_WRITE = {"attempted": False, "may_have_changed": False}
CONTROLS = {
    "lease_refusal": (0, 0, True),
    "stamp_refusal": (0, 0, True),
    "snapshot_refusal": (part.WIDTH, 1, True),
    "same": (part.WIDTH, 1, False),
    "readonly_refusal": (0, 0, True),
}


def names(field, value):
    label = field.rsplit(".", 1)[-1].replace("_", "-")
    label += "-enabled" if value else "-disabled"
    return "public-" + label + ".SLDDRW", "work/" + label + "-working-copy.SLDDRW"


def save(gate, trace, document, name):
    receipt = part.gate_helpers.save_copy(gate, document, name, "SLDDRW")
    require(all(type(receipt["result"][key]) is int for key in ("save_errors", "save_warnings")),
            "native SaveAs3 counters must be integers")
    return receipt, part.file_call(gate, trace, "document.save-as", part.private.SAVE_API)


def edit(row, key, gate, trace, document, before, field, value, **options):
    receipt = part.edit(gate, trace, document, before, value, field=field, operation=SET, **options)
    proof = trace.proofs[-1]
    require(proof["request_id"] == gate.record["events"][-1]["result"]["request_id"],
            "toggle proof belongs to another CLI request")
    row[key + "_call"] = proof
    row[key] = receipt
    return receipt


def seed(gate, trace, row, save_receipt, name):
    working = gate.directory / name
    require(not working.exists() and part.lines.digest(save_receipt["path"]) == save_receipt["sha256"],
            "working destination already exists or source bytes changed")
    copyfile(save_receipt["path"], working)
    row["seed"] = dict(path=str(working), sha256=part.lines.digest(working), size_bytes=working.stat().st_size)
    row["seed_source"] = save_receipt["sha256"]
    require(row["seed"]["sha256"] == save_receipt["sha256"], "independent working copy differs from its source")
    opened, proof, document, foreground = part.open_background(gate, trace, str(working), readonly=False)
    row["seed_open"], row["seed_open_call"] = opened, proof
    return document, foreground


def run_case(gate, trace, row, document, foreground, field, expected, value):
    retired_lease = part.acquire(gate, document)
    before = row["before"] = part.read(gate, trace, document, expected)
    row["foreground_before"] = part.lines.retained_foreground(gate, document, foreground)
    gate.command("document", "lease", "release", retired_lease)
    lease = part.acquire(gate, document)
    require(lease != retired_lease, "retired lease identity was reused")
    row["lease_rotation"] = dict(retired=retired_lease, current=lease)
    edit(row, "lease_refusal", gate, trace, document, before, field, value,
         lease=retired_lease, error="DocumentLeaseConflict")
    edit(row, "stamp_refusal", gate, trace, document, before, field, value,
         stamp=before["document"]["update_stamp"] + 1, error="DocumentUpdateConflict")
    edit(row, "snapshot_refusal", gate, trace, document, before, field, value,
         options={**expected, SENTINEL: not expected[SENTINEL]}, error="ValueError")
    require(part.read(gate, trace, document, expected) == before, "guard refusals changed drawing state")
    changed = edit(row, "write", gate, trace, document, before, field, value)
    edit(row, "same", gate, trace, document, changed, field, value)
    if value:
        other = next(candidate for candidate in ASSEMBLY_CENTER_MARK_FIELDS if candidate != field)
        edit(row, "companion_refusal", gate, trace, document, changed, other, True,
             error="ValueError", refusal_reason="calibrated assembly center-mark guards")
    target = {**expected, field: value}
    row["after_write"] = part.read(gate, trace, document, target)
    row["foreground_after"] = part.lines.retained_foreground(gate, document, foreground)
    require(row["after_write"]["document"] == changed["document"]
            and row["foreground_before"] == row["foreground_after"],
            "write or controls changed the retained document/foreground unexpectedly")
    row["save"], row["save_call"] = save(gate, trace, document, row["name"])
    row["retired"] = part.close_pair(gate, document, foreground)
    opened, proof, reopened, foreground = part.open_background(gate, trace, row["save"]["host_path"], readonly=True)
    row["open"], row["open_call"] = opened, proof
    require(reopened != document, "read-only reopen reused the retired writable document ID")
    part.acquire(gate, reopened)
    read = row["readonly_read"] = part.read(gate, trace, reopened, target, read_only=True)
    edit(row, "readonly_refusal", gate, trace, reopened, read, field, not value,
         error="ValueError", readonly=True)
    require(part.read(gate, trace, reopened, target, read_only=True) == read, "actual read-only refusal changed drawing state")
    row["readonly_retired"] = part.close_pair(gate, reopened, foreground)
    require(part.lines.digest(row["save"]["path"]) == row["save"]["sha256"]
            and part.lines.digest(row["seed"]["path"]) == row["seed"]["sha256"],
            "write, SaveAs3 or read-only reopen changed a retained artifact")
    gate.checkpoint("assembly-default-case-complete")
    return reopened


def run(gate, trace, template):
    host = part.prepare_host(gate)
    made = gate.command("document", "create", "--type", "drawing", "--template", template, "--projection", "first-angle")
    require(made["created"] is True and made["document"]["type"] == 3 and made["views"] == []
            and made["sheet"]["projection"] == "first-angle", "CLI did not create the empty first-angle drawing")
    document, foreground = made["document"]["document_id"], gate.create()
    ids = {document}
    part.acquire(gate, document)
    part.verify_legacy_reads(gate, document, BASELINE)
    source = gate.record["source"] = {"read": part.read(gate, trace, document, BASELINE)}
    # One same-value SDK/MCP call each also verifies the new compiled contract.
    part.contracts(gate, trace, document, source["read"], field=ASSEMBLY_CENTER_MARK_FIELDS[0], operation=SET,
                   writable=ASSEMBLY_CENTER_MARK_FIELDS, sdk_set="detailing_assembly_option_set")
    source["save"], source["save_call"] = save(gate, trace, document, SOURCE)
    source["retired"] = part.close_pair(gate, document, foreground)
    (gate.directory / "work").mkdir()
    for field in ASSEMBLY_CENTER_MARK_FIELDS:
        source_receipt = source["save"]
        for value in (True, False):
            name, seed_name = names(field, value)
            row = dict(name=name, field=field, value=value)
            gate.record["writes"].append(row)
            document, foreground = seed(gate, trace, row, source_receipt, seed_name)
            require(document not in ids, "working copy reused a retired document ID")
            ids.add(document)
            reopened = run_case(gate, trace, row, document, foreground, field,
                                {**BASELINE, field: not value}, value)
            require(reopened not in ids, "read-only drawing reused a retired document ID")
            ids.add(reopened)
            source_receipt = row["save"]
    require(len(ids) == 13 and part.lines.digest(source["save"]["path"]) == source["save"]["sha256"],
            "source drawing changed or a drawing identity was reused")
    gate.record["host_after"] = gate.health()["host"]
    require(gate.record["host_after"] == host, "public validation replaced its owned host")
    gate.record.update(state="completed", success=True, elapsed_seconds=time.monotonic() - gate.group_started)


def verified_file_call(rows, proof, requests, worker, *, operation, api):
    family = ("SaveAs", "SaveAs2", "SaveAs3") if operation == "document.save-as" else ("OpenDoc6", "OpenDoc7")
    request_id = proof["request_id"]
    calls = [row for row in rows if row["request_id"] == request_id and row["call"].rsplit(".", 1)[-1] in family]
    require(request_id not in requests and proof == dict(request_id=request_id, operation=operation, api=api, worker_pid=worker)
            and len(calls) == 2 and [row["phase"] for row in calls] == ["begin", "end"]
            and calls[0]["sequence"] == calls[1]["sequence"]
            and all(row["operation"] == operation and row["call"] == api and row["worker_pid"] == worker for row in calls),
            "retained native file call does not match its case")
    requests.add(request_id)


def verify_saved(output, name, receipt):
    path = output / name
    result = receipt["result"]
    native_path = PureWindowsPath(path)
    require(path.is_file() and not path.is_symlink() and part.lines.digest(path) == receipt["sha256"]
            and path.stat().st_size == receipt["size_bytes"] >= 512
            and PureWindowsPath(receipt["host_path"]) == native_path
            and PureWindowsPath(receipt["path"]) == native_path
            and result["api_saved"] is True and result["document"]["modified"] is False
            and all(type(result[key]) is int and result[key] == 0 for key in ("save_errors", "save_warnings"))
            and PureWindowsPath(result["document"]["path"]) == native_path,
            "retained SaveAs3 original or success receipt differs")


def verify_case_options(row, field, value):
    before, after = {**BASELINE, field: not value}, {**BASELINE, field: value}
    result = row["write"]
    validate_operation_result(SET, result)
    require(row["before"]["options"] == before == result["before"]
            and result["options"] == result["after_set"] == result["after_dirty"] == after
            and row["after_write"]["options"] == row["readonly_read"]["options"] == after
            and result["field"] == field and result["changed"] is result["native_return"] is True,
            "the retained write or read-back differs from its exact eight-value transition")
    for key in ("snapshot_refusal", "same", "readonly_refusal"):
        validate_operation_result(SET, row[key])
        require(row[key]["mutation"] == NO_WRITE, "retained request attempted mutation")
    require(row["same"]["changed"] is False and row["same"]["options"] == after
            and row["readonly_refusal"]["write_enabled"] is False,
            "same-value or read-only refusal receipt differs")


def verify_report(output, watchdog, args):
    path, report, trace_path, rows = part.verify_run(output, watchdog, args, profile=PROFILE, report_name=REPORT)
    require(len(report["writes"]) == 6 and report["source"]["read"]["options"] == BASELINE,
            "six transition edges and their common starting drawing are required")
    setters = [row for row in rows if row["phase"] == "begin" and row["call"] == part.private.gate.SETTER]
    require(len(setters) == 6 and len({row["worker_pid"] for row in setters}) == 1
            and all(row["operation"] == SET for row in setters), "expected six native setters from one daemon worker")
    worker = setters[0]["worker_pid"]
    proof_trace = part.legacy.DetailingTrace(trace_path, snapshot_width=part.WIDTH, auxiliary_getters=(part.LAYOUT_GETTER,))
    file_requests = set()
    events = {event["result"]["request_id"]: event for event in report["events"]
              if isinstance(event.get("result"), dict) and event["result"].get("request_id")}
    source = report["source"]
    verify_saved(output, SOURCE, source["save"])
    verified_file_call(rows, source["save_call"], file_requests, worker, operation="document.save-as", api=part.private.SAVE_API)
    ids = {source["read"]["document"]["document_id"]}
    for index, row in enumerate(report["writes"]):
        field, value = ASSEMBLY_CENTER_MARK_FIELDS[index // 2], index % 2 == 0
        name, seed_name = names(field, value)
        require(row["field"] == field and row["value"] is value and row["name"] == name, "unexpected assembly edge")
        expected_seed = source["save"] if value else report["writes"][index - 1]["save"]
        seed_path = output / seed_name
        require(seed_path.is_file() and not seed_path.is_symlink()
                and PureWindowsPath(row["seed"]["path"]) == PureWindowsPath(seed_path)
                and row["seed_source"] == row["seed"]["sha256"] == expected_seed["sha256"] == part.lines.digest(seed_path)
                and row["seed"]["size_bytes"] == expected_seed["size_bytes"] == seed_path.stat().st_size,
                "the retained independent working copy or source hash differs")
        writable = part.check_open(row["seed_open"], row["seed"]["path"], readonly=False)
        reopened = part.check_open(row["open"], row["save"]["host_path"], readonly=True)
        require(writable["document_id"] == row["before"]["document"]["document_id"]
                and reopened["document_id"] == row["readonly_read"]["document"]["document_id"]
                and not {writable["document_id"], reopened["document_id"]} & ids,
                "file-open receipts disagree with exact or fresh drawing identities")
        ids.update((writable["document_id"], reopened["document_id"]))
        verify_case_options(row, field, value)
        verify_saved(output, name, row["save"])
        for key in ("seed_open_call", "open_call"):
            verified_file_call(rows, row[key], file_requests, worker, operation="document.open", api=part.OPEN_API)
        verified_file_call(rows, row["save_call"], file_requests, worker, operation="document.save-as", api=part.private.SAVE_API)
        expected_calls = {**CONTROLS, "write": (part.WIDTH * 3, 3, False)}
        if value:
            expected_calls["companion_refusal"] = (part.WIDTH, 1, True)
            validate_operation_result(SET, row["companion_refusal"])
            require(row["companion_refusal"]["mutation"] == NO_WRITE
                    and "calibrated assembly center-mark guards" in row["companion_refusal"]["error"]["message"],
                    "companion guard did not preserve the drawing")
        for key, (getters, layout, refused) in expected_calls.items():
            proof = row[key + "_call"]
            actual = proof_trace.verify(proof["request_id"], SET, getters=getters, setters=int(key == "write"), refused=refused)
            require(actual == proof and proof["worker_pid"] == worker, "retained toggle trace does not match the case")
            event = events[proof["request_id"]]
            # PublicGate records operation results in the CLI envelope. Bind
            # that envelope and the literal target to the retained native proof.
            command = event["command"]
            action_index = command.index("detailing-assembly-option-set")
            commanded_value = not value if key == "readonly_refusal" else value
            commanded_field = field
            if key == "companion_refusal":
                commanded_field = next(candidate for candidate in ASSEMBLY_CENTER_MARK_FIELDS if candidate != field)
            require(command[action_index + 1:action_index + 3] == [commanded_field, str(commanded_value).lower()]
                    and command[command.index("--document") + 1] ==
                    (reopened if key == "readonly_refusal" else writable)["document_id"]
                    and event["result"]["ok"] is not refused
                    and all(event["result"].get(name) == item for name, item in row[key].items()),
                    "CLI target, exact document or outcome differs from the retained toggle proof")
            part.verify_layout_trace(actual, layout)
    require(len(ids) == 13 and len(file_requests) == 19, "incomplete owned native document or file identities")
    watchdog.update(public_acceptance=True, worker_report_sha256=part.lines.digest(path),
                    native_trace_sha256=part.lines.digest(trace_path))
    return report


def main(argv=None):
    return part.supervised_main(argv, description=__doc__, profile=PROFILE, report_name=REPORT, run_gate=run)


if __name__ == "__main__":
    raise SystemExit(main())
