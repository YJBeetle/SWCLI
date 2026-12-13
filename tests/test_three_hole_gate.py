"""Portable tests of the deferred Windows gate. Never starts a native process."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest import mock
import zipfile

SPEC = importlib.util.spec_from_file_location("k20_gate", Path(__file__).resolve().parents[1] / "scripts/ci/verify-three-hole-plate.py")
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)


def report(identity=1):
    return dict(success=True, forced_cad=False, forced_daemon=False, cleanup_errors=[], cad_exit=0,
                daemon_exit=0, native_after=[], daemon_pid=identity, cad_identity=dict(pid=identity, created=identity))


class GateTests(unittest.TestCase):
    def test_non_native_entry_refuses_before_host_and_files(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(gate.importlib, "import_module") as load:
            with self.assertRaisesRegex(RuntimeError, "Windows python -I"):
                gate.main(["--run-native", "--output", str(Path(tmp) / "output"),
                           "--product-sha", "b" * 40, "--wheel", "absent.whl"])
            load.assert_not_called()
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_staged_hosts_no_reader_after_writer_failure(self):
        for failure in (None, "writer", "reader"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                paths = []
                def run(path, scenario, label):
                    paths.append((path, label))
                    path.mkdir()
                    if failure and label == "k20-" + failure:
                        return 1
                    (path / "report.json").write_text(json.dumps(report(len(paths))))
                    if label == "k20-writer":
                        (path / "cases.json").write_text("[]")
                    return 0
                host = NS(run_host=mock.Mock(side_effect=run))
                with mock.patch.object(gate, "os", NS(name="nt", environ=dict(RUNNER_TEMP=tmp))), \
                     mock.patch.object(gate, "sys", NS(flags=NS(isolated=1))), \
                     mock.patch.object(gate, "installed_wheel", return_value=dict(wheel_sha256="a"*64)), \
                     mock.patch.object(gate.importlib, "import_module", return_value=host):
                    rc = gate.main(["--run-native", "--output", str(root / "candidate"),
                                    "--product-sha", "b"*40, "--wheel", "not-opened.whl"])
                    self.assertEqual(rc, 0 if failure is None else 1)
                    self.assertEqual(host.run_host.call_count, 1 if failure == "writer" else 2)
                    self.assertEqual(paths[0][1], "k20-writer")
                    if len(paths) == 2:
                        self.assertEqual(paths[1][1], "k20-reader")
                    with self.assertRaisesRegex(RuntimeError, "existing gate directories"):
                        gate.main(["--run-native", "--output", str(root / "candidate"),
                                   "--product-sha", "b"*40, "--wheel", "not-opened.whl"])
                if failure is None:
                    summary = json.loads((root / "candidate/summary.json").read_text())
                    self.assertTrue(summary["candidate_gate_passed"])
                    self.assertFalse(summary["native_acceptance"])
                else:
                    self.assertFalse((root / "candidate/summary.json").exists())

    def test_lifecycle_never_conflates_cleanup_with_native_success(self):
        gate.lifecycle(report(1), report(2))
        for field, value in (("forced_cad", True), ("forced_daemon", True), ("cad_exit", None),
                             ("daemon_exit", 1), ("cleanup_errors", ["stop failed"]),
                             ("native_after", [55]), ("first_error", "COM failure")):
            for reader in (False, True):
                first, last = report(1), report(2)
                (last if reader else first)[field] = value
                with self.subTest(field=field, reader=reader), self.assertRaises(RuntimeError):
                    gate.lifecycle(first, last)
        with self.assertRaises(RuntimeError):
            gate.lifecycle(report(1), report(1))

    def test_native_trace_is_exactly_once_per_public_route(self):
        good = []
        methods = ["CreateLine["+str(i)+"]" for i in range(4)] + [
                   "CreateCircleByRadius["+str(i)+"]" for i in range(3)] + ["blind-boss"]
        for rid in ("cli", "sdk", "mcp"):
            for method in methods:
                good.extend(dict(stage="three-hole-plate", request_id=rid, call=method, phase=p) for p in ("begin", "end"))
        changes = [lambda rows: rows.pop(), lambda rows: rows.append(rows[0]),
                   lambda rows: rows[-1].update(phase="error"),
                   lambda rows: rows[0].update(call="FeatureCut4"),
                   lambda rows: rows[0].update(request_id="fourth")]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "daemon.stderr"
            path.write_text("\n".join(json.dumps(row) for row in good))
            self.assertEqual(gate.verify_trace(Path(tmp))["construction_requests"], 3)
            for change in changes:
                rows = deepcopy(good); change(rows)
                path.write_text("\n".join(json.dumps(row) for row in rows))
                with self.assertRaises(RuntimeError):
                    gate.verify_trace(Path(tmp))

    def test_wheel_bytes_not_just_declared_version(self):
        import swcli
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); package = root / "swcli"; package.mkdir()
            source = package / "__init__.py"; source.write_bytes(b"candidate")
            wheel = root / "candidate.whl"
            with zipfile.ZipFile(wheel, "w") as archive:
                archive.writestr("swcli/__init__.py", b"candidate")
            with mock.patch.object(swcli, "__file__", str(source)):
                self.assertEqual(gate.installed_wheel(wheel)["verified_product_files"], 1)
                source.write_bytes(b"different")
                with self.assertRaisesRegex(RuntimeError, "installed wheel differs"):
                    gate.installed_wheel(wheel)


if __name__ == "__main__":
    unittest.main()
