"""V21 Windows phase runner against a supervisor-prepared isolated worker.

Does not launch/attach/stop CAD or create a daemon. Writer saves the explicitly
supplied isolated drawing in place; the supervisor owns fixture preparation,
native scheduling, movement-propagation witness, close/exit and fresh reader.
A successful phase is NOT full native acceptance. No workflow uses this script.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
import uuid

from swcli import projected_view as contract
from swcli.result_schemas import validate_operation_result


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    require(path.is_file() and not path.is_symlink(), "expected a regular fixture file")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cli_args(operation, parameters, context):
    verb = operation.rsplit(".", 1)[1]
    args = ["drawing", "projected-view", verb, parameters["source_document_id"]]
    for key in ("sheet", "parent_view", "snapshot_id"):
        if key in parameters:
            args.extend(["--"+key.replace("_", "-"), parameters[key]])
    for key, flag in (("document_id", "--document"), ("expected_update_stamp", "--if-update-stamp"),
                      ("lease_id", "--lease")):
        args.extend([flag, str(context[key])])
    return args + ["--json"]


class Surface:
    def __init__(self, args, report):
        from swcli.sdk import Client
        from swcli.mcp import DaemonBridge
        self.args, self.report = args, report
        self.sdk = Client(endpoint=args.endpoint, session_id=args.session)
        self.bridge = DaemonBridge(endpoint=args.endpoint, session_id=args.session)

    def call(self, label, operation, p, ctx, *, expected=True):
        request_id = "v21-" + uuid.uuid4().hex
        entry = dict(label=label, operation=operation, request_id=request_id, parameters=p, context=dict(ctx))
        self.report["receipts"].append(entry)  # Retain intent even on timeout/invalid response.
        surface = self.args.surface
        if operation not in contract.OPERATIONS:
            raw = dict(self.sdk.execute(operation, p, request_id=request_id, **ctx).raw)
            entry["surface"] = "sdk-support"
            result = raw.get("result", {})
        elif surface == "cli":
            command = [sys.executable, "-B", "-m", "swcli", "--endpoint", self.args.endpoint,
                       "--session", self.args.session, "--request-id", request_id, *cli_args(operation, p, ctx)]
            completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=650)
            entry.update(exit_code=completed.returncode, stderr=completed.stderr, stdout=completed.stdout, surface="cli")
            result = json.loads(completed.stdout)
            require(completed.returncode == (0 if expected else 1), "unexpected CLI exit")
            raw = dict(payload=result)
        elif surface == "sdk":
            method = getattr(self.sdk.drawing.projected_view, operation.rsplit(".",1)[1])
            raw = dict(method(**p, **ctx, request_id=request_id).raw)
            entry["surface"] = "sdk"
            result = raw.get("result", {})
        else:
            raw = self.bridge.call("execute", dict(operation=operation, parameters=p, request_id=request_id, **ctx))
            entry["surface"] = "mcp"
            result = raw.get("result", {})
        entry["raw"] = raw
        require(result.get("ok") is expected, label + ": unexpected public result")
        # CLI presentation adds request_id; the operation validator accepts only the contract.
        checked = {key: value for key, value in result.items() if key not in ("request_id", "duration_ms")}
        validate_operation_result(operation, checked)
        if not expected:
            require(checked["mutation"] == dict(attempted=False, may_have_changed=False, native_succeeded=False)
                    and checked["selection_attempted"] is False, label + ": refusal was not zero-write")
        return checked


def frame(result):
    return {k: result[k] for k in ("sheet", "sheet_properties", "projection", "configuration", "parent_view",
                                  "state", "target_position_m", "views")}


def run_phase(args, report, caller):
    ctx = dict(document_id=args.document, expected_update_stamp=args.stamp, lease_id=args.lease)
    p = dict(source_document_id=args.source_document)
    before_source, before_drawing = digest(args.source_path), digest(args.drawing_path)
    report.update(source_sha256_before=before_source, drawing_sha256_before=before_drawing)

    def check_paths(observed):
        require(observed["document"]["document_id"] == args.document and
                os.path.samefile(observed["document"]["path"], args.drawing_path),
                "drawing ID does not identify the fingerprinted file")
        source = caller("source-identity", "document.inspect", {}, dict(document_id=args.source_document))
        require(source["document"]["document_id"] == args.source_document and
                os.path.samefile(source["document"]["path"], args.source_path),
                "source ID does not identify the fingerprinted file")

    if args.phase == "writer":
        old = caller("old-inspection", contract.INSPECT, p, ctx)
        fresh = caller("inspection", contract.INSPECT, p, ctx)
        require(old["state"] == fresh["state"] == "front-only" and not fresh["read_only"] and
                fresh["projection"] == args.projection, "not the supplied single-front writer fixture")
        check_paths(fresh)
        token = lambda result: {key: result[key] for key in ("sheet", "parent_view", "snapshot_id")}
        caller("stale-refused", contract.CREATE, dict(p, **token(old)), ctx, expected=False)
        create_parameters = dict(p, **token(fresh))
        changed = caller("create", contract.CREATE, create_parameters, ctx)
        require(changed["state"] == "projected" and changed["native_verified"] is False,
                "missing candidate projected receipt")
        ctx["expected_update_stamp"] = changed["update_stamp"]
        caller("repeat-refused", contract.CREATE, create_parameters, ctx, expected=False)
        saved = caller("save", "document.save", {}, ctx)
        require(saved.get("api_saved") is True and type(saved.get("save_errors")) is int and
                saved["save_errors"] == 0 and type(saved.get("save_warnings")) is int and
                saved["save_warnings"] == 0 and saved["document"]["modified"] is True and
                saved["document_after"]["modified"] is False and
                saved["document"]["document_id"] == args.document and
                saved["document"]["path"] == saved["document_after"]["path"] == str(args.drawing_path) and
                type(saved["document_after"]["update_stamp"]) is int and
                saved["document_after"]["update_stamp"] >= ctx["expected_update_stamp"],
                "native save was not clean")
        ctx["expected_update_stamp"] = saved["document_after"]["update_stamp"]
        observed = caller("saved-inspection", contract.INSPECT, p, ctx)
        require(frame(observed) == frame(changed) and "snapshot_id" not in observed,
                "saved projected relation changed")
        report.update(saved_frame=frame(observed), old_parameters=create_parameters,
                      drawing_sha256_saved=digest(args.drawing_path))
    else:
        prior = json.loads(args.writer_report.read_text(encoding="utf-8"))
        require(prior["phase_completed"] is True and prior["phase"] == "writer" and
                prior["surface"] == args.surface and prior["projection"] == args.projection and
                prior["product_sha"] == args.product_sha and prior["wheel_sha256"] == args.wheel_sha256 and
                prior["runner_pid"] != os.getpid() and prior["session"] != args.session,
                "reader requires a distinct process/session and matching writer evidence")
        require(prior["drawing_path"] == str(args.drawing_path) and prior["source_path"] == str(args.source_path) and
                prior["source_sha256_before"] == before_source and prior["drawing_sha256_saved"] == before_drawing,
                "saved native files changed before reader")
        observed = caller("reopened-inspection", contract.INSPECT, p, ctx)
        require(observed["read_only"] is True and "snapshot_id" not in observed and
                frame(observed) == prior["saved_frame"], "fresh read-only relation differs")
        check_paths(observed)
        old = dict(prior["old_parameters"], source_document_id=args.source_document)
        caller("old-ticket-refused", contract.CREATE, old, ctx, expected=False)
        report["reopened_frame"] = frame(observed)
    require(digest(args.source_path) == before_source, "source model changed on disk")
    if args.phase == "reader":
        require(digest(args.drawing_path) == before_drawing, "reader changed drawing on disk")
    report.update(source_sha256_after=digest(args.source_path), drawing_sha256_after=digest(args.drawing_path),
                  phase_completed=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("writer", "reader"), required=True)
    parser.add_argument("--surface", choices=("cli", "sdk", "mcp"), required=True)
    parser.add_argument("--projection", choices=("first-angle", "third-angle"), required=True)
    for key in ("endpoint", "session", "document", "source-document", "lease", "product-sha", "wheel-sha256"):
        parser.add_argument("--"+key, required=True)
    parser.add_argument("--stamp", required=True, type=int)
    for key in ("drawing-path", "source-path", "output"):
        parser.add_argument("--"+key, required=True, type=Path)
    parser.add_argument("--writer-report", type=Path)
    parser.add_argument("--ack-isolated-native", action="store_true")
    args = parser.parse_args()
    require(sys.platform == "win32" and struct.calcsize("P") == 8, "Windows x64 Python required")
    require(args.ack_isolated_native, "supervisor isolation acknowledgement required")
    require(re.fullmatch("[0-9a-f]{40}", args.product_sha) and re.fullmatch("[0-9a-f]{64}", args.wheel_sha256),
            "full product SHA and wheel SHA-256 required")
    require(args.phase == "writer" or args.writer_report is not None, "reader needs writer report")
    require(args.drawing_path.is_absolute() and args.source_path.is_absolute(), "absolute fixture paths required")
    # Exclusive report creation prevents overwriting evidence. No CAD action before it exists.
    with args.output.open("x", encoding="utf-8") as stream:
        report = dict(schema="swcli-v21-phase/1", phase=args.phase, surface=args.surface, projection=args.projection,
            product_sha=args.product_sha, wheel_sha256=args.wheel_sha256, native_verified=False,
            phase_completed=False, runner_pid=os.getpid(), python=platform.python_version(), session=args.session,
            drawing_path=str(args.drawing_path), source_path=str(args.source_path), receipts=[],
            outstanding=["native trace audit", "parent-only move/restore witness", "real close enumeration",
                         "fresh CAD/daemon reader identity", "natural CAD/daemon exit codes", "six-cell review"])
        code = 1
        try:
            surface = Surface(args, report)
            run_phase(args, report, surface.call)
            code = 0
        except Exception as exc:
            report["first_error"] = dict(type=type(exc).__name__, message=str(exc))
        finally:
            json.dump(report, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
    print(json.dumps(dict(phase_completed=report["phase_completed"], native_verified=False,
                          report=str(args.output)), ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
