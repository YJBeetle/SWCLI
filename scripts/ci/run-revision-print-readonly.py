"""Bound a revision rendering diagnostic and retain ownership on timeout."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from gate_support.unit_owned_native import capture, terminate


def write_once(path, record):
    with path.open("x", encoding="utf-8") as writer:
        json.dump(record, writer, indent=2, ensure_ascii=False)
        writer.flush()
        os.fsync(writer.fileno())


def run(args):
    args.output_dir.mkdir()
    artifacts = args.output_dir / "gate"
    launch = time.time()
    index = 0
    admission = args.output_dir / "cad-admitted.json"
    command = [
        sys.executable, "-E", "-s", "-B",
        str(Path(__file__).with_name("verify-revision-print-readonly.py")),
        "--output-dir", str(artifacts), "--fixtures", str(args.fixtures),
        "--expected-image", str(args.expected_image), "--admission", str(admission),
    ]
    record = dict(command=command, timeout_seconds=args.timeout, cleanup_errors=[])
    handle = identity = None

    if args.require_native_x64:
        command.append("--require-native-x64")

    def checkpoint():
        nonlocal index
        index += 1
        write_once(args.output_dir / f"supervisor-{index:03d}.json", record)

    def capture_cad(worker_identity):
        nonlocal handle, identity
        if handle is None:
            owned_handle, owned_identity = capture(worker_identity["pid"], launch, str(args.expected_image))
            if owned_identity != worker_identity:
                owned_handle.Close()
                raise RuntimeError("retained CAD identity differs from worker identity")
            handle, identity = owned_handle, owned_identity
            record["cad_identity"] = identity
            checkpoint()
            pending = admission.with_suffix(".pending")
            write_once(pending, identity)
            pending.rename(admission)

    try:
        with (args.output_dir / "driver.stdout.log").open("xb") as out, (
                args.output_dir / "driver.stderr.log").open("xb") as err:
            with subprocess.Popen(command, stdout=out, stderr=err) as worker:
                record["worker_pid"] = worker.pid
                checkpoint()
                deadline = time.monotonic() + args.timeout
                try:
                    monitor_worker(worker, record, artifacts, capture_cad, deadline, checkpoint)
                finally:
                    if worker.poll() is None:
                        worker.kill()
                        worker.wait(timeout=10)
                    record["worker_exit_code"] = worker.returncode
    except Exception as error:
        record.setdefault("first_error", dict(stage="supervise", message=str(error)))
    finally:
        if handle is not None:
            import win32event
            import win32process

            try:
                record["cad_signaled_before_cleanup"] = (
                    win32event.WaitForSingleObject(handle, 3000) == win32event.WAIT_OBJECT_0)
                if not record["cad_signaled_before_cleanup"]:
                    terminate(handle, identity)
                    record["cad_forced"] = True
                if win32event.WaitForSingleObject(handle, 10000) != win32event.WAIT_OBJECT_0:
                    raise RuntimeError("owned CAD did not signal within cleanup budget")
                record["cad_exit_code"] = win32process.GetExitCodeProcess(handle)
            except Exception as error:
                record["cleanup_errors"].append(str(error))
            finally:
                handle.Close()
        record["ok"] = (
            record.get("worker_exit_code") == 0 and record.get("cad_exit_code") == 0
            and record.get("cad_signaled_before_cleanup") is True
            and "first_error" not in record and not record["cleanup_errors"]
        )
        checkpoint()
    return 0 if record["ok"] else 1



def monitor_worker(worker, record, artifacts, capture_cad, deadline, checkpoint):
    report = artifacts / "revision-001.json"
    while worker.poll() is None and time.monotonic() < deadline:
        try:
            snapshot = json.loads(report.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            snapshot = {}
        if snapshot.get("cad_identity") is not None and "cad_identity" not in record:
            capture_cad(snapshot["cad_identity"])
        time.sleep(.1)
    if worker.poll() is None:
        record["first_error"] = dict(stage="wait", message="revision-table worker exceeded budget")
        checkpoint()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("output-dir", "fixtures", "expected-image"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--require-native-x64", action="store_true")
    parser.add_argument("--timeout", type=int, default=180, choices=range(30, 601), metavar="30-600")
    args = parser.parse_args()
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
