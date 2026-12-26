import contextlib
import io
import unittest

from swcli.cli import _typed_operation, build_parser
from swcli.operation_schemas import validate_operation_request


class LeaseDurationTests(unittest.TestCase):
    def test_acquire_and_renew_accept_only_supported_finite_durations(self):
        parser = build_parser()
        for command in (["acquire"], ["renew", "l-123456789abc"]):
            argv = ["document", "lease", *command, "--ttl-seconds"]
            for raw in ("1", "1.5", "3600"):
                with self.subTest(command=command, raw=raw):
                    op, params, _, document, stamp, lease = _typed_operation(parser.parse_args([*argv, raw]))
                    self.assertEqual(params["ttl_seconds"], float(raw))
                    validate_operation_request(op, params, document_id=document,
                                               expected_update_stamp=stamp, lease_id=lease)
            for raw in ("0.99", "3600.1", "nan", "inf", "-inf", "1e500"):
                with self.subTest(command=command, raw=raw), contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        parser.parse_args([*argv, raw])
