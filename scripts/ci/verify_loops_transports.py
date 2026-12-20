"""Check separate Top and Right profiles through CLI and MCP in one fresh part."""

from collections import Counter
import json
import math
from uuid import uuid4

from swcli.result_schemas import validate_operation_result
from swcli.revolve_geometry import calibrated_revolve_plane
from swcli.sdk import Client

from verify_scan_transports import Stdio, invoke_cli, require


def outline(*points):
    return dict(start_mm=dict(zip("xy", points[0])),
                segments=[dict(kind="line", end_mm=dict(zip("xy", p))) for p in (*points[1:], points[0])])


def sample(transport):
    if transport == "cli":
        # Pure lines, opposite windings. The hole belongs only to the second loop.
        left = outline((-20, 0), (-10, 0), (-15, 10))
        right = outline((0, 0), (0, 8), (12, 8), (12, 0))
        right["holes"] = [dict(center_mm=dict(x=4, y=4), radius_mm=2)]
        return dict(plane="top", loops=[left, right]), [1, 3, 4], 146 - 4 * math.pi
    require(transport == "mcp", "unknown transport")
    # A radius-6 semicircle closed by its diameter, plus a separate triangle.
    left = outline((0, -6), (0, 6))
    left["segments"][0].update(kind="arc", center_mm=dict(x=0, y=0), direction="ccw")
    right = outline((10, 0), (16, 0), (13, 4))
    return dict(plane="right", loops=[left, right]), [2, 3], 18 * math.pi + 12


def arguments(params, ctx):
    return ["sketch", "loops", "--document", ctx["document_id"],
            "--if-update-stamp", str(ctx["expected_update_stamp"]), "--lease", ctx["lease_id"],
            "--plane", params["plane"], "--loops", json.dumps(params["loops"], allow_nan=False),
            "--json"]


def _create(client, transport, params, ctx, record):
    result = call_client(client, transport, "sketch.loops", params, ctx, arguments(params, ctx), record)
    require(result["document"]["modified"] and result["document"]["update_stamp"] >= ctx["expected_update_stamp"]
            and result["plane"] == params["plane"] and result["dimensions"]["loops"] == params["loops"],
            "wrong sketch or document")
    return result


def call_client(client, transport, operation, params, ctx, argv, record):
    """Use the same daemon session and keep client exit evidence for each call."""
    require(transport in ("cli", "mcp"), "unknown client")
    rid, event = str(uuid4()), {}
    record(intent=transport, operation=operation, request_id=rid, parameters=params, document_id=ctx["document_id"],
           stamp=ctx["expected_update_stamp"])
    try:
        if transport == "cli":
            payload = invoke_cli(client.endpoint, client.session_id, argv, rid, event)
            require(event["exit_code"] == 0 and not event.get("terminated"), "CLI failed")
            result = {k: v for k, v in payload.items() if k != "request_id"}
        else:
            with Stdio(client.endpoint, client.session_id, event) as rpc:
                init = rpc.request("initialize", dict(protocolVersion="2024-11-05", capabilities={},
                                   clientInfo=dict(name="swcli-loop-verifier", version="1")), 1)
                require(init["serverInfo"]["name"] == "swcli", "unexpected MCP server")
                rpc.send(dict(jsonrpc="2.0", method="notifications/initialized"))
                params_mcp = dict(operation=operation, parameters=params, request_id=rid,
                                  session_id=client.session_id, **ctx)
                reply = rpc.request("tools/call", dict(name="execute", arguments=params_mcp), 2)
                payload = reply["structuredContent"]
                require(not reply.get("isError") and payload.get("success") is True, "MCP failed")
                result = payload["result"]
        require(payload.get("request_id") == rid and not payload.get("replayed"), "wrong request")
        validate_operation_result(operation, result)
        require(result["ok"] and result["session_id"] == client.session_id
                and result["document"]["document_id"] == ctx["document_id"]
                and result["document"]["active"], "wrong session or document")
        return result
    finally:
        for item in event.get("messages", ()):
            args = item.get("sent", {}).get("params", {}).get("arguments", {})
            if "lease_id" in args:
                args["lease_id"] = "<lease>"
        record(transport=transport, event=event)


def check_inspection(info, id_, ctx, plane, sizes):
    doc = info["document"]
    rows = info["segments"]
    require(info["sketch"]["sketch_id"] == id_ and info["geometry_complete"] and not info["editing"]
            and doc["document_id"] == ctx["document_id"] and doc["update_stamp"] == ctx["expected_update_stamp"]
            and doc["active"] and doc["modified"] and calibrated_revolve_plane(info["model_to_sketch_transform"]) == plane
            and info["profile_segment_count"] == info["segment_count"] == len(rows) == sum(sizes)
            and all(not r["construction"] for r in rows), "inspection changed or incomplete")
    groups = Counter(r["references"]["contour"] for r in rows)
    require(sorted(groups.values()) == sizes, "wrong native contour grouping")
    return set(groups)


def run(endpoint, record):
    client = Client(endpoint=endpoint)
    doc = client.document

    def receive(response):
        record(sdk=response.raw)
        require(not response.replayed, "unexpected SDK replay")
        return response.require_result()

    require(receive(doc.list())["count"] == 0, "exclusive empty daemon required")
    part = receive(doc.create(type="part"))["document"]
    ctx = dict(document_id=part["document_id"], expected_update_stamp=part["update_stamp"])
    lease = doc.lease.acquire(document_id=ctx["document_id"], ttl_seconds=240).require_result()["lease"]
    require(lease["session_id"] == client.session_id and lease["document_id"] == ctx["document_id"],
            "lease mismatch")
    sketches = {}
    for transport in ("cli", "mcp"):
        params, sizes, area = sample(transport)
        result = _create(client, transport, params, dict(ctx, lease_id=lease["lease_id"]), record)
        sid = result["sketch"]["sketch_id"]
        require(sid not in sketches and math.isclose(result["dimensions"]["area_mm2"], area,
                                                     rel_tol=0, abs_tol=1e-8), "aliased sketch or wrong area")
        sketches[sid] = (params["plane"], sizes)
        ctx["expected_update_stamp"] = result["document"]["update_stamp"]
    # Read both after the last write, so every new element ID has the same stamp.
    seen = set()
    for sid, (plane, sizes) in sketches.items():
        info = receive(client.sketch.inspect(sketch_id=sid, references=True, **ctx))
        contours = check_inspection(info, sid, ctx, plane, sizes)
        require(contours.isdisjoint(seen), "aliased contour IDs across sketches")
        seen.update(contours)
    require(receive(doc.close(discard=True, lease_id=lease["lease_id"], **ctx))["closed"]
            and receive(doc.list())["count"] == 0, "did not close the test part")
