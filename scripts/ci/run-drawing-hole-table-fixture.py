"""Bound the fixture-only hole table phase using an independently admitted CAD handle."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from gate_support.unit_owned_native import capture, exited, terminate


def stop_process(process):
    if process.poll() is None:
        process.kill()
        process.wait(timeout=10)


def startup_identity(daemon, log, deadline):
    while time.monotonic() < deadline:
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("action") == "daemon.startup" and event.get("phase") == "host-acquired":
                host = event["host"]
                if host.get("owned_by_daemon") is True and type(host.get("process_id")) is int:
                    return host["process_id"]
        if daemon.poll() is not None:
            break
        time.sleep(.1)
    raise TimeoutError("owned CAD startup identity was not available")


def supervise(daemon, *, bind, drive, stop, cleanup, checkpoint):
    record = {"ok": False, "cleanup_errors": []}
    lease = None
    stage = "bind"
    try:
        lease = bind(daemon)
        record["cad_identity"] = lease[1]
        stage = "persist-admission"
        checkpoint(record)
        stage = "fixture"
        record["driver_exit_code"] = drive()
        if record["driver_exit_code"] != 0:
            raise RuntimeError("fixture driver returned nonzero")
        stage = "stop"
        record["stop_exit_code"] = stop()
        record["daemon_exit_code"] = daemon.wait(timeout=20)
        if record["stop_exit_code"] != 0 or record["daemon_exit_code"] != 0:
            raise RuntimeError("daemon stop failed")
        record.update(cleanup(lease, False))
        record["ok"] = record["cad_exit_code"] == 0 and record["cad_signaled_before_cleanup"] is True
    except Exception as error:
        record["first_error"] = dict(stage=stage, type=type(error).__name__, message=str(error))
        try:
            stop_process(daemon)
        except Exception as cleanup_error:
            record["cleanup_errors"].append(str(cleanup_error))
        if lease is not None:
            try:
                record.update(cleanup(lease, True))
            except Exception as cleanup_error:
                record["cleanup_errors"].append(str(cleanup_error))
    finally:
        if lease is not None:
            lease[0].Close()
        try:
            checkpoint(record)
        except OSError as error:
            record["ok"] = False
            record["cleanup_errors"].append(f"final checkpoint: {error}")
            print(json.dumps(record), file=sys.stderr, flush=True)
    return record


def run(args):
    import win32event
    import win32process

    root = args.output_dir.resolve()
    root.mkdir()
    log = root / "daemon.stdout.log"
    endpoint = f"127.0.0.1:{args.port}"
    cli = [sys.executable, "-I", "-m", "swcli", "--endpoint", endpoint]

    def checkpoint(record):
        pending = root / "supervisor.pending"
        pending.write_text(json.dumps(record, indent=2), encoding="utf-8")
        pending.replace(root / "supervisor.json")

    def command(name, argv, timeout):
        with (root / (name + ".stdout.log")).open("xb") as out, (
                root / (name + ".stderr.log")).open("xb") as err:
            with subprocess.Popen(argv, stdout=out, stderr=err) as child:
                try:
                    return child.wait(timeout=timeout)
                finally:
                    stop_process(child)

    admitted = {}

    def bind(daemon):
        pid = startup_identity(daemon, log, time.monotonic() + 120)
        lease = capture(pid, launched, str(args.expected_image))
        admitted.update(lease[1])
        return lease

    def drive():
        if command("health", [*cli, "daemon", "status", "--json"], 120) != 0:
            raise RuntimeError("owned daemon did not report ready")
        health = json.loads((root / "health.stdout.log").read_text(encoding="utf-8"))["result"]
        if not (health["host_connected"] is True and health["host"]["owned_by_daemon"] is True
                and health["host"]["process_id"] == admitted["pid"]):
            raise RuntimeError("daemon health differs from admitted CAD")
        return command("fixture", [sys.executable, "-E", "-s",
                                    str(Path(__file__).with_name("prepare-drawing-hole-table.py")),
                                    "--output-dir", str(root / "fixture"),
                                    "--drawing-template", str(args.drawing_template),
                                    "--endpoint", endpoint], args.timeout)

    def cleanup(lease, allow_terminate):
        handle, identity = lease
        signaled = win32event.WaitForSingleObject(handle, 3000 if allow_terminate else 30000)
        natural = signaled == win32event.WAIT_OBJECT_0
        if not natural:
            if not allow_terminate:
                raise TimeoutError("CAD did not exit after daemon shutdown")
            if not exited(handle):
                terminate(handle, identity)
            if win32event.WaitForSingleObject(handle, 10000) != win32event.WAIT_OBJECT_0:
                raise TimeoutError("bound CAD did not exit after cleanup")
        return dict(cad_signaled_before_cleanup=natural,
                    cad_exit_code=win32process.GetExitCodeProcess(handle))

    import socket

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", args.port))
    with log.open("xb") as out, (root / "daemon.stderr.log").open("xb") as err:
        launched = time.time()
        with subprocess.Popen([*cli, "daemon", "serve", "--host", "127.0.0.1",
                               "--port", str(args.port), "--visible", "--tray", "off"],
                              stdout=out, stderr=err) as daemon:
            record = supervise(daemon, bind=bind, drive=drive,
                               stop=lambda: command("stop", [*cli, "daemon", "stop", "--json"], 20),
                               cleanup=cleanup, checkpoint=checkpoint)
    return 0 if record["ok"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("output-dir", "drawing-template", "expected-image"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--port", type=int, default=48622)
    parser.add_argument("--timeout", type=int, default=180, choices=range(30, 601), metavar="30-600")
    return run(parser.parse_args())


if __name__ == "__main__":
    sys.exit(main())
