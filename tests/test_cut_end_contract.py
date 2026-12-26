"""Portable wire and transport coverage for through-cut end editing."""
import base64
import inspect
import json
import math
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator

from swcli import PROTOCOL_VERSION
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, operation_result_schema, validate_operation_result
from swcli.sdk import Client, ProtocolError


EDIT = "feature.set-cut-end"
VERIFY = "feature.verify-cut-end"
CONTEXT = dict(document_id="d-ab12cd", expected_update_stamp=120, lease_id="l-ab12cd34ef56")
IDS = dict(feature_id="f-ab12cd", face_id="e-ab12cd")
REFS = dict(cut="Y3V0", face="ZmFjZQ==")


def parameters(name, offset=2):
    if name == EDIT:
        return dict(IDS, offset_mm=offset)
    return dict(IDS, expected_offset_mm=offset, references=REFS.copy())


def geometry(offset):
    depth = 10 - offset
    return dict(width_mm=40, height_mm=30, thickness_mm=10, radius_mm=3, center_mm=[7, -4],
                depth_mm=depth, volume_mm3=12000 - 9 * math.pi * depth,
                surface_area_mm2=3800 + 6 * math.pi * depth - (0 if offset else 18 * math.pi),
                face_count=8 if offset else 7)


def success(name, offset=2):
    write = name == EDIT
    row = dict(IDS, action=name, ok=True, offset_mm=offset, references=REFS.copy(),
               end_condition="offset-from-face", native_end_condition=5, reference_type=3,
               geometry=geometry(offset), initial_update_stamp=120, final_update_stamp=124,
               session_id="cut-test", identity_verified=True, selection_released=True,
               document=dict(document_id=CONTEXT["document_id"], active=True, title="Plate",
                             path=r"C:\fixture\Plate.SLDPRT", type=1, modified=write, update_stamp=124),
               mutation=dict(selection_access_attempted=True, setter_attempted=write,
                             commit_attempted=write, committed=write, may_have_changed=True),
               cleanup_errors=[])
    if not write:
        row["document"]["update_stamp"] = row["final_update_stamp"] = 122
    if write:
        row.update(before_geometry=geometry(0), rebuilt=True, previous_end_condition="through-all")
    return row


def wire(row):
    return dict(api_version=PROTOCOL_VERSION, request_id="cut-request", duration_ms=1, success=True, result=row)


class CutEndContractTests(unittest.TestCase):
    def test_schema_round_trip_and_required_fields(self):
        for name in (EDIT, VERIFY):
            request = Draft202012Validator(OPERATION_CATALOG[name].parameters)
            receipt = Draft202012Validator(operation_result_schema(name))
            for offset in (0, 2, 1.25):
                params = json.loads(json.dumps(parameters(name, offset)))
                request.validate(params)
                validate_operation_request(name, params, **CONTEXT)
                row = json.loads(json.dumps(success(name, offset)))
                receipt.validate(row)
                validate_operation_result(name, row)
            for validator, obj in ((request, params), (receipt, row)):
                for key in obj:
                    with self.subTest(name=name, missing=key):
                        self.assertFalse(validator.is_valid({k: v for k, v in obj.items() if k != key}))

    def test_context_targets_and_offsets(self):
        for name, field in ((EDIT, "offset_mm"), (VERIFY, "expected_offset_mm")):
            params = parameters(name)
            for key, bad in (("document_id", "active"), ("expected_update_stamp", True),
                             ("expected_update_stamp", -1), ("lease_id", "l-bad")):
                for value in (None, bad):
                    with self.subTest(name=name, key=key, value=value), self.assertRaises(ValueError):
                        validate_operation_request(name, params, **dict(CONTEXT, **{key: value}))
            for override in (dict(feature_id="Cut1"), dict(face_id="e-ab12cd\n"), dict(save=True),
                             *[{field: value} for value in (-1, 1e-6, 1e-5, True, math.inf, math.nan)]):
                with self.subTest(name=name, override=override), self.assertRaises(ValueError):
                    validate_operation_request(name, dict(params, **override), **CONTEXT)

    def test_invalid_original_references(self):
        too_long = base64.b64encode(b"x" * 65537).decode("ascii")
        for refs in ({"cut": "Y3V0"}, dict(REFS, extra="AAAA"), dict(REFS, cut="****"),
                     dict(REFS, face="Zh=="), dict(REFS, face=REFS["cut"]), dict(REFS, cut=too_long)):
            with self.assertRaises(ValueError):
                validate_operation_request(VERIFY, dict(parameters(VERIFY), references=refs), **CONTEXT)
            for name in (EDIT, VERIFY):
                with self.assertRaises(OperationResultInvalid):
                    validate_operation_result(name, dict(success(name), references=refs))

    def test_update_stamp_matches_native_access_sequence(self):
        for name, stamps in ((EDIT, (121, 122, 123, 124.0)), (VERIFY, (121, 122.0, 123, 124))):
            for stamp in stamps:
                row = success(name)
                row["document"]["update_stamp"] = row["final_update_stamp"] = stamp
                with self.subTest(stamp=stamp, name=name), self.assertRaises(OperationResultInvalid):
                    validate_operation_result(name, row)

    def test_forged_success(self):
        for name in (EDIT, VERIFY):
            for key, value in (("identity_verified", False), ("selection_released", False),
                               ("initial_update_stamp", 124), ("final_update_stamp", 125),
                               ("native_end_condition", 1), ("reference_type", 2), ("offset_mm", 0),
                               ("document.active", False), ("document.modified", name == VERIFY),
                               ("document.path", ""), ("document.type", 2), ("session_id", ""),
                               ("mutation.selection_access_attempted", False), ("mutation.may_have_changed", False),
                               ("geometry.depth_mm", 7), ("geometry.volume_mm3", 12000),
                               ("geometry.surface_area_mm2", 3800), ("geometry.center_mm", [17, 0]),
                               ("geometry.face_count", 7), ("geometry.radius_mm", math.nan),
                               ("cleanup_errors", [dict(stage="release", error="failed")])):
                row = success(name)
                parent, _, leaf = key.rpartition(".")
                (row[parent] if parent else row)[leaf] = value
                with self.subTest(name=name, key=key), self.assertRaises(OperationResultInvalid):
                    validate_operation_result(name, row)

    def test_edit_requires_original_profile_and_completed_commit(self):
        for key in ("setter_attempted", "commit_attempted", "committed"):
            row = success(EDIT)
            row["mutation"][key] = False
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(EDIT, row)
        for override in (dict(rebuilt=False), dict(before_geometry=geometry(2)),
                         dict(before_geometry=dict(geometry(0), center_mm=[6, -4]))):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(EDIT, dict(success(EDIT), **override))

    def test_failures_preserve_mutation_without_references(self):
        for name in (EDIT, VERIFY):
            row = dict(ok=False, action=name, error=dict(type="CutFailed", message="lost identity"),
                       mutation=success(name)["mutation"], cleanup_errors=[])
            validate_operation_result(name, row)
            for override in (dict(references=REFS), dict(mutation=dict(row["mutation"], may_have_changed=False)),
                             dict(mutation=dict(row["mutation"], commit_attempted=False, committed=True))):
                with self.assertRaises(OperationResultInvalid):
                    validate_operation_result(name, dict(row, **override))
            if name == VERIFY:
                row["mutation"]["setter_attempted"] = True
                with self.assertRaises(OperationResultInvalid):
                    validate_operation_result(name, row)

    def test_sdk_signature_and_mcp_forwarding(self):
        client = Client(session_id="cut-test")
        bridge = DaemonBridge(session_id="cut-test")
        for name, method in ((EDIT, client.feature.set_cut_end), (VERIFY, client.feature.verify_cut_end)):
            params = parameters(name)
            signature = inspect.signature(method)
            self.assertEqual(set(signature.parameters), {*params, *CONTEXT, "request_id", "end_condition",
                                                         "references", "expected_offset_mm"})
            for key in (*params, *CONTEXT):
                self.assertIs(signature.parameters[key].kind, inspect.Parameter.KEYWORD_ONLY)
                self.assertIs(signature.parameters[key].default, inspect.Parameter.empty)
            reply = wire(success(name))
            with patch("swcli.sdk.client.call_daemon", return_value=reply) as sdk:
                self.assertEqual(method(**params, **CONTEXT, request_id="cut-request").require_result(), reply["result"])
            with patch("swcli.mcp.call_daemon", return_value=reply) as mcp:
                args = dict(operation=name, parameters=params, request_id="cut-request", **CONTEXT)
                self.assertEqual(bridge.call("execute", args), reply)
            for transport in (sdk, mcp):
                transport.assert_called_once()
                self.assertEqual(transport.call_args.args, (name, params))
                for key, value in dict(CONTEXT, session_id="cut-test", request_id="cut-request").items():
                    self.assertEqual(transport.call_args.kwargs[key], value)
            reply["result"]["identity_verified"] = False
            with patch("swcli.sdk.client.call_daemon", return_value=reply), self.assertRaises(ProtocolError):
                method(**params, **CONTEXT, request_id="cut-request")

    def test_bind_reply_to_caller_and_both_original_targets(self):
        client = Client(session_id="cut-test")
        for key, value in (("feature_id", "f-zyxwvu"), ("face_id", "e-zyxwvu"), ("session_id", "other"),
                           ("initial_update_stamp", 119), ("references", dict(REFS, face="bmV3")),
                           ("document", dict(success(VERIFY)["document"], document_id="d-xyz234"))):
            row = success(VERIFY)
            row[key] = value
            with self.subTest(key=key), patch("swcli.sdk.client.call_daemon", return_value=wire(row)):
                with self.assertRaises(ProtocolError):
                    client.feature.verify_cut_end(**parameters(VERIFY), **CONTEXT, request_id="cut-request")


class CutEndModesTests(unittest.TestCase):
    def test_modes_forwarded_and_bound_to_reply(self):
        for action in (EDIT, VERIFY):
            params = dict(parameters(action, 0), end_condition="up-to-face")
            row = dict(success(action, 0), end_condition="up-to-face", native_end_condition=4)
            self.check_transport(action, params, row)
            self.reject_reply(action, params, success(action, 0))
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(action, dict(row, native_end_condition=5))
        params = dict(parameters(EDIT), expected_offset_mm=1.25, references=REFS)
        row = dict(success(EDIT), previous_offset_mm=1.25,
                   previous_end_condition="offset-from-face", before_geometry=geometry(1.25))
        self.check_transport(EDIT, params, row)
        self.reject_reply(EDIT, params, success(EDIT))
        self.reject_reply(EDIT, params, dict(row, previous_offset_mm=1, before_geometry=geometry(1)))
        self.reject_reply(EDIT, params, dict(row, references=dict(REFS, face="bmV3")))
        self.reject_reply(EDIT, parameters(EDIT), row)
        for bad in (dict(previous_end_condition="through-all"), dict(before_geometry=geometry(0)),
                    dict(previous_offset_mm=2, before_geometry=geometry(2))):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(EDIT, dict(row, **bad))

    def check_transport(self, action, params, row):
        client = Client(session_id="cut-test")
        method = client.feature.set_cut_end if action == EDIT else client.feature.verify_cut_end
        with patch("swcli.sdk.client.call_daemon", return_value=wire(row)) as sdk:
            self.assertEqual(method(**params, **CONTEXT, request_id="cut-request").require_result(), row)
        with patch("swcli.mcp.call_daemon", return_value=wire(row)) as mcp:
            args = dict(operation=action, parameters=params, request_id="cut-request", **CONTEXT)
            self.assertEqual(DaemonBridge(session_id="cut-test").call("execute", args), wire(row))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (action, params))

    def reject_reply(self, action, params, row):
        client = Client(session_id="cut-test")
        method = client.feature.set_cut_end if action == EDIT else client.feature.verify_cut_end
        with patch("swcli.sdk.client.call_daemon", return_value=wire(row)), self.assertRaises(ProtocolError):
            method(**params, **CONTEXT, request_id="cut-request")

    def test_invalid_pairs(self):
        for action in (EDIT, VERIFY):
            bad = dict(parameters(action), end_condition="up-to-face")
            self.assertFalse(Draft202012Validator(OPERATION_CATALOG[action].parameters).is_valid(bad))
            with self.assertRaises(ValueError):
                validate_operation_request(action, bad, **CONTEXT)
        for change in (dict(references=REFS), dict(expected_offset_mm=1),
                       dict(references=REFS, expected_offset_mm=2.000001),
                       dict(references=REFS, expected_offset_mm=1, offset_mm=0, end_condition="up-to-face")):
            with self.assertRaises(ValueError):
                validate_operation_request(EDIT, dict(parameters(EDIT), **change), **CONTEXT)
