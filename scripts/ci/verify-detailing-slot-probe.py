"""Observe the original defaults of one disposable GB A4 drawing without setters."""

from contextlib import redirect_stderr
import hashlib
import importlib.util
import json
from math import isclose
import os
from pathlib import Path
import re
import sys
import traceback
from uuid import uuid4


def load(filename):
    spec = importlib.util.spec_from_file_location(Path(filename).stem, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


shared = load("verify-detailing-lines-calibration.py")
probe = load("detailing_slot_probe.py")
gate = shared.gate
require = gate.require

PROFILE = "drawing-detailing-slot-readonly-v1"
TLB_SHA256 = "95e36f79890b9dcfb6048218af1f46e2244df60e689a7fba62091e37d47005d6"
GB_TEMPLATE_SHA256 = "8662d4f8719a39fb18ebdc9e1cf363a71162c1c0c6d660db5ce04fe118d25783"
OBSERVE = "detailing-slot.readonly"


def check_file(path, expected, *, suffix):
    require(path.is_absolute() and path.suffix.casefold() == suffix and path.is_file()
            and not path.is_symlink() and path.stat().st_size > 0,
            "expected an explicit regular input file: " + str(path))
    require(re.fullmatch(r"[a-f0-9]{64}", expected) is not None, "expected a lowercase SHA256")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    require(digest == expected, "input digest mismatch: " + str(path))
    return dict(path=str(path.resolve()), sha256=digest)


def check_inputs(args):
    require(re.fullmatch(r"[a-f0-9]{40}", args.source_head) is not None, "expected an exact source commit")
    require(args.swconst.name.casefold() == "swconst.tlb", "expected official swconst.tlb")
    template = args.drawing_template
    require(template.name.casefold() == "gb_a4.drwdot" or
            (template.name.casefold() == "gb.drwdot" and args.drawing_template_sha256 == GB_TEMPLATE_SHA256),
            "select a reviewed gb_a4.drwdot or the retained official gb.drwdot")
    return {
        "swconst": check_file(args.swconst, TLB_SHA256, suffix=".tlb"),
        "drawing_template": check_file(template, args.drawing_template_sha256, suffix=".drwdot"),
        "wheel": check_file(args.wheel, args.wheel_sha256, suffix=".whl"),
    }


def check_sheet(sheet):
    properties = sheet["properties"]
    require(sheet["unit"] == "meter" and len(properties) == 8 and properties[0] == 6
            and all(type(value) in (int, float) and isclose(value, expected, abs_tol=0.001)
                    for value, expected in zip(sorted(properties[5:7]), (0.210, 0.297))),
            "selected template did not create an actual A4 sheet")


def verify_report(output, watchdog, args, *, final=True):
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    verify_run(output, watchdog, args, report, profile=PROFILE, mode="readonly", final=final)
    require(report["writes"] == [], "read-only worker emitted writes")
    require(report["fixture_before"] == report["fixture_after"], "fixture changed during observation")
    fixture = report["fixture_before"]
    check_sheet(fixture["sheet"])
    require(fixture["views"] == [] and fixture["drawing"]["type"] == 3
            and fixture["foreground"]["type"] == 1 and fixture["drafting_standard"] == 7
            and fixture["drawing"]["path"] == fixture["foreground"]["path"] == "",
            "expected the unsaved GB drawing and foreground part")
    observation = report["observation"]
    probe._checked_snapshot(observation["options"])
    constants = observation["official_constants"]
    require(constants == probe.REFERENCE_CONSTANTS and all(type(value) is int for value in constants.values()),
            "eight-value observation lacks the expected official constants")
    request_id = report["request_id"]
    rows = [json.loads(line) for line in (output / "native-trace.jsonl").read_text(encoding="utf-8").splitlines()]
    require(all(row.get("event") == "swcli.native-call" and row["worker_pid"] == watchdog["process_id"]
                for row in rows), "invalid native trace event or worker PID")
    gate.check_trace({"request_id": request_id, "trace": rows}, OBSERVE, getters=8, setters=0)
    require(not any(row["phase"] == "begin" and row["call"].rsplit(".", 1)[-1].startswith(
                ("Set", "Save", "New", "Close", "Activate", "Edit", "ForceRebuild", "Exit")) for row in rows),
            "native trace contains a mutation outside the observation contract")
    watchdog["worker_report_sha256"] = hashlib.sha256((output / "report.json").read_bytes()).hexdigest()
    return report


def verify_run(output, watchdog, args, report, *, profile, mode, final):
    require(report["profile"] == profile and report["source_commit"] == args.source_head
            and report["success"] is final and report["mode"] == mode
            and report["full_acceptance_eligible"] is False and report["public_acceptance"] is False
            and report["cleanup_errors"] == [] and "failure" not in report,
            "worker did not complete the expected private profile")
    runtime = report["runtime"]
    require(runtime["mode"] == "wheel" and runtime["wheel_sha256"] == args.wheel_sha256
            and runtime["installed_files"] and report["inputs_before"] == report["inputs_after"] == check_inputs(args)
            and report.get("installed_type_library_same_file") is True, "installed inputs are unproven")
    host = report["host"]
    pid = host["process_id"]
    require(type(pid) is int and pid > 0 and host["revision"] == "33.5.0"
            and host["owned"] is True and host["visible"] is False
            and report["native_before"] == report["native_after"] == []
            and report["native_during"] == [pid] and report["catalog_before"] == report["catalog_after"] == 0
            and report["host_running_on_retained_handle"] is True and report["owned_exit_confirmed"] is True,
            "owned process lifecycle or empty-catalog evidence is missing")
    require(report["supervision"] == json.loads((output / "supervision.json").read_text(encoding="utf-8"))
            and report["supervision"]["worker_pid"] == watchdog["process_id"],
            "report belongs to a different worker")


def runtime_inputs(args, *, check=check_inputs):
    require(args.wheel is not None, "an installed candidate wheel is required")
    inputs = check(args)
    _, head, runtime = shared.candidate_runtime(args)
    require(runtime["mode"] == "wheel" and runtime["wheel_sha256"] == inputs["wheel"]["sha256"],
            "installed wheel identity differs")
    require(sys.prefix != sys.base_prefix and Path(runtime["package"]).resolve().is_relative_to(Path(sys.prefix).resolve()),
            "requires an independent venv with its own installed wheel")
    return head, runtime, inputs


def create_drawing(app, template):
    # Unlike the public fixture helper, this keeps the template's projection.
    from swcli.hosts.native_trace import native_call
    return native_call("drawing-create", "NewDocument", lambda: app.NewDocument(str(template), 6, 0.0, 0.0))


def fixture_state(app, document, foreground, standards):
    from swcli.hosts.windows import _com_value, _describe_document
    from swcli.hosts.windows_drawings import _active, _empty_target
    _active(app, foreground)
    require(_com_value(app, "GetDocumentCount") == 2 and _com_value(foreground, "GetType") == 1,
            "expected exactly the owned drawing and one foreground part")
    state = {}
    _empty_target(document, state)
    check_sheet(state["sheet"])
    extension = _com_value(document, "Extension")
    standard = extension.GetUserPreferenceInteger(standards["swDetailingDimensionStandard"],
                                                  standards["swDetailingNoOptionSpecified"])
    require(type(standard) is int and standard == standards["swDetailingStandardGB"],
            "selected drawing template did not create a GB drawing")
    state["drafting_standard"] = standard
    state["drawing"] = _describe_document(document)
    state["foreground"] = _describe_document(foreground)
    return state


def bound_inputs(parser):
    parser.add_argument("--wheel-sha256", required=True)
    parser.add_argument("--drawing-template-sha256", required=True)


def observe_fixture(app, pid, args, output, engine, report, live, standards):
    from swcli.hosts.native_trace import trace_native_request
    from swcli.hosts.windows_parts import create_part_windows_with_handle

    document = live["document"] = engine.step("create_empty_drawing", lambda: create_drawing(app, args.drawing_template),
                                              {}, "drawing")
    require(document is not None, "NewDocument returned no drawing")
    made, foreground = engine.step("create_foreground_part",
                                   lambda: create_part_windows_with_handle(app=app), {}, "foreground")
    live["foreground"] = foreground
    report["foreground_creation"] = made
    require(made["ok"] and foreground is not None, "could not create the foreground part")
    engine.step("fixture_before", lambda: fixture_state(app, document, foreground, standards), report, "fixture_before")
    request_id = report["request_id"] = "detailing-slot-" + uuid4().hex

    def observe():
        with (output / "native-trace.jsonl").open("x", encoding="utf-8") as stream, redirect_stderr(stream):
            with trace_native_request(request_id, OBSERVE):
                return probe.observe_slots(app=app, document=document, owned_pid=pid)

    engine.step("observation", observe, report, "observation")
    engine.step("fixture_after", lambda: fixture_state(app, document, foreground, standards), report, "fixture_after")


def run_owned(args, output, supervision, *, mode, profile, work, verify, check=check_inputs, close_owned=None):
    report = dict(success=False, mode=mode, source_commit=args.source_head, supervision=supervision, cleanup_errors=[])
    engine = gate.Gate(None, output, report)
    report["profile"] = profile
    live = {}
    app = handle = None
    owned = initialized = inventory_available = False
    lifecycle = load("verify-through-all-calibration.py")
    previous_trace = os.environ.get("SWCLI_TRACE_NATIVE_CALLS")
    try:
        def step(name, function):
            return engine.step(name, function, report, name)

        head, runtime, inputs = step("preflight", lambda: runtime_inputs(args, check=check))
        report.update(source_commit=head, runtime=runtime, inputs_before=inputs)
        from swcli.daemon.server import acquire_resident_app
        from swcli.host_processes import solidworks_process_ids
        from swcli.hosts.windows import _com_value, wait_windows_host_ready
        from swcli.hosts.windows_document_detailing import _load_constants, _native_windows

        require(_native_windows(), "requires native Windows before COM acquisition")
        inventory_available = True
        require(step("native_before", solidworks_process_ids) == [], "existing SOLIDWORKS process prevents probe")
        import pythoncom
        import win32com.client as client
        import win32event
        step("initialize_com", pythoncom.CoInitialize)
        initialized = True
        app, owned = engine.step("acquire_owned_hidden_host",
                                 lambda: acquire_resident_app(client, visible=False), {}, "acquire")
        require(owned is True, "probe cannot attach to an existing host")
        pid = step("owned_pid", lambda: _com_value(app, "GetProcessID"))
        # Capture before readiness polling so failure still leaves genuine exit evidence.
        handle = engine.step("capture_owned_process", lambda: lifecycle.capture_process(pid), {}, "capture")
        require(step("host_running_on_retained_handle",
                     lambda: win32event.WaitForSingleObject(handle, 0) == win32event.WAIT_TIMEOUT),
                "owned process is not running")
        require(step("native_during", solidworks_process_ids) == [pid], "unexpected native process inventory")
        engine.step("wait_owned_ready", lambda: wait_windows_host_ready(app, timeout_seconds=120), {}, "ready")
        host = step("host", lambda: dict(process_id=_com_value(app, "GetProcessID"),
                                        revision=_com_value(app, "RevisionNumber"),
                                        owned=owned, visible=_com_value(app, "Visible")))
        require(host == dict(process_id=pid, revision="33.5.0", owned=True, visible=False),
                "owned host PID, revision or visibility differs")
        require(step("catalog_before", lambda: _com_value(app, "GetDocumentCount")) == 0,
                "owned host must have an empty catalogue")

        def official_type_library():
            executable = Path(_com_value(app, "GetExecutablePath"))
            install = executable.parent if executable.suffix.casefold() == ".exe" else executable
            installed = install / "swconst.tlb"
            check_file(installed, TLB_SHA256, suffix=".tlb")
            return os.path.samefile(installed, args.swconst)

        require(step("installed_type_library_same_file", official_type_library),
                "supplied type library is not the owned host's installed file")

        standards = step("official_standard_constants", lambda: _load_constants(
            str(args.swconst.resolve()), ("swDetailingDimensionStandard", "swDetailingStandardGB")))
        require(standards == {"swDetailingDimensionStandard": 13, "swDetailingStandardGB": 7,
                              "swDetailingNoOptionSpecified": 0}, "unexpected GB standard constants")
        os.environ["SWCLI_TRACE_NATIVE_CALLS"] = "1"
        work(app, pid, args, output, engine, report, live, standards)
    except BaseException as exc:
        report["failure"] = dict(type=type(exc).__name__, message=str(exc), traceback=traceback.format_exc())
    finally:
        def tidy(name, fn):
            try:
                return engine.step("cleanup:" + name, fn, report, name)
            except BaseException as exc:
                report["cleanup_errors"].append(dict(stage=name, type=type(exc).__name__, message=str(exc)))

        if owned:
            if close_owned is not None:
                tidy("close_owned_documents", lambda: close_owned(app, live, output))
            else:
                backend = live.get("backend")
                document = live.get("document") if backend is None else backend.document
                foreground = live.get("foreground") if backend is None else backend.foreground
                if document is not None:
                    tidy("close_drawing", lambda: app.CloseDoc(_com_value(document, "GetTitle")))
                if foreground is not None:
                    tidy("close_foreground", lambda: app.CloseDoc(_com_value(foreground, "GetTitle")))
            tidy("catalog_after", lambda: _com_value(app, "GetDocumentCount"))
            tidy("exit_owned", lambda: _com_value(app, "ExitApp"))
        if handle is not None:
            def wait_exit():
                lifecycle.wait_process(handle)
                return True
            tidy("owned_exit_confirmed", wait_exit)
            tidy("close_process_handle", handle.Close)
        if initialized:
            tidy("uninitialize_com", pythoncom.CoUninitialize)
        if inventory_available:
            tidy("native_after", solidworks_process_ids)
        tidy("inputs_after", lambda: check(args))
        if previous_trace is None:
            os.environ.pop("SWCLI_TRACE_NATIVE_CALLS", None)
        else:
            os.environ["SWCLI_TRACE_NATIVE_CALLS"] = previous_trace
        if "failure" not in report and not report["cleanup_errors"]:
            # Self-verify before success; the parent independently repeats this check.
            engine.persist()
            try:
                verify(output, {"process_id": supervision["worker_pid"]}, args, final=False)
            except Exception as exc:
                report["failure"] = dict(type=type(exc).__name__, message=str(exc))
            else:
                report["success"] = True
        engine.persist()
    return 0 if report["success"] else 1


def main(argv=None):
    args, output, supervision = shared.supervised_worker(
        __doc__, argv, require_wheel=True, configure_parser=bound_inputs)
    require(not args.supervision_probe, "this route requires the explicit native read mode")
    return run_owned(args, output, supervision, mode="readonly", profile=PROFILE, work=observe_fixture, verify=verify_report)


if __name__ == "__main__":
    raise SystemExit(main())
