"""Portable contract tests for the separate preinstalled Chinese x64 lane."""
from contextlib import ExitStack
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch


ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / "scripts" / "ci"
with patch.object(sys, "path", [str(CI), *sys.path]):
    from gate_support import drawing_hole_zh_cn_x64 as CHINESE
    SPEC = importlib.util.spec_from_file_location("chinese_drawing_launcher", CI / "diagnose-drawing-exit-x64.py")
    PROBE = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(PROBE)


def witness_table():
    return {"feature": "孔表1", "annotation_type": 1, "rows": deepcopy(CHINESE.TABLE_ROWS),
            "raw_rows": deepcopy(CHINESE.TABLE_ROWS), "location_use_document_precision": True,
            "location_precision": 2}


def witness_state():
    return {"geometry": [], "circles_m": CHINESE.fixture.HOLES, "units": {
        "values": {"system": {"value": "ips", "native_value": 3}, "linear.unit": {"value": "inch"},
                   "linear.precision": {"value": 2}},
        "native_units": {"length_unit": 3, "round_to_fraction": 0, "significant_digits": 2},
        "linkage": {"swUnitsDecimalRounding": 0},
    }}


class SimplifiedChineseHoleTests(unittest.TestCase):
    def test_source_is_the_integration_product_and_offline_inventory_is_bound(self):
        self.assertEqual(CHINESE.fixture.digest(ROOT / CHINESE.PRODUCT_RELATIVE), CHINESE.PRODUCT_SHA256)
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory).resolve()
            for relative in CHINESE.ACCEPTANCE_FILES:
                path = repo / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((ROOT / relative).read_bytes())
            files = {name: CHINESE.fixture.digest(repo / name) for name in CHINESE.ACCEPTANCE_FILES}
            manifest = repo / "acceptance-source.json"
            doc = {"source_commit": "a" * 40, "files": files}
            CHINESE.fixture.write_json(manifest, doc)
            sha = CHINESE.fixture.digest(manifest)
            self.assertEqual(CHINESE.check_checkout(repo, "a" * 40, sha), {"kind": "source-manifest", "sha256": sha})
            with self.assertRaisesRegex(RuntimeError, "commit or inventory"):
                CHINESE.check_checkout(repo, "b" * 40, sha)
            (repo / CHINESE.ACCEPTANCE_FILES[0]).write_bytes(b"changed")
            with self.assertRaisesRegex(RuntimeError, "source bytes differ"):
                CHINESE.check_checkout(repo, "a" * 40, sha)

    def test_optional_msi_probe_only_admits_the_exact_trusted_package(self):
        valid = {"status": "Valid", "publisher": "Dassault Systèmes SolidWorks Corp.",
                 "thumbprint": CHINESE.ZH_MSI_THUMBPRINT, "sha256": CHINESE.ZH_MSI_SHA256,
                 "size": CHINESE.ZH_MSI_SIZE}
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory).resolve() / "chinese-simplified.msi"
            package.touch()
            with patch.object(CHINESE, "signature_receipt", return_value=valid) as inspect:
                self.assertEqual(CHINESE.language_package_receipt(package), {**valid, "installed_by_gate": False})
                inspect.assert_called_once_with(package)
                for mismatch in ({"status": "NotSigned"}, {"publisher": "Other publisher"},
                                 {"sha256": "0" * 64}, {"thumbprint": "0" * 40}):
                    inspect.return_value = {**valid, **mismatch}
                    with self.subTest(mismatch=mismatch), self.assertRaises(RuntimeError):
                        CHINESE.language_package_receipt(package)

    def test_language_is_native_and_precedes_the_template_and_any_business(self):
        note = Mock()
        with patch.object(CHINESE, "_get", return_value="english"), patch.object(CHINESE, "template_identity") as template:
            with self.assertRaisesRegex(RuntimeError, "did not report chinese-simplified"):
                CHINESE.check_runtime(object(), Path("SLDWORKS.exe"), note)
            note.assert_called_once_with("hole-runtime-language", language="english")
            template.assert_not_called()
        with patch.object(CHINESE, "_get", return_value="chinese-simplified"), patch.object(
                CHINESE, "template_identity", return_value=(Path("witness.sldholtbt"), {"sha256": "0" * 64})):
            with self.assertRaisesRegex(RuntimeError, "template differs"):
                CHINESE.check_runtime(object(), Path("SLDWORKS.exe"), note)

    def test_chinese_raw_cells_are_revalidated_by_the_exact_product_parser(self):
        state = witness_state()
        native = Mock(return_value=witness_table())
        with patch.object(CHINESE, "read_bound_table", native):
            verified = CHINESE.verified_table(None, None, {"parent_view": "工程图视图1"}, "孔表1", state, Mock())
            self.assertEqual(verified["holes_by_tag"], {"A1": (12, 12, 4), "B1": (30, 20, 6)})
            native.return_value["raw_rows"][2][3] = "<MOD-DIAM>0.24 THRU"
            with self.assertRaisesRegex(RuntimeError, "Chinese table cells differ"):
                CHINESE.verified_table(None, None, {"parent_view": "工程图视图1"}, "孔表1", state, Mock())

    def test_writer_calls_installed_product_once_and_saves_only_after_native_verification(self):
        state = witness_state()
        observed = witness_table()
        app = SimpleNamespace(ActivateDoc3=lambda *args: object())
        target = {"parent_view": "工程图视图1"}
        with ExitStack() as context:
            modules = {"pythoncom": SimpleNamespace(VT_BYREF=1, VT_I4=2),
                       "win32com.client": SimpleNamespace(VARIANT=lambda flag, value: value)}
            context.enter_context(patch.dict(sys.modules, modules))
            context.enter_context(patch.object(CHINESE, "_same", return_value=True))
            context.enter_context(patch.object(CHINESE, "_get", side_effect=lambda _, name: name == "GetTitle" or False))
            context.enter_context(patch.object(CHINESE, "observe_geometry", return_value=state))
            context.enter_context(patch.object(CHINESE.fixture, "member_hole_features", return_value=[]))
            observe = context.enter_context(patch.object(CHINESE, "verified_table", return_value=observed))
            write = context.enter_context(patch.object(CHINESE.product, "insert_plate_hole_table"))
            save = context.enter_context(patch.object(CHINESE, "save_as_native_windows",
                return_value={"ok": True, "api_saved": True, "save_errors": 0, "save_warnings": 0}))
            write.return_value = {"ok": False}
            with self.assertRaisesRegex(RuntimeError, "installed Chinese product writer failed"):
                CHINESE.write_table(app, "drawing", "part", target, "template", Path("saved.SLDDRW"), Mock())
            save.assert_not_called()
            observe.assert_not_called()
            write.reset_mock()
            write.return_value = {"ok": True, "mutation": {"attempted": True, "table_returned": True},
                                  "cleanup_errors": [], "selection_marks": CHINESE.fixture.MARKS,
                                  "drawing_units": state["units"], "table": observed}
            result = CHINESE.write_table(app, "drawing", "part", target, "template", Path("saved.SLDDRW"), Mock())
            self.assertEqual(result["table"], observed)
            write.assert_called_once()
            self.assertEqual(write.call_args.kwargs["holes"], CHINESE.fixture.HOLES)
            save.assert_called_once_with("saved.SLDDRW", document="drawing")

    def test_cad_process_query_can_be_limited_to_the_interactive_session(self):
        with patch.object(PROBE.subprocess, "check_output", return_value='"SLDWORKS.exe","8750","RDP","2"') as tasklist:
            self.assertEqual(PROBE.cad_processes(2), [8750])
            self.assertEqual(tasklist.call_args.args[0][-2:], ["/FI", "SESSION eq 2"])

    def test_acceptance_worker_binds_real_base_image_config_and_installed_venv(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as context:
            root = Path(directory).resolve()
            base, venv = root / "real-python", root / "venv"
            site = venv / "Lib" / "site-packages"
            for folder in (base, venv / "Scripts", site):
                folder.mkdir(parents=True)
            base_python = base / "python.exe"
            venv_python = venv / "Scripts" / "python.exe"
            base_python.write_bytes(b"base")
            venv_python.write_bytes(b"launcher")
            conf = venv / "pyvenv.cfg"
            conf.write_text(f"home = {base}\n", encoding="utf-8")
            runtime = SimpleNamespace(prefix=str(venv), executable=str(venv_python), base_prefix=str(base),
                                      _base_executable=str(base_python))
            context.enter_context(patch.object(PROBE, "sys", runtime))
            site_path = context.enter_context(patch.object(PROBE.sysconfig, "get_path", return_value=str(site)))
            image = context.enter_context(patch.object(PROBE, "current_process_image", return_value=base_python))
            product = context.enter_context(patch.object(CHINESE, "check_product_identity", return_value="frozen"))
            result = PROBE.chinese_worker_python()
            self.assertEqual(result, {"base_image": str(base_python), "venv_executable": str(venv_python),
                "venv_prefix": str(venv), "site_packages": str(site), "pyvenv_cfg_sha256": PROBE.sha(conf),
                "installed_product_sha256": "frozen"})
            product.assert_called_once_with(ROOT)
            image.return_value = venv_python
            with self.assertRaisesRegex(RuntimeError, "process image differs"):
                PROBE.chinese_worker_python()
            image.return_value = base_python
            site_path.return_value = str(base)
            with self.assertRaisesRegex(RuntimeError, "outside the venv"):
                PROBE.chinese_worker_python()
            site_path.return_value = str(site)
            conf.write_text(f"home = {venv}\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "does not bind the base"):
                PROBE.chinese_worker_python()
            conf.unlink()
            with self.assertRaisesRegex(RuntimeError, "venv and its pyvenv.cfg"):
                PROBE.chinese_worker_python()
            conf.write_text(f"home = {base}\n", encoding="utf-8")
            base_python.unlink()
            with self.assertRaisesRegex(RuntimeError, "real base Python executable"):
                PROBE.chinese_worker_python()
            runtime.prefix = str(base)
            with self.assertRaisesRegex(RuntimeError, "venv and its pyvenv.cfg"):
                PROBE.chinese_worker_python()

    def test_python_worker_supervises_direct_pid_and_preserves_the_installed_venv(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as context:
            root = Path(directory).resolve()
            identity = {"base_image": "absolute/base/python.exe", "venv_executable": "absolute/venv/Scripts/python.exe"}
            args = SimpleNamespace(fixtures=root / "fixtures", expected_image=root / "SLDWORKS.exe",
                                   drawing_template=root / "gb.drwdot", chinese_python=identity)
            context.enter_context(patch.dict(sys.modules, {"win32event": Mock(), "win32process": Mock()}))
            context.enter_context(patch.object(PROBE, "cad_processes", return_value=[]))
            child = MagicMock(pid=303, returncode=1)
            child.poll.return_value = 1
            popen = context.enter_context(patch.object(PROBE.subprocess, "Popen"))
            popen.return_value.__enter__.return_value = child
            record = PROBE.run_case(args, "generate", root)
            command = popen.call_args.args[0]
            env = popen.call_args.kwargs["env"]
            self.assertEqual(command[:4], [identity["base_image"], "-E", "-s", "-B"])
            self.assertEqual(command[-3:], ["--chinese-hole-table", "--worker-parent-pid", str(PROBE.os.getpid())])
            self.assertEqual(env["__PYVENV_LAUNCHER__"], identity["venv_executable"])
            self.assertEqual((record["worker_pid"], record["worker_exit_code"]), (303, 1))
            proof = {"worker_pid": 303, "worker_parent_pid": 202, "worker_python": identity}
            PROBE.require_chinese_worker(record, proof, 202, identity)
            for mismatch in ({"worker_pid": 404}, {"worker_parent_pid": 303}, {"worker_python": {}}):
                with self.subTest(mismatch=mismatch), self.assertRaisesRegex(RuntimeError, "direct Python worker PID"):
                    PROBE.require_chinese_worker(record, {**proof, **mismatch}, 202, identity)

    def test_preinstalled_launcher_starts_only_three_owned_cases_after_signed_preflight(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as context:
            root = Path(directory).resolve()
            image, template = root / "SLDWORKS.exe", root / "gb.drwdot"
            image.write_bytes(b"installed")
            template.write_bytes(b"standard")
            flags = ["--chinese-hole-table", "--source-commit", "a" * 40, "--expected-image", str(image),
                     "--drawing-template", str(template), "--fixtures", str(root / "fixtures"),
                     "--output", str(root / "receipt")]
            context.enter_context(patch.object(PROBE, "sys", SimpleNamespace(platform="win32",
                                  version_info=(3, 14), version="3.14")))
            context.enter_context(patch.object(PROBE, "machine_type", return_value=(0, 0x8664)))
            context.enter_context(patch.object(PROBE, "session", return_value=2))
            context.enter_context(patch.object(PROBE, "cad_processes", return_value=[]))
            context.enter_context(patch.object(CHINESE, "check_checkout", return_value={"kind": "git-checkout"}))
            context.enter_context(patch.object(PROBE, "chinese_worker_python",
                return_value={"installed_product_sha256": CHINESE.PRODUCT_SHA256}))
            signature = {"status": "Valid", "publisher": "Dassault Systemes SolidWorks Corp.",
                         "thumbprint": "a" * 40, "sha256": PROBE.sha(image)}
            context.enter_context(patch.object(CHINESE, "signature_receipt", return_value=signature))
            phases = context.enter_context(patch.object(PROBE, "run_case",
                return_value={"success": True, "observation_complete": True}))
            self.assertEqual(PROBE.main(flags), 0)
            self.assertEqual([call.args[1] for call in phases.call_args_list], ["generate", "hole-writer", "hole-reader"])
            report = json.loads((root / "receipt" / "matrix.json").read_text(encoding="utf-8"))
            self.assertEqual(report["chinese_writer_sha256"], CHINESE.PRODUCT_SHA256)
            self.assertEqual(report["scope"], CHINESE.SCOPE)


if __name__ == "__main__":
    unittest.main()
