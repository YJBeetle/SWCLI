"""Optional MCP stdio frontend; all CAD work uses the existing swclid protocol."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from functools import partial
import json
import os
import sys
import uuid
from typing import Any, Dict, Optional

from jsonschema import Draft202012Validator

from . import __version__, reference_planes
from .reply_contracts import for_reply
from .daemon.client import (
    DEFAULT_ENDPOINT, InvalidActionReply, call_checked_daemon as call_daemon,
    check_action_status, parse_endpoint, validate_selectors,
)
from .daemon.timeouts import validate_timeout
from .daemon_manager import DaemonManager
from .protocol import load_schema
from .sdk.batch_check import MAX_BATCH_STEPS, check_batch, parse_batch_plan

STARTUP_MESSAGE = (
    "Starting swclid and SOLIDWORKS can take tens of seconds to several minutes. "
    "This call waits for readiness. Do not start again while it is pending; "
    "after a timeout, inspect status before deciding what to do."
)


def tool_definitions(*, file_transfer=False) -> list[Dict[str, Any]]:
    fields = load_schema("request")["properties"]
    execute = {name: deepcopy(fields[name]) for name in (
        "operation", "parameters", "session_id", "document_id", "expected_update_stamp", "lease_id", "request_id",
    )}
    required = {"execute": ["operation", "parameters"], "batch_check": ["plan"]}
    definitions = (
        ("status", "Check daemon, SW ownership, other instances and window visibility without startup. See freshness flags.", {}),
        ("daemon_start", STARTUP_MESSAGE + " Explicitly start or reuse the selected local host. The host launcher owns Wine/Python selection. visible affects only a newly owned SW; attach_existing explicitly shares a user SW and preserves its window.", {
            "visible": {"type": "boolean", "default": False},
            "tray": {"enum": ["auto", "on", "off"], "default": "auto", "description": "Daemon icon only: auto shows on native Windows and is off under Wine; independent of SW window visibility."},
            "attach_existing": {"type": "boolean", "default": False},
            "attach_pid": {"type": "integer", "minimum": 1, "maximum": 4294967295,
                           "description": "Requires attach_existing=true. Pin an existing PID in the same native Windows session on 127.0.0.1."},
            "startup_timeout_seconds": {"type": "number", "exclusiveMinimum": 0, "maximum": 600, "default": 120},
        }),
        ("daemon_stop", "Global shutdown affects all clients. Save/close owned documents first. Attached SW and MCP stay open.", {
            "request_id": deepcopy(fields["request_id"]),
        }),
        ("capabilities", "Query a running daemon. Supply operation for exact schemas and x-swcli-context.", {
            "operation": {"type": "string", "minLength": 1},
        }),
        ("execute", "Run one advertised operation. Check its schema, session/document, lease and stamp first. Writes/save/close require authority. No startup or recovery. Render/export attach up to 8 MiB unless include_content=false. Check artifact.content.status separately from CAD success.", execute),
        ("batch_check", "Check an inline text property plan, selected-profile extrusion or a front rectangle, polygon, capsule or mixed contour followed by an extrusion offline. "
         "Validates bounded, nondegenerate analytic plan geometry and one-based $ref bindings with the installed SDK. "
         "Decoded numbers cannot recover original JSON token rounding; dimensions are millimetres, never inferred units. "
         "A saved profile may end in batch.verify-reopen, which needs a second local daemon at execution. "
         "Never connects to swclid, executes steps, or verifies live capabilities, leases, stamps or geometry.", {
            "include_types": {"type": "boolean", "default": False,
                              "description": "Describe finite text/sketch-handle/feature-handle/profile-handle/circle-handles binding types."},
            "plan": {
                "type": "array", "minItems": 1, "maxItems": MAX_BATCH_STEPS,
                "items": {
                    "type": "object", "additionalProperties": False, "required": ["operation"],
                    "properties": {
                        "operation": {"type": "string", "minLength": 1},
                        "parameters": {"type": "object"},
                        "expected_update_stamp": {"type": "integer", "minimum": 0},
                    },
                },
            },
        }),
    )
    if file_transfer:
        for direction in ("upload", "download"):
            source_side, target_side = ("MCP client", "daemon") if direction == "upload" else ("daemon", "MCP client")
            fields = {"source": {"type": "string", "minLength": 1},
                      "destination": {"type": "string", "minLength": 1},
                      "overwrite": {"type": "boolean", "default": False},
                      "request_id": {"type": "string", "minLength": 1, "maxLength": 128}}
            if direction == "upload":
                fields["resume_transfer"] = {"type": "string", "pattern": "^[0-9a-f]{48}$"}
            required[direction + "_file"] = ["source", "destination"]
            definitions += ((direction + "_file",
                f"Stream a file from the configured {source_side} workspace to the configured {target_side} workspace. "
                "Paths must be relative to those roots. Does not start SW or rerun CAD. Uses bounded chunks, SHA256 and atomic publication; "
                "overwrite requires explicit authority. Large downloads are saved in the MCP server's client workspace, not embedded in chat. "
                "On failure inspect transfer_id and session_id before resuming an upload; no automatic retry.", fields),)
    return [{
        "name": name, "description": description,
        "inputSchema": {"type": "object", "additionalProperties": False, "properties": properties,
                        "required": required.get(name, []),
                        **({"dependentSchemas": {"attach_pid": {
                            "required": ["attach_existing"], "properties": {"attach_existing": {"const": True}},
                        }}} if name == "daemon_start" else {})},
        "annotations": {"readOnlyHint": name in ("status", "capabilities", "batch_check"),
                        "destructiveHint": name in ("execute", "daemon_stop", "upload_file", "download_file"),
                        "idempotentHint": name in ("status", "capabilities", "batch_check"),
                        "openWorldHint": name != "batch_check"},
    } for name, description, properties in definitions]


class DaemonBridge:
    def __init__(self, *, endpoint: Optional[str] = None, session_id: Optional[str] = None,
                 timeout_seconds: float = 600.0, connect_timeout_seconds: float = 3.0,
                 host_launcher: Optional[str] = None, client_workspace: Optional[str] = None):
        self.endpoint = endpoint or os.environ.get("SWCLI_ENDPOINT", DEFAULT_ENDPOINT)
        parse_endpoint(self.endpoint)
        self.timeout_seconds = validate_timeout(timeout_seconds, name="request timeout", margin=10)
        self.connect_timeout_seconds = validate_timeout(connect_timeout_seconds, name="connection timeout")
        validate_selectors(session_id, None)
        self.session_id = session_id or os.environ.get("SWCLI_SESSION_ID") or f"mcp-{uuid.uuid4()}"
        self.client_workspace = client_workspace or os.environ.get("SWCLI_CLIENT_WORKSPACE")
        if self.client_workspace:
            from .safe_workspace import SafeWorkspace
            with SafeWorkspace(self.client_workspace):
                pass
        self.tools = tool_definitions(file_transfer=bool(self.client_workspace))
        self.schemas = {tool["name"]: tool["inputSchema"] for tool in self.tools}
        self.validators = {name: Draft202012Validator(schema) for name, schema in self.schemas.items()}
        self.compact = False
        self.response_validator = Draft202012Validator(load_schema("response"))
        self.manager = DaemonManager(endpoint=self.endpoint, host_launcher=host_launcher,
                                     connect_timeout_seconds=self.connect_timeout_seconds)

    def call(self, name: str, arguments: Dict[str, Any], *, progress=None) -> Dict[str, Any]:
        request_id = str(uuid.uuid4())
        submitted = False
        try:
            if name not in self.schemas:
                raise ValueError(f"unknown MCP tool: {name}")
            self.validators[name].validate(arguments)
            if name == "batch_check":
                report = check_batch(parse_batch_plan(arguments["plan"]),
                                     include_types=arguments.get("include_types", False))
                return {"success": True, "request_id": request_id, "result": report}
            arguments = deepcopy(arguments)
            request_id = arguments.pop("request_id", request_id)
            if name in ("upload_file", "download_file"):
                from .file_transfer import FileTransferClient
                client = FileTransferClient(self.client_workspace, endpoint=self.endpoint, session_id=self.session_id,
                    timeout_seconds=self.timeout_seconds, connect_timeout_seconds=self.connect_timeout_seconds)
                submitted = True
                value = getattr(client, "upload" if name == "upload_file" else "download")(
                    **arguments, request_id=request_id, progress=progress)
                result = {"success": True, "result": value}
            elif name == "status":
                result = self.manager.status()
            elif name == "daemon_start":
                submitted = True
                result = self.manager.start(**arguments)
            elif name == "daemon_stop":
                submitted = True
                result = self.manager.stop(request_id=request_id, timeout_seconds=self.timeout_seconds)
            else:
                if name == "capabilities":
                    operation, parameters = "daemon.capabilities", {"include_schemas": False, **arguments}
                else:
                    operation, parameters = arguments.pop("operation"), arguments.pop("parameters")
                    if operation == "daemon.shutdown":
                        raise ValueError("use daemon_stop for explicit global shutdown")
                from .cli import translate_parameter_paths
                if (operation in reference_planes.OPERATIONS
                        or operation in ("document.equations", "document.set-equation", "sketch.loops", "feature.extrude-profile", "entity.face-trace")
                        or (operation == "feature.list" and "loft_cuts" in parameters)):
                    from .operation_schemas import validate_operation_request
                    validate_operation_request(operation, parameters, **{
                        key: arguments.get(key) for key in ("document_id", "expected_update_stamp", "lease_id")})
                translate_parameter_paths(parameters)
                if (name == "execute" and operation in ("document.render", "document.export")
                        and "include_content" not in parameters):
                    capability = call_daemon("daemon.capabilities", {"operation": operation},
                        endpoint=self.endpoint, timeout_seconds=10,
                        connect_timeout_seconds=self.connect_timeout_seconds,
                        request_id=str(uuid.uuid4()), session_id=self.session_id)
                    self.response_validator.validate(capability)
                    if not capability.get("success"):
                        return capability
                    advertised = capability.get("result", {}).get("operation_schemas", {}).get(operation, {})
                    if "include_content" in advertised.get("properties", {}):
                        parameters["include_content"] = True
                submitted = True
                result = call_daemon(
                    operation, parameters, endpoint=self.endpoint,
                    timeout_seconds=self.timeout_seconds if name == "execute" else 10,
                    connect_timeout_seconds=self.connect_timeout_seconds, request_id=request_id,
                    session_id=arguments.get("session_id", self.session_id) if name == "execute" else self.session_id,
                    **{key: arguments[key] for key in ("document_id", "expected_update_stamp", "lease_id") if key in arguments},
                )
                contract = for_reply(operation, parameters, result)
                if contract is not None:
                    contract.validate_reply(operation, result, dict(
                        arguments, request_id=request_id, parameters=parameters,
                        session_id=arguments.get("session_id", self.session_id)))
                else:
                    self.response_validator.validate(result)
                if name == "execute" and not operation.startswith(("daemon.", "workspace.")):
                    check_action_status(operation, result)
                    # Legacy protocol success may carry a native refusal.
                    native = result.get("result")
                    if result["success"] and isinstance(native, dict) and native.get("ok") is False:
                        refusal = native.get("error") or {}
                        result = dict(result, success=False, error=dict(
                            code=refusal.get("type", "OperationFailed"),
                            message=refusal.get("message", "operation failed")))
            result.setdefault("request_id", request_id)
            return result
        except InvalidActionReply as exc:
            return dict(success=False, request_id=request_id, outcome_unknown=True,
                        error=dict(code="ProtocolError", message=str(exc)), **exc.details)
        except Exception as exc:
            from .file_transfer import TransferError
            details = ({"transfer_id": exc.transfer_id, "session_id": exc.session_id} if isinstance(exc, TransferError) else {})
            phase = getattr(exc, "_swcli_transport_phase", None)
            if name == "execute" and submitted and phase == "connect":
                details["recovery"] = "Connection failed before submission. Retry after restoring connectivity."
            return {"success": False, "request_id": request_id, **details,
                    "error": {"code": type(exc).__name__, "message": str(exc)},
                    "outcome_unknown": submitted and phase not in ("connect", "configuration", "tls", "authenticate")}


def create_server(bridge: DaemonBridge):
    from mcp import types
    from mcp.server.lowlevel import Server
    import anyio
    server = Server("swcli", version=__version__, instructions=(
        "Use batch_check for offline plan validation without status or startup. "
        "For live CAD, first call status and explicitly call daemon_start if needed. "
        + STARTUP_MESSAGE + " Then query capabilities for one operation schema and call execute. "
        "Use explicit document IDs, leases and fresh stamps for writes. Check success and result/error in "
        "structuredContent; visibility_current=false is a startup report, not a live window observation. "
        "Stopping affects the shared endpoint; never discard open documents to stop it. "
        "MCP disconnect does not stop SW; daemon_stop is explicit and keeps MCP alive."
    ))

    @server.list_tools()
    async def list_tools():
        return [types.Tool(**tool) for tool in bridge.tools]

    @server.call_tool()
    async def call_tool(name: str, arguments: Dict[str, Any]):
        meta = server.request_context.meta
        token = getattr(meta, "progressToken", None) if meta is not None else None
        if name == "daemon_start" and token is not None:
            await server.request_context.session.send_progress_notification(token, 0, 1, STARTUP_MESSAGE)
        session = server.request_context.session
        last_progress = [0.0]
        def progress(done, total):
            import time
            now = time.monotonic()
            if token is not None and (done == 0 or done == total or now - last_progress[0] >= 0.25):
                last_progress[0] = now
                anyio.from_thread.run(session.send_progress_notification, token, done, total, "Transferring workspace file bytes")
        payload = await anyio.to_thread.run_sync(partial(bridge.call, name, arguments, progress=progress))
        if name == "daemon_start" and token is not None:
            message = "Daemon/SW startup finished; inspect the returned readiness." if payload.get("success") else "Startup failed; inspect the error and status before another start."
            await server.request_context.session.send_progress_notification(token, 1, 1, message)
        from .mcp_artifacts import tool_result
        operation = arguments.get("operation") if name == "execute" else None
        if arguments.get("parameters", {}).get("include_content") is False:
            operation = None
        return tool_result(payload, operation, compact=bridge.compact)
    return server


def configure_parser(subcommands):
    parser = subcommands.add_parser("mcp", help="serve the optional MCP frontend for SWCLI")
    commands = parser.add_subparsers(dest="mcp_command", required=True)
    serve_parser = commands.add_parser("serve", help="serve MCP stdio; daemon start/stop are explicit tools")
    serve_parser.add_argument("--compact", action="store_true",
                              help="summarize successful action text for clients using structuredContent")


async def serve(bridge):
    from mcp.server.stdio import stdio_server
    server = create_server(bridge)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def run(args):
    if sys.version_info < (3, 10):
        print("SWCLI MCP requires Python 3.10+ and swcli[mcp]; base CLI supports Python 3.9.", file=sys.stderr)
        return 2
    try:
        bridge = DaemonBridge(endpoint=args.endpoint, session_id=args.session,
                              timeout_seconds=args.request_timeout, connect_timeout_seconds=args.connect_timeout,
                              host_launcher=args.host_launcher, client_workspace=args.client_workspace)
        bridge.compact = getattr(args, "compact", False)
        asyncio.run(serve(bridge))
    except ModuleNotFoundError as exc:
        if exc.name == "mcp" or (exc.name or "").startswith("mcp."):
            print('Install python -m pip install "swcli[mcp]" (or ".[mcp]" from source).', file=sys.stderr)
            return 2
        raise
    except KeyboardInterrupt:
        return 130
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0
