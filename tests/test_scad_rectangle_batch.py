"""Portable parser and real batch preflight with a simulated transport."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

from swcli.cli import main
from swcli.sdk import BatchStep
from swcli.sdk._batch_references import prepare_references
from test_batch_model_references import SID, response
from test_batch_reference_wire import ARGS, DOC

SCRIPT = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/dev/scad-rectangle-batch.py"))
BOX = b"linear_extrude(height=10) square([40,30],center=true);"


class ScadRectangleTests(unittest.TestCase):
    def test_dimensions_and_sdk_preflight(self):
        source = b"\nlinear_extrude ( height = 2.50 )\r\n square ( [12.25,\t7] , center = true ) ; "
        steps = [BatchStep(**item) for item in SCRIPT["compile_batch"](source, unit="mm")]
        plan = prepare_references(steps, document_id=DOC, session_id="test", request_ids=["a", "b"])
        self.assertEqual(plan.resolve_next([]), BatchStep("sketch.rectangle", {
            "plane": "front", "width_mm": 12.25, "height_mm": 7,
        }))
        self.assertEqual(steps[1], BatchStep("feature.extrude", {
            "sketch_id": {"$ref": {"step": 1, "field": "sketch.sketch_id"}}, "depth_mm": 2.5,
        }))

    def test_script_stdout_as_cli_stdin(self):
        with patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(BOX))), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(SCRIPT["main"](["--unit", "mm"]), 0)
        calls = []

        def transport(operation, parameters, **context):
            calls.append((operation, parameters))
            return response(dict(operation=operation, parameters=parameters, **context))

        with patch.dict("os.environ", {"SWCLI_TLS": "0", "SWCLI_AUTH_TOKEN_FILE": "",
                                      "SWCLI_TLS_CA_FILE": "", "SWCLI_TLS_SERVER_NAME": "",
                                      "SWCLI_PATH_TRANSLATE_CMD": ""}), \
                patch("swcli.sdk.client.call_daemon", side_effect=transport), \
                patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(out.getvalue().encode()))), \
                redirect_stdout(io.StringIO()) as result:
            self.assertEqual(main(["--session", "test", "batch", "-", *ARGS]), 0)
        self.assertTrue(json.loads(result.getvalue())["ok"])
        self.assertEqual(calls, [
            ("sketch.rectangle", dict(plane="front", width_mm=40, height_mm=30)),
            ("feature.extrude", dict(sketch_id=SID, depth_mm=10)),
        ])

    def test_unsupported_syntax_and_semantics(self):
        invalid = [
            b"", BOX[:-1], BOX + BOX, BOX + b"\0", b"include <evil.scad>\n" + BOX,
            b"translate([1,0,0])" + BOX, b"// unit=in\n" + BOX, BOX + b" echo(1);",
            BOX.replace(b",center=true", b""), BOX.replace(b"true", b"false"),
            BOX.replace(b"10)", b"10,center=true)"), BOX.replace(b"10)", b"10,twist=5)"),
            BOX.replace(b"height=", b""), BOX.replace(b"square", b"sq uare"),
            BOX.replace(b"40", b"0"), BOX.replace(b"30", b"-1"), BOX.replace(b"30", b"3,0"),
            b" " * 4096 + BOX,
        ]
        for value in (b"0", b"-1", b"1 0", b"10mm", b"1e2", b"1+2", b"x", b"NaN", b"inf",
                      b"9007199254740993", b"9" * 400, b"0." + b"0" * 330 + b"1", b"\xff"):
            invalid.append(BOX.replace(b"10", value))
        for source in invalid:
            with self.subTest(source=source), self.assertRaises(ValueError):
                SCRIPT["compile_batch"](source, unit="mm")

    def test_errors_emit_no_partial_plan(self):
        for args, source in (([], BOX), (["--unit", "cm"], BOX), (["--unit", "mm"], BOX + b"!")):
            with self.subTest(args=args), patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(source))), \
                    redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as exc:
                SCRIPT["main"](args)
            self.assertEqual(exc.exception.code, 2)
            self.assertEqual(out.getvalue(), "")
