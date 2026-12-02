"""Create arc fixtures or verify them in separate owned SOLIDWORKS processes."""
import argparse
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

from swcli.host_processes import solidworks_process_ids
from swcli.hosts.windows import _com_value, _dispatch, wait_windows_host_ready
from swcli.hosts.windows_document_detailing import _native_windows
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_measurements import measure_part_windows
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_sketch_inspection import inspect_sketch_windows
from swcli.hosts.windows_sketches import _sketch_feature, _standard_plane, create_circle_sketch_windows_with_handle
from swcli.hosts.windows_sweeps import verify_sweep_source_geometry
from swcli.sweep_geometry import SWEEP_QUARTER_ARC, verify_sweep_metrics

HERE = Path(__file__).resolve().parent
NAMES = {"profile": "SweepCircle", "path": "SweepArc"}
FILENAMES = {90: "SweepArc90.SLDPRT", 270: "SweepArc270.SLDPRT"}


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sweep = load("_sweep_public", HERE / "verify-sweep-public.py")
owned = load("_sweep_owned", HERE / "gate_support/unit_owned_native.py")
require = sweep.require


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def persist(path, value):
    scratch = path.with_suffix(".tmp")
    with scratch.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    scratch.replace(path)


def retained(pid, launched, image, record, save):
    def observe(value):
        record["capture_observation"] = value
        save()

    require(type(pid) is int and pid > 0 and solidworks_process_ids() == [pid],
            "expected exactly one fresh native PID")
    handle, record["identity"] = owned.capture(pid, launched, str(image), terminate_right=False, observe=observe)
    return handle


def wait_native_exit(handle, record):
    import win32event
    import win32process

    require(win32event.WaitForSingleObject(handle, 15000) == win32event.WAIT_OBJECT_0,
            "retained native process did not exit")
    record["native_exit_code"] = win32process.GetExitCodeProcess(handle)
    require(record["native_exit_code"] == 0 and solidworks_process_ids() == [],
            "native process exit was unclean or the PID inventory is not empty")
    record["exit_observed_timestamp"] = time.time()
    record["exit_confirmed"] = True


@contextmanager
def direct_host(image, record, save):
    import pythoncom
    import win32com.client
    from swcli.daemon.server import acquire_resident_app

    require(solidworks_process_ids() == [], "an existing SOLIDWORKS process prevents an owned launch")
    app = handle = None
    owns_app = False
    pythoncom.CoInitialize()
    try:
        launched = time.time()
        app, owns_app = acquire_resident_app(win32com.client, visible=False)
        require(owns_app, "native host is not owned by this phase")
        handle = retained(_com_value(app, "GetProcessID"), launched, image, record, save)
        wait_windows_host_ready(app, timeout_seconds=120)
        record["revision"] = _com_value(app, "RevisionNumber")
        require(record["revision"] == "33.5.0" and not tuple(_com_value(app, "GetDocuments") or ()),
                "expected a fresh SOLIDWORKS 2025 SP5 host")
        save()
        yield app
    finally:
        primary = sys.exc_info()[1]
        try:
            if owns_app:
                _com_value(app, "ExitApp")
            if handle is not None:
                wait_native_exit(handle, record)
        except Exception as exc:
            record["cleanup_error"] = str(exc)
            if primary is None:
                raise
        finally:
            try:
                if handle is not None:
                    handle.Close()
            finally:
                pythoncom.CoUninitialize()
                save()


def close_document(app, document, record):
    primary = sys.exc_info()[1]
    try:
        app.CloseDoc(_com_value(document, "GetTitle"))
    except Exception as exc:
        record["document_close_error"] = str(exc)
        if primary is None:
            raise


def seed(app, directory, degrees, record, save):
    result, document = create_part_windows_with_handle(app=app)
    require(result["ok"] and document is not None, f"seed part creation failed: {result}")
    try:
        result, profile = create_circle_sketch_windows_with_handle(
            app=app, document=document, plane="top", radius_mm=5)
        require(result["ok"] and profile is not None, f"seed circle creation failed: {result}")
        profile.Name = NAMES["profile"]
        verify_sweep_source_geometry(app, document, profile, "profile")

        plane = _standard_plane(document, "front", primary_only=True)
        document.ClearSelection2(True)
        require(plane is not None and plane.Select2(False, 0), "front path plane selection failed")
        manager = _com_value(document, "SketchManager")
        manager.InsertSketch(True)
        original_add_to_db = _com_value(manager, "AddToDB")
        try:
            require(_com_value(manager, "ActiveSketch") is not None, "path sketch did not enter edit")
            manager.AddToDB = True
            # From center-to-start (-X) to center-to-end (+Y), the minor arc is clockwise.
            direction = -1 if degrees == 90 else 1
            arc = manager.CreateArc(.030, 0, 0, 0, 0, 0, .030, .030, 0, direction)
            require(arc is not None, "CreateArc returned no segment")
            sketch = _com_value(manager, "ActiveSketch")
        finally:
            manager.AddToDB = original_add_to_db
            manager.InsertSketch(True)
            document.ClearSelection2(True)

        path_feature = _sketch_feature(app, document, sketch)
        require(path_feature is not None, "exact path sketch feature was not found")
        path_feature.Name = NAMES["path"]
        observed = inspect_sketch_windows(app=app, document=document, sketch_feature=path_feature, max_segments=1)
        native_segments = tuple(_com_value(sketch, "GetSketchSegments") or ())
        require(observed["ok"] and len(native_segments) == 1, f"seed arc observation failed: {observed}")
        length_mm = float(_com_value(_dispatch(native_segments[0]), "GetLength")) * 1000
        record.update(sketch=observed, arc_length_mm=length_mm)
        save()
        require(math.isclose(length_mm, 30 * math.radians(degrees), rel_tol=0, abs_tol=1e-6),
                "native seed length differs from the intended sweep angle")
        if degrees == 90:
            require(verify_sweep_source_geometry(app, document, path_feature, "path") == SWEEP_QUARTER_ARC,
                    "seed failed positive sweep preflight")
        else:
            from swcli.hosts.windows_feature_inspection import _FeatureError

            try:
                verify_sweep_source_geometry(app, document, path_feature, "path")
            except _FeatureError as exc:
                require(exc.code == "SweepPathConflict" and str(exc) == "arc path must follow the 90 degree minor arc",
                        f"seed missed the major-arc refusal boundary: {exc}")
            else:
                raise RuntimeError("major-arc seed passed sweep preflight")
        require(not tuple(document.GetBodies2(-1, False) or ()), "seed must have no bodies")
        destination = directory / FILENAMES[degrees]
        record["save"] = save_as_native_windows(str(destination), document=document)
        save()
        require(record["save"]["ok"] and record["save"]["api_saved"]
                and record["save"]["save_errors"] == record["save"]["save_warnings"] == 0
                and not record["save"]["document"]["modified"] and destination.stat().st_size >= 512,
                "seed save failed")
        record["sha256"] = digest(destination)
        save()
    finally:
        close_document(app, document, record)


def writer_host(daemon, log, endpoint):
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        for line in log.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("action") == "daemon.serve" and event.get("ok") is True:
                require(event["endpoint"] == endpoint and daemon.poll() is None,
                        "writer endpoint or daemon status changed")
                host = event["host"]
                require(host["owned_by_daemon"] is True and host["shared_interactive"] is False
                        and host["visible"] is False and host["revision"] == "33.5.0",
                        "writer did not start an owned, hidden SOLIDWORKS 2025 SP5 host")
                return host
        require(daemon.poll() is None, "writer daemon exited before readiness")
        time.sleep(1)
    raise RuntimeError("writer daemon readiness timed out")


def run_writer(directory, fixtures, image, record, save, *, probe_factory=None, artifact_name="sweep-output.SLDPRT"):
    require(solidworks_process_ids() == [], "an existing SOLIDWORKS process prevents the writer launch")
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    endpoint = f"127.0.0.1:{port}"
    cli = [sys.executable, "-I", "-m", "swcli"]
    command = [*cli, "daemon", "serve", "--host", "127.0.0.1", "--port", str(port),
               "--startup-timeout", "120", "--tray", "off"]
    stdout = directory / "writer-daemon.stdout"
    stderr = directory / "writer-daemon.stderr"
    handle = None
    with stdout.open("xb") as out, stderr.open("xb") as err:
        launched = time.time()
        daemon = subprocess.Popen(command, stdout=out, stderr=err, env={**os.environ, "SWCLI_TRACE_NATIVE_CALLS": "1"})
        try:
            record["daemon_pid"] = daemon.pid
            record["endpoint"] = endpoint
            save()
            host = writer_host(daemon, stdout, endpoint)
            handle = retained(host["process_id"], launched, image, record, save)
            record["host"] = host
            save()
            writer = directory / "writer"
            probe = [sys.executable, "-I", str(HERE / "verify-sweep-public.py"), "--writer-only", "--quarter-arc",
                     "--fixture", str(fixtures / FILENAMES[90]), "--major-arc-fixture", str(fixtures / FILENAMES[270]),
                     "--profile-name", NAMES["profile"], "--path-name", NAMES["path"],
                     "--output-dir", str(writer), "--endpoint", endpoint]
            if probe_factory is not None:
                probe = probe_factory(writer, endpoint)
            with (directory / "writer-probe.stdout").open("xb") as probe_out, \
                    (directory / "writer-probe.stderr").open("xb") as probe_err:
                record["probe_exit_code"] = subprocess.run(probe, stdout=probe_out, stderr=probe_err,
                                                          timeout=600, check=False).returncode
            save()
            require(record["probe_exit_code"] == 0, "writer probe failed; see its original output and journal")
            result = json.loads((writer / "modeling.json").read_text(encoding="utf-8"))
            require(result["success"] is True and result["writer_host"]["process_id"] == host["process_id"],
                    "writer report is not from the retained native host")
            artifact = result["writer_output"]
            output = writer / artifact_name
            require(Path(artifact["path"]) == output and digest(output) == artifact["sha256"],
                    "writer did not produce the expected saved artifact")
            return artifact
        finally:
            primary = sys.exc_info()[1]
            try:
                if handle is not None:
                    if daemon.poll() is None:
                        stop = [*cli, "--endpoint", endpoint, "--request-timeout", "10", "daemon", "stop", "--json"]
                        with (directory / "writer-stop.stdout").open("xb") as stop_out, \
                                (directory / "writer-stop.stderr").open("xb") as stop_err:
                            record["stop_exit_code"] = subprocess.run(
                                stop, stdout=stop_out, stderr=stop_err, timeout=30, check=False).returncode
                    record["daemon_exit_code"] = daemon.wait(timeout=30)
                    wait_native_exit(handle, record)
                    require(record.get("stop_exit_code") == 0 and record["daemon_exit_code"] == 0,
                            "writer daemon shutdown was unclean")
            except Exception as exc:
                record["cleanup_error"] = str(exc)
                if primary is None:
                    raise
            finally:
                if handle is not None:
                    handle.Close()
                if daemon.poll() is None:
                    daemon.terminate()
                    record["daemon_forced_exit_code"] = daemon.wait(timeout=15)
                save()


def read_saved(app, artifact, record, save):
    path = Path(artifact["path"]).resolve()
    require(digest(path) == artifact["sha256"], "artifact hash changed before reader open")
    opened, document = open_windows_document_with_handle(str(path), app=app, read_only=True, mode="resolved")
    record["open"] = opened
    save()
    require(document is not None, "reader did not obtain the saved part handle")
    try:
        mode = opened["open_mode"]
        require(opened["ok"] is True and opened["read_only"] is True and mode["actual_read_only"] is True
                and mode["actual"] == "resolved" and mode["view_only"] is False
                and opened["api_errors"] == opened["api_warnings"] == 0 and not opened["document"]["modified"],
                "reader did not open the artifact in actual resolved read-only mode")
        measured = measure_part_windows(document=document)
        record["measurement"] = measured
        save()
        require(measured["ok"] is True, "reader measurement failed")
        verify_sweep_metrics(measured["metrics"], SWEEP_QUARTER_ARC)
        definition, stamps = sweep.inspect_reopened_definition(
            app, document, path, artifact["feature"]["name"], NAMES, SWEEP_QUARTER_ARC)
        record.update(definition=definition, definition_update_stamps=stamps)
        save()
        require(definition == artifact["definition"], "independent reader observed a different sweep definition")
    finally:
        close_document(app, document, record)
    require(not tuple(_com_value(app, "GetDocuments") or ()), "reader document did not close")
    record["sha256_after_close"] = digest(path)
    require(record["sha256_after_close"] == artifact["sha256"], "read-only reader changed saved bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("seed", "verify"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--solidworks-exe", type=Path, required=True)
    parser.add_argument("--fixture-dir", type=Path)
    args = parser.parse_args()
    if (args.phase == "verify") != (args.fixture_dir is not None):
        parser.error("--fixture-dir is required for verify and applies only to verify")
    if sys.platform != "win32" or not _native_windows():
        parser.error("native Windows is required")
    image = args.solidworks_exe
    if not image.is_absolute() or image.name.casefold() != "sldworks.exe" or not image.is_file():
        parser.error("--solidworks-exe must name the absolute installed SLDWORKS.exe")
    directory = args.output_dir.resolve()
    directory.mkdir()
    report = {"phase": args.phase, "success": False}

    def save():
        persist(directory / "report.json", report)

    try:
        save()
        if args.phase == "seed":
            with direct_host(image, report.setdefault("host", {}), save) as app:
                cases = report["seeds"] = {}
                for degrees in FILENAMES:
                    seed(app, directory, degrees, cases.setdefault(str(degrees), {}), save)
                    require(not tuple(_com_value(app, "GetDocuments") or ()), "seed document did not close")
        else:
            fixtures = args.fixture_dir.resolve()
            source = json.loads((fixtures / "report.json").read_text(encoding="utf-8"))
            require(source["phase"] == "seed" and source["success"] is True and source["host"]["exit_confirmed"],
                    "seed stage did not complete with a confirmed native exit")
            hashes = report["fixture_hashes"] = {name: digest(fixtures / name) for name in FILENAMES.values()}
            require(all(hashes[name] == source["seeds"][str(angle)]["sha256"]
                        for angle, name in FILENAMES.items()), "seed bytes differ from the completed seed report")
            writer = report["writer"] = {}
            artifact = run_writer(directory, fixtures, image, writer, save)
            require(writer["exit_confirmed"] is True, "writer host exit must precede reader launch")
            report["writer_output"] = artifact
            reader = report["reader"] = {}
            with direct_host(image, reader, save) as app:
                require(reader["identity"]["creation_timestamp"] >= writer["exit_observed_timestamp"],
                        "reader must be a distinct native process created after the writer")
                read_saved(app, artifact, reader, save)
            require(all(digest(fixtures / name) == value for name, value in hashes.items()),
                    "native verification changed original seed bytes")
        report["success"] = True
    except Exception as exc:
        report["first_error"] = {"type": type(exc).__name__, "message": str(exc)}
        raise
    finally:
        save()


if __name__ == "__main__":
    main()
