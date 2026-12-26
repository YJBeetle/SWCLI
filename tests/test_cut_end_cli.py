"""Cut end CLI parsing, handoff and rendering without a backend."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import unittest

from swcli.cli import _print_action_result, _typed_operation, build_parser


REFS = {"cut": "Y3V0", "face": "ZmFjZQ=="}
COMMON = ["f-ab12cd", "--face-id", "e-ab12cd", "--document", "d-ab12cd",
          "--if-update-stamp", "12", "--lease", "l-ab12cd34ef56"]
SET = ["set-cut-end", *COMMON, "--offset-mm", "0"]
VERIFY = ["verify-cut-end", *COMMON, "--expected-offset-mm", "2", "--references", json.dumps(REFS)]


class CutEndCliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parser = build_parser()

    def route(self, command):
        return _typed_operation(self.parser.parse_args(["feature", *command]))

    def reject(self, command):
        with self.subTest(command=command), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            self.route(command)

    def render(self, payload, as_json=False):
        output = StringIO()
        with redirect_stdout(output):
            _print_action_result(payload, as_json)
        return output.getvalue()

    def test_exact_routes(self):
        for command, extra in ((SET, {"offset_mm": 0.0}), (SET[:-1] + ["1.5"], {"offset_mm": 1.5}),
                               (VERIFY, {"expected_offset_mm": 2.0, "references": REFS})):
            params = dict(feature_id="f-ab12cd", face_id="e-ab12cd", **extra)
            for as_json in (True, False):
                self.assertEqual(self.route(command + (["--json"] if as_json else [])),
                                 ("feature." + command[0], params, as_json, "d-ab12cd", 12, "l-ab12cd34ef56"))

    def test_required_arguments(self):
        for command in (SET, VERIFY):
            self.reject(command[:1] + command[2:])
            for index in range(2, len(command), 2):
                self.reject(command[:index] + command[index + 2:])

    def test_invalid_offsets(self):
        for command in (SET, VERIFY):
            index = command.index("--offset-mm" if command == SET else "--expected-offset-mm") + 1
            for offset in ("-1", "nan", "inf", "1e999", "1e-400", "-1e-400", "1e-5"):
                self.reject(command[:index] + [offset] + command[index + 1:])

    def test_reject_ambiguous_or_incomplete_references(self):
        for raw in ('{"cut":"a","face":"b","cut":"c"}', "null", "[]", '{"cut":"a"}',
                    '{"cut":"a","face":"b","other":"c"}', '{"cut":"","face":"b"}',
                    '{"cut":NaN,"face":"b"}', '{"cut":"a","face":false}'):
            self.reject(VERIFY[:-1] + [raw])

    def test_rejected_reply_does_not_echo_raw_references(self):
        from unittest.mock import patch
        from swcli import PROTOCOL_VERSION
        from swcli.cli import main
        payload = dict(api_version=PROTOCOL_VERSION, request_id="cut-id", duration_ms=1, success=False,
                       error=dict(code="Error", message="failed"),
                       result=dict(ok=False, action="feature.set-cut-end", references=REFS,
                                   error=dict(type="Error", message="failed"),
                                   mutation=dict(selection_access_attempted=False, setter_attempted=False,
                                                 commit_attempted=False, committed=False, may_have_changed=False),
                                   cleanup_errors=[]))
        with patch("swcli.cli.call_daemon", return_value=payload) as daemon, redirect_stdout(StringIO()) as out:
            self.assertEqual(main(["--request-id", "cut-id", "feature", *SET]), 1)
        daemon.assert_called_once()
        self.assertIn("invalid cut end result", out.getvalue())
        for token in REFS.values():
            self.assertNotIn(token, out.getvalue())

    def test_render_and_reuse_references(self):
        for command in (SET, VERIFY):
            result = dict(action="feature." + command[0], ok=True, document=dict(update_stamp=14),
                          geometry=dict(depth_mm=8), offset_mm=2, references=REFS)
            text = self.render(result)
            for value in ("Update stamp: 14", "Offset (mm): 2", "Depth (mm): 8", "face ID is stale"):
                self.assertIn(value, text)
            raw = text.split("References: ")[1].splitlines()[0]
            self.assertEqual(self.route(VERIFY[:-1] + [raw])[1]["references"], REFS)
            self.assertEqual(json.loads(self.render(result, as_json=True)), result)

    def test_failed_text_never_prints_partial_references(self):
        for command in (SET, VERIFY):
            action = "feature." + command[0]
            failure = dict(action=action, ok=False, references=REFS, error=dict(type="Invalid", message="failed"))
            self.assertEqual(self.render(failure), "SWCLI " + action + ": failed\nInvalid: failed\n")

    def test_native_face_and_reedit_options(self):
        self.assertEqual(self.route(SET + ["--end-condition", "up-to-face"])[1]["end_condition"], "up-to-face")
        self.reject(SET + ["--end-condition", "blind"])
        params = self.route(SET + ["--expected-offset-mm", "2", "--references", json.dumps(REFS)])[1]
        self.assertEqual((params["expected_offset_mm"], params["references"]), (2, REFS))
