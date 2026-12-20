"""Exercise CLI argument binding and the diameter verification transport adapters."""

from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import MagicMock, Mock, patch

from swcli.cli import _typed_operation, build_parser

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_profile_diameter_transports as case


def params(mode="create"):
    return dict(sketch_id="s-abc234", profile_id="sp-" + "a"*32,
                segment_ids=["se-" + c*32 for c in "bc"], mode=mode,
                from_mm=3 if mode == "create" else 4, diameter_mm=4 if mode == "create" else 5)


def result(parameters, context, error=None):
    stamp = context["expected_update_stamp"]
    value = dict(parameters, action=case.OPERATION, ok=error is None, session_id="fixture",
                 before_update_stamp=stamp, attempted=error is None, may_have_changed=error is None,
                 setter_attempted=error is None, added_pairs=int(error is None and parameters["mode"] == "create"),
                 cleanup_errors=[], document=dict(title="Part1", path="", type=1, modified=True,
                    document_id=context["document_id"], active=True, update_stamp=stamp if error else stamp+2))
    if error:
        value["error"] = dict(type=error, message="refused")
    else:
        value.update(native_name="D1", configuration="Default", rebuilt=True, centers_mm=[[4, 5], [16, 8]],
                     diameters_mm=[parameters["diameter_mm"]]*2, final_update_stamp=stamp+2,
                     verified_profile_count=2, other_circle_count=1)
    return value


class ProfileDiameterTransportTests(unittest.TestCase):
    def setUp(self):
        self.context = dict(document_id="d-abc234", expected_update_stamp=140, lease_id="l-abc234abc234")
        self.client = SimpleNamespace(endpoint="127.0.0.1:1234", session_id="fixture", sketch=Mock())
        self.events = []

    def test_cli_arguments_round_trip_and_expected_refusal_exit(self):
        values = params()
        argv = case.arguments(values, self.context)
        self.assertEqual(_typed_operation(build_parser().parse_args(argv)), (
            case.OPERATION, values, True, self.context["document_id"],
            self.context["expected_update_stamp"], self.context["lease_id"]))

        def invoke(endpoint, session, arguments, request_id, event):
            self.assertEqual((endpoint, session, arguments), (self.client.endpoint, self.client.session_id, argv))
            event.update(pid=12, exit_code=1)
            return dict(result(values, self.context, "ValueError"), request_id=request_id)

        with patch.object(case, "invoke_cli", side_effect=invoke):
            response = case._invoke(self.client, case._REQUESTS[0], values, self.context,
                                    lambda **event: self.events.append(event))
        self.assertFalse(response.success)
        self.assertEqual(response.error.code, "ValueError")
        intent, completed = self.events
        self.assertEqual(intent["request"]["request_id"], completed["response"]["request_id"])
        self.assertEqual(completed["event"]["exit_code"], 1)

    def test_mcp_refusal_has_native_result_and_natural_process_exit(self):
        values = params("set")
        stream = MagicMock()
        stream.__enter__.return_value = stream

        def respond(method, arguments, identity):
            if identity == 1:
                self.assertEqual(method, "initialize")
                return {"serverInfo": {"name": "swcli"}}
            request = arguments["arguments"]
            self.assertEqual(request["parameters"], values)
            self.assertEqual(request["document_id"], self.context["document_id"])
            self.assertEqual(request["session_id"], self.client.session_id)
            reply = dict(api_version="swcli/v1", request_id=request["request_id"], success=False,
                         duration_ms=1, result=result(values, self.context, "ProfileReferenceStale"),
                         error=dict(code="ProfileReferenceStale", message="stale"))
            return dict(isError=True, structuredContent=reply)

        stream.request.side_effect = respond

        def launch(endpoint, session, event):
            self.assertEqual((endpoint, session), (self.client.endpoint, self.client.session_id))
            stream.__exit__.side_effect = lambda *args: event.update(pid=34, exit_code=0)
            return stream

        with patch.object(case, "Stdio", side_effect=launch):
            response = case._invoke(self.client, case._REQUESTS[4], values, self.context,
                                    lambda **event: self.events.append(event))
        self.assertFalse(response.success)
        stream.send.assert_called_once_with(dict(jsonrpc="2.0", method="notifications/initialized"))
        self.assertEqual(self.events[-1]["event"]["exit_code"], 0)

    def test_bad_exit_or_request_correlation_stops_before_response_is_reused(self):
        for code, matched in ((0, True), (1, False)):
            with self.subTest(code=code, matched=matched):
                def invoke(endpoint, session, argv, request_id, event):
                    event.update(pid=56, exit_code=code)
                    return dict(result(params(), self.context, "ValueError"),
                                request_id=request_id if matched else "foreign")

                with patch.object(case, "invoke_cli", side_effect=invoke) as called, self.assertRaises(ValueError):
                    case._invoke(self.client, case._REQUESTS[0], params(), self.context, None)
                called.assert_called_once()
        self.client.sketch.link_diameter.assert_not_called()

    def test_writer_uses_fixed_plan_and_reader_never_opens_a_child(self):
        previous = dict(sha256="writer")

        def fixture(client, path, expected_sha, record, *, previous=None):
            if previous:
                self.assertIs(client, self.client)
                return "reader"
            for mode in ("create", "create", "create", "create", "set", "set"):
                client.sketch.link_diameter(**params(mode), **self.context)
            return "writer"

        with patch.object(case, "run_sdk_stage", side_effect=fixture), patch.object(case, "_invoke") as sent:
            self.assertEqual(case.run_stage(self.client, "writer path"), "writer")
            self.assertEqual([call.args[1] for call in sent.call_args_list], list(case._REQUESTS))
            self.assertEqual(case.run_stage(self.client, "reader path", previous=previous), "reader")
        self.assertEqual(sent.call_count, 6)
        self.client.sketch.link_diameter.assert_not_called()
