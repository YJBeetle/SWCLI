"""Transport and registry tests for the generated two-line driving length."""
import unittest
from unittest.mock import Mock, patch

from swcli import cli, line_constraints, line_length
from swcli.daemon import operations
from swcli.daemon.documents import DocumentEntry, DocumentRegistry
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from test_public_line_constraints import CTX, SKETCH, doc, receipt


WRITE = line_length.CREATE
READ = line_length.INSPECT
QUERY = {"sketch_id": SKETCH}


def driven(name):
    result = receipt(name)
    result.update(relation_count=3, driving=True, length_mm=11., modification_may_have_happened=name == WRITE)
    result["horizontal"]["start_mm"]["x"] -= 11 - line_length.INITIAL_MM
    if name == WRITE:
        result.update(initial_length_mm=line_length.INITIAL_MM, setter_status=0, rebuilt=True)
    return result


def native(result):
    return {k: v for k, v in result.items() if k not in ("document", "session_id", "sketch_id")}


class ApiTests(unittest.TestCase):
    def test_three_transports(self):
        parser = cli.build_parser()
        for name in (WRITE, READ):
            context = dict(CTX)
            args = ["sketch", name.split(".")[1], SKETCH, "--document", CTX["document_id"],
                    "--if-update-stamp", "0", "--json"]
            if name == WRITE:
                args.extend(["--lease", CTX["lease_id"]])
            else:
                context.pop("lease_id")
            self.assertEqual(cli._typed_operation(parser.parse_args(args)),
                             (name, QUERY, True, CTX["document_id"], 0, context.get("lease_id")))
            answer = dict(api_version="swcli/v1", request_id="r1", success=True,
                          duration_ms=1, result=driven(name))
            with patch("swcli.sdk.client.call_daemon", return_value=answer) as sdk:
                client = Client(session_id="agent")
                method = client.sketch.line_length if name == WRITE else client.sketch.line_length_inspect
                self.assertEqual(method(**QUERY, **context, request_id="r1").result, driven(name))
            with patch("swcli.mcp.call_daemon", return_value=answer) as mcp:
                self.assertEqual(DaemonBridge(session_id="agent").call(
                    "execute", dict(operation=name, parameters=QUERY, **context, request_id="r1")), answer)
            for wire in (sdk, mcp):
                wire.assert_called_once()
                self.assertEqual(wire.call_args.args, (name, QUERY))
                for key, value in dict(session_id="agent", **context).items():
                    self.assertEqual(wire.call_args.kwargs[key], value)

    def test_requests(self):
        for name in (READ, WRITE):
            context = CTX if name == WRITE else dict(document_id=CTX["document_id"])
            for params in ({}, dict(QUERY, length_mm=11), dict(sketch_id=SKETCH+"\n"),
                           dict(QUERY, suppress_prompt=True), dict(sketch_id=None)):
                with self.assertRaises(ValueError):
                    validate_operation_request(name, params, **context)
            for values in (dict(context, document_id="active"), dict(context, expected_update_stamp=True),
                           dict(context, expected_update_stamp=-1), dict(context, lease_id="bad")):
                with self.assertRaises(ValueError):
                    validate_operation_request(name, QUERY, **values)
        for key in CTX:
            with self.assertRaises(ValueError):
                validate_operation_request(WRITE, QUERY, **{k: v for k, v in CTX.items() if k != key})

    def test_receipts(self):
        for name in (READ, WRITE):
            validate_operation_result(name, driven(name))
            for mutate in (lambda r: r.update(length_mm=float("nan")), lambda r: r.update(driving=False),
                           lambda r: r.update(length_mm=10), lambda r: r.update(relation_count=2),
                           lambda r: r.update(modification_may_have_happened=name != WRITE),
                           lambda r: r.update(vertical=r["horizontal"]), lambda r: r.update(update_stamp=1),
                           lambda r: r["horizontal"]["start_mm"].update(x=2),
                           lambda r: r["document"].update(active=False)):
                result = driven(name)
                mutate(result)
                with self.assertRaises(OperationResultInvalid):
                    validate_operation_result(name, result)
        for values in (dict(initial_length_mm=11), dict(setter_status=0.0),
                       dict(setter_status=1), dict(rebuilt=False)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(WRITE, dict(driven(WRITE), **values))


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.registry = registry = Mock(spec=DocumentRegistry)
        self.entry = registry.resolve.return_value = DocumentEntry(CTX["document_id"], object())
        registry.describe.return_value = doc()
        self.profile = registry.resolve_sketch.return_value = object()
        registry.register_sketch.return_value = SKETCH
        self.creation = patch("swcli.hosts.windows_line_constraints.create_constraints",
                              return_value=(native(receipt(line_constraints.CREATE)), self.profile))
        self.creation.start()
        self.addCleanup(self.creation.stop)
        edit = patch("swcli.hosts.windows_line_length.drive_line_length")
        self.drive = edit.start()
        self.addCleanup(edit.stop)

    def issue(self, name, params=QUERY, session="agent", **values):
        return operations.execute_operation(None, name, params, session_id=session,
                                            documents=self.registry, **values)

    def create(self):
        self.issue(line_constraints.CREATE, dict(plane="front"), **CTX)

    def test_discovery_or_failed_creation_never_grants_write(self):
        with self.assertRaises(operations.DocumentUpdateConflict):
            self.issue(WRITE, **CTX)
        with patch("swcli.hosts.windows_line_constraints.create_constraints",
                   return_value=(dict(ok=False, action=line_constraints.CREATE), self.profile)):
            self.create()
        with self.assertRaises(operations.DocumentUpdateConflict):
            self.issue(WRITE, **CTX)
        self.drive.assert_not_called()

    def test_creation_fences_and_one_shot(self):
        self.create()
        for params, options in ((QUERY, dict(CTX, expected_update_stamp=1)), (QUERY, dict(CTX, session="other")),
                                (QUERY, dict(CTX, lease_id="l-123456789abc")), (dict(sketch_id="s-000000"), CTX)):
            with self.assertRaises(operations.DocumentUpdateConflict):
                self.issue(WRITE, params, **options)
        for values in (dict(update_stamp=4), dict(active=False), dict(path="x.sldprt"), dict(modified=False)):
            self.registry.describe.return_value = dict(doc(), **values)
            with self.assertRaises(operations.DocumentUpdateConflict):
                self.issue(WRITE, **dict(CTX, expected_update_stamp=values.get("update_stamp", 0)))
        self.drive.assert_not_called()
        self.registry.describe.return_value = doc()

        def edit(app, document, profile, stamp, check_target):
            self.assertIs(self.profile, profile)
            self.assertEqual(stamp, 0)
            check_target(stamp)
            self.registry.describe.return_value = dict(doc(), update_stamp=5)
            check_target(5)
            return dict(native(driven(WRITE)), update_stamp=5)

        self.drive.side_effect = edit
        result = self.issue(WRITE, **CTX)
        validate_operation_result(WRITE, result)
        self.assertEqual(result["update_stamp"], 5)
        with self.assertRaises(operations.DocumentUpdateConflict):
            self.issue(WRITE, **dict(CTX, expected_update_stamp=5))
        self.drive.assert_called_once()

    def test_mid_write_target_replacement_and_no_retry(self):
        self.create()

        def edit(app, document, profile, stamp, check_target):
            self.registry.resolve_sketch.return_value = object()
            check_target(stamp)

        self.drive.side_effect = edit
        with self.assertRaisesRegex(operations.DocumentUpdateConflict, "target changed"):
            self.issue(WRITE, **CTX)
        with self.assertRaisesRegex(operations.DocumentUpdateConflict, "original generated sketch"):
            self.issue(WRITE, **CTX)
        self.drive.assert_called_once()

    def test_read_only_reopen_inspection_without_write_authority(self):
        self.registry.describe.return_value = doc(True)
        with patch("swcli.hosts.windows_line_length.inspect_line_length",
                   return_value=native(driven(READ))) as inspect:
            result = self.issue(READ, dict(sketch_id="s-222222"), document_id="d-222222")
            validate_operation_result(READ, result)
            inspect.assert_called_once_with(None, self.entry.document, self.profile)
            self.assertEqual(result["sketch_id"], "s-222222")
        self.assertIsNone(self.entry.line_length_binding)
