"""Check the shipped examples with local parsers, without running a shell or CAD."""
import json
from pathlib import Path
import re
import shlex
from unittest import TestCase

from jsonschema import Draft202012Validator

from swcli.cli import _typed_operation, build_parser
from swcli.mcp import tool_definitions
from swcli.operation_schemas import OPERATION_SCHEMAS, validate_operation_request
from swcli.sdk.batch_check import check_batch, parse_batch_plan


GUIDES = Path(__file__).resolve().parents[1] / "src/swcli/skills/swcli"
# Substitute only placeholders requiring concrete ID formats or numeric values.
VALUES = {
    **dict.fromkeys(("DOC", "DOCUMENT_ID", "DOC_ID", "DRAWING_ID", "$DOC"), "d-ab12cd"),
    **dict.fromkeys(("LEASE", "LEASE_ID", "$LEASE"), "l-123456789abc"),
    **dict.fromkeys(("SKETCH_ID", "START_SKETCH_ID", "$SKETCH", "$rectangle.sketch.sketch_id"), "s-ab12cd"),
    **dict.fromkeys(("DIAMETER_ID", "DIMENSION_ID", "$size.dimensions.width.dimension_id"), "m-ab12cd"),
    **dict.fromkeys(("STAMP", "$STAMP", "X_STAMP", "NEW_STAMP", "REBUILD_STAMP", "DIAMETER_STAMP"), "141"),
    "$size.dimensions.height.dimension_id": "m-cc12cd",
    "END_SKETCH_ID": "s-bb12cd", "SOURCE_DOCUMENT_ID": "d-ab12ab", "PART_ID": "d-bb12cd",
    "FEATURE_ID": "f-bb12cd", "$BOSS": "f-bb12cd", "EDGE_ID": "e-cc12cd", "FACE_ID": "e-cc12cd",
    "SNAPSHOT": "mc-" + "a" * 64, "MATE_ID": "am-" + "b" * 64,
    "GUIDE_ID": "am-" + "c" * 64, "DISTANCE_ID": "am-" + "d" * 64,
    "NEXT_CURSOR": "sfpg-" + "e" * 32, "FIXED": "0", "FLOATING": "1", "DIRECTION": "2",
    "OLD": "0.4.0", "NEW": "0.5.0", "OLD_SUM": "1" * 64, "NEW_SUM": "2" * 64,
    "NEW_ABSOLUTE_HOST_PDF": r"C:\temp\sheet.pdf",
    "HOST_STANDARD_REVISION_BLOCK": r"C:\temp\table.sldrevtbt",
}


def blocks():
    for path in sorted(GUIDES.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"^```(\w+)\n(.*?)^```[ \t]*$", text, re.M | re.S):
            yield path.name, text.count("\n", 0, match.start()) + 1, match[1], match[2]


def commands(lang, block):
    """Handle the guides' wrapped commands, JSON strings and PowerShell captures."""
    powershell = lang == "powershell"
    block = block.replace("`\n" if powershell else "\\\n", " ")
    pending = ""
    for line in block.splitlines():
        if not pending:
            line = line.strip()
            if not line or line.startswith(("#", "python ", "$env:")):
                continue
            if powershell:
                line = re.sub(r"^\$\w+ = ", "", line).removesuffix(" | ConvertFrom-Json")
        pending += line + "\n"
        words = shlex.shlex(pending, posix=True)
        words.whitespace_split = True
        if powershell:
            words.escape = ""
        try:
            command, *args = list(words)
        except ValueError as error:
            if str(error) == "No closing quotation":
                continue
            raise
        if command != "swcli":
            raise ValueError(f"Unrecognized skill command: {command}")
        yield [VALUES.get(arg, arg) for arg in args]
        pending = ""
    if pending:
        raise ValueError(f"Unfinished command: {pending}")


class BundledExamples(TestCase):
    def test_commands_match_parser_and_typed_requests(self):
        parser = build_parser()
        seen = set()
        for name, line, lang, block in blocks():
            if lang not in ("console", "bash", "sh", "shell", "powershell"):
                continue
            with self.subTest(guide=name, line=line):
                for argv in commands(lang, block):
                    with self.subTest(argv=argv):
                        args = parser.parse_args(argv)
                        request = _typed_operation(args)
                        if request is None:
                            self.assertIn(args.command, {"daemon", "capabilities", "transfer", "mcp", "version", "batch", "batch-check", "update"})
                            if args.command == "update":
                                self.assertFalse(args.yes)
                                if args.offline:
                                    self.assertTrue(args.check and args.version)
                                    self.assertEqual(args.sums_sha256, [VALUES["OLD_SUM"], VALUES["NEW_SUM"]])
                            if args.command == "capabilities" and args.operation:
                                self.assertIn(args.operation, OPERATION_SCHEMAS)
                            continue
                        operation, params, _, doc, stamp, lease = request
                        validate_operation_request(operation, params, document_id=doc,
                                                   expected_update_stamp=stamp, lease_id=lease)
                        seen.add(operation)
        self.assertTrue({"sketch.contour", "assembly.mates.create", "document.open"} <= seen)

    def test_mcp_tools_and_batch_plans(self):
        schemas = {t["name"]: Draft202012Validator(t["inputSchema"])
                   for t in tool_definitions(file_transfer=True)}
        seen = set()
        for name, line, lang, block in blocks():
            if lang != "json":
                continue
            with self.subTest(guide=name, line=line):
                payload = json.loads(block)
                if isinstance(payload, list):
                    self.assertTrue(check_batch(parse_batch_plan(payload))["ok"])
                    continue
                if "mcpServers" in payload:
                    self.assertEqual(payload["mcpServers"]["swcli"]["args"], ["mcp", "serve"])
                    continue
                if "operation" in payload:
                    tool = "execute"
                    validate_operation_request(**payload)
                elif "plan" in payload:
                    tool = "batch_check"
                    self.assertTrue(check_batch(parse_batch_plan(payload["plan"]))["ok"])
                elif "destination" in payload:
                    tool = "download_file"
                else:
                    self.assertTrue({"attach_pid", "tray"} & payload.keys())
                    tool = "daemon_start"
                schemas[tool].validate(payload)
                seen.add(tool)
        self.assertEqual(seen, {"daemon_start", "batch_check", "download_file", "execute"})

    def test_python_snippets_compile_without_execution(self):
        for name, line, lang, block in blocks():
            if lang == "python":
                with self.subTest(guide=name, line=line):
                    compile(block, f"{name}:{line}", "exec")
