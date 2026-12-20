"""One public sketch selection, one native attempt, and a correlated closed receipt."""

from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli import cli
from swcli.daemon import operations
from swcli.hosts import windows_profile_extrusion as host
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client, ProtocolError
from test_material_profiles_api import SKETCH, OWNER, DOC
from test_sdk import document, envelope
from test_windows_profile_extrusion import Model

OP = "feature.extrude-profile"
CTX = dict(document_id=DOC, expected_update_stamp=12, lease_id="l-1234567890ab")
CALL = dict(**CTX, request_id="boss-123")
FAKE = "sp-" + "0"*32


class Case:
    def __init__(self):
        self.model = m = Model()
        profile, = [p for p in m.groups if len(p["hole_contour_ids"]) == 2]
        self.params = dict(sketch_id=SKETCH, profile_id=profile["profile_id"], depth_mm=5.5, reverse=True)
        self.entry = NS(document_id=DOC, document=m.doc, entities=Mock())
        self.reg = NS(resolve=Mock(return_value=self.entry), resolve_sketch=Mock(return_value=m.profile),
                      describe=Mock(side_effect=self.describe), require_lease=Mock(return_value=CTX),
                      register_feature=Mock(return_value="f-abcdef"))

    def describe(self, entry, **kwargs):
        doc = self.entry.document
        return dict(document(doc.GetUpdateStamp), modified=doc.GetSaveFlag, active=self.model.app.ActiveDoc is doc)

    def run(self, **changes):
        def diagnose(doc, maximum, *, observations):
            observations.append(dict(rolled_back=False))
            return dict(healthy=True, issues=[], issue_count=0, scanned_feature_count=1, truncated=False, limit=maximum)

        def measure(app, doc, geometry, depth, *, reverse, plane):
            area = abs(geometry.signed_area_mm2)
            return dict(solid_body_count=1, volume_mm3=area*depth, area_mm2=2*area+geometry.perimeter_mm*depth,
                        hole_count=2, face_count=6)

        with patch.object(host, "_running_command", return_value={"ui_active": False}), \
                patch.object(host, "_diagnose_features", side_effect=diagnose), \
                patch.object(host, "verify_profile_solid", side_effect=measure):
            answer = operations.execute_operation(self.model.app, OP, dict(self.params, **changes),
                                                  documents=self.reg, session_id=OWNER, **CTX)
        validate_operation_result(OP, answer)
        return answer


class ProfileBoss(unittest.TestCase):
    def test_handle_retirement_and_exact_final_descriptor(self):
        case = Case()
        reply = case.run()
        self.assertTrue(reply["ok"], reply)
        case.model.write.assert_called_once()
        case.entry.entities.retire_scope.assert_called_once()
        case.reg.register_feature.assert_called_once_with(case.entry, case.model.boss)
        self.assertEqual(reply["feature"]["feature_id"], "f-abcdef")
        self.assertEqual(reply["final_update_stamp"], reply["document"]["update_stamp"])
        self.assertGreater(case.reg.require_lease.call_count, 3)

    def test_foreign_profile_or_lease_and_background_doc_do_not_write(self):
        for kind in ("stale", "lease", "background"):
            case = Case()
            if kind == "stale":
                reply = case.run(profile_id=FAKE)
                self.assertEqual(reply["error"]["type"], "ProfileReferenceStale")
            elif kind == "lease":
                case.reg.require_lease.side_effect = [CTX, CTX, None]
                reply = case.run()
            else:
                case.model.app.ActiveDoc = NS()
                reply = case.run()
            self.assertFalse(reply["ok"])
            self.assertFalse(any(reply["mutation"].values()))
            case.model.write.assert_not_called()
            case.entry.entities.retire_scope.assert_not_called()

    def test_finalization_keeps_first_error_and_mutation(self):
        for issue in ("entities", "register", "descriptor", "drift", "native"):
            case = Case()
            if issue == "entities":
                case.entry.entities.retire_scope.side_effect = ValueError(issue)
            elif issue == "register":
                case.reg.register_feature.side_effect = ValueError(issue)
            else:
                def read(entry, **kwargs):
                    if case.model.write.called:
                        if issue == "drift":
                            return document(24)
                        raise ValueError("unreadable")
                    return case.describe(entry)
                case.reg.describe.side_effect = read
                if issue == "native":
                    case.model.write.side_effect = ValueError("first failure")
            reply = case.run()
            self.assertFalse(reply["ok"])
            self.assertTrue(reply["cleanup_errors"])
            self.assertTrue(reply["mutation"]["may_have_changed"])
            self.assertEqual(reply["mutation"]["creation_returned"], issue != "native")
            if issue == "native":
                self.assertEqual(reply["error"]["message"], "first failure")
            case.model.write.assert_called_once()

    def test_exact_context_and_parameters(self):
        params = Case().params
        for key, value in (("document_id", "active"), ("lease_id", "l-wrong"), ("expected_update_stamp", True),
                           ("expected_update_stamp", -1), ("lease_id", None), ("expected_update_stamp", None)):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, params, **dict(CTX, **{key: value}))
        for key, value in (("depth_mm", 0), ("depth_mm", float("nan")), ("depth_mm", 2e-6), ("depth_mm", 1e7),
                           ("reverse", 1), ("merge", False), ("profile_id", "se-"+FAKE[3:]),
                           ("profile_id", FAKE+"\n"), ("sketch_id", SKETCH+"\n"), ("profile_id", None)):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(params, **{key: value}), **CTX)

    def test_false_native_proof_rejected(self):
        result = Case().run()
        for parent, key, value in (
                ("mutation", "attempted", False), ("mutation", "creation_returned", False),
                ("feature", "kind", "cut-extrude"), ("feature", "native_type", "Cut"),
                ("profile", "hole_contour_ids", ["se-"+"0"*32]*2), ("profile", "net_area_mm2", 100.),
                ("definition", "end_condition", 1), ("definition", "reverse_direction", False),
                ("diagnostics", "healthy", False), ("document", "active", False), ("document", "update_stamp", 12),
                ("geometry_verification", "face_count", 7), ("geometry_verification", "area_mm2", 100),
                ("geometry_verification", "volume_mm3", 100), ("geometry_verification", "hole_count", 1),
                (None, "selected_contour_count", 2), (None, "final_update_stamp", 12), (None, "cleanup_errors", ["x"])):
            fake = deepcopy(result)
            (fake if parent is None else fake[parent])[key] = value
            with self.subTest(parent=parent, key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, fake)

    def test_sdk_cli_mcp_match_and_reject_another_request(self):
        env = patch.dict("os.environ", {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        case = Case()
        client, bridge = Client(session_id=OWNER), DaemonBridge(session_id=OWNER)
        args = ["--session", OWNER, "--request-id", CALL["request_id"], "feature", "extrude-profile",
                SKETCH, "--profile-id", case.params["profile_id"], "--depth-mm", "5.5", "--reverse",
                "--document", DOC, "--if-update-stamp", "12", "--lease", CTX["lease_id"], "--json"]
        result = case.run()
        for wrong in (False, True):
            raw = envelope(dict(result, sketch_id="s-000000" if wrong else SKETCH), request_id=CALL["request_id"])
            with patch("swcli.cli.call_daemon", return_value=deepcopy(raw)) as cmd, redirect_stdout(StringIO()) as out:
                self.assertEqual(cli.main(args), int(wrong), out.getvalue())
                if not wrong:
                    self.assertEqual(json.loads(out.getvalue()), dict(result, request_id=CALL["request_id"]))
            with patch("swcli.sdk.client.call_daemon", return_value=deepcopy(raw)) as sdk:
                if wrong:
                    with self.assertRaises(ProtocolError):
                        client.feature.extrude_profile(**case.params, **CALL)
                else:
                    self.assertEqual(client.feature.extrude_profile(**case.params, **CALL).require_result(), result)
            with patch("swcli.mcp.call_daemon", return_value=deepcopy(raw)) as mcp:
                message = bridge.call("execute", dict(operation=OP, parameters=case.params, **CALL))
                self.assertEqual(message["success"], not wrong)
            for sent in (cmd, sdk, mcp):
                sent.assert_called_once()
                self.assertEqual(sent.call_args.args, (OP, case.params))
                for key, value in dict(CALL, session_id=OWNER).items():
                    self.assertEqual(sent.call_args.kwargs[key], value)
