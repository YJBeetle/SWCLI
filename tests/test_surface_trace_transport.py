"""Sampled face trace transport and request/reply binding."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch

from swcli import cli, face_trace, mcp, PROTOCOL_VERSION
from swcli.operation_schemas import validate_operation_request
from swcli.sdk import Client, ProtocolError
from test_face_trace_routes import CTX, OP, PARAMS, ARGS


class SurfaceTraceTransport(unittest.TestCase):
    def test_curvature_remote_error_is_preserved(self):
        params = dict(PARAMS, bridge_mm=[0, 15, 5], require_double_curvature=True)
        envelope = dict(api_version=PROTOCOL_VERSION, request_id="once", duration_ms=1, success=False,
                        error=dict(code="SurfaceCurvatureUnavailable", message="native curvature unavailable"))
        argv = ["--request-id", "once", "--session", "trace", *ARGS, "--bridge-mm", "0", "15", "5",
                "--require-double-curvature"]
        out = StringIO()
        with patch("swcli.cli.call_daemon", return_value=envelope) as c, \
             patch("swcli.mcp.call_daemon", return_value=envelope) as m, \
             patch("swcli.sdk.client.call_daemon", return_value=envelope) as s:
            with redirect_stdout(out):
                self.assertEqual(cli.main(argv), 1)
            self.assertEqual(json.loads(out.getvalue())["error"]["type"], envelope["error"]["code"])
            self.assertEqual(mcp.DaemonBridge(session_id="trace").call(
                "execute", dict(operation=OP, parameters=params, request_id="once", **CTX)), envelope)
            self.assertEqual(Client(session_id="trace").entity.face_trace(
                request_id="once", **CTX, **params).raw, envelope)
            for wire in (c, m, s):
                wire.assert_called_once()
                self.assertEqual(wire.call_args.args, (OP, params))

    def test_curvature_forwarding_and_reply_mode_binding(self):
        bridge = [0, 15, 5]
        params = dict(PARAMS, bridge_mm=bridge, require_double_curvature=True)
        plain = dict(normals=[[0, 1, 0], [0, 1, 0]], areas_mm2=[400], bridge_distance_mm=0)
        curved = dict(plain, native_surface_types=[4006, 4006], principal_curvatures_per_mm=[[0.01, 0.02], [-0.03, -0.01]])
        state = dict(configuration="Default", update_stamp=0, modified=False, editing=False, foreground_present=True)
        doc = dict(document_id=CTX["document_id"], path=r"C:\p.sldprt", title="p.sldprt", type=1,
                   modified=False, update_stamp=0)
        incomplete = dict(plain, principal_curvatures_per_mm=curved["principal_curvatures_per_mm"])
        conflicting = dict(curved, native_surface_types=[4005, 4006])
        for requested, evidence in ((True, curved), (True, plain), (False, curved),
                                    (True, incomplete), (True, conflicting)):
            request_params = params if requested else dict(PARAMS, bridge_mm=bridge)
            token = face_trace.encode(dict(path=r"c:\p.sldprt", configuration="Default", stamp=0, body="Yg",
                                           faces=["YQ"], witness_mm=PARAMS["witness_mm"], indices=[0, 0],
                                           bridge_mm=bridge, surface_evidence=evidence))
            value = dict(action=OP, ok=True, document=doc, session_id="trace", reference=token,
                         observation=dict(before=state, after=state, unchanged=True), face_indices=[0, 0],
                         native_status=[], native_matches=[], relation="capture", surface_evidence=evidence)
            envelope = dict(api_version=PROTOCOL_VERSION, request_id="once", duration_ms=1, success=True, result=value)
            argv = ["--request-id", "once", "--session", "trace", *ARGS, "--bridge-mm", *map(str, bridge)]
            if requested:
                argv.append("--require-double-curvature")
            out = StringIO()
            with self.subTest(requested=requested, evidence=evidence), \
                 patch("swcli.cli.call_daemon", return_value=envelope) as c, \
                 patch("swcli.mcp.call_daemon", return_value=envelope) as m, \
                 patch("swcli.sdk.client.call_daemon", return_value=envelope) as s:
                with redirect_stdout(out):
                    code = cli.main(argv)
                payload = json.loads(out.getvalue())
                result = mcp.DaemonBridge(session_id="trace").call(
                    "execute", dict(operation=OP, parameters=request_params, request_id="once", **CTX))
                sdk = Client(session_id="trace")
                if requested == (evidence is curved):
                    self.assertEqual(code, 0)
                    self.assertEqual(result, envelope)
                    self.assertEqual(sdk.entity.face_trace(request_id="once", **CTX, **request_params).raw, envelope)
                else:
                    self.assertEqual(code, 1)
                    self.assertTrue(payload["outcome_unknown"] and result["outcome_unknown"])
                    with self.assertRaises(ProtocolError):
                        sdk.entity.face_trace(request_id="once", **CTX, **request_params)
                for wire in (c, m, s):
                    wire.assert_called_once()
                    self.assertEqual(wire.call_args.args, (OP, request_params))

    def test_bridge_forwarding_and_reply_binding(self):
        params = dict(PARAMS, bridge_mm=[0, 15, 5])
        evidence = dict(normals=[[0, 1, 0], [0, 1, 0]], areas_mm2=[400], bridge_distance_mm=0)
        token = face_trace.encode(dict(path=r"c:\p.sldprt", configuration="Default", stamp=0, body="Yg",
                                       faces=["YQ"], witness_mm=params["witness_mm"], indices=[0, 0],
                                       bridge_mm=params["bridge_mm"], surface_evidence=evidence))
        state = dict(configuration="Default", update_stamp=0, modified=False, editing=False, foreground_present=True)
        doc = dict(document_id=CTX["document_id"], path=r"C:\p.sldprt", title="p.sldprt", type=1,
                   modified=False, update_stamp=0)
        value = dict(action=OP, ok=True, document=doc, session_id="trace", reference=token,
                     observation=dict(before=state, after=state, unchanged=True), face_indices=[0, 0],
                     native_status=[], native_matches=[], relation="capture", surface_evidence=evidence)
        envelope = dict(api_version=PROTOCOL_VERSION, request_id="once", duration_ms=1, success=True, result=value)
        for mismatch in (False, True):
            request_params = dict(params, bridge_mm=[1, 15, 5]) if mismatch else params
            argv = ["--request-id", "once", "--session", "trace", *ARGS,
                    "--bridge-mm", *map(str, request_params["bridge_mm"])]
            out = StringIO()
            with self.subTest(mismatch=mismatch), \
                 patch("swcli.cli.call_daemon", return_value=envelope) as c, \
                 patch("swcli.mcp.call_daemon", return_value=envelope) as m, \
                 patch("swcli.sdk.client.call_daemon", return_value=envelope) as s:
                with redirect_stdout(out):
                    code = cli.main(argv)
                payload = json.loads(out.getvalue())
                result = mcp.DaemonBridge(session_id="trace").call(
                    "execute", dict(operation=OP, parameters=request_params, request_id="once", **CTX))
                sdk = Client(session_id="trace")
                if mismatch:
                    self.assertEqual(code, 1)
                    self.assertTrue(payload["outcome_unknown"] and result["outcome_unknown"])
                    with self.assertRaises(ProtocolError):
                        sdk.entity.face_trace(request_id="once", **CTX, **request_params)
                else:
                    self.assertEqual(code, 0)
                    self.assertEqual(result, envelope)
                    self.assertEqual(sdk.entity.face_trace(request_id="once", **CTX, **request_params).raw, envelope)
                for wire in (c, m, s):
                    wire.assert_called_once()
                    self.assertEqual(wire.call_args.args, (OP, request_params))

    def test_invalid_bridge_never_reaches_transport(self):
        bridge = mcp.DaemonBridge(session_id="trace")
        invalid = ([0, 15], [0, 15, float("nan")], [0, 15, 5.0001], [-10, 15, 5], [True, 15, 5])
        with patch("swcli.mcp.call_daemon") as wire:
            for point in invalid:
                params = dict(PARAMS, bridge_mm=point)
                with self.subTest(point=point), self.assertRaises((ValueError, TypeError)):
                    validate_operation_request(OP, params, **CTX)
                self.assertFalse(bridge.call("execute", dict(operation=OP, parameters=params, **CTX))["success"])
            wire.assert_not_called()
        with patch("swcli.cli.call_daemon") as wire:
            for point in (["nan", "15", "5"], ["-10", "15", "5"], ["0", "15", "5.0001"]):
                with self.subTest(point=point), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    cli.main([*ARGS, "--bridge-mm", *point])
            wire.assert_not_called()
