"""F17 Windows candidate smoke: three real public routes and a fresh reader host.

Not wired into CI. Codex must explicitly schedule on an isolated Windows x64
runner. Success means this smoke only; full definition/reference read-only reopen
and TLB/value calibration remain separate acceptance requirements.
"""
import argparse
from functools import partial
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support.assembly_target_public_plan import digest, durable, require
from swcli.fillet_radius_contract import OPERATION, close, supported_radius, volume
from swcli.result_schemas import validate_operation_result

public = importlib.import_module("verify-public-next")
fillets = importlib.import_module("verify-fillets")
host = importlib.import_module("verify-cli-batch")
ROUTES = ("cli", "sdk", "mcp")


class Clients(public.Clients):
    def sdk(self, label, operation, parameters, **context):
        require(operation == OPERATION, "unexpected typed edit")
        durable(self.root / (label + ".intent.json"), dict(surface="sdk", operation=operation,
                parameters=parameters, session_id=self.session, **context))
        response = dict(self.client.feature.set_fillet_radius(**parameters, **context).raw)
        durable(self.root / (label + ".json"), response)
        require(response["success"] is True and response["result"]["ok"] is True
                and not response.get("replayed"), "typed SDK edit failed")
        self.surfaces.add("sdk")
        return response["result"]


def _trace(root, success_labels, refused_labels):
    requests = {}
    for label in success_labels + refused_labels:
        body = json.loads((root / (label + ".json")).read_bytes())
        requests[label] = body["request_id"]
    events = []
    for line in (root / "daemon.stderr").read_bytes().splitlines():
        if b"swcli.native-call" in line:
            event = json.loads(line)
            if event["operation"] == OPERATION:
                events.append(event)
    dangerous = {"set.DefaultRadius", "ModifyDefinition", "CreateFeature", "Initialize", "set.Edges"}
    for label, request in requests.items():
        rows = [e for e in events if e["request_id"] == request and e["call"] in dangerous]
        wanted = ["set.DefaultRadius", "ModifyDefinition"] if label in success_labels else []
        require([e["call"] for e in rows if e["phase"] == "begin"] == wanted
                and [e["call"] for e in rows if e["phase"] == "end"] == wanted
                and not any(e["phase"] == "error" for e in rows), "unexpected or incomplete mutation trace: " + label)
    require(len(set(requests.values())) == len(requests), "request IDs must not be reused")
    return requests


def _check_saved_edit(saved, doc, path, stamp):
    before, after = saved["document"], saved["document_after"]
    require(saved["action"] == "document.save" and saved["ok"] is True and saved["api_saved"] is True
            and all(type(saved[k]) is int and saved[k] == 0 for k in ("save_errors", "save_warnings"))
            and before["document_id"] == doc and after.get("document_id", doc) == doc
            and before["modified"] is True and after["modified"] is False
            and all(row["path"] == str(path) and row["type"] == 1 and row["update_stamp"] == stamp
                    for row in (before, after)), "edited fillet native save failed")


def writer(root, endpoint, session, cli, *, radius_mm=3):
    require(supported_radius(radius_mm), "unsupported target fillet radius")
    require(cli("initial", "document", "list")["count"] == 0, "initial documents are not empty")
    client = Clients(root, endpoint, session, cli)
    results, passed, rejected = [], [], []
    try:
        for route in ROUTES:
            def command(label, *args, **kwargs):
                return cli(route + "-" + label, *args, **kwargs)
            doc = command("create", "document", "create", "--type", "part")["document"]["document_id"]
            target = ["--document", doc]
            lease = command("lease", "document", "lease", "acquire", *target, "--ttl-seconds", "1800")["lease"]["lease_id"]
            owned = target + ["--lease", lease]
            sketch = command("rectangle", "sketch", "rectangle", "--plane", "front", "--width-mm", "40", "--height-mm", "30", *owned)
            command("extrude", "feature", "extrude", sketch["sketch"]["sketch_id"], "--depth-mm", "10", *owned)
            edges = command("edges", "entity", "list", "--kind", "edge", *target)
            edge = fillets.fixture_edge(edges["entities"])
            created = command("fillet", "feature", "fillet", edge, "--radius-mm", "2", *owned,
                              "--if-update-stamp", str(edges["document"]["update_stamp"]))
            require(not created.get("warnings"), "2 mm creation did not issue edit authority")
            feature = created["feature"]["feature_id"]
            path = root / (route + "-fillet.SLDPRT")
            require(not path.exists(), "refuse existing native fixture")
            saved = command("save-baseline", "document", "save-as", str(path), *owned)
            require(saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
                    and not saved["document"]["modified"], "2 mm baseline save failed")
            stamp = saved["document"]["update_stamp"]
            args = ["feature", "set-fillet-radius", feature, "--radius-mm", str(radius_mm), *owned]
            stale = command("stale", *args, "--if-update-stamp", str(stamp + 1), expected=1)
            require(stale["error"]["type"] == "DocumentUpdateConflict", "wrong stale-stamp refusal")
            invalid = command("radius", "feature", "set-fillet-radius", feature, "--radius-mm", "30", *owned,
                              "--if-update-stamp", str(stamp), expected=1)
            require(invalid["ok"] is False, "out-of-slice radius accepted")
            rejected.append(route + "-stale")  # invalid radius can fail client-side without a request ID
            before = command("before", "document", "inspect", *target)["document"]
            require(before["update_stamp"] == stamp and not before["modified"], "prewrite refusals changed part")
            context = dict(document_id=doc, expected_update_stamp=stamp, lease_id=lease)
            old_edges = command("old-edges", "entity", "list", "--kind", "edge", *target)["entities"]
            if route == "cli":
                changed = command("edit", *args, "--if-update-stamp", str(stamp))
            else:
                changed = getattr(client, route)(route + "-edit", OPERATION,
                                                 dict(feature_id=feature, radius_mm=radius_mm), **context)
            validate_operation_result(OPERATION, {k: v for k, v in changed.items() if k != "request_id"})
            require(changed["radius_mm"] == radius_mm and changed["feature_id"] == feature
                    and changed["document"]["document_id"] == doc, "edit target differs")
            require(changed["native_acceptance"] is False and changed["ticket_consumed"] is True,
                    "candidate must not self-certify native acceptance")
            passed.append(route + "-edit")
            again = command("repeat", *args, "--if-update-stamp", str(changed["document"]["update_stamp"]), expected=1)
            require(again["error"]["type"] == "FilletEditSourceMismatch", "second edit not refused")
            rejected.append(route + "-repeat")
            stale_edge = command("stale-edge", "entity", "inspect", old_edges[0]["entity_id"], "--kind", "edge", *target, expected=1)
            require(stale_edge["error"]["type"] == "EntityReferenceStale", "old topology handle survived")
            saved = command("save-edited", "document", "save", *owned)
            _check_saved_edit(saved, doc, path, changed["document"]["update_stamp"])
            sha = digest(path)
            command("close", "document", "close", *owned)
            results.append(dict(route=route, path=str(path), sha256=sha, result=changed))
        require(client.surfaces == {"sdk", "mcp"}, "missing public route")
        require(cli("final", "document", "list")["count"] == 0, "writer retained open documents")
        return dict(cases=results, requests=_trace(root, passed, rejected), native_acceptance=False)
    finally:
        # No feature deletion, repair, save retry or automatic discard on failure.
        # The owning host harness records first error and natural/forced exit.
        try:
            client.stdio.close()
        finally:
            durable(root / "mcp-info.json", client.stdio.info)


def reader(source, *, radius_mm=3):
    require(supported_radius(radius_mm), "unsupported target fillet radius")
    def scenario(root, endpoint, session, cli):
        report = json.loads((source / "report.json").read_bytes())
        require(report["success"] is True, "writer host did not finish naturally")
        require(cli("initial", "document", "list")["count"] == 0, "reader host not empty")
        results = []
        cases = report["business"]["cases"]
        require(tuple(case["route"] for case in cases) == ROUTES, "missing or repeated writer route")
        for case in cases:
            route, path = case["route"], Path(case["path"])
            require(case["result"]["radius_mm"] == radius_mm, "writer radius differs from reader target")
            require(digest(path) == case["sha256"], "saved file changed before reader")
            opened = cli(route + "-open", "document", "open", str(path), "--read-only", "--mode", "resolved")
            doc, mode = opened["document"], opened["open_mode"]
            require(mode["actual_read_only"] is True and mode["actual"] == "resolved"
                    and mode["view_only"] is False and mode["matches_request"] is True
                    and doc["modified"] is False and os.path.samefile(doc["path"], path)
                    and opened["api_errors"] == opened["api_warnings"] == 0,
                    "actual read-only mode not proved")
            target = ["--document", doc["document_id"]]
            metrics = cli(route + "-measure", "document", "measure", *target)["metrics"]
            require(close(metrics["volume_mm3"], volume(radius_mm)), "reader volume differs")
            faces = cli(route + "-faces", "entity", "list", "--kind", "face", *target)["entities"]
            cylinders = [f["surface_geometry"]["cylinder"] for f in faces if f["surface_kind"] == "cylinder"]
            require(len(faces) == 7 and len(cylinders) == 1 and close(cylinders[0]["radius_mm"], radius_mm),
                    "reader cylinder differs")
            after = cli(route + "-after", "document", "inspect", *target)["document"]
            require(after["update_stamp"] == doc["update_stamp"] and not after["modified"], "reader changed model state")
            cli(route + "-close", "document", "close", *target)
            require(digest(path) == case["sha256"], "read-only reader changed file bytes")
            results.append(dict(route=route, sha256=case["sha256"], radius_mm=cylinders[0]["radius_mm"],
                                volume_mm3=metrics["volume_mm3"], geometry_smoke=True))
        return dict(cases=results, native_acceptance=False,
                    pending="independent full definition/persistent-reference/adjacency/tangency reopen collector")
    return scenario


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--radius-mm", type=float, default=3,
                        help="Target radius in mm: 0.1 through 0.3 inclusive, 1.5, 2.5 or 3 (default).")
    args = parser.parse_args(argv)
    if not supported_radius(args.radius_mm):
        parser.error("unsupported --radius-mm (expected 0.1 through 0.3 inclusive, 1.5, 2.5 or 3)")
    require(sys.platform == "win32" and sys.flags.isolated and re.fullmatch(r"[0-9a-f]{40}", args.expected_head),
            "explicit Windows python -I and full expected SHA required")
    checkout = Path(__file__).resolve().parents[2]
    actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip()
    require(actual == args.expected_head, "candidate SHA differs")
    require(not subprocess.check_output(["git", "status", "--porcelain", "--", "src", "scripts/ci", ".github/workflows"], cwd=checkout),
            "execution sources changed")
    import swcli
    installed = Path(swcli.__file__).parent
    # Compare all tracked product Python files, not merely the package version.
    tracked = subprocess.check_output(["git", "ls-files", "src/swcli"], cwd=checkout, text=True).splitlines()
    for name in tracked:
        if name.endswith(".py"):
            relative = Path(name).relative_to("src/swcli")
            require(digest(checkout / name) == digest(installed / relative), "installed candidate differs: " + name)
    output = args.output
    reader_output = output.with_name(output.name + "-reader")
    require(output.is_absolute() and output.parent.resolve() == Path(os.environ["RUNNER_TEMP"]).resolve()
            and not output.exists() and not reader_output.exists(), "fresh directories under RUNNER_TEMP required")
    code = host.run_host(output, partial(writer, radius_mm=args.radius_mm), "f17-writer")
    if code:
        return code
    return host.run_host(reader_output, reader(output, radius_mm=args.radius_mm), "f17-reader")


if __name__ == "__main__":
    raise SystemExit(main())
