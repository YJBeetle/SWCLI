"""Reference coverage is independent of feature health, interference and file hints."""

from contextlib import redirect_stdout
from copy import copy, deepcopy
from io import StringIO
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase, mock

from jsonschema import Draft202012Validator
import test_assembly_mate_operations as fixtures
from swcli import PROTOCOL_VERSION, assembly_diagnostics as contract, cli, document_load, mcp
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
# Import before the COM fixture restores sys.modules. Python 3.9 string
# patching can otherwise resolve a stale submodule attribute on the package.
from swcli.hosts import windows_assembly_diagnostics, windows_documents, windows_reference_files
from swcli.operation_schemas import OPERATION_SCHEMAS, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client, ProtocolError

OP = "document.diagnose"
OPEN = "document.open"
PAIR = ["anchor-1", "moving-1"]
OPTS = dict(assembly_references=True, reference_pair=PAIR, check_reference_files=True)
LFS = b"version https://git-lfs.github.com/spec/v1\noid sha256:" + b"a" * 64 + b"\nsize 79631\n"


class ReferenceDiagnosticsTests(TestCase):
    def setUp(self):
        self.t = t = fixtures.MateListTests()
        self.addCleanup(t.doCleanups)
        # macOS exposes its temporary root through a /var symlink.
        with mock.patch.object(tempfile, "tempdir", str(Path(tempfile.gettempdir()).resolve())):
            t.setUp()
        self.asm, self.parts = t.asm, t.f.components
        self.file = Path(t.part.GetPathName)
        self.asm.HasUnloadedComponents = False
        self.asm.FirstFeature = None
        self.asm.ClearSelection2 = mock.Mock()
        self.asm.EditRebuild3 = mock.Mock()
        self.addCleanup(self.ensure_clean)
        for patch in (mock.patch.object(windows_documents, "sys", NS(platform="win32")),
                      mock.patch.dict("sys.modules", {"win32com": NS(client=t.f.modules["win32com.client"])})):
            patch.start()
            self.addCleanup(patch.stop)

    def ensure_clean(self):
        for action in (self.asm.ClearSelection2, self.asm.EditRebuild3, self.asm.Save3):
            action.assert_not_called()

    def read(self, params=OPTS, *, ok=True, **kw):
        reply = execute_operation(self.t.app, OP, params, documents=self.t.documents,
                                  **dict(self.t.context, **kw))
        self.assertIs(reply["ok"], ok, reply.get("error"))
        validate_operation_result(OP, reply)
        return reply

    def info(self, params=OPTS):
        return self.read(params)["assembly_references"]

    def test_multiple_instances_do_not_require_multiple_documents(self):
        self.asm.SelectionManager.GetSelectedObjectCount2 = lambda mark: 1
        self.asm.IsOpenedReadOnly = False
        self.asm.Extension.NeedsRebuild2 = 1
        data = self.info()
        self.assertEqual([r["name"] for r in data["components"]], PAIR)
        self.assertEqual([r["file_observation"] for r in data["components"]], ["present"] * 2)
        self.assertEqual((data["coverage"], data["pair"]["coverage"]), ("loaded", "loaded"))
        self.assertEqual((data["selection_count"], data["needs_rebuild"], data["read_only"]), (1, 1, False))
        self.assertFalse(data["interference_checked"])
        self.assertEqual(self.asm.GetComponents.call_args_list, [mock.call(False)] * 2)

    def test_parent_paths_reordering_and_hidden_unloaded(self):
        self.parts[1].Name2 = "嵌套-1/moving-1"
        names = [PAIR[0], self.parts[1].Name2]
        self.asm.HasUnloadedComponents = True
        self.asm.GetComponents.side_effect = [tuple(self.parts), tuple(reversed(self.parts))]
        result = self.info(dict(OPTS, reference_pair=names))
        self.assertEqual((result["coverage"], result["pair"]["coverage"]), ("incomplete", "loaded"))
        self.assertEqual(result["pair"]["not_found"], [])

    def test_unknown_pair_does_not_guess_by_basename_or_position(self):
        self.parts[1].Name2 = "嵌套-1/moving-1"
        result = self.info()
        self.assertEqual(result["pair"], dict(names=PAIR, not_found=["moving-1"], coverage="unknown"))

    def test_unknown_unloaded_flag_unavailable_metadata_and_no_instances(self):
        del self.asm.HasUnloadedComponents
        self.assertEqual(self.info()["coverage"], "unknown")
        self.asm.GetComponentCount = lambda _: 0
        self.asm.GetComponents.side_effect = lambda _: None
        self.assertEqual(self.info()["coverage"], "unknown")

    def test_nonresolved_never_requests_model_even_if_file_missing(self):
        self.file.unlink()
        first = self.parts[0]
        first.GetModelDoc2 = mock.Mock(spec=())
        for state, expected in ((0, "suppressed"), (1, "lightweight"), (4, "lightweight"),
                                (5, "id_mismatch"), (42, "unknown"), (True, "unknown")):
            with self.subTest(state=state):
                first.GetSuppression2 = state
                row = self.info()["components"][0]
                self.assertEqual((row["status"], row["file_observation"]), (expected, "missing"))
                self.assertEqual(row["model_observation"], "not_requested")
        first.GetModelDoc2.assert_not_called()

    def test_model_null_vs_failed_vs_mismatched(self):
        first = self.parts[0]
        first.GetSuppression2 = 3
        for model, status, raw in ((None, "unloaded", "null"),
                                   (mock.Mock(spec=(), side_effect=OSError()), "unknown", "unavailable")):
            first.GetModelDoc2 = model
            row = self.info()["components"][0]
            self.assertEqual((row["status"], row["model_observation"]), (status, raw))
        first.GetModelDoc2 = self.t.part
        first.ReferencedConfiguration = "对照"
        self.assertEqual(self.info()["components"][0]["status"], "configuration_difference")
        first.GetPathName = str(self.file.parent / "other.SLDPRT")
        self.assertEqual(self.info()["components"][0]["status"], "path_difference")
        first.IsVirtual = True
        row = self.info()["components"][0]
        self.assertEqual((row["status"], row["file_observation"]), ("virtual", "out_of_scope"))
        del first.IsVirtual
        self.assertEqual(self.info()["components"][0]["status"], "unknown")

    def test_mixed_inventory_over_64_preserves_independent_pair(self):
        original = self.parts[0]
        for i in range(123):
            item = copy(original)
            item.Name2 = "部件-" + str(i)
            if i < 14:
                item.GetSuppression2 = 0
            self.parts.append(item)
        self.asm.GetComponentCount = lambda _: 125
        info = self.info()
        self.assertEqual((info["count"], info["counts"]["loaded"], info["counts"]["suppressed"]), (125, 111, 14))
        self.assertEqual((info["coverage"], info["pair"]["coverage"]), ("incomplete", "loaded"))

    def test_absent_default_and_file_check_opt_in(self):
        with mock.patch.object(windows_assembly_diagnostics, "observe_file") as read:
            self.assertNotIn("assembly_references", self.read({}))
            self.asm.GetComponents.assert_not_called()
            info = self.info({"assembly_references": True})
            self.assertIsNone(info["pair"])
            self.assertEqual({r["file_observation"] for r in info["components"]}, {"not_checked"})
            read.assert_not_called()

    def test_overflow_incomplete_and_duplicate_names_do_not_produce_partial_coverage(self):
        self.asm.GetComponentCount = lambda _: contract.MAX_OCCURRENCES + 1
        self.assertIn("actual=1025, limit=1024", self.read(ok=False)["error"]["message"])
        self.asm.GetComponents.assert_not_called()
        self.asm.GetComponentCount = lambda _: 3
        self.assertIn("incomplete", self.read(ok=False)["error"]["message"])
        self.asm.GetComponentCount = lambda _: 2
        self.parts[1].Name2 = "Anchor-1"
        reply = self.read(ok=False)
        self.assertIn("ambiguous", reply["error"]["message"])
        self.assertNotIn("assembly_references", reply)

    def test_stale_or_inactive_never_traverses_the_assembly(self):
        with self.assertRaises(DocumentUpdateConflict):
            self.read(expected_update_stamp=8)
        self.t.app.ActiveDoc = self.t.part
        self.assertIn("active", self.read(ok=False)["error"]["message"])
        self.asm.GetComponents.assert_not_called()

    def test_binding_change_despite_identical_names_paths_and_stamps(self):
        self.parts[1].GetModelDoc2 = mock.Mock(spec=(), side_effect=(self.t.part, copy(self.t.part)))
        self.assertIn("identity changed", self.read(ok=False)["error"]["message"])

    def test_inventory_drift_selection_and_reference_file_replacement(self):
        self.asm.SelectionManager.GetSelectedObjectCount2 = mock.Mock(side_effect=(1, 0))
        self.assertIn("state changed", self.read(ok=False)["error"]["message"])
        self.asm.SelectionManager.GetSelectedObjectCount2 = lambda _: 0
        self.asm.HasUnloadedComponents = mock.Mock(spec=(), side_effect=(False, True))
        self.assertIn("observations changed", self.read(ok=False)["error"]["message"])
        self.asm.HasUnloadedComponents = False
        with mock.patch.object(windows_assembly_diagnostics, "observe_file",
                               side_effect=(("present", 2), ("present", 3))):
            self.assertIn("observations changed", self.read(ok=False)["error"]["message"])

    def test_sibling_file_hints_are_independent_of_loaded_object(self):
        for data, expected in ((b"", "empty"), (LFS, "lfs_pointer"),
                               (LFS.replace(b"\n", b"\r\n"), "lfs_pointer"),
                               (LFS + b"extra", "present"), (b"<<<<<<< HEAD\nnot cad", "conflict_marker"),
                               (b"\0\n<<<<<<< HEAD\n", "present"), (b"a" * 1024 + LFS, "present")):
            self.file.write_bytes(data)
            with self.subTest(expected=expected):
                info = self.info()
                row = info["components"][0]
                self.assertEqual((row["file_observation"], row["status"]), (expected, "loaded"))
                self.assertEqual(info["coverage"], "loaded" if expected == "present" else "incomplete")
                self.assertEqual(self.file.read_bytes(), data)

    def test_relocated_unloaded_occurrence_has_independent_sibling_hint(self):
        old = str(self.file.parent.parent / "original" / self.file.name)
        self.parts[0].GetPathName = old
        self.parts[0].GetSuppression2 = 0
        self.file.write_bytes(LFS)
        with mock.patch.object(windows_assembly_diagnostics, "observe_file",
                               wraps=windows_reference_files.observe_file) as checks:
            info = self.info()
            row = info["components"][0]
            self.assertEqual((row["reported_path"], row["file_observation"]), (old, "out_of_scope"))
            self.assertEqual(row["sibling_candidate"], dict(path=str(self.file), observation="lfs_pointer"))
            self.assertEqual(row["status"], "suppressed")
            self.assertEqual(info["coverage"], "incomplete")
            self.assertEqual(checks.call_args_list, [
                mock.call(self.asm.GetPathName, old), mock.call(self.asm.GetPathName, str(self.file)),
            ] * 2)
        self.assertIsNone(self.info(dict(assembly_references=True))["components"][0]["sibling_candidate"])
        self.file.unlink()
        result = self.read()
        candidate = result["assembly_references"]["components"][0]["sibling_candidate"]
        self.assertEqual(candidate["observation"], "missing")
        candidate["path"] = old
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, result)

    def test_windows_path_candidate_is_lexical_and_never_resolves_external_locations(self):
        base = r"C:\review\outer.SLDASM"
        def candidate(path):
            return contract.sibling(base, dict(reported_path=path, file_observation="out_of_scope",
                                               virtual=False, model_observation="not_requested"))
        self.assertEqual(candidate(r"C:\prior\子组件.sldasm"), r"C:\review\子组件.sldasm")
        for path in (r"\\network\shared\a.SLDPRT", r"C:\prior\..\a.SLDPRT", "a.SLDPRT",
                     r"C:\review\a.SLDPRT", r"C:\prior\outer.sldasm", r"C:\prior\note:stream.SLDPRT"):
            self.assertIsNone(candidate(path))

    def test_no_remote_or_indirect_reads(self):
        parent = self.file.parent
        for path in (parent / "../part.SLDPRT", parent / "sub/part.SLDPRT", parent / "bad.txt",
                     parent / "file:stream.SLDPRT", Path("part.SLDPRT"), Path(r"\\server\docs\secret.SLDASM")):
            with self.subTest(path=path), mock.patch.object(Path, "open") as reader:
                self.assertEqual(windows_reference_files.observe_file(self.asm.GetPathName, str(path)),
                                 ("out_of_scope", None))
                reader.assert_not_called()
        with mock.patch.object(Path, "open", side_effect=PermissionError):
            self.assertEqual(self.info()["components"][0]["file_observation"], "unreadable")
        with mock.patch.object(windows_reference_files, "_ordinary", return_value=False):
            self.assertEqual(self.info()["components"][0]["file_observation"], "out_of_scope")

    def test_schema_and_runtime_conditions(self):
        validator = Draft202012Validator(OPERATION_SCHEMAS[OP])
        for bad in ({"reference_pair": PAIR}, {"check_reference_files": True},
                    dict(OPTS, parametric=True), dict(OPTS, reference_pair=["x", "x"]),
                    dict(OPTS, reference_pair=["x"])):
            self.assertFalse(validator.is_valid(bad))
            with self.assertRaises(ValueError):
                validate_operation_request(OP, bad)
        for pair in (["", "b"], [" ", "b"], ["a", "A"]):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(OPTS, reference_pair=pair))

    def test_consistency_including_rederived_summary(self):
        base = self.read()
        for update in ({"coverage": "unknown"}, {"count": 3}, {"update_stamp": 15},
                       {"interference_checked": True}, {"files_requested": False},
                       {"pair": dict(names=PAIR, not_found=PAIR, coverage="unknown")}):
            reply = deepcopy(base)
            reply["assembly_references"].update(update)
            with self.subTest(update=update), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, reply)
        for update in ({"suppression": 0}, {"loaded_configuration": "other"},
                       {"status": "suppressed"}, {"source_modified": None}, {"model_observation": "unavailable"}):
            reply = deepcopy(base)
            reply["assembly_references"]["components"][0].update(update)
            with self.subTest(update=update), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, reply)

    def test_open_load_masks_from_native_result_are_optional_and_independent(self):
        from swcli.hosts.windows import _describe_document
        raw = dict(ok=True, action=OPEN, path=self.asm.GetPathName, document=_describe_document(self.asm),
                   read_only=True, configuration=None, api_errors=2, api_warnings=2)
        params = dict(path=raw["path"], read_only=True)
        for opt_in in (True, False):
            with mock.patch("swcli.daemon.operations.open_windows_document_with_handle",
                            return_value=(deepcopy(raw), self.asm)) as opener:
                result = execute_operation(self.t.app, OPEN, dict(params, explain_load=opt_in),
                                           documents=self.t.documents, session_id="mates")
                validate_operation_result(OPEN, result)
                self.assertNotIn("explain_load", opener.call_args.kwargs)
                self.assertEqual("load_diagnostics" in result, opt_in)
                if opt_in:
                    self.assertEqual(result["load_diagnostics"], document_load.explain(2, 2))
                    self.assertTrue(result["ok"])

    def test_load_explanation_on_all_clients_and_failure_without_document(self):
        from swcli.hosts.windows import _describe_document
        params = dict(path=self.asm.GetPathName, mode="resolved", read_only=True, explain_load=True)
        result = dict(ok=True, action=OPEN, path=params["path"], read_only=True,
                      configuration=None, session_id="mates", api_errors=2, api_warnings=2,
                      open_mode=dict(requested="resolved", actual="resolved", options={}, matches_request=True),
                      document=dict(_describe_document(self.asm), active=True, current=True,
                                    document_id=self.t.entry.document_id),
                      load_diagnostics=document_load.explain(2, 2))
        reply = dict(api_version=PROTOCOL_VERSION, request_id="read", duration_ms=1, success=True, result=result)
        args = ["open", self.asm.GetPathName, "--explain-load", "--read-only", "--mode", "resolved"]
        client = Client(session_id="mates")
        bridge = mcp.DaemonBridge(session_id="mates")
        for variant in ("valid", "absent", "wrong", "wrong_mode", "failure"):
            with self.subTest(variant=variant):
                message = deepcopy(reply)
                current = message["result"]
                if variant == "absent":
                    del current["load_diagnostics"]
                if variant == "wrong":
                    current["api_warnings"] = 0
                if variant == "wrong_mode":
                    current["open_mode"]["requested"] = "lightweight"
                if variant == "failure":
                    message.update(success=False, error=dict(code="OpenFailed", message="no document"))
                    current.update(ok=False, error=dict(type="OpenFailed", message="no document"))
                    del current["document"], current["session_id"]
                good = variant in ("valid", "failure")
                code, payload = self.cli(args, message)
                with mock.patch("swcli.mcp.call_daemon", return_value=deepcopy(message)):
                    value = bridge.call("execute", dict(operation=OPEN, parameters=params, request_id="read"))
                with mock.patch("swcli.sdk.client.call_daemon", return_value=deepcopy(message)):
                    if good:
                        self.assertEqual(code, int(variant == "failure"), payload)
                        self.assertEqual(value, message)
                        self.assertEqual(client.document.open(**params, request_id="read").raw, message)
                        self.assertEqual(payload["load_diagnostics"], document_load.explain(2, 2))
                    else:
                        self.assertEqual(code, 1)
                        self.assertEqual(payload["error"]["type"], "ProtocolError")
                        self.assertFalse(value["success"])
                        with self.assertRaises(ProtocolError):
                            client.document.open(**params, request_id="read")

    def cli(self, args, message):
        argv = ["--request-id", "read", "--session", "mates", "document", *args, "--json"]
        with mock.patch("swcli.cli.call_daemon", return_value=deepcopy(message)), redirect_stdout(StringIO()) as out:
            code = cli.main(argv)
        return code, json.loads(out.getvalue())

    def test_cli_sdk_mcp_reject_different_snapshot_scope_or_request(self):
        reply = dict(api_version=PROTOCOL_VERSION, request_id="read", duration_ms=1, success=True, result=self.read())
        ctx = dict(request_id="read", document_id=self.t.entry.document_id, expected_update_stamp=7)
        args = ["diagnose", "--document", ctx["document_id"], "--if-update-stamp", "7",
                "--reference-pair", *PAIR, "--check-reference-files"]
        client = Client(session_id="mates")
        bridge = mcp.DaemonBridge(session_id="mates")
        for variant in ("valid", "missing", "pair", "scope", "stamp", "session", "id", "request", "summary"):
            with self.subTest(variant=variant):
                message = deepcopy(reply)
                result = message["result"]
                info = result["assembly_references"]
                if variant == "missing":
                    del result["assembly_references"]
                if variant == "pair":
                    info["pair"]["names"].reverse()
                if variant == "scope":
                    info["files_requested"] = False
                    for item in info["components"]:
                        item["file_observation"] = "not_checked"
                if variant == "stamp":
                    info["update_stamp"] = result["document"]["update_stamp"] = 8
                if variant == "session":
                    result["session_id"] = "other"
                if variant == "id":
                    result["document"]["document_id"] = "d-aaaaaa"
                if variant == "request":
                    message["request_id"] = "different"
                if variant == "summary":
                    info["counts"]["loaded"] -= 1
                code, payload = self.cli(args, message)
                with mock.patch("swcli.mcp.call_daemon", return_value=deepcopy(message)):
                    value = bridge.call("execute", dict(operation=OP, parameters=OPTS, **ctx))
                with mock.patch("swcli.sdk.client.call_daemon", return_value=deepcopy(message)):
                    if variant == "valid":
                        self.assertEqual(code, 0, payload)
                        self.assertEqual(payload["assembly_references"], info)
                        self.assertEqual(value, reply)
                        self.assertEqual(client.document.diagnose(**OPTS, **ctx).raw, reply)
                    else:
                        self.assertEqual(code, 1)
                        self.assertEqual(payload["error"]["type"], "ProtocolError")
                        self.assertFalse(value["success"])
                        with self.assertRaises(ProtocolError):
                            client.document.diagnose(**OPTS, **ctx)

    def test_text_reminds_assembly_coverage_and_warning_scope(self):
        for reply, snippets in ((self.read(), ("Reference coverage loaded", "Reference pair", "anchor-1",
                                              "Assembly interference was not checked")),
                                (dict(ok=False, action=OPEN, api_errors=2, api_warnings=2,
                                      error=dict(type="OpenFailed", message="failure"),
                                      load_diagnostics=document_load.explain(2, 2)),
                                 ("swFileNotFoundError", "swFileLoadWarning_ReadOnly"))):
            with redirect_stdout(StringIO()) as out:
                cli._print_action_result(reply, False)
            for snippet in snippets:
                self.assertIn(snippet, out.getvalue())


class FileLoadFlagTests(TestCase):
    def test_different_masks_and_unrecognized_bits(self):
        self.assertEqual(document_load.explain(2, 2), dict(errors=["swFileNotFoundError"],
                         warnings=["swFileLoadWarning_ReadOnly"], unknown_error_bits=0,
                         unknown_warning_bits=0, references_checked=False))
        decoded = document_load.explain(0x80000003, -2147483646)
        self.assertEqual(decoded["errors"], ["swGenericError", "swFileNotFoundError"])
        self.assertEqual(decoded["warnings"], ["swFileLoadWarning_ReadOnly"])
        self.assertEqual((decoded["unknown_error_bits"], decoded["unknown_warning_bits"]), (2**31, 2**31))
        self.assertIn("unknown=0x80000000", next(document_load.format_masks(-2147483648, 0)))
        for bad in (True, 3.0, "2", 2**32, -2**31-1):
            with self.assertRaises(ValueError):
                document_load.explain(0, bad)
