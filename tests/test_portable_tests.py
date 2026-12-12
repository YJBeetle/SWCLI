"""Branch optimizations cannot narrow a release or hide a failed lane."""
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("portable", ROOT / "scripts/ci/run-portable-tests.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class PortableTests(unittest.TestCase):
    def test_every_module_once_for_main_manual_and_tag(self):
        modules = sorted(p.stem for p in runner.TESTS.glob("test*.py"))
        for event, ref in (("push", "refs/heads/main"), ("push", "refs/tags/v1.2.3"),
                           ("workflow_dispatch", "refs/heads/topic")):
            with patch.dict(os.environ, GITHUB_EVENT_NAME=event, GITHUB_REF=ref), patch.object(runner.subprocess, "run") as git:
                self.assertEqual(runner.plan(), modules)
                git.assert_not_called()
        self.assertEqual(sorted(m for lane in runner.split(modules) for m in lane), modules)

    def test_development_branch_only_narrows_known_test_changes(self):
        modules = sorted(p.stem for p in runner.TESTS.glob("test*.py"))
        with patch.dict(os.environ, GITHUB_EVENT_NAME="push", GITHUB_REF="refs/heads/feature"), patch.object(runner.subprocess, "run") as git:
            git.return_value = Mock(returncode=0, stdout=b"tests/test_sdk.py\0docs/guide.md\0")
            self.assertEqual(set(runner.plan()), runner.SMOKE | {"test_sdk"})
            for other in (b"src/swcli/cli.py", b"tests/helper.py", b"tests/test_removed.py", b".github/workflows/ci.yml"):
                git.return_value.stdout = b"tests/test_sdk.py\0" + other + b"\0"
                self.assertEqual(runner.plan(), modules)
            git.return_value = Mock(returncode=1)
            self.assertEqual(runner.plan(), modules)

    def test_failure_from_either_lane_fails_job(self):
        for codes in ([0, 1], [1, 0], [0, 0]):
            with patch.object(runner, "plan", return_value=["test_a", "test_b"]), patch.object(runner, "run_lane", side_effect=codes):
                self.assertEqual(runner.main(), int(any(codes)))
