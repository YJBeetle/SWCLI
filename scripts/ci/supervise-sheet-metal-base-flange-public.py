"""Supervise one installed public sheet-metal gate with a retained native PID handle."""

import argparse
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
import traceback

from swcli.daemon.client import call_daemon
from swcli.host_processes import solidworks_process_ids


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    # -I intentionally removes the script directory. Add just the pinned
    # supervisor helpers, while swcli comes from the installed wheel.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from gate_support.unit_owned_native import capture, exited, require, terminate

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", required=True, choices=("save", "reopen"))
    parser.add_argument("--source-head", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--template", type=Path)
    parser.add_argument("--writer-directory", type=Path)
    args = parser.parse_args()
    require(sys.flags.isolated and sys.dont_write_bytecode, "run with Python -I -B")
    require(args.output_dir.is_absolute() and args.image.is_absolute(), "output and CAD image must be absolute")
    require((args.phase == "save" and args.template and args.template.is_absolute() and not args.writer_directory)
            or (args.phase == "reopen" and args.writer_directory and args.writer_directory.is_absolute() and not args.template),
            "save takes the exact template; reopen takes the completed writer directory")

    import swcli
    import win32event
    import win32process

    require(Path(swcli.__file__).is_relative_to(sys.prefix), "candidate must be installed in the isolated Python environment")
    args.output_dir.mkdir()
    report_path = args.output_dir / "supervisor.json"
    report = {"success": False, "phase": args.phase, "source_head": args.source_head, "python": sys.executable,
              "installed_swcli": swcli.__file__, "cleanup_errors": []}

    def persist():
        scratch = report_path.with_suffix(".tmp")
        scratch.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        scratch.replace(report_path)

    def record_error(error):
        detail = {"type": type(error).__name__, "message": str(error), "traceback": traceback.format_exc()}
        if "first_error" in report:
            report["cleanup_errors"].append(detail)
        else:
            report["first_error"] = detail
        persist()

    daemon = gate = handle = identity = None
    endpoint = None
    try:
        require(solidworks_process_ids() == [], "preexisting CAD prevents owned admission")
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        endpoint = f"127.0.0.1:{port}"
        report["endpoint"] = endpoint
        report["image_sha256"] = digest(args.image)
        report["stage"] = "daemon-startup"
        persist()
        command = [sys.executable, "-I", "-B", "-u", "-m", "swcli", "daemon", "serve",
                   "--host", "127.0.0.1", "--port", str(port), "--startup-timeout", "120", "--tray", "off"]
        daemon_stdout = args.output_dir / "daemon.stdout.log"
        with daemon_stdout.open("xb") as stdout, (args.output_dir / "daemon.stderr.log").open("xb") as stderr:
            launched = time.time()
            daemon = subprocess.Popen(command, stdout=stdout, stderr=stderr)
        report["daemon_pid"] = daemon.pid
        deadline = time.monotonic() + 150
        while b'"action": "daemon.serve"' not in daemon_stdout.read_bytes():
            require(daemon.poll() is None and time.monotonic() < deadline, "owned daemon startup failed")
            time.sleep(0.2)
        health = call_daemon("daemon.health", {}, endpoint=endpoint, timeout_seconds=10)
        report["health"] = health
        host = health["result"]["host"]
        pid = host["process_id"]
        require(health["success"] is True and health["result"]["host_connected"] is True
                and host["owned_by_daemon"] is True and host["shared_interactive"] is False
                and host["revision"] == "33.5.0" and type(pid) is int and solidworks_process_ids() == [pid],
                "unexpected owned CAD identity")
        handle, identity = capture(pid, launched, str(args.image), observe=lambda row: report.update(identity_evidence=row))
        report["host"] = identity
        report["stage"] = "native-gate"
        persist()
        gate_dir = args.output_dir / "gate"
        gate_script = Path(__file__).with_name("verify-sheet-metal-base-flange-public.py")
        command = [sys.executable, "-I", "-B", str(gate_script), "--phase", args.phase,
                   "--source-head", args.source_head, "--endpoint", endpoint, "--output-dir", str(gate_dir)]
        command.extend(["--template", str(args.template)] if args.phase == "save" else
                       ["--writer-directory", str(args.writer_directory)])
        with (args.output_dir / "gate.stdout.log").open("xb") as stdout, (args.output_dir / "gate.stderr.log").open("xb") as stderr:
            gate = subprocess.Popen(command, stdout=stdout, stderr=stderr)
        report["gate_exit"] = gate.wait(timeout=450)
        require(report["gate_exit"] == 0, "public native gate failed; see the original modeling receipt")
        require(json.loads((gate_dir / "modeling.json").read_text(encoding="utf-8"))["success"] is True,
                "public native gate receipt absent or failed")
        report["business_success"] = True
    except Exception as error:
        record_error(error)
    finally:
        report["stage"] = "cleanup"
        persist()
        try:
            if gate is not None and gate.poll() is None:
                gate.kill()
                report["gate_exit"] = gate.wait(timeout=15)
            if daemon is not None and daemon.poll() is None and handle is not None:
                stopped = call_daemon("daemon.shutdown", {}, endpoint=endpoint, timeout_seconds=15)
                report["daemon_stop"] = stopped
                require(stopped["success"] is True and stopped["result"]["stopping"] is True,
                        "owned daemon did not accept clean shutdown")
                report["daemon_exit"] = daemon.wait(timeout=40)
                require(report["daemon_exit"] == 0, "owned daemon exited nonzero")
            if handle is not None:
                require(win32event.WaitForSingleObject(handle, 30_000) == win32event.WAIT_OBJECT_0,
                        "owned SOLIDWORKS did not exit")
                report["host_exit"] = win32process.GetExitCodeProcess(handle)
                require(report["host_exit"] == 0, "owned SOLIDWORKS exited nonzero")
        except Exception as error:
            record_error(error)
        finally:
            # The retained handle is the only native process that may be terminated.
            try:
                if daemon is not None and daemon.poll() is None:
                    daemon.kill()
                    report["daemon_exit"] = daemon.wait(timeout=15)
                if handle is not None and not exited(handle):
                    terminate(handle, identity)
                    require(win32event.WaitForSingleObject(handle, 30_000) == win32event.WAIT_OBJECT_0,
                            "verified owned process remained after termination")
                    report["host_exit"] = win32process.GetExitCodeProcess(handle)
                if handle is not None:
                    handle.Close()
                report["native_after"] = solidworks_process_ids()
                require(report["native_after"] == [], "native process remains")
                if endpoint is not None:
                    with socket.socket() as probe:
                        probe.settimeout(2)
                        report["listener_closed"] = probe.connect_ex(("127.0.0.1", port)) != 0
                    require(report["listener_closed"], "owned daemon listener remains")
            except Exception as error:
                record_error(error)
    report["stage"] = "completed"
    report["success"] = report.get("business_success") is True and "first_error" not in report
    persist()
    return 0 if report["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
