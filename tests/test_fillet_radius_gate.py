"""Offline checks for the unexecuted Windows F17 script and mutation trace gate."""
import ast
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from swcli.cli import build_parser

PATH = Path(__file__).resolve().parents[1] / "scripts/ci/verify-public-fillet-radius.py"
spec = importlib.util.spec_from_file_location("f17_gate", PATH)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class FilletRadiusGateTests(unittest.TestCase):
    def test_save_uses_post_save_state(self):
        path = "case.SLDPRT"
        before = dict(path=path, type=1, update_stamp=155, modified=True, document_id="d-fixture")
        after = dict(path=path, type=1, update_stamp=155, modified=False)
        saved = dict(action="document.save", ok=True, api_saved=True, save_errors=0, save_warnings=0,
                     document=before, document_after=after)
        gate._check_saved_edit(saved, "d-fixture", path, 155)
        for change in (dict(modified=True), dict(update_stamp=156), dict(path="other.SLDPRT")):
            with self.subTest(change=change), self.assertRaises(Exception):
                gate._check_saved_edit(dict(saved, document_after=dict(after, **change)), "d-fixture", path, 155)

    def test_windows_entry_does_not_dispatch_on_this_platform(self):
        with patch.object(gate.sys, "platform", "linux"), patch.object(gate.host, "run_host") as native:
            with self.assertRaises(Exception):
                gate.main(["--output", "/not-used", "--expected-head", "a" * 40])
            native.assert_not_called()

    def test_all_static_script_command_verbs_exist(self):
        parser = build_parser()
        commands = [
            ["document", "create", "--type", "part"],
            ["document", "lease", "acquire", "--document", "d-abc123", "--ttl-seconds", "1800"],
            ["sketch", "rectangle", "--plane", "front", "--width-mm", "40", "--height-mm", "30"],
            ["feature", "extrude", "s-abc123", "--depth-mm", "10"],
            ["feature", "fillet", "e-abc123", "--radius-mm", "2"],
            ["feature", "set-fillet-radius", "f-abc123", "--radius-mm", "3"],
            ["document", "save-as", "candidate.SLDPRT"], ["document", "save"],
            ["document", "open", "candidate.SLDPRT", "--read-only", "--mode", "resolved"],
            ["document", "inspect"], ["document", "measure"], ["document", "close"],
            ["entity", "list", "--kind", "face"], ["entity", "inspect", "e-abc123", "--kind", "edge"],
        ]
        for command in commands:
            with self.subTest(command=command):
                parser.parse_args(command + ["--json"])

    def test_trace_requires_exactly_one_paired_setter_and_commit_and_zero_on_refusal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "write.json").write_text(json.dumps({"request_id": "write"}))
            (root / "reject.json").write_text(json.dumps({"request_id": "reject"}))
            events = [dict(request_id="write", operation=gate.OPERATION, call=call, phase=phase)
                      for call in ("set.DefaultRadius", "ModifyDefinition") for phase in ("begin", "end")]
            def write(events):
                (root / "daemon.stderr").write_text("\n".join(json.dumps(dict(event="swcli.native-call", **e)) for e in events))
            write(events)
            self.assertEqual(gate._trace(root, ["write"], ["reject"]), {"write": "write", "reject": "reject"})
            variants = [events[:-1], events + events[:2], events + [dict(events[0], request_id="reject")],
                        events + [dict(events[0], call="CreateFeature")], events + [dict(events[0], phase="error")]]
            for rows in variants:
                write(rows)
                with self.assertRaises(Exception):
                    gate._trace(root, ["write"], ["reject"])

    def test_script_keeps_native_acceptance_false_and_has_no_workflow_dispatch(self):
        text = PATH.read_text()
        tree = ast.parse(text)
        flags = [node.value.value for node in ast.walk(tree) if isinstance(node, ast.keyword)
                 and node.arg == "native_acceptance" and isinstance(node.value, ast.Constant)]
        self.assertEqual(flags, [False, False])
        for forbidden in ("workflow run", "gh api", "--resume", "resume(", "DeleteFeature", "SelectByID2"):
            self.assertNotIn(forbidden, text)


if __name__ == "__main__":
    unittest.main()
