"""Run the profile-diameter fixture with CLI and MCP link-diameter requests.

The caller owns both hosts and the raw evidence sink. Reader stages use the
same SDK path as verify_profile_diameters and do not start child clients.
"""

import json
from uuid import uuid4

from swcli.linked_diameter import validate_reply
from swcli.result_schemas import validate_operation_result
from swcli.sdk.runtime import Response

from verify_hub_sdk import require
from verify_profile_diameters import run_stage as run_sdk_stage
from verify_scan_transports import Stdio, invoke_cli


OPERATION = "sketch.link-diameter"
# Alternate the four negative requests independently from the two writes.
_REQUESTS = (
    ("wrong-profile", "cli", "create", "ValueError"),
    ("cross-profile", "mcp", "create", "ValueError"),
    ("outside-profile", "cli", "create", "ValueError"),
    ("create", "cli", "create", None),
    ("stale-profile", "mcp", "set", "ProfileReferenceStale"),
    ("set", "mcp", "set", None),
)
_CONTEXT = ("document_id", "expected_update_stamp", "lease_id")


def arguments(params, context):
    return ["sketch", "link-diameter", params["sketch_id"], "--mode", params["mode"],
            "--profile-id", params["profile_id"], "--segment-ids",
            json.dumps(params["segment_ids"], allow_nan=False, separators=(",", ":")),
            "--from-mm", str(params["from_mm"]), "--diameter-mm", str(params["diameter_mm"]),
            "--document", context["document_id"], "--if-update-stamp", str(context["expected_update_stamp"]),
            "--lease", context["lease_id"], "--json"]


def _natural_exit(event, exit_code):
    require(type(event.get("pid")) is int and event["pid"] > 0 and event.get("exit_code") == exit_code
            and not any(event.get(key) for key in ("timeout", "terminated", "killed")),
            "unexpected client process identity or exit")


def _check_result(result, request, expected_error):
    params = request["parameters"]
    require(result["action"] == OPERATION and result["ok"] is (expected_error is None)
            and result["session_id"] == request["session_id"]
            and result["document"]["document_id"] == request["document_id"]
            and result["document"]["active"] is True
            and result["before_update_stamp"] == request["expected_update_stamp"]
            and all(result[key] == value for key, value in params.items()), "wrong link-diameter receipt identity")
    if expected_error is not None:
        require(result["error"]["type"] == expected_error
                and result["document"]["update_stamp"] == request["expected_update_stamp"]
                and result["attempted"] is result["setter_attempted"] is result["may_have_changed"] is False
                and result["added_pairs"] == 0 and not result["cleanup_errors"],
                "refusal did not prove unchanged state")
    else:
        require(result["document"]["update_stamp"] == result["final_update_stamp"] > request["expected_update_stamp"],
                "write did not bind its final stamp")


def _invoke(client, step, params, context, record):
    label, transport, _, expected_error = step
    argv = arguments(params, context)
    request = dict(operation=OPERATION, parameters=params, session_id=client.session_id,
                   request_id=str(uuid4()), **context)
    event, payload = {}, None
    if record:
        record(profile_diameter_intent=label, transport=transport, expected_error=expected_error, request=request)
    try:
        if transport == "cli":
            payload = invoke_cli(client.endpoint, client.session_id, argv, request["request_id"], event)
            _natural_exit(event, int(expected_error is not None))
            require(payload.get("request_id") == request["request_id"] and not payload.get("replayed")
                    and not payload.get("outcome_unknown"), "CLI request was uncorrelated, replayed or uncertain")
            result = {key: value for key, value in payload.items() if key not in ("request_id", "replayed")}
            validate_operation_result(OPERATION, result)
            # CLI emits a validated flat result. Supply only the envelope fields
            # the shared fixture needs, and preserve the flat receipt separately.
            normalized = dict(request_id=request["request_id"], success=result["ok"], result=result)
        else:
            with Stdio(client.endpoint, client.session_id, event) as rpc:
                init = rpc.request("initialize", dict(protocolVersion="2024-11-05", capabilities={},
                                                     clientInfo=dict(name="swcli-diameter-verifier", version="1")), 1)
                require(init["serverInfo"]["name"] == "swcli", "unexpected MCP stdio server")
                rpc.send(dict(jsonrpc="2.0", method="notifications/initialized"))
                payload = rpc.request("tools/call", dict(name="execute", arguments=request), 2)
            _natural_exit(event, 0)
            require(payload.get("isError", False) is (expected_error is not None), "unexpected MCP tool status")
            normalized = payload["structuredContent"]
            require(not normalized.get("replayed") and not normalized.get("outcome_unknown"),
                    "MCP request was replayed or uncertain")
            validate_reply(OPERATION, normalized, request)
            result = normalized["result"]
        _check_result(result, request, expected_error)
        return Response(normalized)
    finally:
        if record:
            record(profile_diameter_transport=label, transport=transport, request_id=request["request_id"],
                   event=event, response=payload)


class _Sketch:
    def __init__(self, client, record):
        self.client = client
        self.record = record
        self.submitted = 0

    def __getattr__(self, name):
        return getattr(self.client.sketch, name)

    def link_diameter(self, **request):
        require(self.submitted < len(_REQUESTS), "fixture attempted an extra diameter request")
        step = _REQUESTS[self.submitted]
        require(request["mode"] == step[2], "diameter fixture request order changed")
        context = {key: request.pop(key) for key in _CONTEXT}
        self.submitted += 1
        return _invoke(self.client, step, request, context, self.record)


class _Client:
    def __init__(self, client, record):
        self.client = client
        self.sketch = _Sketch(client, record)

    def __getattr__(self, name):
        return getattr(self.client, name)


def run_stage(client, path, expected_sha=None, record=None, *, previous=None):
    """Run the shared writer with six child calls, or its SDK-only reader."""
    if previous is not None:
        return run_sdk_stage(client, path, expected_sha, record, previous=previous)
    adapter = _Client(client, record)
    result = run_sdk_stage(adapter, path, expected_sha, record)
    require(adapter.sketch.submitted == len(_REQUESTS), "diameter fixture did not exercise every client request")
    return result
