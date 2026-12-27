"""A performance-log exception is a clue, not a replacement for the exit code."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci.gate_support import drawing_shutdown as shutdown


START = 1798385925.01
STOP = START + 2
HEAD = b"<BEGIN_SHUTDOWN>\r\n<FT>1798385925\r\n<F>\r\n"
FAULT = b'<EXCEPTION> "\xd6\xd0\xce\xc4 PRIVATE"\r\n' + b"\r\n".join(
    b"  at " + name + b")" for name in (
        b"System.StubHelpers.StubHelpers.GetCOMIPFromRCW(",
        b"MS.Win32.Penimc.IPimcContext2.ShutdownComm(",
        b"System.Windows.Input.PenThreadWorker.RemovePenContext(",
        b"System.Windows.Input.PenThreadWorker.ThreadProc(",
    )
) + b"\r\n<FT>1798385926\r\n"


class ShutdownLog(unittest.TestCase):
    def test_current_fault_redacts_all_free_text(self):
        data = HEAD + FAULT
        self.assertEqual(shutdown.summarize(data, START, STOP), {
            "status": "time_correlated", "exceptions": 1, "pen_shutdown_rcw": True,
            "sha256": hashlib.sha256(data).hexdigest(),
        })

    def test_old_exception_does_not_leak_into_current_shutdown(self):
        report = shutdown.summarize(HEAD + FAULT + HEAD, START, STOP)
        self.assertEqual(report["exceptions"], 0)
        self.assertFalse(report["pen_shutdown_rcw"])

    def test_requires_one_ordered_stack_and_a_shutdown_record(self):
        for malformed in (FAULT.replace(b"ShutdownComm", b"Other"),
                          FAULT.replace(b"RemovePenContext", b"\n<EXCEPTION> RemovePenContext"),
                          FAULT.replace(b"ThreadProc", b"\n<OTHER2>\nThreadProc"),
                          FAULT.replace(b"ThreadProc", b"\n<MEMORY>\nThreadProc")):
            with self.subTest(malformed=malformed):
                self.assertFalse(shutdown.summarize(HEAD + malformed, START, STOP)["pen_shutdown_rcw"])
        self.assertEqual(shutdown.summarize(FAULT, START, STOP)["status"], "no_shutdown_record")

    def test_missing_or_foreign_timestamp_does_not_count(self):
        for data in (b"<BEGIN_SHUTDOWN>\n", HEAD + b"<FT>1798385931\n", HEAD.replace(b"5925", b"5922"),
                     HEAD + b"<FT>bogus\n", HEAD + b"<BEGIN_SHUTDOWN>\n<FT>\n", HEAD + b"<FT>1798385926.5\n"):
            self.assertEqual(shutdown.summarize(data, START, STOP), {"status": "outside_exit_window"})

    def test_observer_only_reads_fresh_bounded_logs(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"APPDATA": str(Path(d).resolve())}):
            log = Path(d) / "SOLIDWORKS" / "SOLIDWORKS 2025" / "SolidWorksPerformance.log"
            self.assertEqual(shutdown.observe(START, STOP), {"status": "unavailable"})
            log.parent.mkdir(parents=True)
            log.write_bytes(HEAD + FAULT)
            os.utime(log, (START-30, START-30))
            self.assertEqual(shutdown.observe(START, STOP), {"status": "stale_file"})
            os.utime(log, (STOP, STOP))
            self.assertTrue(shutdown.observe(START, STOP)["pen_shutdown_rcw"])
            with patch.object(shutdown, "_LIMIT", 4):
                self.assertEqual(shutdown.observe(START, STOP), {"status": "unsupported_file"})
            with patch.object(Path, "open", side_effect=PermissionError("PRIVATE")):
                self.assertEqual(shutdown.observe(START, STOP), {"status": "unavailable"})

    def test_stable_timestamp_is_not_enough_when_file_is_replaced(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"APPDATA": str(Path(d).resolve())}):
            path = Path(d) / "SOLIDWORKS" / "SOLIDWORKS 2025" / "SolidWorksPerformance.log"
            path.parent.mkdir(parents=True)
            other = path.with_suffix(".old")
            for file in (path, other):
                file.write_bytes(HEAD + FAULT)
                os.utime(file, (STOP, STOP))
            with patch.object(os, "fstat", return_value=other.stat()):
                self.assertEqual(shutdown.observe(START, STOP), {"status": "unstable_file"})

    def test_no_appdata_or_inverted_window_does_not_guess_a_log(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(shutdown.observe(START, STOP), {"status": "unavailable"})
        with patch.dict(os.environ, {"APPDATA": "."}):
            self.assertEqual(shutdown.observe(START, STOP), {"status": "unavailable"})
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"APPDATA": str(Path(d).resolve())}):
            log = Path(d) / "SOLIDWORKS" / "SOLIDWORKS 2025" / "SolidWorksPerformance.log"
            log.parent.mkdir(parents=True)
            log.write_bytes(HEAD)
            self.assertEqual(shutdown.observe(STOP, START), {"status": "unavailable"})
