"""Explicit lifecycle, protocol preservation and official-SDK stdio interoperability."""

import contextlib
from copy import deepcopy
from datetime import timedelta
import importlib.util
import io
import json
import os
from pathlib import Path
import socketserver
import sys
import tempfile
import threading
import unittest
from unittest import mock

from swcli import PROTOCOL_VERSION
from swcli.cli import build_parser, main
from swcli.mcp import DaemonBridge, tool_definitions, STARTUP_MESSAGE
from swcli.protocol import load_schema
from swcli.runtime_state import snapshot

SDK_AVAILABLE = sys.version_info >= (3, 10) and importlib.util.find_spec("mcp") is not None


def modeling_plan():
    return [
        {"operation": "sketch.rectangle", "parameters": {"plane": "front", "width_mm": 40, "height_mm": 30}},
        {"operation": "feature.extrude", "parameters": {
            "sketch_id": {"$ref": {"step": 1, "field": "sketch.sketch_id"}}, "depth_mm": 10,
        }},
        {"operation": "document.save"},
    ]


def response(request_id="request-1", **fields):
    return {"api_version": PROTOCOL_VERSION, "request_id": request_id, "success": True,
            "duration_ms": 0, "result": {"ok": True}, **fields}


def health():
    return {"worker_alive": True, "host_connected": True,
            "host": {"process_id": 10, "owned_by_daemon": True, "visible": False}}


class MCPBridgeTests(unittest.TestCase):
    def setUp(self):
        env=mock.patch.dict(os.environ,{},clear=True);env.start();self.addCleanup(env.stop)
        self.manager=mock.Mock()
        self.manager.status.return_value={"success":True,"result":snapshot(daemon_running=False,reachable=False)}
        self.manager.start.return_value={"success":True,"result":{"started":True}}
        self.manager.stop.return_value={"success":True,"result":{"stopping":True}}
        manager=mock.patch("swcli.mcp.DaemonManager",return_value=self.manager);manager.start();self.addCleanup(manager.stop)
        self.bridge=DaemonBridge(session_id="agent-1")
        transport=mock.patch("swcli.mcp.call_daemon",return_value=response());self.call=transport.start();self.addCleanup(transport.stop)

    def test_rectangle_pair_preflight(self):
        op = "dimension.discover-rectangle"
        params = dict(sketch_id="s-ab12cd", target_width_mm=12, target_height_mm=9)
        args = dict(operation=op, parameters=params, document_id="d-ab12cd", expected_update_stamp=7)
        self.assertTrue(self.bridge.call("execute", args)["success"])
        self.assertEqual(self.call.call_args.args, (op, params))
        self.assertEqual(self.call.call_args.kwargs["expected_update_stamp"], 7)

    def test_small_stable_tool_contract_and_shared_context(self):
        tools=tool_definitions()
        self.assertEqual([t["name"] for t in tools],["status","daemon_start","daemon_stop","capabilities","execute","batch_check"])
        self.assertLess(len(json.dumps(tools)),7500)
        execute = next(t for t in tools if t["name"] == "execute")
        for name,field in execute["inputSchema"]["properties"].items():
            self.assertEqual(field,load_schema("request")["properties"][name])
        self.assertTrue(tools[0]["annotations"]["readOnlyHint"])
        self.assertFalse(tools[1]["annotations"]["readOnlyHint"])
        self.assertIn(STARTUP_MESSAGE,tools[1]["description"])
        self.assertEqual(tools[1]["inputSchema"]["properties"]["tray"]["enum"],
                         ["auto", "on", "off"])
        self.assertEqual(tools[1]["inputSchema"]["properties"]["tray"]["default"], "auto")
        execute["inputSchema"]["properties"].clear()
        fresh = next(t for t in tool_definitions() if t["name"] == "execute")
        self.assertIn("document_id", fresh["inputSchema"]["properties"])

    def test_only_short_tool_names_dispatch_and_old_names_have_no_side_effects(self):
        for name in ("status", "daemon_start", "daemon_stop", "capabilities", "execute", "batch_check"):
            self.assertFalse(self.bridge.call("swcli_" + name, {})["success"])
        self.call.assert_not_called()
        self.manager.start.assert_not_called(); self.manager.stop.assert_not_called()
        self.manager.status.assert_not_called()

    def test_batch_check_only_accepts_inline_plans_and_never_dispatches(self):
        from swcli.sdk.batch_check import check_batch, parse_batch_plan
        for transfer in (False, True):
            tool, = (t for t in tool_definitions(file_transfer=transfer) if t["name"] == "batch_check")
            self.assertEqual(tool["annotations"], {
                "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False,
            })
            self.assertEqual(tool["inputSchema"]["required"], ["plan"])
        plan = modeling_plan()
        before = deepcopy(plan)
        with mock.patch("swcli.cli.translate_parameter_paths") as translate:
            report = self.bridge.call("batch_check", {"plan": plan})
            self.assertTrue(report["success"], report)
            self.assertEqual(report["result"], check_batch(parse_batch_plan(before)))
            self.assertEqual(plan, before)
            properties = [
                {"operation": "document.property-add", "parameters": {"name": "来源", "value": "甲"}},
                {"operation": "document.property-add", "parameters": {
                    "name": "副本", "value": {"$ref": {"step": 1, "field": "property.evaluated_value"}},
                }},
            ]
            copied = self.bridge.call("batch_check", {"plan": properties})
            self.assertTrue(copied["success"], copied)
            self.assertEqual(copied["result"]["steps"][1]["bindings"], [
                {"parameter": "value", "step": 1, "field": "property.evaluated_value"},
            ])
            invalid = (
                {}, {"plan": []}, {"plan": "plan.json"}, {"plan": plan, "document_id": "d-ab12cd"},
                {"plan": plan, "execute": True}, {"plan": [{"operation": "daemon.shutdown"}]},
                {"plan": plan + [{"operation": "document.save"}]},
                {"plan": [{"operation": "document.save", "lease_id": "l-ab12cd34ef56"}]},
            )
            for arguments in invalid:
                with self.subTest(arguments=arguments):
                    refused = self.bridge.call("batch_check", arguments)
                    self.assertFalse(refused["success"])
                    self.assertFalse(refused["outcome_unknown"])
            translate.assert_not_called()
        self.call.assert_not_called()
        self.assertEqual(self.manager.mock_calls, [])

    def test_native_operations_preserve_write_context(self):
        from swcli.operation_schemas import validate_operation_request
        cases = (
            ("feature.chamfer", {"entity_id": "e-ab12cd", "distance_mm": 2.54}),
            ("document.units", {}),
            ("document.units-set", {"length_unit": "inch", "expected_length_unit": "mm"}),
            ("document.annotation-options", {}),
            ("document.annotation-option-set", {"field": "arrow.edge_vertex", "value": "dot", "expected_value": "closed"}),
        )
        for operation, parameters in cases:
            with self.subTest(operation=operation):
                context = (dict(document_id="d-ab12cd", expected_update_stamp=0, lease_id="l-ab12cd34ef56")
                           if operation == "feature.chamfer" else {})
                validate_operation_request(operation, parameters, **context)
                arguments = {"operation": operation, "parameters": parameters,
                             "session_id": "options", "document_id": "d-ab12cd",
                             "expected_update_stamp": 0, "lease_id": "l-ab12cd34ef56"}
                if operation == "feature.chamfer":
                    from test_parametric_flange_api import success_receipts
                    chamfer = success_receipts()[1][2]
                    chamfer.update(parameters, session_id="options", before_volume_mm3=12000,
                                   after_volume_mm3=11967.742,
                                   verification=dict(passed=True, distance_mm=2.54, angle_deg=45,
                                                     edge_count=1, tangent_propagation=True))
                    chamfer["document"]["document_id"] = arguments["document_id"]
                    arguments["request_id"] = "request-1"
                    self.call.return_value = response(result=chamfer)
                elif operation == "document.units-set":
                    from test_document_units import DocumentUnitsTests
                    fixture = DocumentUnitsTests()
                    fixture.setUp()
                    self.addCleanup(fixture.doCleanups)
                    result = fixture.operation(operation, parameters)
                    result["session_id"] = arguments["session_id"]
                    result["document"]["document_id"] = arguments["document_id"]
                    arguments["request_id"] = "request-1"
                    self.call.return_value = response(result=result)
                else:
                    self.call.return_value = response()
                answer = self.bridge.call("execute", arguments)
                self.assertTrue(answer["success"], answer)
                self.assertEqual(self.call.call_args.args, (operation, parameters))
                self.assertEqual(self.call.call_args.kwargs["session_id"], "options")
                self.assertEqual(self.call.call_args.kwargs["document_id"], "d-ab12cd")
                self.assertEqual(self.call.call_args.kwargs["expected_update_stamp"], 0)
                self.assertEqual(self.call.call_args.kwargs["lease_id"], "l-ab12cd34ef56")
        self.manager.start.assert_not_called()

    def test_rectangle_width_options_are_forwarded_with_write_context(self):
        from test_linear_dimension_contracts import LinearDimensionContractTests

        def anchored_reply(operation, parameters, **context):
            # Exercise the native adapter's simulated readback. A bare ok flag
            # is deliberately insufficient for a dimension mutation.
            helper = LinearDimensionContractTests()
            self.addCleanup(helper.doCleanups)
            kind = "width" if "width_anchor" in parameters else "height"
            fixture = helper.fixture(kind)
            fixture.stamp = context["expected_update_stamp"]
            axis = 0 if kind == "width" else 1
            anchor = kind + "_anchor"
            direction = -1 if parameters[anchor] == "right" else 1

            def solve(value, configuration, names):
                fixture.center[axis] += direction * (value * 1000 - getattr(fixture, kind)) / 2
                return fixture.set_value(value, configuration, names)

            fixture.setter.side_effect = solve
            result = helper.wire(fixture.set_call(parameters["value_mm"], **{anchor: parameters[anchor]}))
            result["dimension"]["dimension_id"] = parameters["dimension_id"]
            return response(request_id=context["request_id"], result=result)

        ctx = dict(document_id="d-ab12cd", expected_update_stamp=7)
        for operation, params in (
            ("dimension.discover-rectangle", dict(sketch_id="s-ab12cd", width_only=True)),
            ("dimension.set", dict(dimension_id="m-ab12cd", value_mm=12, width_anchor="right")),
            ("dimension.set", dict(dimension_id="m-ab12ce", value_mm=8, height_anchor="bottom")),
        ):
            if operation == "dimension.set":
                ctx["lease_id"] = "l-ab12cd34ef56"
                self.call.side_effect = anchored_reply
            result = self.bridge.call("execute", dict(operation=operation, parameters=params, **ctx))
            self.assertTrue(result["success"], result)
            self.assertEqual(self.call.call_args.args, (operation, params))
            for k, v in ctx.items():
                self.assertEqual(self.call.call_args.kwargs[k], v)

    def test_rectangle_edit_rejects_acknowledgment_without_readback(self):
        result = self.bridge.call("execute", dict(
            operation="dimension.set", document_id="d-ab12cd", expected_update_stamp=7,
            lease_id="l-ab12cd34ef56", parameters=dict(
                dimension_id="m-ab12cd", value_mm=12, width_anchor="right"),
        ))
        self.assertFalse(result["success"])
        self.assertEqual(result["error"]["code"], "OperationResultInvalid")
        self.assertTrue(result["outcome_unknown"])
        self.call.assert_called_once()

    def test_mcp_forwards_explicit_linear_observation_without_changing_operation(self):
        operation = "document.font-scopes"
        parameters = {"include_linear": True}
        self.assertTrue(self.bridge.call("execute", {"operation": operation, "parameters": parameters,
            "document_id": "d-ab12cd", "expected_update_stamp": 7, "session_id": "fonts"})["success"])
        self.assertEqual(self.call.call_args.args, (operation, parameters))
        self.assertEqual(self.call.call_args.kwargs["expected_update_stamp"], 7)
        self.assertEqual(self.call.call_args.kwargs["session_id"], "fonts")
        self.manager.start.assert_not_called()

    def test_mcp_forwards_general_table_opt_in_without_starting_the_daemon(self):
        operation = "document.font-scopes"
        parameters = {"include_general_table": True}
        self.assertTrue(self.bridge.call("execute", {"operation": operation, "parameters": parameters,
            "document_id": "d-ab12cd", "expected_update_stamp": 7, "session_id": "fonts"})["success"])
        self.assertEqual(self.call.call_args.args, (operation, parameters))
        self.assertEqual(self.call.call_args.kwargs["expected_update_stamp"], 7)
        self.manager.start.assert_not_called()

    def test_status_capability_and_cad_calls_never_start_a_host(self):
        self.assertFalse(self.bridge.call("status",{})["result"]["daemon_running"])
        self.manager.status.assert_called_once_with()
        self.bridge.call("capabilities",{"operation":"document.properties"})
        self.assertEqual(self.call.call_args.args,("daemon.capabilities",{"include_schemas":False,"operation":"document.properties"}))
        self.bridge.call("execute",{"operation":"document.list","parameters":{}})
        self.manager.start.assert_not_called()

    def test_start_is_explicit_with_runtime_selection_and_budget(self):
        result=self.bridge.call("daemon_start",{"visible":True,"attach_existing":True,"startup_timeout_seconds":600})
        self.assertTrue(result["success"])
        self.manager.start.assert_called_once_with(visible=True,attach_existing=True,startup_timeout_seconds=600)
        self.call.assert_not_called()

    def test_stop_is_explicit_and_preserves_refusal_without_restart(self):
        refused={"success":False,"error":{"code":"ActiveDocument","message":"close explicitly"}}
        self.manager.stop.return_value=refused
        result=self.bridge.call("daemon_stop",{"request_id":"stop-once"})
        self.assertEqual(result["error"],refused["error"])
        self.manager.stop.assert_called_once_with(request_id="stop-once",timeout_seconds=600)
        self.manager.start.assert_not_called()

    def test_execute_preserves_zero_cas_session_lease_and_request_identity(self):
        result=self.bridge.call("execute",{"operation":"document.summary.set","parameters":{"author":"中文"},"document_id":"d-ab12cd","expected_update_stamp":0,"lease_id":"l-ab12cd34ef56","session_id":"writer","request_id":"request-1"})
        self.assertTrue(result["success"])
        self.call.assert_called_once_with("document.summary.set",{"author":"中文"},endpoint="127.0.0.1:18495",timeout_seconds=600,connect_timeout_seconds=3,request_id="request-1",session_id="writer",document_id="d-ab12cd",expected_update_stamp=0,lease_id="l-ab12cd34ef56")

    def test_process_default_sessions_differ_and_explicit_shared_session_is_preserved(self):
        one,two=DaemonBridge(),DaemonBridge()
        self.assertNotEqual(one.session_id,two.session_id)
        with mock.patch.dict(os.environ,{"SWCLI_SESSION_ID":"shared"}):
            self.assertEqual(DaemonBridge().session_id,"shared")

    def test_paths_reuse_existing_mapper_without_mutating_input(self):
        args={"operation":"document.open","parameters":{"path":"/workspace/中文 零件.SLDPRT"}}
        with mock.patch.dict(os.environ,{"SWCLI_PATH_TRANSLATE_CMD":"wine-path"}),mock.patch("swcli.cli.subprocess.check_output",return_value="Z:\\workspace\\中文 零件.SLDPRT\n") as mapper:
            self.bridge.call("execute",args)
        mapper.assert_called_once_with(["wine-path",args["parameters"]["path"]],text=True)
        self.assertEqual(self.call.call_args.args[1],{"path":"Z:\\workspace\\中文 零件.SLDPRT"})

    def test_invalid_inputs_never_reach_native_transport_or_manager(self):
        for name,args in (("wrong",{}),("execute",{"operation":"document.list"}),("execute",{"operation":"daemon.shutdown","parameters":{}}),("daemon_start",{"startup_timeout_seconds":601}),("daemon_start",{"host_launcher":"/arbitrary"}),("execute",{"operation":"document.list","parameters":{},"expected_update_stamp":True})):
            with self.subTest(name=name,args=args):
                self.assertFalse(self.bridge.call(name,args)["success"])
        self.call.assert_not_called();self.manager.start.assert_not_called();self.manager.stop.assert_not_called()

    def test_future_daemon_operation_is_not_blocked_by_client_catalog(self):
        self.bridge.call("execute",{"operation":"future.operation","parameters":{"x":1}})
        self.assertEqual(self.call.call_args.args,("future.operation",{"x":1}))

    def test_native_refusal_details_are_preserved_and_never_retried(self):
        refused=response(success=False,result=None,error={"code":"DocumentLeaseConflict","message":"held","details":{"partial":True}})
        self.call.return_value=refused
        self.assertEqual(self.bridge.call("execute",{"operation":"document.save","parameters":{}}),refused)
        self.call.assert_called_once()

    def test_lost_mutation_reply_is_unknown_with_stable_id(self):
        self.call.side_effect=TimeoutError("lost reply")
        result=self.bridge.call("execute",{"operation":"document.save","parameters":{},"request_id":"once"})
        self.assertEqual(result["request_id"],"once");self.assertTrue(result["outcome_unknown"]);self.call.assert_called_once()
        self.manager.start.assert_not_called()

    def test_connect_failure_never_tries_start(self):
        error=ConnectionRefusedError("offline");error._swcli_transport_phase="connect";self.call.side_effect=error
        result=self.bridge.call("capabilities",{})
        self.assertFalse(result["outcome_unknown"]);self.manager.start.assert_not_called()

    def test_malformed_or_incompatible_native_response_fails_closed(self):
        for value in ({},response(api_version="other/v1"),response(success="yes")):
            self.call.return_value=value
            self.assertFalse(self.bridge.call("execute",{"operation":"document.list","parameters":{}})["success"])

    def test_missing_extra_error_uses_stderr_only(self):
        from swcli import mcp as adapter
        output,error=io.StringIO(),io.StringIO()
        with mock.patch.object(adapter,"serve",side_effect=ModuleNotFoundError(name="mcp")),contextlib.redirect_stdout(output),contextlib.redirect_stderr(error):
            self.assertEqual(adapter.run(build_parser().parse_args(["mcp","serve"])),2)
        self.assertEqual(output.getvalue(),"");self.assertIn("swcli[mcp]",error.getvalue())


@unittest.skipUnless(SDK_AVAILABLE,"optional official MCP SDK requires Python 3.10+")
class MCPStdioIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def fake_daemon(self):
        captured=[]
        state={"running":True}
        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                request=json.loads(self.rfile.readline());captured.append(request)
                operation=request["operation"]
                if operation=="daemon.runtime-status":
                    value=snapshot(health() if state["running"] else None,daemon_running=state["running"])
                    payload=response(request["request_id"],result=value)
                elif operation=="daemon.health":
                    payload=response(request["request_id"],result=health())
                elif operation=="daemon.shutdown":
                    state["running"]=False;payload=response(request["request_id"],result={"stopping":True})
                elif operation=="document.list":
                    payload=response(request["request_id"],result=dict(ok=True, action=operation,
                        session_id=request["session_id"], current_document_id=None, documents=[], count=0))
                elif operation=="document.save":
                    payload=response(request["request_id"],success=False,result=None,error={"code":"UpdateStampConflict","message":"changed"})
                else:
                    payload=response(request["request_id"],result={"echo":request})
                self.wfile.write(json.dumps(payload,ensure_ascii=False).encode("utf-8")+b"\n")
        daemon=socketserver.ThreadingTCPServer(("127.0.0.1",0),Handler)
        threading.Thread(target=daemon.serve_forever,daemon=True).start()
        self.addCleanup(daemon.server_close);self.addCleanup(daemon.shutdown)
        return daemon,captured

    def parameters(self,daemon):
        from mcp import StdioServerParameters
        env=dict(os.environ,PYTHONPATH=str(Path(__file__).resolve().parents[1]/"src"))
        for key in ("SWCLI_SESSION_ID","SWCLI_DAEMON_UTILS","SWCLI_DAEMON_UTILS_ACTIVE","SWCLI_PATH_TRANSLATE_CMD"):
            env.pop(key,None)
        return StdioServerParameters(command=sys.executable,args=["-m","swcli","--endpoint",f"127.0.0.1:{daemon.server_address[1]}","mcp","serve"],env=env)

    async def test_batch_check_stdio_reports_bindings_and_rejects_without_daemon_traffic(self):
        from mcp import ClientSession
        from mcp.client.stdio import stdio_client
        daemon, captured = self.fake_daemon()
        async with stdio_client(self.parameters(daemon)) as streams:
            async with ClientSession(*streams, read_timeout_seconds=timedelta(seconds=15)) as session:
                initialized = await session.initialize()
                self.assertIn("batch_check", initialized.instructions)
                plan = modeling_plan()
                checked = await session.call_tool("batch_check", {"plan": plan})
                self.assertFalse(checked.isError, checked.content)
                self.assertEqual(json.loads(checked.content[0].text), checked.structuredContent)
                report = checked.structuredContent["result"]
                self.assertTrue(report["offline"])
                self.assertFalse(report["executed"])
                self.assertFalse(report["live_state_checked"])
                self.assertEqual(report["step_count"], 3)
                self.assertEqual(report["steps"][1]["bindings"], [
                    {"parameter": "sketch_id", "step": 1, "field": "sketch.sketch_id"},
                ])
                plan[1]["parameters"]["sketch_id"]["$ref"]["step"] = 2
                refused = await session.call_tool("batch_check", {"plan": plan})
                self.assertTrue(refused.isError)
                self.assertFalse(refused.structuredContent["outcome_unknown"])
                self.assertTrue((await session.call_tool("batch_check", {"plan": "file.json"})).isError)
                await session.send_ping()
        self.assertEqual(captured, [])

    async def test_official_sdk_discovery_lifecycle_progress_errors_and_eof(self):
        from mcp import ClientSession
        from mcp.client.stdio import stdio_client
        daemon,captured=self.fake_daemon()
        messages=[]
        async def progress(value,total,message):messages.append(message)
        with tempfile.TemporaryFile(mode="w+",encoding="utf-8") as errors:
            async with stdio_client(self.parameters(daemon),errlog=errors) as streams:
                async with ClientSession(*streams,read_timeout_seconds=timedelta(seconds=15)) as session:
                    initialized=await session.initialize();self.assertEqual(initialized.serverInfo.name,"swcli")
                    discovered=(await session.list_tools()).tools
                    self.assertEqual([tool.name for tool in discovered],
                                     ["status", "daemon_start", "daemon_stop", "capabilities", "execute", "batch_check"])
                    self.assertEqual(discovered[1].inputSchema["properties"]["tray"]["enum"],
                                     ["auto", "on", "off"])
                    self.assertNotIn("swcli_", initialized.instructions)
                    self.assertEqual(captured,[])
                    status=await session.call_tool("status",{});self.assertFalse(status.isError)
                    started=await session.call_tool("daemon_start",{"tray":"off"},progress_callback=progress)
                    self.assertTrue(started.structuredContent["result"]["already_running"])
                    self.assertTrue(any(message and "SOLIDWORKS" in message for message in messages))
                    capabilities=await session.call_tool("capabilities",{"operation":"document.summary"})
                    self.assertEqual(capabilities.structuredContent["result"]["echo"]["parameters"],{"include_schemas":False,"operation":"document.summary"})
                    result=await session.call_tool("execute",{"operation":"document.list","parameters":{},"request_id":"once"})
                    self.assertFalse(result.isError)
                    self.assertEqual(result.structuredContent["request_id"],"once")
                    self.assertEqual(json.loads(result.content[0].text),result.structuredContent)
                    refused=await session.call_tool("execute",{"operation":"document.save","parameters":{}})
                    self.assertTrue(refused.isError)
                    before=len(captured)
                    self.assertTrue((await session.call_tool("execute",{"operation":"document.list"})).isError)
                    self.assertEqual(len(captured),before)
                    stopped=await session.call_tool("daemon_stop",{})
                    self.assertFalse(stopped.isError)
                    observed=await session.call_tool("status",{})
                    self.assertFalse(observed.structuredContent["result"]["daemon_running"])
                    await session.send_ping()
        self.assertEqual([r["operation"] for r in captured].count("daemon.shutdown"),1)

    async def test_two_mcp_clients_have_distinct_sessions_and_disconnect_does_not_stop_daemon(self):
        from mcp import ClientSession
        from mcp.client.stdio import stdio_client
        daemon,captured=self.fake_daemon();parameters=self.parameters(daemon)
        async with stdio_client(parameters) as second_streams:
            async with ClientSession(*second_streams,read_timeout_seconds=timedelta(seconds=15)) as second:
                await second.initialize()
                async with stdio_client(parameters) as first_streams:
                    async with ClientSession(*first_streams,read_timeout_seconds=timedelta(seconds=15)) as first:
                        await first.initialize()
                        one=await first.call_tool("execute",{"operation":"document.list","parameters":{}})
                        two=await second.call_tool("execute",{"operation":"document.list","parameters":{}})
                        self.assertNotEqual(one.structuredContent["result"]["session_id"],two.structuredContent["result"]["session_id"])
                self.assertFalse((await second.call_tool("status",{})).isError)
        self.assertNotIn("daemon.shutdown",[r["operation"] for r in captured])
