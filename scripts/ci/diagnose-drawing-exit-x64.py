"""Compare native CAD exit codes for a synthetic part and its drawing on hosted x64."""
import argparse
import csv
import ctypes
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
from ctypes import wintypes

from gate_support.unit_owned_native import capture, terminate


PART = "drilled-plate.SLDPRT"
DRAWING = "drilled-plate.SLDDRW"
CASES = ("generate", "part", "drawing")
HOLE_CASES = ("hole-writer", "hole-reader")


def require(value, message):
    if not value:
        raise RuntimeError(message)


def sha(path):
    sha256 = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha256.update(block)
    return sha256.hexdigest()


def persist(path, value):
    pending = path.with_suffix(".pending")
    pending.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    pending.replace(path)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def validate_native_x64(machine):
    require(all(type(value) is int for value in machine) and machine == (0, 0x8664),
            "native Windows AMD64 required for this control")
    return {"process_machine": machine[0], "native_machine": machine[1]}


def machine_type(handle=None):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    if handle is None:
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        handle = kernel.GetCurrentProcess()
    call = kernel.IsWow64Process2
    call.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.USHORT), ctypes.POINTER(wintypes.USHORT)]
    call.restype = wintypes.BOOL
    process, machine = wintypes.USHORT(), wintypes.USHORT()
    if not call(int(handle), ctypes.byref(process), ctypes.byref(machine)):
        raise ctypes.WinError(ctypes.get_last_error())
    return process.value, machine.value


def session(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    call = kernel.ProcessIdToSessionId
    call.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    call.restype = wintypes.BOOL
    result = wintypes.DWORD()
    if not call(pid, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    return result.value


def cad_processes():
    output = subprocess.check_output(
        ["tasklist.exe", "/FO", "CSV", "/NH", "/FI", "IMAGENAME eq SLDWORKS.exe"],
        timeout=15, text=True, errors="replace",
    )
    return [int(row[1]) for row in csv.reader(output.splitlines())
            if len(row) >= 2 and row[0].casefold() == "sldworks.exe"]


def fixture_digests(fixtures):
    return {name: sha(fixtures / name) for name in (PART, DRAWING)}


def generate_fixture(app, fixtures, template, note):
    from swcli.hosts.windows import _com_value as get
    from swcli.hosts.windows_cuts import cut_extrude_sketch_windows_with_handle
    from swcli.hosts.windows_drawings import create_drawing_windows_with_handle, insert_standard_views_windows
    from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
    from swcli.hosts.windows_measurements import measure_part_windows
    from swcli.hosts.windows_native_files import save_as_native_windows
    from swcli.hosts.windows_parts import create_part_windows_with_handle
    from swcli.hosts.windows_sketches import create_circle_sketch_windows_with_handle, create_rectangle_sketch_windows_with_handle

    def verify(name, result):
        note(name, result=result)
        require(result.get("ok") is True, f"native step failed: {name}")

    fixtures.mkdir()
    result, part = create_part_windows_with_handle(app=app)
    verify("create-part", result)
    result, profile = create_rectangle_sketch_windows_with_handle(
        app=app, document=part, plane="front", width_mm=40, height_mm=30)
    verify("rectangle", result)
    result, _ = extrude_sketch_windows_with_handle(app=app, document=part, sketch_feature=profile, depth_mm=8)
    verify("extrude", result)
    for x, y, radius in ((-8, -3, 2), (10, 5, 3)):
        result, profile = create_circle_sketch_windows_with_handle(
            app=app, document=part, plane="front", radius_mm=radius, center_x_mm=x, center_y_mm=y)
        verify("circle", result)
        result, _ = cut_extrude_sketch_windows_with_handle(
            app=app, document=part, sketch_feature=profile, end_condition="through-all")
        verify("cut-through-all", result)
        require(result["end_condition"] == "through-all", "unexpected hole termination")
    measured = measure_part_windows(document=part)
    verify("verify-fixture-geometry", measured)
    metrics = measured["metrics"]
    require(metrics["solid_body_count"] == 1 and math.isclose(
        metrics["volume_mm3"], (40 * 30 - math.pi * (2**2 + 3**2)) * 8, rel_tol=1e-7),
        "synthetic plate physical volume differs")
    part_path = fixtures / PART
    verify("save-part", save_as_native_windows(str(part_path), document=part))
    configuration = get(get(get(part, "ConfigurationManager"), "ActiveConfiguration"), "Name")
    result, drawing = create_drawing_windows_with_handle(app=app, template=str(template), projection="third-angle")
    verify("create-drawing", result)
    views = insert_standard_views_windows(
        app=app, document=drawing, source_document=part, configuration=configuration)
    verify("three-standard-views", views)
    require(len(views["views"]) == 3, "expected three generated model views")
    verify("save-drawing", save_as_native_windows(str(fixtures / DRAWING), document=drawing))
    require(get(part, "GetSaveFlag") is False and get(drawing, "GetSaveFlag") is False,
            "synthetic documents are dirty after save")
    return [(DRAWING, get(drawing, "GetTitle")), (PART, get(part, "GetTitle"))]


def open_fixture(app, fixtures, name, note):
    from swcli.hosts.windows import _com_value as get
    from swcli.hosts.windows_open_modes import open_explicit_document

    source = (fixtures / name).resolve()
    receipt = {}
    kind = 1 if name == PART else 3
    note("OpenDoc7.begin", file=name)
    document = open_explicit_document(app, source, kind, "resolved", {}, True, None, receipt)
    note("OpenDoc7.return", file=name, receipt=receipt)
    mode = receipt["open_mode"]
    require(document is not None and receipt["api_errors"] == 0 and mode["actual"] == "resolved"
            and mode["actual_read_only"] is True and mode["view_only"] is False
            and get(document, "GetSaveFlag") is False and Path(get(document, "GetPathName")).resolve() == source,
            f"unexpected native read-only state for {name}")
    title = get(document, "GetTitle")
    require(isinstance(title, str) and title, f"unexpected title for {name}")
    return document, (name, title)


def reopen_fixtures(app, fixtures, watched_case, note):
    from swcli.hosts.windows import _com_value as get, _dispatch

    part, part_title = open_fixture(app, fixtures, PART, note)
    if watched_case == "part":
        require(get(app, "GetDocumentCount") == 1, "expected only the explicit part")
        return [part_title]

    drawing, drawing_title = open_fixture(app, fixtures, DRAWING, note)
    groups = get(drawing, "GetViews")
    require(len(groups) == 1 and len(groups[0]) == 4, "expected one sheet with three model views")
    expected = (fixtures / PART).resolve()
    references = []
    for raw in groups[0][1:]:
        reference = get(_dispatch(raw), "ReferencedDocument")
        require(reference is not None, "model view did not resolve the synthetic part")
        observed = Path(get(reference, "GetPathName")).resolve()
        same = app.IsSame(reference, part)
        references.append({"path": str(observed), "is_same": same})
        require(observed == expected and same == 1, "model view reference differs from the open part")
    note("verified-view-references", references=references)
    require(get(app, "GetDocumentCount") == 2, "expected only the explicit drawing and part")
    return [drawing_title, part_title]


def observe_case(args):
    import pythoncom
    import win32com.client
    import win32event
    import win32process
    from swcli.daemon.server import acquire_resident_app
    from swcli.hosts.windows import _com_value as get, wait_windows_host_ready

    record = {"case": args.case, "worker_pid": os.getpid(), "events": [],
              "business_complete": False, "success": False}
    receipt = args.output / "worker.json"

    def note(label, **details):
        record["events"].append({"event": label, "monotonic": time.monotonic(), **details})
        persist(receipt, record)

    def observe_exit(label):
        state = win32event.WaitForSingleObject(handle, 0)
        require(state in (win32event.WAIT_OBJECT_0, win32event.WAIT_TIMEOUT), "process wait failed")
        signaled = state == win32event.WAIT_OBJECT_0
        note(label, signaled=signaled, code=win32process.GetExitCodeProcess(handle) if signaled else None)
        return signaled

    app = handle = None
    pythoncom.CoInitialize()
    try:
        record["python_machine"] = validate_native_x64(machine_type())
        started = time.time()
        app, owned = acquire_resident_app(win32com.client, visible=True)
        require(owned, "unexpected existing CAD host")
        pid = get(app, "GetProcessID")
        require(type(pid) is int and pid > 0 and session(pid) == session(os.getpid()), "CAD session differs")
        handle, identity = capture(pid, started, str(args.expected_image), terminate_right=False)
        persist(args.output / "offer.json", identity)
        end = time.monotonic() + 30
        while not args.admission.is_file():
            require(time.monotonic() < end, "external CAD admission timed out")
            time.sleep(.1)
        require(load(args.admission) == identity, "external CAD identity differs")
        record["cad_machine"] = validate_native_x64(machine_type(handle))
        wait_windows_host_ready(app, timeout_seconds=120)
        record["host"] = {k: get(app, k) for k in (
            "RevisionNumber", "Visible", "UserControl", "UserControlBackground")}
        record["host"]["session"] = session(pid)
        require(record["host"]["RevisionNumber"] == "33.5.0", "unexpected installed SOLIDWORKS build")
        require(record["host"]["Visible"] is True and record["host"]["UserControl"] is True
                and get(app, "GetDocumentCount") == 0, "expected empty foreground host")
        note("admitted-empty")
        hole_expected = None
        if args.case == "generate":
            titles = generate_fixture(app, args.fixtures, args.drawing_template, note)
            expected = fixture_digests(args.fixtures)
        else:
            expected = load(args.output.parent / "fixture-sha256.json")
            require(fixture_digests(args.fixtures) == expected, "synthetic fixture bytes differ")
            if args.case in HOLE_CASES:
                from gate_support.drawing_hole_x64 import close_targets, input_digests, observe_english_case
                try:
                    hole_expected = observe_english_case(args, app, note)
                except Exception as error:
                    record["first_error"] = {"type": type(error).__name__, "message": str(error)}
                    note("hole-first-error")
                titles = close_targets(app, args.fixtures / args.case)
            else:
                titles = reopen_fixtures(app, args.fixtures, args.case, note)
        gc.collect()
        for name, title in titles:
            before = get(app, "GetDocumentCount")
            note("CloseDoc.begin", file=name, count=before)
            app.CloseDoc(title)
            note("CloseDoc.return", file=name)
            require(not observe_exit("CloseDoc.after"), "CAD exited during CloseDoc")
            after = get(app, "GetDocumentCount")
            note("CloseDoc.catalog", file=name, count=after)
            require(after == before - 1, "closing a specific document did not remove exactly one entry")
        require(get(app, "GetDocumentCount") == 0, "post-close CAD catalog is not empty")
        require(fixture_digests(args.fixtures) == expected, "fixture bytes changed during lifecycle")
        record["fixture_sha256"] = expected
        if hole_expected is not None:
            record["hole_file_sha256_after_close"] = input_digests(args.fixtures / args.case, hole_expected)
            require(record["hole_file_sha256_after_close"] == hole_expected, "English hole case bytes changed on close")
        record["business_complete"] = "first_error" not in record
        note("empty-catalog")
        if args.case == "generate":
            persist(args.output.parent / "fixture-sha256.json", expected)
        until = time.monotonic() + 2
        while time.monotonic() < until:
            pythoncom.PumpWaitingMessages()
            time.sleep(.05)
        require(not observe_exit("before-ExitApp"), "CAD exited before ExitApp")
        note("ExitApp.begin")
        get(app, "ExitApp")
        note("ExitApp.return")
        app = None
        gc.collect()
        note("app-released")
        until = time.monotonic() + 35
        while time.monotonic() < until:
            pythoncom.PumpWaitingMessages()
            if win32event.WaitForSingleObject(handle, 100) == win32event.WAIT_OBJECT_0:
                break
        require(observe_exit("after-ExitApp"), "CAD did not naturally signal after ExitApp")
        record["cad_exit_code"] = win32process.GetExitCodeProcess(handle)
        record["success"] = record["business_complete"] and record["cad_exit_code"] == 0
    except Exception as error:
        key = "cleanup_error" if "first_error" in record else "first_error"
        record[key] = {"type": type(error).__name__, "message": str(error)}
    finally:
        app = None
        gc.collect()
        pythoncom.CoUninitialize()
        if handle is not None:
            handle.Close()
        persist(receipt, record)
    return 0 if record["success"] else 1


def complete_observation(record, worker):
    code = record.get("cad_exit_code")
    return (record.get("naturally_signaled") is True and type(code) is int
            and type(worker.get("cad_exit_code")) is int and code == worker["cad_exit_code"]
            and type(record.get("worker_pid")) is int and record["worker_pid"] == worker.get("worker_pid")
            and worker.get("business_complete") is True
            and record.get("worker_exit_code") == (0 if code == 0 else 1)
            and not record.get("forced") and not record.get("first_error") and not record.get("cleanup_error")
            and not worker.get("first_error"))


def retain_worker_cad(proposal, worker_pid, launched, image):
    pid = proposal.get("pid")
    require(type(pid) is int and pid > 0, "invalid offered CAD PID")
    require(session(pid) == session(worker_pid), "offered CAD session differs")
    handle, observed = capture(pid, launched, str(image))
    if proposal != observed:
        handle.Close()
        raise RuntimeError("worker and supervisor CAD identity differ")
    return handle, observed


def run_case(args, case, base):
    import win32event
    import win32process

    out = base / case
    out.mkdir()
    handle = identity = None
    record = {"case": case, "forced": False, "success": False}
    worker = {}
    admission = out / "admitted.json"
    command = [sys.executable, "-E", "-s", __file__, "--worker", "--case", case,
               "--output", str(out), "--fixtures", str(args.fixtures),
               "--expected-image", str(args.expected_image), "--drawing-template", str(args.drawing_template),
               "--admission", str(admission)]
    try:
        require(not cad_processes(), "pre-existing CAD before phase")
        launched = time.time()
        with (out / "worker.stderr.log").open("wb") as err, (
                out / "worker.stdout.log").open("wb") as stdout:
            with subprocess.Popen(command, stderr=err, stdout=stdout) as child:
                record["worker_pid"] = child.pid
                try:
                    deadline = time.monotonic() + 240
                    while child.poll() is None and time.monotonic() < deadline:
                        offer = out / "offer.json"
                        if handle is None and offer.is_file():
                            proposal = load(offer)
                            handle, identity = retain_worker_cad(proposal, child.pid, launched, args.expected_image)
                            record["cad_identity"] = identity
                            record["cad_machine"] = validate_native_x64(machine_type(handle))
                            persist(out / "supervisor.json", record)
                            persist(admission, identity)
                        time.sleep(.1)
                    require(child.poll() is not None, "owned case timed out")
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait(timeout=10)
                    record["worker_exit_code"] = child.returncode
    except Exception as error:
        record["first_error"] = str(error)
    finally:
        if handle is not None:
            try:
                record["naturally_signaled"] = (
                    win32event.WaitForSingleObject(handle, 5000) == win32event.WAIT_OBJECT_0)
                if not record["naturally_signaled"]:
                    terminate(handle, identity)
                    record["forced"] = True
                require(win32event.WaitForSingleObject(handle, 10000) == win32event.WAIT_OBJECT_0,
                        "bound CAD did not signal")
                record["cad_exit_code"] = win32process.GetExitCodeProcess(handle)
            except Exception as error:
                record["cleanup_error"] = str(error)
            finally:
                handle.Close()
        if (out / "worker.json").is_file():
            worker = load(out / "worker.json")
        complete = complete_observation(record, worker)
        record["success"] = complete and record["cad_exit_code"] == 0
        record["observation_complete"] = complete
        persist(out / "supervisor.json", record)
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("output", "fixtures", "expected-image", "drawing-template"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--case", choices=(*CASES, *HOLE_CASES))
    parser.add_argument("--english-hole-table", action="store_true")
    parser.add_argument("--admission", type=Path)
    args = parser.parse_args(argv)
    if args.worker:
        return observe_case(args)
    require(sys.platform == "win32" and sys.version_info[:2] == (3, 14)
            and os.environ.get("RUNNER_ARCH") == "X64", "requires hosted Windows x64 and Python 3.14")
    require(args.expected_image.is_absolute() and args.expected_image.name.casefold() == "sldworks.exe"
            and args.expected_image.is_file(), "expected installed CAD image")
    require(args.drawing_template.is_absolute() and args.drawing_template.is_file(),
            "expected installed drawing template")
    require(args.output.is_absolute() and args.fixtures.is_absolute() and not args.fixtures.exists()
            and not args.output.is_relative_to(args.fixtures) and not args.fixtures.is_relative_to(args.output),
            "expected separate fresh fixture and evidence roots")
    args.output.mkdir()
    summary = {"process_machine": validate_native_x64(machine_type()), "cases": {},
               "source_commit": os.environ["GITHUB_SHA"], "image_sha256": sha(args.expected_image),
               "python_version": sys.version, "runner_arch": os.environ["RUNNER_ARCH"],
               "drawing_template_sha256": sha(args.drawing_template), "success": False}
    summary["scope"] = "english-hole-table-lifecycle-only" if args.english_hole_table else "drawing-exit-only"
    for case in ((*CASES, *HOLE_CASES) if args.english_hole_table else CASES):
        if case in HOLE_CASES and not all(row["success"] for row in summary["cases"].values()):
            return 1
        result = summary["cases"][case] = run_case(args, case, args.output)
        persist(args.output / "matrix.json", summary)
        if not result["observation_complete"] or cad_processes():
            return 1
    summary["success"] = all(row["success"] for row in summary["cases"].values())
    persist(args.output / "matrix.json", summary)
    return 0 if summary["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
