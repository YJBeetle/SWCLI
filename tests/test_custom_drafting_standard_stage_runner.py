"""Portable stage-boundary tests. Fixture bytes stand in for native output."""

import importlib.util
import io
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
HEAD = "a" * 40
NAME = "SWCLI_Custom_GB_abcdef012345"
PROFILE = {"observed_defaults": {"annotations": {"bent_leader.enabled": {"value": True}}}}


def script(filename):
    spec = importlib.util.spec_from_file_location(filename, ROOT / "scripts/ci" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = script("run-custom-drafting-standard-stages.py")
verifier = script("verify-custom-drafting-standard.py")


class StageRunnerTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.workspace = Path(scratch.name).resolve()
        self.output = self.workspace / "fresh"

    def manifest(self, folder, stage, files):
        runner.write_json(folder / "manifest.json", {
            "source_head": HEAD, "mode": stage, "full_acceptance_eligible": False,
            "files": [{"path": file.relative_to(folder).as_posix(), "sha256": runner.digest(file),
                       "size": file.stat().st_size} for file in files],
        })

    def generate(self, folder, *, cleanup_errors=()):
        (folder / "custom").mkdir(parents=True)
        original = folder / "custom" / (NAME + ".sldstd")
        original.write_bytes(b"opaque portable fixture")
        self.fixture = {"path": str(original), "sha256": runner.digest(original), "size": original.stat().st_size}
        receipt = folder / "fixture-receipt.json"
        runner.write_json(receipt, {"native_name": NAME, "fixture": self.fixture, "profile": PROFILE})
        runner.write_json(folder / "report.json", {
            "diagnostic_case": "standards-custom-generate", "success": not cleanup_errors,
            "cleanup_errors": list(cleanup_errors),
        })
        self.manifest(folder, "generate", (receipt, original))
        return original

    def imported(self, folder, *, replay_profile=PROFILE):
        (folder / "custom").mkdir(parents=True)
        proof = folder / "custom/report.json"
        common = {"name": NAME, "input": {"sha256": self.fixture["sha256"]}}
        runner.write_json(proof, {"stage": "standards-custom", "success": True, "cases": [
            {"custom": {**common, "readonly_profile": profile}} for profile in (PROFILE, replay_profile)
        ]})
        runner.write_json(folder / "report.json", {
            "diagnostic_case": "standards-custom", "success": True, "cleanup_errors": [],
        })
        self.manifest(folder, "import", (proof,))

    def execute(self, effect):
        with patch.object(runner.subprocess, "run", side_effect=effect) as child, redirect_stderr(io.StringIO()):
            code = runner.run_stages(self.output, HEAD, Path("installed.tlb"), Path("gb.drwdot"))
        return code, runner.read_json(self.output / "stages.json"), child.call_count

    def test_success_runs_separate_processes_with_the_exact_original(self):
        def child(command, **kwargs):
            self.assertEqual(command[1:3], ["-I", str(runner.VERIFIER)])
            folder = Path(command[command.index("--output-dir") + 1])
            kwargs["stdout"].write(b"separate stage output")
            if folder.name == "generate":
                self.assertEqual(command[-1], "--generate-fixture")
                self.generate(folder)
            else:
                self.assertEqual(command[-6:], ["--fixture", self.fixture["path"],
                                                "--fixture-sha256", self.fixture["sha256"], "--expected-name", NAME])
                self.imported(folder)
            return SimpleNamespace(returncode=0)

        code, result, calls = self.execute(child)
        self.assertEqual((code, calls), (0, 2))
        self.assertIs(result["success"], True)
        self.assertIs(result["full_acceptance_eligible"], False)
        self.assertEqual([row["status"] for row in result["stages"]], ["passed", "passed"])
        self.assertEqual((self.output / "import.stdout.log").read_bytes(), b"separate stage output")

    def test_generation_failure_retains_primary_error_and_skips_import(self):
        def child(command, **kwargs):
            folder = self.output / "generate/custom"
            folder.mkdir(parents=True)
            runner.write_json(folder / "report.json", {
                "failure": {"message": "Copy name differs"}, "first_call_failure": {"message": "later cleanup failed"},
            })
            kwargs["stderr"].write(b"original stderr")
            return SimpleNamespace(returncode=1)

        code, result, calls = self.execute(child)
        self.assertEqual((code, calls), (1, 1))
        self.assertEqual(result["stages"][0]["first_failure"], {
            "record": "custom/report.json", "field": "failure", "detail": {"message": "Copy name differs"},
        })
        self.assertFalse((self.output / "import").exists())
        self.assertEqual((self.output / "generate.stderr.log").read_bytes(), b"original stderr")

    def test_generation_rejects_changed_bytes_before_import(self):
        def child(*args, **kwargs):
            original = self.generate(self.output / "generate")
            original.write_bytes(b"changed")
            return SimpleNamespace(returncode=0)

        code, result, calls = self.execute(child)
        self.assertEqual((code, calls), (1, 1))
        self.assertIn("no longer matches", result["stages"][0]["first_failure"]["detail"])

    def test_generation_rejects_unconfirmed_cleanup_before_import(self):
        def child(*args, **kwargs):
            self.generate(self.output / "generate", cleanup_errors=[{"error": "process still running"}])
            return SimpleNamespace(returncode=0)

        code, result, calls = self.execute(child)
        self.assertEqual((code, calls), (1, 1))
        self.assertIn("cleanup was not confirmed", result["stages"][0]["first_failure"]["detail"])

    def test_import_rejects_replay_profile_mismatch_without_retry(self):
        def child(command, **kwargs):
            if command[-1] == "--generate-fixture":
                self.generate(self.output / "generate")
            else:
                self.imported(self.output / "import", replay_profile={})
            return SimpleNamespace(returncode=0)

        code, result, calls = self.execute(child)
        self.assertEqual((code, calls), (1, 2))
        self.assertIn("readonly profile differs", result["stages"][1]["first_failure"]["detail"])

    def test_target_must_be_new_and_beneath_existing_workspace_parents(self):
        self.output.mkdir()
        verifier.validate_output_path(self.output / "generate", self.workspace)
        with self.assertRaisesRegex(RuntimeError, "unused"):
            verifier.validate_output_path(self.output, self.workspace)
        with self.assertRaisesRegex(RuntimeError, "beneath"):
            verifier.validate_output_path(self.workspace.parent / "other", self.workspace)
        with self.assertRaisesRegex(RuntimeError, "parents must already exist"):
            verifier.validate_output_path(self.output / "missing" / "generate", self.workspace)

    def test_existing_workspace_link_is_rejected(self):
        self.output.mkdir()
        link = self.workspace / "link"
        try:
            link.symlink_to(self.output, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"directory symlink unavailable: {error}")
        with self.assertRaisesRegex(RuntimeError, "symlink or reparse"):
            verifier.validate_output_path(link / "generate", self.workspace)


if __name__ == "__main__":
    unittest.main()
