"""Supervise a single private DimXpert observation on native Windows."""

import argparse
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def persist(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, UnicodeError, json.JSONDecodeError):
        return {}


def supervise(worker, acquire, admit, owned, receipt, *, budget, monotonic=time.monotonic, pause=time.sleep):
    """Own only the exact worker and an identity-verified, retained CAD handle."""
    deadline = monotonic() + budget
    handle = identity = None
    try:
        while worker.poll() is None:
            if handle is None and "capture_error" not in receipt:
                try:
                    captured = acquire()
                    if captured is not None:
                        handle, identity = captured
                        receipt["cad_identity"] = identity
                        admit(identity)
                except Exception as error:
                    receipt["capture_error"] = repr(error)
            if monotonic() >= deadline:
                receipt["timed_out"] = True
                break
            pause(0.2)
        receipt["worker_exit"] = worker.poll()
        if handle is not None:
            try:
                if not owned.exited(handle):
                    receipt["forced_cad_cleanup"] = True
                    owned.terminate(handle, identity)
                    until = monotonic() + 5
                    while not owned.exited(handle) and monotonic() < until:
                        pause(0.2)
                receipt["cad_exited"] = owned.exited(handle)
                if receipt["cad_exited"]:
                    import win32process
                    receipt["cad_exit"] = win32process.GetExitCodeProcess(handle)
            except Exception as error:
                receipt["cad_cleanup_error"] = repr(error)
    finally:
        try:
            if worker.poll() is None:
                try:
                    receipt["worker_exit"] = worker.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    worker.kill()
                    receipt["forced_worker_cleanup"] = True
                    receipt["worker_exit"] = worker.wait(timeout=5)
        finally:
            if handle is not None:
                handle.Close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("output-dir", "install"):
        parser.add_argument("--" + option, type=Path, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--part-template", type=Path)
    source.add_argument("--fixture", type=Path)
    parser.add_argument("--expect-features", action="store_true")
    parser.add_argument("--source-head", required=True)
    args = parser.parse_args(argv)
    if sys.platform != "win32" or not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.error("run with the direct native Windows Python using -I -B")
    if Path(sys.executable).resolve() != Path(sys._base_executable).resolve():
        parser.error("use the direct Python interpreter")

    import win32process
    # Import only the known checkout helper after verifying the pinned source.
    checkout = Path(__file__).resolve().parents[2]
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True, timeout=20).strip()
    if head != args.source_head or subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=all"], cwd=checkout, timeout=20
    ):
        parser.error("expected clean source checkout at --source-head")
    sys.path.insert(0, str(Path(__file__).resolve().parent / "gate_support"))
    import unit_owned_native as owned

    cad = (args.install / "SLDWORKS.exe").resolve(strict=True)
    tasklist = Path(os.environ["SystemRoot"]) / "System32" / "tasklist.exe"
    listed = subprocess.check_output([str(tasklist), "/NH", "/FO", "CSV", "/FI", "IMAGENAME eq SLDWORKS.exe"],
                                     timeout=15, text=True, errors="replace")
    if any(row and row[0].casefold() == "sldworks.exe" for row in csv.reader(listed.splitlines())):
        parser.error("existing SOLIDWORKS process")

    output = args.output_dir.resolve()
    if output.is_relative_to(checkout):
        parser.error("output directory must be outside candidate checkout")
    output.mkdir()
    native = output / "native"
    receipt = {"source_head": head, "timed_out": False, "success": False}
    worker_script = Path(__file__).with_name("verify-dimxpert-read.py").resolve()
    command = [sys.executable, "-I", "-B", str(worker_script), "--output-dir", str(native)]
    for name in ("swconst", "sldworks", "swdimxpert"):
        command += ["--" + name, str(args.install.resolve() / (name + ".tlb"))]
    if args.fixture:
        command += ["--fixture", str(args.fixture.resolve())]
    else:
        command += ["--part-template", str(args.part_template.resolve())]
    if args.expect_features:
        command += ["--expect-features"]
    try:
        with (output / "worker.stdout").open("xb") as stdout, (output / "worker.stderr").open("xb") as stderr:
            launched = time.time()
            worker = subprocess.Popen(command, stdout=stdout, stderr=stderr)
            receipt["worker_pid"] = worker.pid

            def acquire():
                marker = read_json(native / "window.json")
                if not marker:
                    return None
                pid, hwnd = marker.get("cad_pid"), marker.get("hwnd")
                host = read_json(native / "report.json").get("host", {})
                if not host:
                    return None
                if (marker.get("worker_pid") != worker.pid or type(pid) is not int or pid <= 0
                        or type(hwnd) is not int or host.get("process_id") != pid or host.get("revision") != "33.5.0"
                        or win32process.GetWindowThreadProcessId(hwnd)[1] != pid):
                    raise RuntimeError("worker, native host and HWND did not identify the same owned CAD")
                return owned.capture(pid, launched, str(cad),
                                     observe=lambda value: persist(output / "cad-identity.json", value))

            def admit(identity):
                persist(native / "admitted.json", {"worker_pid": worker.pid, "cad_pid": identity["pid"]})

            supervise(worker, acquire, admit, owned, receipt, budget=360)
        report = read_json(native / "report.json")
        receipt["native_failure"] = report.get("failure")
        receipt["native_cleanup_errors"] = report.get("cleanup_errors")
        receipt["success"] = (
            report.get("success") is True and receipt.get("worker_exit") == 0 and receipt.get("cad_exit") == 0
            and not receipt["timed_out"] and not receipt.get("capture_error")
            and not receipt.get("forced_cad_cleanup") and not receipt.get("forced_worker_cleanup")
        )
    except Exception as error:
        receipt["supervisor_error"] = repr(error)
    finally:
        persist(output / "supervision.json", receipt)
    return 0 if receipt["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
