"""Owned Windows drawing calibration for the two candidate hole-table defaults."""

import argparse
from copy import deepcopy
from functools import partial
import hashlib
import importlib.util
from pathlib import Path

from swcli.daemon import operations
from swcli.daemon.operations import DocumentUpdateConflict
from swcli.daemon.documents import DocumentLeaseConflict, DocumentRegistry
from swcli.document_tables import HOLE_TABLE_FIELDS, HOLE_TABLE_SNAPSHOT_FIELDS
from swcli.hosts import windows_document_tables as adapter
from swcli.hosts.native_trace import trace_native_request
from swcli.hosts.windows import _com_value
from swcli.hosts.windows_documents import _diagnose_features, open_windows_document_with_handle
from swcli.hosts.windows_feature_inspection import _same
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.result_schemas import OperationResultInvalid, validate_operation_result

spec = importlib.util.spec_from_file_location("_hole_owned_fixtures", Path(__file__).with_name("prepare-annotation-fixtures.py"))
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)
checked = fixtures.checked

READ = "document.hole-table-options"
WRITE = "document.hole-table-option-set"
IDLE = dict(attempted=False, may_have_changed=False)
ENTERED = dict(attempted=True, may_have_changed=True)
# These are observed only by the gate, never exposed as candidate setters.
REVISION_FIELDS = {
    "revision.box_border": {"kind": "Integer", "symbol": "swDetailingRevisionTableBorderLineWeight", "types": (3,)},
    "revision.grid_border": {"kind": "Integer", "symbol": "swDetailingRevisionTableGridLineWeight", "types": (3,)},
}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require_initial_options(target, peer):
    checked(set(target) == set(peer) == set(HOLE_TABLE_SNAPSHOT_FIELDS), "incomplete drawing snapshots")
    for field in HOLE_TABLE_FIELDS:
        checked(target[field] == {"value": "thin", "native_value": 0}, "unplanned initial hole value: " + field)


def calibrate_case(app, output, constants, plane, reverse, call, case, report, live,
                   *, profile_kind, drawing_template, swconst):
    case.update(success=False, document_type=3, writes=[], noops=[], conflicts=[],
                peer_observations=[], target_revision_observations=[])
    fixtures_proof = case["fixtures"] = {}
    for name in ("hole-source", "hole-peer"):
        proof = fixtures_proof[name] = {}
        fixtures.prepare_case(app, output, constants, plane, reverse, call, proof, report, live,
                              profile_kind=profile_kind, drawing_template=drawing_template, filename_stem=name)
    source = Path(fixtures_proof["hole-source"]["path"])
    peer_path = Path(fixtures_proof["hole-peer"]["path"])
    saved = output / "hole-edited.SLDDRW"

    def open_drawing(path, read_only):
        result, handle = open_windows_document_with_handle(str(path), app=app, read_only=read_only)
        case.setdefault("opens", []).append(result)
        checked(result["ok"] and result["api_errors"] == result["api_warnings"] == 0
                and result["read_only"] is read_only and handle is not None
                and _com_value(handle, "GetType") == 3 and not _com_value(handle, "GetSaveFlag"),
                "drawing fixture did not open with the requested access")
        return handle

    def close_drawing(handle):
        app.CloseDoc(_com_value(handle, "GetTitle"))

    document = call("open-hole-source-writable", lambda: open_drawing(source, False))
    live["document"] = document
    peer = call("open-independent-hole-peer", lambda: open_drawing(peer_path, False))
    checked(not _same(app, document, peer) and _same(app, peer, _com_value(app, "ActiveDoc"))
            and _com_value(app, "GetDocumentCount") == 2, "expected an independent foreground drawing")
    fields = {**HOLE_TABLE_SNAPSHOT_FIELDS, **REVISION_FIELDS}
    installed = call("resolve-installed-hole-table-constants", lambda: adapter._constants(app, fields))
    case["constants"] = installed
    checked(installed == call("cross-check-hole-swconst", lambda: adapter._read_constants(swconst, fields)),
            "explicit swconst differs from the owning installation")
    checked(len({installed[spec["symbol"]] for spec in fields.values() if spec["kind"] == "Integer"})
            == sum(spec["kind"] == "Integer" for spec in fields.values()), "table integer preferences alias each other")

    registry = DocumentRegistry(app)
    target_entry = registry.register(document)
    peer_entry = registry.register(peer)
    checked(target_entry.document_id != peer_entry.document_id, "target and peer share a registry identity")
    session = "hole-table-calibration"
    lease = registry.acquire_lease(target_entry, session_id=session, ttl_seconds=1800)["lease_id"]

    def execute(name, entry, parameters=None, *, token=None):
        descriptor = registry.describe(entry, session_id=session)
        result = operations.execute_operation(app, name, parameters or {}, documents=registry,
            session_id=session, document_id=entry.document_id, expected_update_stamp=descriptor["update_stamp"], lease_id=token)
        try:
            validate_operation_result(name, result)
        except OperationResultInvalid:
            case["invalid_receipt"] = {"operation": name, "result": result}
            raise
        return result

    def read(entry):
        result = execute(READ, entry)
        checked(result["ok"], "hole-table observation failed: " + str(result.get("error")))
        return result

    def revision_options(handle):
        snapshot = adapter._capture(app, handle)
        result = adapter._read_options(handle, installed, REVISION_FIELDS)
        adapter._verify(app, handle, snapshot)
        return result

    def observe_peer():
        result = read(peer_entry)
        result["revision"] = revision_options(peer)
        case["peer_observations"].append(result)
        return result

    initial = case["initial"] = call("read-target-hole-defaults", lambda: read(target_entry))
    initial_peer = call("read-foreground-peer-defaults", observe_peer)
    revision = case["initial_revision"] = call("read-target-revision-defaults", lambda: revision_options(document))
    checked(initial["document"]["active"] is False and initial_peer["document"]["active"] is True, "drawing ownership changed")
    require_initial_options(initial["options"], initial_peer["options"])
    health = case["feature_health"] = call("read-hole-drawing-feature-health", lambda: _diagnose_features(document, 500))
    checked(health["healthy"] and not health["truncated"], "source drawing feature scan is incomplete")

    def parameters(field, expected):
        return dict(field=field, value="normal", expected_options=expected)

    blocked = case["public_write_gate"] = call("verify-hole-public-refusal",
        lambda: execute(WRITE, target_entry, dict(field="hole.box_border", value="thick",
                                                 expected_options=initial["options"]), token=lease))
    checked(not blocked["ok"] and blocked["error"]["type"] == "DocumentTableCalibrationRequired"
            and blocked["mutation"] == IDLE, "uncalibrated public hole write was allowed")

    def refuse_precondition(label, fault, *, stamp, writer):
        try:
            operations.execute_operation(app, WRITE, parameters("hole.box_border", initial["options"]),
                documents=registry, session_id=writer, document_id=target_entry.document_id,
                expected_update_stamp=stamp, lease_id=lease)
        except fault as error:
            case.setdefault("precondition_refusals", {})[label] = {"type": type(error).__name__, "message": str(error)}
        else:
            raise RuntimeError("hole table request bypassed " + label)

    stamp = initial["document"]["update_stamp"]
    call("reject-stale-hole-update-stamp", lambda: refuse_precondition(
        "stamp", DocumentUpdateConflict, stamp=stamp + 1, writer=session))
    call("reject-competing-hole-lease", lambda: refuse_precondition(
        "lease", DocumentLeaseConflict, stamp=stamp, writer=session + "-contender"))

    public_handler = operations.set_document_hole_table_option_windows
    current = initial
    # Process-local candidate entry only. The installed public handler remains closed.
    operations.set_document_hole_table_option_windows = partial(adapter._edit_table_option, calibration=True, hole=True)
    try:
        for field in HOLE_TABLE_FIELDS:
            expected = deepcopy(current["options"])
            changed = call("internal-hole-write:" + field,
                lambda: execute(WRITE, target_entry, parameters(field, expected), token=lease))
            case["writes"].append(changed)
            checked(changed["ok"] and changed["changed"] and changed["mutation"] == ENTERED
                    and changed["native_returned"] is True, "hole write failed: " + str(changed.get("error")))
            expected_after = {**expected, field: {"value": "normal", "native_value": 1}}
            checked(changed["before"] == expected and changed["options"] == expected_after
                    and changed["document"]["modified"] is True
                    and all(changed["document"][key] == initial["document"][key] for key in
                            ("document_id", "title", "path", "type", "active", "current")), "hole write changed an unrelated default or identity")
            current = changed
            noop = call("internal-hole-noop:" + field,
                lambda: execute(WRITE, target_entry, parameters(field, current["options"]), token=lease))
            case["noops"].append(noop)
            checked(noop["ok"] and not noop["changed"] and noop["mutation"] == IDLE
                    and noop["options"] == current["options"] and noop["document"] == current["document"], "hole no-op changed state")
            conflict = call("internal-hole-cas:" + field,
                lambda: execute(WRITE, target_entry, parameters(field, expected), token=lease))
            case["conflicts"].append(conflict)
            checked(not conflict["ok"] and conflict["error"]["type"] == "DocumentTableConflict"
                    and conflict["mutation"] == IDLE, "stale hole snapshot did not fail closed")
            checked(call("check-foreground-peer:" + field, observe_peer) == initial_peer, "independent drawing defaults or state changed")
            observed_revision = call("check-target-revision-defaults:" + field, lambda: revision_options(document))
            case["target_revision_observations"].append(observed_revision)
            checked(observed_revision == revision, "revision table defaults changed")
            checked(call("check-hole-feature-health:" + field, lambda: _diagnose_features(document, 500)) == health,
                    "drawing feature health changed")
    finally:
        operations.set_document_hole_table_option_windows = public_handler

    case["final_options"] = current["options"]
    case["save"] = call("save-hole-defaults-to-new-file", lambda: save_as_native_windows(str(saved), document=document))
    save = case["save"]
    checked(save["ok"] and save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and saved.is_file() and saved.stat().st_size >= 512 and not _com_value(document, "GetSaveFlag"),
            "edited drawing did not save cleanly")
    case["saved_sha256"] = sha256(saved)
    call("close-writable-hole-target", lambda: close_drawing(document))
    live["document"] = document = None
    reopened = call("reopen-edited-hole-target-readonly", lambda: open_drawing(saved, True))
    live["document"] = reopened
    reopened_entry = registry.register(reopened)
    readback = case["persisted"] = call("read-persisted-hole-defaults", lambda: read(reopened_entry))
    checked(reopened_entry.document_id != target_entry.document_id and readback["options"] == current["options"]
            and not readback["document"]["modified"], "fresh read-only drawing did not preserve hole defaults")
    deny = case["readonly_refusal"] = call("reject-readonly-hole-write", lambda: adapter._edit_table_option(
        app=app, document=reopened, field="hole.box_border", value="thin", expected_options=readback["options"],
        calibration=True, hole=True))
    validate_operation_result(WRITE, deny)
    checked(not deny["ok"] and deny["error"]["type"] == "ValueError" and deny["mutation"] == IDLE,
            "read-only drawing allowed a setter")
    case["after_readonly_refusal"] = call("read-hole-defaults-after-readonly-refusal", lambda: read(reopened_entry))
    checked(case["after_readonly_refusal"] == readback, "read-only refusal changed the saved drawing")
    case["persisted_revision"] = call("read-persisted-revision-defaults", lambda: revision_options(reopened))
    checked(case["persisted_revision"] == revision and sha256(saved) == case["saved_sha256"]
            and sha256(source) == fixtures_proof["hole-source"]["file_sha256"]
            and sha256(peer_path) == fixtures_proof["hole-peer"]["file_sha256"], "a source, peer or saved drawing changed unexpectedly")
    call("close-reopened-hole-target", lambda: close_drawing(reopened))
    live["document"] = None
    checked(call("check-foreground-peer-after-reopen", observe_peer) == initial_peer, "independent peer changed during save/reopen")
    call("close-foreground-hole-peer", lambda: close_drawing(peer))
    checked(_com_value(app, "GetDocumentCount") == 0, "hole calibration left open documents")
    case["success"] = True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--swconst", type=Path, required=True)
    parser.add_argument("--drawing-template", type=Path, required=True)
    args = parser.parse_args(argv)
    checked(args.swconst.is_file(), "official swconst type library is required")
    template = args.drawing_template
    checked(template.is_file() and not template.is_symlink()
            and template.suffix.lower() == ".drwdot" and template.stat().st_size > 0,
            "explicit regular nonempty drawing template is required")
    args.output_dir.mkdir()
    runner = partial(calibrate_case, drawing_template=template.resolve(), swconst=args.swconst.resolve())
    with trace_native_request("hole-table-defaults-calibration", "internal.hole-table-defaults"):
        return fixtures.harness.run(args.output_dir.resolve(), args.swconst.resolve(), False, case_runner=runner,
            case_plan=[("drawing", "front", False)], diagnostic_case="document-hole-table-defaults-internal")


if __name__ == "__main__":
    raise SystemExit(main())
