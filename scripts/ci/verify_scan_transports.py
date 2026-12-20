"""Verify read-only scan-solids through CLI and a real MCP stdio server.

The caller owns the already-running daemon and three registered read-only
documents. This module never starts/stops the daemon or opens/closes documents.
record is a mutable dict, including on failure. The interpreter needs the
project's dependencies and the MCP extra installed in its environment.
"""
import json
import math
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import uuid

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
# -I ignores PYTHONPATH. Run the same module entry point with this exact src
# first on sys.path, while retaining isolated interpreter and bytecode flags.
BOOTSTRAP = ("import runpy,sys;sys.path.insert(0,sys.argv.pop(1));"
             "runpy.run_module('swcli',run_name='__main__',alter_sys=True)")
OP = "assembly.scan-solids"
TIMEOUT = 600
EXIT_TIMEOUT = 15


def require(condition, message):
    if not condition:
        raise ValueError(message)


def prefix():
    return [sys.executable, "-I", "-B", "-X", "utf8", "-c", BOOTSTRAP, str(SRC)]


def cli_arguments(parameters, context):
    args = ["assembly", "scan-solids", "--document", context["document_id"],
            "--if-update-stamp", str(context["expected_update_stamp"])]
    for key, value in parameters.items():
        flag = {"part_document_id": "--part-document",
                "moving_part_document_id": "--moving-part-document"}.get(key, "--" + key.replace("_", "-"))
        if isinstance(value, bool):
            require(value, "false CLI switches must be omitted: " + key)
            args.append(flag)
        else:
            args += [flag, json.dumps(value, allow_nan=False, separators=(",", ":"))
                     if isinstance(value, (dict, list)) else str(value)]
    return [*args, "--json"]


def stop_client(process, outcome):
    """Reap only the subprocess created by this verifier."""
    try:
        process.wait(timeout=EXIT_TIMEOUT)
    except subprocess.TimeoutExpired:
        outcome["terminated"] = True
        process.terminate()
        try:
            process.wait(timeout=EXIT_TIMEOUT)
        except subprocess.TimeoutExpired:
            outcome["killed"] = True
            process.kill()
            process.wait(timeout=EXIT_TIMEOUT)
    outcome["exit_code"] = process.returncode


def run_cli(endpoint, session, parameters, context, request_id, event):
    return invoke_cli(endpoint, session, cli_arguments(parameters, context), request_id, event)


def invoke_cli(endpoint, session, arguments, request_id, event):
    """Run a CLI client with the same interpreter and package as the test runner."""
    argv = [*prefix(), "--endpoint", endpoint, "--session", session, "--request-id", request_id,
            "--request-timeout", str(TIMEOUT), *arguments]
    event.update(argv=["<lease>" if i and argv[i-1] == "--lease" else arg
                       for i, arg in enumerate(argv)], request_id=request_id)
    process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    event["pid"] = process.pid
    try:
        try:
            out, err = process.communicate(timeout=TIMEOUT + EXIT_TIMEOUT)
        except subprocess.TimeoutExpired:
            event["timeout"] = True
            process.terminate()
            stop_client(process, event)
            out, err = process.communicate(timeout=EXIT_TIMEOUT)
            event.update(stdout=out.decode("utf-8", "replace"), stderr=err.decode("utf-8", "replace"))
            raise
        event.update(exit_code=process.returncode, stdout=out.decode("utf-8-sig"),
                     stderr=err.decode("utf-8", "replace"))
        return json.loads(event["stdout"])
    finally:
        if process.poll() is None:
            stop_client(process, event)


class Stdio:
    """MCP JSON-RPC over newline-delimited stdio. Only owns this client."""
    def __init__(self, endpoint, session, event):
        self.event = event
        self.messages = queue.Queue()
        self.stderr = []
        self.argv = [*prefix(), "--endpoint", endpoint, "--session", session,
                     "--request-timeout", str(TIMEOUT), "mcp", "serve"]
        self.process = None

    def __enter__(self):
        self.event.update(argv=self.argv, messages=[])
        self.process = subprocess.Popen(self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE)
        self.event["pid"] = self.process.pid

        def read_stdout():
            try:
                for line in self.process.stdout:
                    self.messages.put(line)
            finally:
                self.messages.put(None)

        def read_stderr():
            for line in self.process.stderr:
                self.stderr.append(line.decode("utf-8", "replace"))

        self.readers = [threading.Thread(target=f, daemon=True) for f in (read_stdout, read_stderr)]
        for thread in self.readers:
            thread.start()
        return self

    def send(self, message):
        self.event["messages"].append({"sent": message})
        self.process.stdin.write((json.dumps(message, allow_nan=False) + "\n").encode("utf-8"))
        self.process.stdin.flush()

    def request(self, method, params, ident):
        self.send(dict(jsonrpc="2.0", id=ident, method=method, params=params))
        # Server notifications may precede a response.
        import time
        deadline = time.monotonic() + TIMEOUT + EXIT_TIMEOUT
        while True:
            line = self.messages.get(timeout=max(0, deadline - time.monotonic()))
            require(line is not None, "MCP server exited before response")
            message = json.loads(line.decode("utf-8"))
            self.event["messages"].append({"received": message})
            require(message.get("jsonrpc") == "2.0", "invalid MCP JSON-RPC")
            if "id" not in message:
                continue
            require(message["id"] == ident and "error" not in message, "MCP response mismatch or error")
            return message["result"]

    def __exit__(self, exc_type, exc, tb):
        try:
            self.process.stdin.close()
        finally:
            stop_client(self.process, self.event)
            for thread in self.readers:
                thread.join(timeout=EXIT_TIMEOUT)
            self.event["stderr"] = "".join(self.stderr)
            self.process.stdout.close()
            self.process.stderr.close()
        if exc_type is None:
            require(self.event["exit_code"] == 0 and not self.event.get("terminated"),
                    "MCP client did not exit naturally with code 0")


def equivalent(a, b):
    """Compare observations with a small numerical tolerance, preserving types."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isfinite(a) and math.isfinite(b) and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-8)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(equivalent(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(equivalent(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def check_result(result, parameters, context, session, request_id, *, rejected=False):
    from swcli.result_schemas import validate_operation_result
    from swcli.assembly_motion_contract import validate_reply
    if rejected:
        # Stamp conflicts are raised before dispatch. The CLI synthesizes a
        # typed failure from the envelope, which has no document/session.
        require(result.get("action") == OP and result.get("ok") is False
                and result.get("error", {}).get("type") == "DocumentUpdateConflict"
                and "samples" not in result and not result.get("outcome_unknown"),
                "stale stamp was not rejected")
        return
    validate_operation_result(OP, result)
    require(result.get("action") == OP and result.get("session_id") == session,
            "wrong action or session")
    require(result.get("ok") is True, "scan failed")
    # Validate the same request/result binding used by the public transports.
    validate_reply(OP, dict(api_version="swcli/v1", request_id=request_id, success=True,
                            duration_ms=0, result=result),
                   dict(parameters=parameters, **context, session_id=session, request_id=request_id))
    if parameters.get("observe_distance"):
        require(all(row["state"] != "unknown" for row in result["distance_observations"]),
                "native distance observation unavailable")


def check_wire(payload, parameters, context, session, request_id):
    from swcli.assembly_motion_contract import validate_reply
    validate_reply(OP, payload, dict(parameters=parameters, **context,
                                     session_id=session, request_id=request_id))


def verify(endpoint, session_id, parameters, context, record):
    """Populate record and return it on success. Raise on failure, retaining evidence.

    Run against one exclusive local daemon with three registered, clean,
    read-only documents. Supply both local gears, follower_offset_mm,
    observe_distance=True and interference_details=True. No daemon lifecycle
    or CAD document management is performed here.
    """
    record.update(success=False, events=[], comparisons=[], first_error=None)
    try:
        require(isinstance(endpoint, str) and re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}", endpoint)
                and 0 < int(endpoint.rsplit(":", 1)[1]) < 65536, "explicit loopback endpoint required")
        require(isinstance(session_id, str) and session_id, "session required")
        require(set(context) == {"document_id", "expected_update_stamp"}
                and type(context["expected_update_stamp"]) is int
                and context["expected_update_stamp"] >= 0, "explicit assembly context required")
        require(all(k in parameters for k in ("driver_gear", "follower_gear", "follower_offset_mm"))
                and parameters.get("observe_distance") is True
                and parameters.get("interference_details") is True, "coupled distance and detail request required")
        # CLI boolean switches cannot represent explicit false values.
        require(not any(v is False for v in parameters.values()), "omit false CLI switches")
        from swcli.operation_schemas import validate_operation_request
        validate_operation_request(OP, parameters, **context)
        overlap = {k: v for k, v in parameters.items() if k != "observe_distance"}
        stale = dict(context, expected_update_stamp=context["expected_update_stamp"] + 1)
        cases = [("distance", parameters, context, False), ("overlap", overlap, context, False),
                 ("stale", parameters, stale, True)]
        results = {}
        for name, params, ctx, rejected in cases:
            rid = str(uuid.uuid4())
            event = dict(transport="cli", case=name, request_id=rid, parameters=params, context=ctx)
            record["events"].append(event)
            payload = run_cli(endpoint, session_id, params, ctx, rid, event)
            require(payload.get("request_id") == rid and not payload.get("replayed"), "CLI request correlation")
            require(event["exit_code"] == (1 if rejected else 0), "CLI exit code")
            result = {k: v for k, v in payload.items() if k != "request_id"}
            check_result(result, params, ctx, session_id, rid, rejected=rejected)
            results["cli", name] = result
        mcp_event = dict(transport="mcp-process")
        record["events"].append(mcp_event)
        with Stdio(endpoint, session_id, mcp_event) as client:
            init = client.request("initialize", dict(protocolVersion="2024-11-05", capabilities={},
                                  clientInfo=dict(name="swcli-scan-verifier", version="1")), 1)
            require(init["serverInfo"]["name"] == "swcli", "unexpected MCP server")
            client.send(dict(jsonrpc="2.0", method="notifications/initialized"))
            tools = client.request("tools/list", {}, 2)
            require("execute" in {tool["name"] for tool in tools["tools"]}, "MCP execute missing")
            for index, (name, params, ctx, rejected) in enumerate(cases, 3):
                rid = str(uuid.uuid4())
                args = dict(operation=OP, parameters=params, session_id=session_id, request_id=rid, **ctx)
                reply = client.request("tools/call", dict(name="execute", arguments=args), index)
                payload = reply["structuredContent"]
                event = dict(transport="mcp", case=name, request_id=rid, response=payload,
                             is_error=reply.get("isError", False))
                record["events"].append(event)
                require(payload.get("request_id") == rid and not payload.get("replayed"), "MCP request correlation")
                check_wire(payload, params, ctx, session_id, rid)
                require(payload.get("success") is (not rejected) and event["is_error"] is rejected, "MCP status")
                if rejected:
                    require(payload.get("error", {}).get("code") == "DocumentUpdateConflict",
                            "MCP stale stamp error")
                    require("result" not in payload and not payload.get("outcome_unknown"),
                            "stale request reached operation handler")
                else:
                    result = payload["result"]
                    check_result(result, params, ctx, session_id, rid)
                    results["mcp", name] = result
        for name in ("distance", "overlap"):
            require(equivalent(results["cli", name], results["mcp", name]), name + " transport mismatch")
            record["comparisons"].append(name + ": CLI/MCP equivalent")
        for transport in ("cli", "mcp"):
            distance = dict(results[transport, "distance"])
            distance.pop("observe_distance")
            distance.pop("distance_observations")
            require(equivalent(distance, results[transport, "overlap"]), transport + " distance/overlap mismatch")
            record["comparisons"].append(transport + ": distance/overlap equivalent")
        record["success"] = True
        return record
    except BaseException as exc:
        record["first_error"] = dict(type=type(exc).__name__, message=str(exc))
        raise
