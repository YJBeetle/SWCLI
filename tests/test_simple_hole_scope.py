"""Explicit selection rollback is not a passive inspect or a second creation."""
import copy
import unittest
from unittest.mock import Mock, patch

from swcli.daemon import operations
from swcli.daemon.documents import DocumentEntry, DocumentRegistry
from swcli.hosts import windows_simple_holes as native
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.simple_hole import VERIFY, INSPECT
from simple_hole_fakes import Fixture, CTX


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.f = f = Fixture(True)
        self.doc = doc = f.document
        self.data = data = f.definition
        doc.IsOpenedReadOnly, doc.GetSaveFlag, doc.GetPathName = True, False, "fixture.SLDPRT"
        data.AutoSelect = False
        data.GetFeatureScopeBodiesCount = -1

        def access(target, component):
            self.assertIs(target, doc)
            self.assertIsNone(component)
            doc.GetUpdateStamp += 1
            data.GetFeatureScopeBodiesCount = 1
            return True

        def release():
            doc.GetUpdateStamp += 1
            data.GetFeatureScopeBodiesCount = -1

        data.AccessSelections = Mock(side_effect=access)
        data.ReleaseSelectionAccess = Mock(spec=release, side_effect=release)
        self.registry = registry = Mock(spec=DocumentRegistry)
        self.entry = entry = DocumentEntry(CTX["document_id"], doc)
        entry.entities = Mock()
        registry.resolve.return_value = entry
        registry.describe.side_effect = lambda *a, **kw: f.public({})["document"]
        registry.register_feature.return_value = "f-123abc"

    def run_scope(self):
        with self.f.patches(), patch.object(native, "_null_dispatch", return_value=None):
            result = operations.execute_operation(self.f.app, VERIFY, {}, documents=self.registry,
                                                  session_id="agent", **CTX)
        self.assertEqual(self.f.calls, [])
        return result

    def test_explicit_access_only(self):
        with self.f.patches():
            passive, _ = self.f.inspect()
        self.assertFalse(passive["ok"])
        self.data.AccessSelections.assert_not_called()
        result = self.run_scope()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["update_stamp"], 2)
        self.assertFalse(result["observation_unchanged"])
        self.assertFalse(result["mutation"]["creation_returned"])
        self.data.AccessSelections.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.entry.entities.retire_scope.assert_called_once()
        validate_operation_result(VERIFY, result)
        for key in ("released", "count", "identity_verified", "stamp_after"):
            bad = copy.deepcopy(result)
            bad["native_evidence"]["scope_access"][key] = 0
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(VERIFY, bad)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(INSPECT, dict(result, action=INSPECT))

    def test_lost_lease_after_release_retires_entities(self):
        self.registry.require_lease.side_effect = lambda *a, **kw: None if self.doc.GetUpdateStamp else {"valid":True}
        result = self.run_scope()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.entry.entities.retire_scope.assert_called_once()

    def test_sdk_and_mcp_preserve_context_and_final_stamp(self):
        from swcli.mcp import DaemonBridge
        from swcli.sdk import Client
        answer = dict(api_version="swcli/v1", request_id="v1", success=True, duration_ms=1, result=self.run_scope())
        with patch("swcli.sdk.client.call_daemon", return_value=answer) as sdk:
            response = Client(session_id="test").feature.simple_hole_verify_scope(request_id="v1", **CTX)
            self.assertEqual(response.result["update_stamp"], 2)
        with patch("swcli.mcp.call_daemon", return_value=answer) as mcp:
            args = dict(operation=VERIFY, parameters={}, request_id="v1", **CTX)
            self.assertEqual(DaemonBridge(session_id="test").call("execute", args), answer)
        for call in (sdk, mcp):
            call.assert_called_once()
            self.assertEqual(call.call_args.args, (VERIFY, {}))
            for key, value in CTX.items():
                self.assertEqual(call.call_args.kwargs[key], value)

    def test_invalid_context(self):
        for key in CTX:
            with self.assertRaises(ValueError):
                validate_operation_request(VERIFY, {}, **{k:v for k,v in CTX.items() if k != key})
        with self.assertRaises(ValueError):
            validate_operation_request(VERIFY, {"feature_id":"f-123abc"}, **CTX)

    def test_never_enter_for_dirty_writable_or_unsaved(self):
        for name, value in (("IsOpenedReadOnly", False), ("GetSaveFlag", True), ("GetPathName", "")):
            with self.subTest(name=name), patch.object(self.doc, name, value):
                self.assertFalse(self.run_scope()["ok"])
                self.data.AccessSelections.assert_not_called()

    def test_wrong_body_releases_and_retires(self):
        self.data.FeatureScopeBodies = [object()]
        result = self.run_scope()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.entry.entities.retire_scope.assert_called_once()

    def test_failed_release_is_not_retried(self):
        self.data.ReleaseSelectionAccess.side_effect = RuntimeError("release failed")
        result = self.run_scope()
        self.assertFalse(result["ok"])
        self.assertEqual(result["cleanup_errors"][0]["stage"], "scope-release")
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.entry.entities.retire_scope.assert_called_once()
