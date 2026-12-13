"""Three single-use native plate depth edits with independent saved-part readbacks."""

import argparse
from functools import partial
import importlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gate_support.assembly_target_public_plan import durable, require
from gate_support.public_capsule_depth import ROUTES, verify_trace
from gate_support.public_next_trace import verify_edits
from gate_support.public_plate import exercise, verify_metrics
from swcli.result_schemas import validate_operation_result

sizes = importlib.import_module("verify-public-plate-sizes")
public = importlib.import_module("verify-public-next")


class Clients(sizes.PlateClients):
    # Keep typed plate creation via the SDK. Use the normal stdio transport
    # instead of the asymmetric plate's geometry-specific negative controls.
    mcp = public.Clients.mcp


def edit(client, route, feature_id, doc, token, stamp, params, *, depth=10):
    label = route + "-edit"
    arguments = dict(feature_id=feature_id, depth_mm=depth)
    context = dict(document_id=doc, lease_id=token, expected_update_stamp=stamp)
    if route == "cli":
        target = ["--document", doc]
        before = client.cli("edit-before", "document", "inspect", *target)["document"]
        require(before["update_stamp"] == stamp, "creation stamp changed")
        args = ["feature", "set-depth", feature_id, *target, "--lease", token, "--depth-mm"]
        for name, value, cas, error in (
            ("stale", depth, stamp + 1, "DocumentUpdateConflict"),
            ("unsupported", 9, stamp, "UnsupportedDepthProfile"),
        ):
            refusal = client.cli("edit-" + name, *args, str(value), "--if-update-stamp", str(cas), expected=1)
            require(refusal["error"]["type"] == error, "unexpected depth refusal")
            after = client.cli("after-" + name, "document", "inspect", *target)["document"]
            require(after == before, "rejected edit changed the plate")
        result = client.cli(label, *args, str(depth), "--if-update-stamp", str(stamp))
    elif route == "sdk":
        durable(client.root / (label + ".intent.json"), dict(method="feature.set_depth", **arguments, **context))
        body = dict(client.client.feature.set_depth(**arguments, **context).raw)
        durable(client.root / (label + ".json"), body)
        require(body["success"] is True and not body.get("replayed"), "SDK depth edit failed or replayed")
        result = body["result"]
    else:
        result = client.mcp(label, "feature.set-depth", arguments, **context)
    validate_operation_result("feature.set-depth", {k: v for k, v in result.items() if k != "request_id"})
    require(result["ok"] and not result.get("warnings") and result["feature_id"] == feature_id
            and result["document"]["document_id"] == doc and result["document"]["modified"]
            and result["depth_changed"] and result["rebuilt"] and all(result["mutation"].values())
            and result["before_depth_mm"] == 1 and result["definition_after"]["depth_mm"] == depth
            and result["selection_checks"]["preflight"]["observation"]["before"]["update_stamp"] == stamp,
            "depth change not proved")
    verify_metrics(result["measurement_before"], params)
    verify_metrics(result["measurement_after"], dict(params, depth_mm=depth))
    if route == "cli":
        current = client.cli("before-repeat", "document", "inspect", *target)["document"]
        repeat = client.cli("repeat", *args, str(10 if depth == 5 else 5),
                            "--if-update-stamp", str(current["update_stamp"]), expected=1)
        require(repeat["error"]["type"] == "UnsupportedDepthProfile", "unexpected repeat refusal")
        require(client.cli("after-repeat", "document", "inspect", *target)["document"] == current,
                "rejected repeated edit changed document state")
    return result


def scenario(root, endpoint, session, cli, *, depth=10):
    require(cli("catalog-before", "document", "list")["count"] == 0, "initial documents")
    client = Clients(root, endpoint, session, cli)
    try:
        source = sizes.plate(40, 20, (12, 0, 3), (-12, 0, 3))
        source["depth_mm"] = 1
        cases = [exercise(client, root, route, source, edit=partial(edit, depth=depth)) for route in ROUTES]
        require(client.surfaces == {"sdk", "mcp"} and cli("catalog-after", "document", "list")["count"] == 0,
                "missing transports or open documents")
        created, edited = verify_edits(root, "plate"), verify_trace(root)
        require(created["worker_pid"] == edited["worker_pid"]
                and not set(created["requests"].values()).intersection(edited["requests"]),
                "worker changed or duplicate public request")
        return dict(target_depth_mm=depth, cases=cases, creation=created, edits=edited)
    finally:
        try:
            client.stdio.close()
        finally:
            durable(root / "mcp-info.json", client.stdio.info)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--depth-mm", type=int, choices=(5, 10), default=10)
    args = parser.parse_args()
    host = importlib.import_module("verify-cli-batch")
    raise SystemExit(host.run_host(args.output, partial(scenario, depth=args.depth_mm), "public-plate-edit"))
