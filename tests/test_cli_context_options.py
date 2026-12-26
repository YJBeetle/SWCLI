import argparse
import contextlib
import io
import unittest

from swcli.cli import _typed_operation, build_parser
from swcli.operation_schemas import operation_schemas, validate_operation_request


class CliContextOptionsTests(unittest.TestCase):
    def test_cli_never_advertises_forbidden_context(self):
        catalog = operation_schemas()

        def visit(parser, prefix=()):
            for action in parser._actions:
                if isinstance(action, argparse._SubParsersAction):
                    for name, child in action.choices.items():
                        visit(child, (*prefix, name))
                    return
            op = ".".join(prefix)
            if op in catalog:
                fields = catalog[op]["x-swcli-context"]
                for action in parser._actions:
                    self.assertNotEqual(fields.get(action.dest), "forbidden", (op, action.dest))

        visit(build_parser())

    def test_linear_pattern_inspect_requires_document_without_stamp(self):
        parser = build_parser()
        argv = ["feature", "linear-pattern-inspect", "f-ab12cd"]
        selected = [*argv, "--document", "d-ab12cd"]
        for invalid in (argv, [*selected, "--if-update-stamp", "17"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parser.parse_args(invalid)
        name, params, _, document, stamp, lease = _typed_operation(parser.parse_args(selected))
        self.assertEqual((name, document, stamp, lease),
                         ("feature.linear-pattern-inspect", "d-ab12cd", None, None))
        validate_operation_request(name, params, document_id=document)
