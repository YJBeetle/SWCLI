"""Portable CLI handoff checks. No CAD or network access."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch

from swcli.cli import _typed_operation, build_parser, main
from swcli.operation_schemas import validate_operation_request

CONTEXT = ["--document", "d-ab12cd", "--if-update-stamp", "12", "--lease", "l-ab12cd34ef56"]
FILLET = ["fillet", "e-ab12cd", "--radius-mm", "2"]
CAPTURE = [*FILLET, "--include-references", *CONTEXT]
REFS = dict(fillet="ZmlsbGV0", edge="ZWRnZQ==", support_x="eA==", support_y="eQ==")
VERIFY = ["linear-pattern-verify-axis", "--references",
          '{"pattern":"YWJj","seed":"ZGVm","direction":"Z2hp"}', *CONTEXT]
SHA = "b" * 64
PREPARE = [*VERIFY, "--prepare-edit-sha256", SHA]


class ReopenCliTests(unittest.TestCase):
    def invoke(self, args, result):
        output = StringIO()
        response = dict(success=result["ok"], result=result)
        if args[0] == "fillet":
            response.update(api_version="swcli/v1", request_id="fillet-test", duration_ms=1)
            if not result["ok"]:
                response.update(error=dict(code="Invalid", message="failed"))
        with patch("swcli.cli.call_daemon", return_value=response), redirect_stdout(output):
            self.assertEqual(main(["--request-id", "fillet-test", "feature", *args]), 0 if result["ok"] else 1)
        return output.getvalue()

    def test_fillet_capture_roundtrip_and_default(self):
        from test_fillet_contract import success
        result = success()
        self.assertEqual(self.invoke(FILLET, result), "SWCLI feature.fillet: ok\n")
        result.update(references=REFS)
        lines = self.invoke(CAPTURE, result).splitlines()
        self.assertEqual(lines[1], "Fillet ID: f-ab12cd")
        self.assertTrue(lines[2].startswith("References: "))
        parsed = build_parser().parse_args(["feature", "set-fillet-radius", "f-123abc", "--references",
                                            lines[2].split(" ", 1)[1], "--reopen-sha256", SHA,
                                            "--expected-radius-mm", "2", "--radius-mm", "3", *CONTEXT])
        self.assertEqual(_typed_operation(parsed)[1]["references"], REFS)
        self.assertEqual(json.loads(self.invoke([*CAPTURE, "--json"], result)), dict(result, request_id="fillet-test"))

    def test_fillet_listing_and_default(self):
        result = dict(ok=True, action="feature.list", scope="part-extrusions", features=[])
        self.assertEqual(self.invoke(["list"], result), "SWCLI feature.list: ok\n")
        result.update(scope="part-fillets", features=[dict(feature_id="f-123abc", name="圆角1")])
        self.assertIn('f-123abc "圆角1"', self.invoke(["list", "--fillets"], result))

    def test_prepared_axis_text_and_readonly_default(self):
        result = dict(ok=True, action="feature.linear-pattern-verify-axis",
                      feature_id="f-123abc", snapshot=dict(pitch_mm=12, update_stamp=14))
        self.assertEqual(self.invoke(VERIFY, result), "SWCLI feature.linear-pattern-verify-axis: ok\n")
        result.update(prepared_edit_sha256=SHA)
        text = self.invoke(PREPARE, result)
        for value in ("Pattern ID: f-123abc", "Pitch (mm): 12", "Update stamp: 14", SHA):
            self.assertIn(value, text)
        self.assertEqual(json.loads(self.invoke([*PREPARE, "--json"], result)), result)

    def test_failed_text_omits_partial_references_and_preparation(self):
        for args in (CAPTURE, PREPARE, ["list", "--fillets"]):
            action = "feature." + args[0]
            result = dict(ok=False, action=action, references=REFS, prepared_edit_sha256=SHA,
                          scope="part-fillets", error=dict(type="Invalid", message="failed"))
            if args == CAPTURE:
                text = self.invoke(args, result)
                self.assertIn("ProtocolError", text)
                self.assertNotIn("References:", text)
                result = dict(ok=False, action=action, entity_id="e-ab12cd", radius_mm=2, error=result["error"])
            self.assertEqual(self.invoke(args, result), "SWCLI " + action + ": failed\nInvalid: failed\n")

    def test_ambiguous_or_null_references_rejected_before_dispatch(self):
        for command in (["linear-pattern-verify-axis"], ["linear-pattern-inspect", "f-ab12cd"],
                        ["set-fillet-radius", "f-ab12cd", "--radius-mm", "3"]):
            for raw in ('{"edge":"AAAA","edge":"AQID"}', 'null', '[]'):
                with self.subTest(command=command, raw=raw), patch("swcli.cli.call_daemon") as call:
                    with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                        main(["feature", *command, "--references", raw, *CONTEXT[:4],
                              *([] if command[0].endswith("inspect") else CONTEXT[4:])])
                    call.assert_not_called()

    def test_explicit_context_only_for_capture(self):
        params = dict(entity_id="e-ab12cd", radius_mm=2)
        validate_operation_request("feature.fillet", params)
        validate_operation_request("feature.fillet", dict(params, include_references=False))
        params["include_references"] = True
        context = dict(document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd34ef56")
        validate_operation_request("feature.fillet", params, **context)
        for key, invalid in (("document_id", "active"), ("expected_update_stamp", True), ("lease_id", "bad")):
            for value in (invalid, None):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    validate_operation_request("feature.fillet", params, **dict(context, **{key: value}))
