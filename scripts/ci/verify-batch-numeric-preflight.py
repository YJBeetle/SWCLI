"""Windows Z26 offline product gate. Never starts/attaches CAD or a daemon.

Run from a clean checkout with installed development dependencies. Git is used
only for identity checks, before the runtime network/process/COM fence. A local
rehearsal is explicitly labelled and never counts as Windows/native acceptance.
"""

import argparse
# ctypes initializes Python's own API handle on import (PyDLL(None) on Unix).
# Do that before the fence; no external library or COM interface is requested.
import ctypes
from contextlib import redirect_stdout, redirect_stderr
import hashlib
import io
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE_FILES = (
    "src/swcli/batch_preflight.py", "src/swcli/sdk/_batch_model.py",
    "src/swcli/sdk/batch_check.py", "src/swcli/sdk/__init__.py",
    "src/swcli/cli.py", "src/swcli/mcp.py", "src/swcli/_model_metrics.py",
    "src/swcli/polygon_geometry.py", "src/swcli/contour_geometry.py",
    "tests/test_batch_numeric_preflight.py", "scripts/ci/verify-batch-numeric-preflight.py",
)


class OfflineViolation(RuntimeError):
    pass


def install_fence():
    def audit(event, args):
        if (event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn"))
                or event in ("os.system", "ctypes.dlopen")):
            raise OfflineViolation("offline gate forbids " + event)
        if event == "import" and str(args[0]).split(".")[0] in (
                "pythoncom", "win32com", "comtypes", "win32api"):
            raise OfflineViolation("offline gate forbids native COM imports")
    sys.addaudithook(audit)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-sha", required=True, help="exact reviewed 40-character Git commit")
    parser.add_argument("--report", type=Path, help="new UTF-8 JSON file; never overwrites")
    parser.add_argument("--allow-non-windows", action="store_true", help="label as local rehearsal only")
    parser.add_argument("--allow-dirty", action="store_true", help="development rehearsal only")
    args = parser.parse_args(argv)
    report = dict(action="verify.batch-numeric-preflight", ok=False, offline=True,
                  native_executed=False, native_accepted=False, windows_verified=False,
                  platform=sys.platform, python=sys.version, python_bits=struct.calcsize("P") * 8,
                  processor_architecture=os.environ.get("PROCESSOR_ARCHITECTURE"),
                  expected_sha=args.expected_sha, tests_run=0)
    output = io.StringIO()
    try:
        if sys.platform != "win32" and not args.allow_non_windows:
            raise ValueError("Windows is required; use --allow-non-windows only for a labelled rehearsal")
        if not re.fullmatch(r"[0-9a-f]{40}", args.expected_sha):
            raise ValueError("expected-sha must be a full lowercase Git SHA")
        if args.report is not None and (args.report.exists() or not args.report.parent.is_dir()):
            raise ValueError("report must be a new file in an existing directory")
        def git(*arguments):
            return subprocess.check_output(["git", "-C", str(ROOT), *arguments], text=True).strip()
        report["actual_sha"] = git("rev-parse", "HEAD")
        if report["actual_sha"] != args.expected_sha:
            raise ValueError("candidate SHA differs from the reviewed SHA")
        # A source checkout is required; include untracked product inputs too.
        report["worktree_status"] = git("status", "--porcelain", "--untracked-files=normal")
        if report["worktree_status"] and not args.allow_dirty:
            raise ValueError("clean checkout required; --allow-dirty is a rehearsal only")
        report["rehearsal"] = (sys.platform != "win32" or bool(report["worktree_status"])
                               or args.allow_dirty or args.allow_non_windows)
        report["source_sha256"] = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                                     for name in SOURCE_FILES}
        sys.dont_write_bytecode = True
        sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
        install_fence()
        report["runtime_fence"] = "network/process/ctypes/COM imports forbidden after Git identity checks"
        with redirect_stdout(output), redirect_stderr(output):
            suite = unittest.defaultTestLoader.loadTestsFromName("test_batch_numeric_preflight")
            result = unittest.TextTestRunner(stream=output, verbosity=2).run(suite)
        report.update(tests_run=result.testsRun, failures=len(result.failures), errors=len(result.errors),
                      skipped=len(result.skipped))
        report["ok"] = result.wasSuccessful() and not result.skipped and result.testsRun >= 10
        report["windows_verified"] = report["ok"] and not report["rehearsal"]
    except Exception as exc:
        report["error"] = dict(type=type(exc).__name__, message=str(exc))
    report["test_output"] = output.getvalue()
    encoded = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)
    if args.report is not None:
        try:
            with args.report.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(encoded + "\n")
        except OSError as exc:
            print("Cannot write new report: " + str(exc), file=sys.stderr)
            return 2
    print(encoded)
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
