"""Run both native mirror phases with a retained, installation-verified CAD handle."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

from gate_support.revolve_direction import durable, require
from gate_support.unit_owned_native import capture, exited, terminate
from swcli.host_processes import solidworks_process_ids


def run_worker(command, phase, root, receipt):
    with (root / (phase + ".stdout")).open("xb") as stdout, \
            (root / (phase + ".stderr")).open("xb") as stderr:
        worker = subprocess.Popen(command, stdout=stdout, stderr=stderr, env=os.environ.copy())
        try:
            receipt["worker_exit"] = worker.wait(timeout=600)
        except BaseException:
            receipt["worker_wait_error"] = traceback.format_exc()
            try:
                if worker.poll() is None:
                    worker.kill()
                receipt["worker_exit"] = worker.wait(timeout=15)
            except Exception:
                receipt["worker_cleanup_error"] = traceback.format_exc()
            raise
    require(receipt["worker_exit"] == 0, phase + " worker failed")


def run_phase(args, phase, extra, receipt):
    require(not solidworks_process_ids(), "existing CAD process; refusing to launch")
    launched = time.time()
    cad = subprocess.Popen([str(args.cad)], cwd=args.cad.parent)
    receipt["cad_pid"] = cad.pid
    retained = None
    try:
        retained, identity = capture(cad.pid, launched, str(args.cad),
            observe=lambda value: durable(args.output_dir / (phase + "-identity-observation.json"), value))
        receipt["identity"] = identity
        durable(args.output_dir / (phase + "-ownership.json"), receipt)
        command = [sys.executable, "-B", str(Path(__file__).with_name("verify-part-mirror-calibration.py")),
                   "--source-commit", args.source_commit, "--host-pid", str(cad.pid),
                   "--sldworks", str(args.sldworks), "--output-dir", str(args.output_dir / phase),
                   *extra]
        run_worker(command, phase, args.output_dir, receipt)
        receipt["cad_exit"] = cad.wait(timeout=30)
        require(receipt["cad_exit"] == 0, phase + " CAD did not exit normally")
    except BaseException:
        receipt["first_error"] = traceback.format_exc()
        raise
    finally:
        try:
            if cad.poll() is None:
                if retained is None:
                    # The original CreateProcess handle remains bound to this child.
                    cad.kill()
                elif not exited(retained):
                    terminate(retained, identity)
                receipt["cad_cleanup_requested"] = True
            receipt["cad_exit"] = cad.wait(timeout=15)
        except Exception:
            receipt["cleanup_error"] = traceback.format_exc()
        finally:
            if retained is not None:
                try:
                    retained.Close()
                except Exception:
                    receipt["handle_close_error"] = traceback.format_exc()
    require("cleanup_error" not in receipt and "handle_close_error" not in receipt
            and not solidworks_process_ids(), "CAD cleanup did not complete")


def supervise(args, report):
    run_phase(args, "writer", [], report["writer"])
    writer_receipt = args.output_dir / "writer" / "report.json"
    writer = json.loads(writer_receipt.read_text(encoding="utf-8"))
    require(writer["success"] is True and writer["source_commit"] == args.source_commit
            and writer["host"]["process_id"] == report["writer"]["cad_pid"],
            "writer receipt did not pass against the owned host")
    run_phase(args, "reader", ["--writer-receipt", str(writer_receipt)], report["reader"])
    reader_path = args.output_dir / "reader" / "report.json"
    reader = json.loads(reader_path.read_text(encoding="utf-8"))
    require(reader["success"] is True and reader["source_commit"] == args.source_commit
            and reader["host"]["process_id"] == report["reader"]["cad_pid"]
            and reader["host"]["process_id"] != writer["host"]["process_id"],
            "reader receipt did not pass against a distinct owned host")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cad", type=Path, required=True)
    parser.add_argument("--sldworks", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--source-commit", required=True)
    args = parser.parse_args()
    require(sys.platform == "win32", "native Windows is required")
    args.cad = args.cad.resolve(strict=True)
    args.sldworks = args.sldworks.resolve(strict=True)
    require(args.cad.name.casefold() == "sldworks.exe", "native SOLIDWORKS image required")
    args.output_dir = args.output_dir.resolve()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    report = dict(source_commit=args.source_commit, success=False, writer={}, reader={})
    try:
        supervise(args, report)
        report["success"] = True
    except BaseException:
        report["first_error"] = traceback.format_exc()
        raise
    finally:
        durable(args.output_dir / "supervision.json", report)


if __name__ == "__main__":
    main()
