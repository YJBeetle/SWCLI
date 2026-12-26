"""Exercise candidate selection and both publication paths without network access."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("publisher", ROOT / "scripts/ci/tag-release.py")
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)


class ReuseTests(unittest.TestCase):
    def setUp(self):
        repo = {"full_name": publisher.REPOSITORY}
        sha = "a" * 40
        self.tag = {"commit": sha, "tag": "v1.2.3", "version": "1.2.3"}
        self.run = dict(id=123, head_sha=sha, repository=repo, head_repository=repo,
                        path=".github/workflows/ci.yml", event="workflow_dispatch",
                        head_branch="main", status="completed", conclusion="success", run_attempt=1)
        self.publisher = dict(self.run, id=456, event="push", head_branch=self.tag["tag"], status="in_progress")
        self.jobs = [dict(name=name, conclusion="success", head_sha=sha,
                          started_at="2026-12-01T00:00:00Z", completed_at="2026-12-01T01:00:00Z")
                     for name in publisher.load_selector().JOBS[1:]]
        self.marker = dict(name="Verify main release candidate receipts", conclusion="success")
        self.jobs[-1]["steps"] = [self.marker]
        self.rows = [dict(id=i, name=name, digest="sha256:" + "b" * 64, expired=False,
                          size_in_bytes=50, workflow_run=dict(id=123, head_sha=sha))
                     for i, name in enumerate(["swcli-dist", "swcli-windows-hosted-123-1"], 1)]
        self.api = Mock()
        self.api.api.side_effect = self.get

    def get(self, path):
        if path.startswith("actions/workflows/ci.yml/runs?"):
            self.assertIn("head_sha=" + self.tag["commit"], path)
            return {"workflow_runs": [self.run]}
        if path == "actions/runs/456":
            return self.publisher
        self.assertTrue(path.startswith("actions/runs/123"))
        if "/jobs?" in path:
            return {"jobs": self.jobs}
        if "/artifacts?" in path:
            return {"artifacts": self.rows}
        return self.run

    def test_main_reuse_supports_post_and_dev_tags(self):
        for version in ("0.5.1.dev1", "0.5.0.post1"):
            tag = dict(self.tag, tag="v" + version, version=version)
            with self.subTest(version=version), patch.dict(self.publisher, head_branch=tag["tag"]):
                context = publisher.find_candidate(self.api, tag)
                self.assertEqual(context["version"], version)
                env = dict(SWCLI_MAIN_RUN="123", SWCLI_MAIN_PIN=publisher.fingerprint(context),
                           GITHUB_RUN_ID="456", GITHUB_RUN_ATTEMPT="1", GITHUB_SHA=tag["commit"])
                self.assertEqual(publisher.release_source(self.api, env, tag)[0], "123")

    def test_select_original_pair_and_pin_before_download_and_publish(self):
        context = publisher.find_candidate(self.api, self.tag)
        env = dict(SWCLI_MAIN_RUN="123", SWCLI_MAIN_PIN=publisher.fingerprint(context),
                   GITHUB_RUN_ID="456", GITHUB_RUN_ATTEMPT="1", GITHUB_SHA=self.tag["commit"])
        source, artifacts = publisher.release_source(self.api, env, self.tag)
        self.assertEqual(source, "123")
        self.assertEqual([item["id"] for item in artifacts.values()], [1, 2])
        with tempfile.TemporaryDirectory() as directory, patch.object(publisher, "validate_tag", return_value=self.tag), \
                patch.object(publisher, "git", return_value=self.tag["commit"]), \
                patch.object(publisher, "verify_packages", return_value=[]), \
                patch.object(publisher, "verify_native", return_value={}):
            root = Path(directory)
            (root / "docs/releases").mkdir(parents=True)
            (root / "docs/releases/v1.2.3.md").write_text("notes")
            publisher.prepare(root, root, root, root / "out", env, artifacts)
            proof = json.loads((root / "out/provenance.json").read_text())
            self.assertEqual(proof["run_id"], "456")
            self.assertEqual(proof["verification_source"]["run_id"], "123")
        with patch.dict(self.publisher, head_branch="main"), self.assertRaises(ValueError):
            publisher.release_source(self.api, env, self.tag)
        for change in ({"id": 9}, {"digest": "sha256:" + "c" * 64}, {"size_in_bytes": 51}):
            with patch.dict(self.rows[0], change), self.assertRaisesRegex(ValueError, "changed"):
                publisher.release_source(self.api, env, self.tag)
        with patch.dict(self.rows[1], expired=True), self.assertRaises(RuntimeError):
            publisher.release_source(self.api, env, self.tag)

    @patch("builtins.print")
    def test_ineligible_run_falls_back_before_skipping_native(self, _print):
        for change in (dict(event="push"), dict(head_branch="other"), dict(path="other.yml"),
                       dict(repository={}), dict(head_repository={}), dict(run_attempt=2),
                       dict(conclusion="failure"), dict(status="in_progress"), dict(head_sha="d" * 40)):
            with self.subTest(change=change), patch.dict(self.run, change):
                self.assertIsNone(publisher.find_candidate(self.api, self.tag))
        for item in [*self.jobs, self.marker]:
            with patch.dict(item, conclusion="skipped"):
                self.assertIsNone(publisher.find_candidate(self.api, self.tag))
        with patch.dict(self.jobs[-1], steps=[]):
            self.assertIsNone(publisher.find_candidate(self.api, self.tag))
        for row in self.rows:
            for change in (dict(expired=True), dict(workflow_run={}), dict(digest="bad"), dict(size_in_bytes=0)):
                with patch.dict(row, change):
                    self.assertIsNone(publisher.find_candidate(self.api, self.tag))
        self.rows.append(copy.deepcopy(self.rows[0]))
        self.assertIsNone(publisher.find_candidate(self.api, self.tag))
        with patch.object(publisher, "verify_run_artifacts", return_value={"original": 1}):
            self.assertEqual(publisher.release_source(self.api, {"GITHUB_RUN_ID": "456"}, self.tag),
                             ("456", {"original": 1}))

    def test_tag_only_reuse_and_strict_download_wiring(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        native, release = workflow.split("  solidworks-e2e:", 1)[1].split("  release:", 1)
        self.assertIn("needs.tag-policy.outputs.source == ''", native.split("runs-on:", 1)[0])
        marker = native.split("- name: " + self.marker["name"], 1)[1].split("- name:", 1)[0]
        for condition in ("inputs.native_full", "inputs.main_acceptance == 'none'", "refs/heads/main",
                          "workflow_dispatch", "profile == 'full'", "tag-release.py verify-main"):
            self.assertIn(condition, marker)
        self.assertIn("needs.solidworks-e2e.result == 'skipped' && needs.tag-policy.outputs.source != '' && needs.tag-policy.outputs.pin != ''", release)
        self.assertEqual(release.count("run-id: ${{ steps.release-source.outputs.source }}"), 2)
        self.assertEqual(release.count("digest-mismatch: error"), 2)
