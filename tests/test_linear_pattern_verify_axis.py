"""Synthetic controls for the explicit axis verification on a read-only reopen."""
import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from swcli.cli import _typed_operation, build_parser
from swcli.hosts import windows_linear_pattern_observation as obs
from swcli.linear_pattern_edit import VERIFY
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from test_linear_pattern_edit import CONTEXT, REFS, fixture


class AxisTests(unittest.TestCase):
    def test_request(self):
        params = {"references": REFS}
        validate_operation_request(VERIFY, params, **CONTEXT)
        for key in CONTEXT:
            with self.assertRaises(ValueError):
                validate_operation_request(VERIFY, params, **{k:v for k,v in CONTEXT.items() if k != key})
        for invalid in ({}, {"feature_id":"f-ab12cd"}, {"references":dict(REFS, seed="bad")}):
            with self.assertRaises(ValueError):
                validate_operation_request(VERIFY, invalid, **CONTEXT)
        args = build_parser().parse_args(["feature", "linear-pattern-verify-axis", "--references", json.dumps(REFS),
             "--document", CONTEXT["document_id"], "--lease", CONTEXT["lease_id"], "--if-update-stamp", "12", "--json"])
        self.assertEqual(_typed_operation(args), (VERIFY, params, True, CONTEXT["document_id"], 12, CONTEXT["lease_id"]))

    def setUp(self):
        self.doc = NS(IsOpenedReadOnly=True, GetPathName="plate.sldprt")
        self.data = NS(AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=Mock(spec=lambda:None, return_value=None))
        self.pattern = NS(GetDefinition=lambda:self.data)
        self.initial = dict(configuration="Default", update_stamp=12, modified=False)
        self.during = dict(self.initial, update_stamp=13)
        self.final = dict(self.initial, update_stamp=14)
        self.audit, self.errors = {}, []
        self.definition = Mock(return_value=fixture()["definition"])

    def window(self, preparing=False):
        with patch.multiple(obs, ready=Mock(side_effect=[self.initial,self.final]),
                            _state=lambda *a:(self.during,None,self.doc), _null_dispatch=lambda:None,
                            definition=self.definition):
            return obs._axis_window(NS(IsSame=lambda a,b:int(a is b)), self.doc, self.pattern, {},
                                    8, False, REFS, self.initial, self.errors, self.audit, Mock(), preparing=preparing)

    def test_explicit_preparation_requires_writable_clean_file(self):
        with self.assertRaises(ValueError):
            self.window(preparing=True)
        self.data.AccessSelections.assert_not_called()
        self.doc.IsOpenedReadOnly = False
        _, after = self.window(preparing=True)
        self.assertTrue(self.audit["axis_access"]["released"])
        self.assertEqual(after, self.final)
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_preparation_file_check(self):
        from hashlib import sha256
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from swcli.daemon.linear_pattern_edits import _saved_file, DocumentUpdateConflict

        with TemporaryDirectory() as root:
            path = Path(root) / "plate.SLDPRT"
            path.write_bytes(b"before")
            key = sha256(b"before").hexdigest()
            doc = NS(IsOpenedReadOnly=False, GetPathName=str(path))
            self.assertEqual(_saved_file(doc, key), (path, key))
            doc.IsOpenedReadOnly = True
            with self.assertRaises(DocumentUpdateConflict):
                _saved_file(doc, key)
            doc.IsOpenedReadOnly = False
            path.write_bytes(b"after")
            with self.assertRaises(DocumentUpdateConflict):
                _saved_file(doc, key)

    def test_preparation_routes(self):
        from swcli.sdk._generated import FeatureOperations
        from swcli.mcp import DaemonBridge
        params = dict(references=REFS, prepare_edit_sha256="a"*64)
        validate_operation_request(VERIFY, params, **CONTEXT)
        for bad in (True, "a"*63, "x"*64, "0"*65, None):
            with self.assertRaises(ValueError):
                validate_operation_request(VERIFY, dict(params, prepare_edit_sha256=bad), **CONTEXT)
        args = build_parser().parse_args(["feature", "linear-pattern-verify-axis", "--references", json.dumps(REFS),
            "--prepare-edit-sha256", "a"*64, "--document", CONTEXT["document_id"], "--lease", CONTEXT["lease_id"],
            "--if-update-stamp", "12", "--json"])
        self.assertEqual(_typed_operation(args), (VERIFY, params, True, CONTEXT["document_id"], 12, CONTEXT["lease_id"]))
        client = Mock()
        FeatureOperations(client).linear_pattern_verify_axis(**params, **CONTEXT)
        client._execute.assert_called_once_with(VERIFY, params, request_id=None, **CONTEXT)
        with patch("swcli.mcp.call_daemon", return_value={"success": True}) as call:
            DaemonBridge(session_id="reopen").call("execute", dict(operation=VERIFY, parameters=params, **CONTEXT))
        self.assertEqual(call.call_args.args, (VERIFY, params))

    def test_receipt(self):
        _, after = self.window()
        self.assertEqual(after,self.final)
        self.data.ReleaseSelectionAccess.assert_called_once()
        row = dict(fixture(), modified=False, update_stamp=14)
        result = dict(self.audit, action=VERIFY, ok=True, feature_id="f-ab12cd", snapshot=row, cleanup_errors=[])
        validate_operation_result(VERIFY,result)
        for field in ("stamp_before","stamp_during","stamp_after","released"):
            bad = dict(result, axis_access=dict(result["axis_access"], **{field:False if field=="released" else 17}))
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(VERIFY,bad)

    def test_bad_axis_still_releases(self):
        self.definition.side_effect=ValueError("D1Axis")
        with self.assertRaisesRegex(ValueError, "D1Axis"):
            self.window()
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.assertTrue(self.audit["modification_may_have_happened"])

    def test_failed_access_never_guesses_ownership(self):
        self.data.AccessSelections.return_value=False
        with self.assertRaises(ValueError):
            self.window()
        self.data.ReleaseSelectionAccess.assert_not_called()
        self.assertTrue(self.audit["modification_may_have_happened"])

    def test_writable_part_is_rejected_before_access(self):
        self.doc.IsOpenedReadOnly=False
        with self.assertRaises(ValueError):
            self.window()
        self.data.AccessSelections.assert_not_called()

    def test_bad_stamp_and_dirty_rejected(self):
        for state, key, value in ((self.during,"update_stamp",22),(self.final,"update_stamp",12),(self.final,"modified",True)):
            with patch.dict(state,{key:value}), self.assertRaises(ValueError):
                self.window()

    def test_release_exception(self):
        self.data.ReleaseSelectionAccess.side_effect=RuntimeError("failed")
        with self.assertRaises(ValueError):
            self.window()
        self.assertEqual(self.errors[0]["stage"],"ReleaseSelectionAccess")

    def test_worker_verifies_references_and_retires_ids(self):
        from swcli.daemon import linear_pattern_edits as handler
        self.doc.Extension = object()
        registry = Mock()
        entry = NS(document=self.doc, entities=Mock(), linear_pattern_edit_binding=None)
        registry.resolve.return_value = entry
        registry.register_feature.return_value = "f-ab12cd"
        ctx = NS(operation=VERIFY, documents=registry, entry=entry, session_id="session",
                 app=NS(IsSame=lambda a,b:int(a is b)), **CONTEXT)
        axis, seed = object(), object()
        self.data.D1Spacing, self.data.D1Axis = .008, None
        self.state = self.initial
        def release():
            self.state = self.final
        self.data.ReleaseSelectionAccess.side_effect = release
        registry.describe.side_effect = lambda *a, **kw:dict(self.state, active=True, document_id=ctx.document_id)
        with patch("swcli.hosts.windows_entity_references.resolve_verified_reference",return_value=self.pattern), \
             patch.multiple(obs, ready=lambda *a:self.state, _state=lambda *a:(self.during,None,self.doc),
                            _null_dispatch=lambda:None, definition=self.definition,
                            census=lambda *a:(fixture()["tree"],[self.pattern],seed),
                            direction=lambda *a:(axis,False,{},[]),
                            reference_identity=lambda *a:(REFS,fixture()["identity"]),
                            geometry=lambda *a:fixture()["geometry"]):
            result = handler.execute(ctx, dict(references=REFS), lambda *a,**k:a[0])
        self.assertTrue(result["ok"],result)
        self.assertIsNone(entry.linear_pattern_edit_binding)
        entry.entities.retire_scope.assert_called_once()
        self.assertEqual(result["snapshot"]["update_stamp"],14)
        validate_operation_result(VERIFY,result)
