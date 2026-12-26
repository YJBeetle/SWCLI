"""Offline, same-request-ID substitution at public metadata write boundaries."""

from contextlib import redirect_stdout
import io
import json
import unittest
from unittest.mock import patch

from swcli.cli import main
from swcli.mcp import DaemonBridge
from swcli.sdk import Client, ProtocolError
import test_document_unit_profile
import test_document_units
from test_sdk import document, envelope
from test_sdk_batch_references import row


class MetadataReplies(unittest.TestCase):
    def sdk(self, result, params, *, invalid=False, selector="d-ab12cd"):
        raw = envelope(result)
        client = Client(endpoint="127.0.0.1:9", session_id="writer")

        def execute():
            return client.execute(result["action"], params, document_id=selector, request_id="request",
                                  lease_id="l-ab12cd34ef56", expected_update_stamp=7).require_result()

        with patch("swcli.sdk.client.call_daemon", return_value=raw) as send:
            if invalid:
                with self.assertRaises(ProtocolError) as caught:
                    execute()
                self.assertEqual(caught.exception.raw, raw)
            else:
                self.assertEqual(execute(), result)
            send.assert_called_once()

    @staticmethod
    def changed(action, **fields):
        return dict(ok=True, action="document." + action, session_id="writer",
                    document=dict(document(8), modified=True), changed=True,
                    mutation=dict(attempted=True, may_have_changed=True), **fields)

    def test_property_set_context_and_scope(self):
        params = dict(name="A", value="new", expected_value="old", configuration="Default")
        result = self.changed("property-set", name="A", scope="configuration", configuration="Default",
                              before=row("A", "old", "old"), property=row("A", "new", "new"))
        self.sdk(result, params)
        for changes in (
            dict(session_id="other"), dict(document=dict(result["document"], document_id="d-cdefab")),
            dict(document=dict(result["document"], type=3)), dict(configuration="Other"), dict(name="B"), dict(before=row("B", "old", "old")),
            dict(property=row("A", "other", "new")), dict(before=row("A", "other", "old")),
            dict(property=dict(result["property"], type="integer")), dict(document=document(8)),
            dict(changed=False),
        ):
            with self.subTest(changes=changes):
                self.sdk(dict(result, **changes), params, invalid=True)
        wrong_scope = dict(result, scope="document")
        del wrong_scope["configuration"]
        self.sdk(wrong_scope, params, invalid=True)
        inactive = dict(result, document=dict(result["document"], active=False, current=True))
        self.sdk(inactive, params, selector=None)
        self.sdk(inactive, params, selector="active", invalid=True)

    def test_add_type_and_delete_prevalue(self):
        added = self.changed("property-add", name="A", scope="document", before=None, property=row("A", "1", "1"))
        self.sdk(added, dict(name="A", value="1"))
        self.sdk(added, dict(name="A", value="1", type="integer"), invalid=True)
        deleted = dict(added, action="document.property-delete", before=added["property"], property=None)
        self.sdk(deleted, dict(name="A", expected_value="1"))
        self.sdk(deleted, dict(name="A", expected_value="2"), invalid=True)

    def test_summary_comment(self):
        result = self.changed("summary-set", field="comment", before_value="old\n", value="new\n")
        params = dict(field="comment", expected_value="old\r\n", value="new\r\n")
        self.sdk(result, params)
        self.sdk(dict(result, field="title"), params, invalid=True)
        self.sdk(dict(result, value="other"), params, invalid=True)

    def test_partial_failure_preserves_error_and_actual_prevalue(self):
        result = dict(ok=False, action="document.property-set", session_id="writer",
                      document=document(8), scope="document", name="A", before=row("A", "old", "old"),
                      error=dict(type="NativeFailure", message="after Set2"),
                      mutation=dict(attempted=True, may_have_changed=True))
        raw = envelope(success=False, error=dict(code="NativeFailure", message="after Set2"))
        raw["result"] = result
        client = Client(endpoint="127.0.0.1:9", session_id="writer")
        with patch("swcli.sdk.client.call_daemon", return_value=raw) as send:
            reply = client.execute(result["action"], dict(name="A", value="new"), document_id="d-ab12cd",
                                   request_id="request", lease_id="l-ab12cd34ef56", expected_update_stamp=7)
        self.assertEqual(reply.raw, raw)
        send.assert_called_once()

    def test_profile_noop(self):
        fixture = test_document_unit_profile.UnitProfileTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        params = dict(field="linear.unit", value="mm", expected_snapshot=fixture.expected)
        result = fixture.operation("document.unit-profile-set", params, lease_id=fixture.lease["lease_id"],
                                   expected_update_stamp=7)
        selector = fixture.entry.document_id
        self.sdk(result, params, selector=selector)
        self.sdk(result, dict(params, value="inch"), selector=selector, invalid=True)
        fixture.raw["angular.precision"] = 4
        self.sdk(result, dict(params, expected_snapshot=fixture.snap()), selector=selector, invalid=True)
        self.sdk(dict(result, document=dict(result["document"], update_stamp=8)), params,
                 selector=selector, invalid=True)

    def test_units_preserve_omitted_and_native_fields(self):
        fixture = test_document_units.DocumentUnitsTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        params = dict(length_unit="inch")
        result = fixture.operation("document.units-set", params)
        selector = fixture.entry.document_id
        self.sdk(result, params, selector=selector)
        self.sdk(result, dict(params, expected_decimal_places=5), selector=selector, invalid=True)
        for updates in (dict(fraction_value=0), dict(significant_digits=4)):
            units = result["units"]
            wrong = dict(units, native_units=dict(units["native_units"], **updates))
            if "significant_digits" in updates:
                wrong["decimal_places"] = 4
            self.sdk(dict(result, units=wrong), params, selector=selector, invalid=True)

        def send(operation, parameters, **kwargs):
            return envelope(dict(result, session_id="other"), request_id=kwargs["request_id"])

        with patch("swcli.cli.call_daemon", side_effect=send), redirect_stdout(io.StringIO()) as out:
            rc = main(["--session", "writer", "document", "units-set", "--document", selector,
                       "--length-unit", "inch", "--json"])
        self.assertEqual(rc, 1)
        self.assertTrue(json.loads(out.getvalue())["outcome_unknown"])
        with patch("swcli.mcp.call_daemon", side_effect=send):
            reply = DaemonBridge(endpoint="127.0.0.1:9", session_id="writer").call(
                "execute", dict(operation="document.units-set", parameters=params, document_id=selector))
        self.assertFalse(reply["success"])
        self.assertTrue(reply["outcome_unknown"])
