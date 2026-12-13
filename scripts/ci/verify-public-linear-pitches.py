"""Write four disposable parts. A fresh reader host must independently verify them."""
import argparse
import importlib
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gate_support.assembly_target_public_plan import digest, durable, require
from gate_support.public_linear_pitches import CASES, OP, edges, snapshot, trace
from swcli.result_schemas import validate_operation_result

public = importlib.import_module("verify-public-next")


def send(client, case, params, context):
    route = case[:3]
    label = case+"-pattern"
    rid = str(uuid.uuid4())
    args = dict(operation=OP, parameters=params, request_id=rid, session_id=client.session, **context)
    durable(client.root / (label+".intent.json"), dict(surface=route, arguments=args))
    if route == "sdk":
        body = dict(client.client.feature.linear_pattern(request_id=rid, **params, **context).raw)
    else:
        require(route == "mcp", "unexpected client")
        body, presentation = client.stdio.call("execute", args)
        durable(client.root / (label+".mcp.json"), presentation)
    durable(client.root / (label+".json"), body)
    require(body["request_id"] == rid and body["success"] is True and not body.get("replayed"),
            "failed or replayed pattern")
    client.surfaces.add(route)
    return body["result"]


def write(client, case, pitch):
    def cli(label, *args, **opts):
        return client.cli(case+"-"+label, *args, **opts)

    part = client.root / (case+".SLDPRT")
    require(not part.exists() and not part.is_symlink(), "use a new part")
    created = cli("create", "document", "create", "--type", "part")["document"]
    doc = created["document_id"]
    target = ["--document", doc]
    pending = target.copy()
    try:
        require(not created["path"] and created["current"] and created["active"], "expected new active part")
        lease = cli("lease", "document", "lease", "acquire", *target, "--ttl-seconds", "600")["lease"]
        require(lease["document_id"] == doc and lease["session_id"] == client.session, "wrong lease")
        pending.extend(["--lease", lease["lease_id"]])

        def change(label, state, *args):
            require(state["document_id"] == doc and type(state["update_stamp"]) is int, "wrong seed target")
            r = cli(label, *args, *pending, "--if-update-stamp", str(state["update_stamp"]))
            require(r["document"]["document_id"] == doc and r["geometry_verification"]["passed"],
                    "seed geometry not verified")
            return r

        rect = change("rect", created, "sketch", "rectangle", "--plane", "front",
                      "--width-mm", "60", "--height-mm", "30", "--center-x-mm", "0", "--center-y-mm", "0")
        boss = change("boss", rect["document"], "feature", "extrude", rect["sketch"]["sketch_id"],
                      "--depth-mm", "10")
        circle = change("circle", boss["document"], "sketch", "circle", "--plane", "front",
                        "--radius-mm", "2", "--center-x-mm", "0", "--center-y-mm", "0")
        cut = change("seed", circle["document"], "feature", "cut-extrude", circle["sketch"]["sketch_id"],
                     "--depth-mm", "4")
        seed = cut["feature"]
        before = cut["document"]
        stamp = before["update_stamp"]
        listed = cli("edges", "entity", "list", "--kind", "edge", *target)
        require(listed["document"] == before, "edge observation changed part")
        edge = edges(listed["entities"], 15)

        def pattern(label, seed_id=seed["feature_id"], direction=edge, step=pitch,
                    count=3, expected_stamp=stamp, error=None):
            row = cli(label, "feature", "linear-pattern", seed_id, direction, "--pitch-mm", str(step),
                      "--total-instances", str(count), *pending, "--if-update-stamp", str(expected_stamp),
                      expected=1 if error else 0)
            if error:
                require(row["error"]["type"] == error, "unexpected refusal")
                if error == "RuntimeError":
                    require(row["mutation"] == dict(attempted=False, creation_returned=False,
                                                     may_have_changed=False)
                            and row["cleanup_errors"] == [] and row["document"] == before, "target changed")
            return row

        if case == "cli8":
            baseline = snapshot(cli, "control", target, before, seed["name"])
            pattern("pitch9", step=9, error="ValueError")
            pattern("negative", step=-8, error="ValueError")
            pattern("count4", count=4, error="ValueError")
            pattern("stale", expected_stamp=stamp+1, error="DocumentUpdateConflict")
            pattern("wrong-seed", seed_id=boss["feature"]["feature_id"], error="RuntimeError")
            pattern("wrong-edge", direction=edges(listed["entities"], -15), error="RuntimeError")
            require(snapshot(cli, "unchanged", target, before, seed["name"]) == baseline,
                    "controls changed one-hole fixture")
        params = dict(feature_id=seed["feature_id"], entity_id=edge, pitch_mm=pitch, total_instances=3)
        context = dict(document_id=doc, expected_update_stamp=stamp, lease_id=lease["lease_id"])
        result = pattern("pattern") if case.startswith("cli") else send(client, case, params, context)
        validate_operation_result(OP, {k: v for k, v in result.items() if k != "request_id"})
        current = result["document"]
        require(result["ok"] and all(result[k] == v for k, v in params.items())
                and result["session_id"] == client.session and current["document_id"] == doc
                and current["modified"] and current["update_stamp"] != stamp, "pattern target or stamp mismatch")
        feature = result["feature"]["name"]
        observed = snapshot(cli, "writer", target, current, seed["name"], feature, pitch)
        saved = cli("save", "document", "save-as", str(part), *pending,
                    "--if-update-stamp", str(current["update_stamp"]))
        require(saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
                and not saved.get("warnings") and saved["document"]["document_id"] == doc
                and not saved["document"]["modified"] and part.samefile(saved["document"]["path"])
                and part.stat().st_size >= 512, "native save failed")
        sha = digest(part)
        args = pending.copy()
        pending.clear()
        require(cli("close", "document", "close", *args)["closed"]
                and cli("empty", "document", "list")["count"] == 0 and digest(part) == sha, "close failed")
        return dict(case=case, pitch_mm=pitch, seed=seed["name"], pattern=feature, sha256=sha,
                    holes=observed["holes"], metrics=observed["metrics"])
    except Exception:
        if pending:
            try:
                cli("discard", "document", "close", *pending, "--discard")
            except Exception as exc:
                print(f"writer cleanup failed: {exc}", file=sys.stderr)
        raise


def scenario(root, endpoint, session, cli):
    require(cli("catalog-before", "document", "list")["count"] == 0, "initial documents")
    client = public.Clients(root, endpoint, session, cli)
    try:
        cases = [write(client, case, pitch) for case, pitch in CASES]
        require(client.surfaces == {"sdk", "mcp"}, "missing transport")
        return dict(cases=cases, native=trace(root, reader=False))
    finally:
        first_error = sys.exc_info()[1]
        try:
            try:
                client.stdio.close()
            finally:
                durable(root / "mcp-info.json", client.stdio.info)
        except Exception as exc:
            if first_error is None:
                raise
            print(f"MCP cleanup failed: {exc}", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    host = importlib.import_module("verify-cli-batch")
    raise SystemExit(host.run_host(parser.parse_args().output, scenario, "public"))
