"""Run each calibration phase against an exact, newly started Windows CAD process."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

from gate_support.unit_owned_native import capture, exited, terminate
from swcli.host_processes import solidworks_process_ids
from swcli.hosts.windows_fillets import _check


def run_phase(args, phase, extra, receipt):
    _check(not solidworks_process_ids(), "existing SOLIDWORKS process; refuse to launch")
    launched = time.time()
    cad = subprocess.Popen([str(args.cad)], cwd=args.cad.parent)
    receipt["cad_pid"] = cad.pid
    retained = None
    try:
        retained, identity = capture(cad.pid, launched, str(args.cad))
        receipt["identity"] = identity
        env = dict(os.environ, SWCLI_TRACE_NATIVE_CALLS="1",
                   PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
        command = [sys.executable, "-B", str(Path(__file__).with_name("verify-circular-pattern-calibration.py")),
                   "--source-head", args.source_head, "--host-pid", str(cad.pid), "--fixture", args.fixture,
                   "--output-dir", str(args.output_dir / phase), *extra]
        with (args.output_dir / (phase + ".stdout")).open("xb") as stdout, \
                (args.output_dir / (phase + ".stderr")).open("xb") as stderr:
            with subprocess.Popen(command, env=env, stdout=stdout, stderr=stderr) as worker:
                try:
                    receipt["worker_exit"] = worker.wait(timeout=600)
                except subprocess.TimeoutExpired:
                    receipt["timed_out"] = True
                    worker.kill()
                    receipt["worker_exit"] = worker.wait(timeout=15)
        _check(receipt["worker_exit"] == 0 and not receipt.get("timed_out"), phase + " worker failed")
        receipt["cad_exit"] = cad.wait(timeout=30)
        _check(receipt["cad_exit"] == 0, phase + " SOLIDWORKS process failed to exit normally")
    finally:
        try:
            if cad.poll() is None:
                if retained is None:
                    # This Popen object has the original CreateProcess handle.
                    cad.kill()
                elif not exited(retained):
                    terminate(retained, identity)
                receipt["cad_terminated"] = True
            receipt["cad_exit"] = cad.wait(timeout=15)
        except Exception:
            receipt["cleanup_error"] = traceback.format_exc()
        finally:
            if retained is not None:
                retained.Close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cad", type=Path, required=True)
    parser.add_argument("--typelib", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--source-head", required=True)
    parser.add_argument("--typelib-sha256", required=True)
    parser.add_argument("--fixture", default="30x3", choices=("30x3", "45x2"))
    args = parser.parse_args()
    args.cad = args.cad.resolve(strict=True)
    args.typelib = args.typelib.resolve(strict=True)
    _check(sys.platform == "win32" and args.cad.name.casefold() == "sldworks.exe", "Windows SOLIDWORKS required")
    checkout = Path(__file__).resolve().parents[2]
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, timeout=15, text=True).strip()
    _check(head == args.source_head, "source HEAD differs")
    _check(not subprocess.check_output(["git", "status", "--porcelain"], cwd=checkout, timeout=15, text=True),
           "source checkout must be clean")
    input_digest = hashlib.sha256(args.typelib.read_bytes()).hexdigest()
    _check(input_digest == args.typelib_sha256, "type library report differs")
    args.output_dir = args.output_dir.resolve()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    report = dict(source_head=args.source_head, fixture=args.fixture, success=False, typelib_report_sha256=input_digest, write={}, reopen={})
    try:
        run_phase(args, "write", ["--typelib", str(args.typelib)], report["write"])
        run_phase(args, "reopen", ["--writer-directory", str(args.output_dir / "write")], report["reopen"])
        report["success"] = True
    except Exception:
        report["first_error"] = traceback.format_exc()
        raise
    finally:
        (args.output_dir / "supervision.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
