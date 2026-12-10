"""Run one public drawing-table phase under a retained, independently owned CAD handle."""

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

from swcli.daemon.client import call_daemon
from swcli.host_processes import solidworks_process_ids


def invoke(args):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from gate_support.unit_owned_native import capture, exited, require, terminate
    import swcli
    import win32event
    import win32process

    require(Path(swcli.__file__).is_relative_to(sys.prefix), "must load SWCLI from the installed candidate wheel")
    args.output_dir.mkdir()
    report = {"success": False, "suite": args.suite, "phase": args.phase, "source_head": args.source_head,
              "installed_swcli": swcli.__file__, "errors": [], "forced_cad_cleanup": False}

    def checkpoint():
        path = args.output_dir / "supervisor.json"
        staging = path.with_suffix(".pending")
        staging.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        staging.replace(path)

    def record_error(stage, error):
        report["errors"].append(dict(stage=stage, type=type(error).__name__, message=str(error)))
        checkpoint()

    def start(command, name, **options):
        with (args.output_dir / (name + ".stdout.log")).open("xb") as out, (
                args.output_dir / (name + ".stderr.log")).open("xb") as err:
            return subprocess.Popen(command, stdout=out, stderr=err, **options)

    daemon = gate = handle = identity = None
    endpoint = port = None
    venv_executable = Path(sys.executable).resolve(strict=True)
    base_executable = Path(sys._base_executable).resolve(strict=True)
    require(not base_executable.samefile(venv_executable)
            and venv_executable.parent == (Path(sys.prefix) / "Scripts").resolve(),
            "expected the installed Windows venv and its separate base interpreter")
    python = [str(base_executable), "-I", "-X", "utf8", "-B"]
    launch_environment = {**os.environ, "__PYVENV_LAUNCHER__": str(venv_executable)}
    report["base_python"], report["venv_python"] = str(base_executable), str(venv_executable)
    try:
        require(solidworks_process_ids() == [], "preexisting SOLIDWORKS prevents owned admission")
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        endpoint = f"127.0.0.1:{port}"
        launch = time.time()
        env = {**launch_environment, "SWCLI_TRACE_NATIVE_CALLS": "1"}
        daemon = start([*python, "-u", "-m", "swcli", "daemon", "serve", "--host", "127.0.0.1",
                        "--port", str(port), "--startup-timeout", "120", "--tray", "off", "--visible"],
                       "daemon", env=env)
        report["daemon_pid"] = daemon.pid
        checkpoint()
        deadline = time.monotonic() + 150
        stdout = args.output_dir / "daemon.stdout.log"
        while b'"action": "daemon.serve"' not in stdout.read_bytes():
            require(daemon.poll() is None and time.monotonic() < deadline, "native daemon did not start")
            time.sleep(.2)
        health = call_daemon("daemon.health", {}, endpoint=endpoint, timeout_seconds=10)
        report["health"] = health
        host = health["result"]["host"]
        pid = host["process_id"]
        require(health["success"] and health["result"]["host_connected"]
                and host["owned_by_daemon"] and not host["shared_interactive"]
                and host["revision"] == "33.5.0" and type(pid) is int and solidworks_process_ids() == [pid],
                "cannot bind the single owned native SOLIDWORKS instance")
        handle, identity = capture(pid, launch, str(args.image), observe=lambda row: report.update(identity_evidence=row))
        report["cad_identity"] = identity
        checkpoint()
        gate_dir = args.output_dir / "gate"
        command = [*python, str(Path(__file__).with_name("verify-drawing-table-instances-public.py")),
                   "--endpoint", endpoint, "--phase", args.phase, "--suite", args.suite,
                   "--source-head", args.source_head, "--fixtures", str(args.fixtures), "--output-dir", str(gate_dir)]
        if args.revision_template is not None:
            command.extend(("--revision-template", str(args.revision_template)))
        if args.writer_directory is not None:
            command.extend(("--writer-directory", str(args.writer_directory)))
        gate = start(command, "gate", env=launch_environment)
        report["gate_pid"] = gate.pid
        report["gate_exit"] = gate.wait(timeout=480)
        require(report["gate_exit"] == 0, "public drawing table gate failed, see the gate's original receipt")
        receipt = json.loads((gate_dir / "modeling.json").read_text(encoding="utf-8"))
        require(receipt["success"] and receipt["gate_pid"] == gate.pid,
                "gate receipt did not bind to the retained worker PID")
    except Exception as error:
        record_error("business", error)
    finally:
        try:
            if gate is not None and gate.poll() is None:
                gate.kill()
                report["gate_exit"] = gate.wait(timeout=15)
            if daemon is not None and daemon.poll() is None and handle is not None:
                stopped = call_daemon("daemon.shutdown", {}, endpoint=endpoint, timeout_seconds=15)
                report["daemon_stop"] = stopped
                require(stopped["success"] and stopped["result"]["stopping"], "owned daemon refused shutdown")
                report["daemon_exit"] = daemon.wait(timeout=45)
            if handle is not None:
                report["cad_natural_exit"] = (win32event.WaitForSingleObject(handle, 30_000) == win32event.WAIT_OBJECT_0)
                require(report["cad_natural_exit"], "verified CAD did not exit within the natural shutdown budget")
        except Exception as error:
            record_error("natural-cleanup", error)
        finally:
            try:
                if daemon is not None and daemon.poll() is None:
                    daemon.kill()
                    report["daemon_exit"] = daemon.wait(timeout=15)
                if handle is not None and not exited(handle):
                    report["forced_cad_cleanup"] = True
                    terminate(handle, identity)
                    require(win32event.WaitForSingleObject(handle, 30_000) == win32event.WAIT_OBJECT_0,
                            "retained owned CAD did not signal")
                if handle is not None:
                    report["cad_exit"] = win32process.GetExitCodeProcess(handle)
                report["remaining_cad"] = solidworks_process_ids()
                if port is not None:
                    with socket.socket() as probe:
                        probe.settimeout(2)
                        report["listener_closed"] = probe.connect_ex(("127.0.0.1", port)) != 0
            except Exception as error:
                record_error("cleanup", error)
            finally:
                if handle is not None:
                    handle.Close()
    report["success"] = (not report["errors"] and report.get("cad_natural_exit") is True
                         and report.get("gate_exit") == report.get("daemon_exit") == report.get("cad_exit") == 0
                         and report.get("remaining_cad") == [] and report.get("listener_closed") is True)
    checkpoint()
    return 0 if report["success"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("save", "reopen"), required=True)
    parser.add_argument("--suite", choices=("hole", "hole-english", "revision"), required=True)
    parser.add_argument("--source-head", required=True)
    for name in ("output-dir", "image", "fixtures"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--revision-template", type=Path)
    parser.add_argument("--writer-directory", type=Path)
    args = parser.parse_args()
    opens = args.phase == "reopen"
    if (not all(path.is_absolute() for path in (args.output_dir, args.image, args.fixtures))
            or opens != bool(args.writer_directory)
            or (args.suite == "revision" and not opens) != bool(args.revision_template)):
        parser.error("supply absolute paths, a revision template for its writer, and the writer gate directory for reopen")
    return invoke(args)


if __name__ == "__main__":
    raise SystemExit(main())
