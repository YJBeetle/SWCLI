"""Read one face chain via CLI, MCP stdio, then SDK on an already open part.

The caller owns the daemon, session, document and evidence sink. This probe
never changes the selected document, opens a model or starts SOLIDWORKS.
"""
from uuid import uuid4

from swcli.result_schemas import validate_operation_result
from swcli.surface_page import OP
from verify_scan_transports import Stdio, invoke_cli, require


def _read(client, context, transport, params, record):
    request = dict(operation=OP, parameters=params, session_id=client.session_id,
                   request_id=str(uuid4()), **context)
    event, response = {}, None
    try:
        if transport == "cli":
            args = ["entity", "surface-page", "--document", context["document_id"],
                    "--if-update-stamp", str(context["expected_update_stamp"]), "--json"]
            for key, value in params.items():
                args.extend(["--" + key.replace("_", "-"), str(value)])
            response = invoke_cli(client.endpoint, client.session_id, args, request["request_id"], event)
            result = {k: v for k, v in response.items() if k not in ("request_id", "replayed")}
        else:
            if transport == "mcp":
                with Stdio(client.endpoint, client.session_id, event) as rpc:
                    init = rpc.request("initialize", dict(protocolVersion="2024-11-05", capabilities={},
                                       clientInfo=dict(name="swcli-page-verifier", version="1")), 1)
                    require(init["serverInfo"]["name"] == "swcli", "unexpected MCP server")
                    rpc.send(dict(jsonrpc="2.0", method="notifications/initialized"))
                    payload = rpc.request("tools/call", dict(name="execute", arguments=request), 2)
                    require(not payload.get("isError"), "surface page rejected via MCP")
                    response = payload["structuredContent"]
            else:
                response = client.entity.surface_page(**context, **params, request_id=request["request_id"]).raw
            require(response["success"] is True, "surface page refused")
            result = response["result"]
        if transport != "sdk":
            require(event["exit_code"] == 0 and not any(event.get(k) for k in ("timeout", "terminated", "killed")),
                    "client did not exit cleanly")
        require(response["request_id"] == request["request_id"] and not response.get("replayed")
                and not response.get("outcome_unknown"), "uncorrelated or replayed response")
        validate_operation_result(OP, result)
        require(result["ok"] and result["session_id"] == client.session_id, "invalid surface page session")
        return result
    finally:
        record(transport=transport, request=request, response=response, event=event)


def traverse(client, document, record, *, expected_counts, page_size, surface_kind="all"):
    """Return matching positions and geometry. Continue past empty filtered pages."""
    ctx = dict(document_id=document["document_id"], expected_update_stamp=document["update_stamp"])
    params = dict(page_size=page_size, surface_kind=surface_kind)
    rows, tokens = [], set()
    offset = 0
    while offset < sum(expected_counts):
        transport = "cli" if offset == 0 else "mcp" if offset == page_size else "sdk"
        result = _read(client, ctx, transport, params, record)
        require(result["document"] == document and result["offset"] == offset
                and result["page_size"] == page_size and result["surface_kind"] == surface_kind
                and result["body_face_counts"] == expected_counts, "part, counts, filter or page order changed")
        rows.extend(result["faces"])
        offset += result["visited_count"]
        if result["has_more"]:
            token = result["next_cursor"]
            require(token not in tokens, "repeated continuation")
            tokens.add(token)
            params = {"cursor": token}
    require(offset == sum(expected_counts), "incomplete traversal")
    return rows
