"""Diameter groups must be complete within one resolved material region."""

from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import unittest
from unittest.mock import patch

from swcli import cli
from swcli.linked_diameter import preflight, profile_membership, ProfileReferenceStale
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client, ProtocolError
from test_linked_diameter import A, B, CTX, OP, PARAMS, receipt
from test_material_profiles_api import fixture, inspect
from test_sdk import envelope


P = "sp-" + "f" * 32
ARGS = dict(PARAMS, profile_id=P)
CALL = dict(CTX, request_id="scoped-link")


def scoped():
    return dict(receipt(), profile_id=P, before_update_stamp=12, final_update_stamp=16,
                verified_profile_count=2, other_circle_count=1)


class GroupChecks(unittest.TestCase):
    def setUp(self):
        self.model = fixture()
        self.indexed = {}
        result = inspect(self.model, native_index=self.indexed)
        self.assertTrue(result["ok"], result)
        self.profiles = result["material_profiles"]
        self.region, = [p for p in self.profiles if len(p["hole_contour_ids"]) == 2]
        self.neighbor, = [p for p in self.profiles if p != self.region]
        self.rows = result["segments"]
        circles = sorted([r for r in self.rows if r["geometry"].get("complete_circle")],
                         key=lambda r: r["geometry"]["center_mm"]["x"])
        self.a, self.b, self.third = [r["references"]["segment"] for r in circles]
        self.params = dict(ARGS, segment_ids=[self.b, self.a], from_mm=2., diameter_mm=3.,
                           profile_id=self.region["profile_id"])

    def test_one_group_only_preserving_driver_first(self):
        self.assertEqual(preflight(self.rows, self.params, self.profiles), [[2., 2.], [-2., 2.]])
        legacy = dict(self.params)
        del legacy["profile_id"]
        with self.assertRaisesRegex(ValueError, "incomplete circle"):
            preflight(self.rows, legacy)
        for change in (dict(profile_id=self.neighbor["profile_id"]),
                       dict(segment_ids=[self.b, self.third]), dict(segment_ids=[self.a, self.b, self.third]),
                       dict(diameter_mm=4), dict(from_mm=1.9)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                preflight(self.rows, dict(self.params, **change), self.profiles)
        for invalid in (None, [], inspect(self.model, scope=("other", "d-ab12cd", "s-ab12cd", 12))["material_profiles"]):
            with self.assertRaises(ProfileReferenceStale):
                preflight(self.rows, self.params, invalid)

    def test_check_hole_ownership_by_native_key_across_refresh(self):
        before = profile_membership(self.indexed, self.profiles)
        self.model.document.GetUpdateStamp = 27
        refreshed = {}
        now = inspect(self.model, scope=("test", "d-abc123", "s-abc123", 27), native_index=refreshed)
        profiles = now["material_profiles"]
        self.assertTrue({p["profile_id"] for p in profiles}.isdisjoint(p["profile_id"] for p in self.profiles))
        self.assertEqual(profile_membership(refreshed, profiles[::-1]), before)
        x, y = (p["hole_contour_ids"] for p in profiles)
        x[0], y[0] = y[0], x[0]
        self.assertNotEqual(profile_membership(refreshed, profiles), before)


class ProfileLinkAPI(unittest.TestCase):
    def test_optional_region_and_receipt(self):
        validate_operation_request(OP, ARGS, **CTX)
        for key in (None, A, True, "sp-", P + "\n", P.upper()):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(ARGS, profile_id=key), **CTX)
        validate_operation_result(OP, scoped())
        for change in (dict(before_update_stamp=16), dict(final_update_stamp=19), dict(verified_profile_count=1),
                       dict(other_circle_count=17), dict(document=dict(scoped()["document"], active=False))):
            with self.subTest(change=change), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(scoped(), **change))
        for key in ("profile_id", "before_update_stamp", "verified_profile_count", "other_circle_count"):
            partial = scoped()
            del partial[key]
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, partial)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(scoped(), ok=False,
                error=dict(type="ProfileReferenceStale", message="after write")))

    def test_transport_must_not_accept_an_unscoped_or_wrong_group_success(self):
        client, bridge = Client(session_id="test"), DaemonBridge(session_id="test")
        argv = ["--session", "test", "--request-id", CALL["request_id"], "sketch", "link-diameter",
                PARAMS["sketch_id"], "--profile-id", P, "--mode", "create", "--segment-ids", json.dumps([A, B]),
                "--from-mm", "3", "--diameter-mm", "4", "--document", CTX["document_id"],
                "--if-update-stamp", "12", "--lease", CTX["lease_id"], "--json"]
        for good, result in ((True, scoped()), (False, receipt()),
                             (False, dict(scoped(), segment_ids=[B, A])),
                             (False, dict(scoped(), profile_id="sp-" + "0"*32)),
                             (False, dict(scoped(), before_update_stamp=9))):
            raw = envelope(result, request_id=CALL["request_id"])
            with patch("swcli.sdk.client.call_daemon", return_value=deepcopy(raw)) as sdk:
                if good:
                    self.assertEqual(client.sketch.link_diameter(**ARGS, **CALL).require_result(), result)
                else:
                    with self.assertRaises(ProtocolError):
                        client.sketch.link_diameter(**ARGS, **CALL)
            with patch("swcli.mcp.call_daemon", return_value=deepcopy(raw)) as mcp:
                reply = bridge.call("execute", dict(operation=OP, parameters=ARGS, **CALL))
                self.assertIs(reply["success"], good)
                if not good:
                    self.assertTrue(reply["outcome_unknown"])
            with patch("swcli.cli.call_daemon", return_value=deepcopy(raw)) as cmd, redirect_stdout(StringIO()) as out:
                self.assertEqual(cli.main(argv), int(not good))
                self.assertEqual(json.loads(out.getvalue()).get("outcome_unknown", False), not good)
            for transport in (sdk, mcp, cmd):
                transport.assert_called_once()
                self.assertEqual(transport.call_args.args, (OP, ARGS))
