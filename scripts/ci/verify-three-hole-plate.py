"""K20 hosted Windows candidate gate. Not run by portable CI; Codex schedules it.

Two owned host lifetimes: all three writers exit before a fresh reader starts.
The existing harness records first/cleanup errors, forced exits and native codes.
"""
import argparse
from copy import deepcopy
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import sys
import uuid
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support.assembly_target_public_plan import digest, durable, require
from swcli import three_hole_plate as contract
from swcli.result_schemas import validate_operation_result

public = importlib.import_module("verify-public-next")


class Clients(public.Clients):
    def sdk(self, label, operation, parameters, **context):
        method = {contract.OPERATION: self.client.feature.three_hole_plate,
                  contract.INSPECT: self.client.feature.three_hole_plate_inspect}[operation]
        rid = str(uuid.uuid4())
        durable(self.root / (label + ".intent.json"), dict(surface="sdk", operation=operation,
                parameters=parameters, context=context, request_id=rid))
        reply = method(**parameters, **context, request_id=rid)
        durable(self.root / (label + ".json"), dict(reply.raw))
        require(reply.ok and not reply.replayed and reply.request_id == rid, "SDK rejected/replayed/miscorrelated")
        self.surfaces.add("sdk")
        return reply.result


def checked_result(result, operation):
    validate_operation_result(operation, {k: v for k, v in result.items() if k != "request_id"})
    require(result["ok"] is True and result["qualification"] == contract.QUALIFICATION, "wrong candidate receipt")
    # Independently derived gold, not the production calculator.
    from math import pi
    area = 1200 - 14*pi
    gold = dict(volume_mm3=12000-140*pi, surface_area_mm2=3800+92*pi)
    for key, value in gold.items():
        require(abs(result["metrics"][key] - value) <= 1e-5, "independent metric mismatch: " + key)
    for key, value in zip("xyz", (66*pi/area, 49*pi/area, 5)):
        require(abs(result["metrics"]["centroid_mm"][key] - value) <= 1e-5, "independent centroid mismatch")


def inspect(client, route, label, feature_id, doc, stamp):
    if route == "cli":
        r = client.cli(label, "feature", "three-hole-plate-inspect", feature_id,
                       "--document", doc, "--if-update-stamp", str(stamp))
    else:
        r = getattr(client, route)(label, contract.INSPECT, dict(feature_id=feature_id),
                                  document_id=doc, expected_update_stamp=stamp)
    checked_result(r, contract.INSPECT)
    return r


def write_cases(root, endpoint, session, cli):
    require(cli("catalog-before", "document", "list")["count"] == 0, "documents already open")
    c = Clients(root, endpoint, session, cli)
    cases = []
    try:
        for route in ("cli", "sdk", "mcp"):
            def call(label, *args, **kwargs):
                return cli(route + "-" + label, *args, **kwargs)
            p = contract.parameters()
            doc = call("new", "document", "create", "--type", "part")["document"]["document_id"]
            target = ["--document", doc]
            token = call("lease", "document", "lease", "acquire", *target, "--ttl-seconds", "600")["lease"]["lease_id"]
            write_target = [*target, "--lease", token]
            before = call("before", "document", "inspect", *target)["document"]
            stamp = before["update_stamp"]
            creation = ["feature", "three-hole-plate", "--plane", "front", "--depth-mm", "10",
                        "--lower-left-mm", json.dumps(p["lower_left_mm"]),
                        "--upper-right-mm", json.dumps(p["upper_right_mm"]), "--holes", json.dumps(p["holes"]), *write_target]
            refused = call("stale", *creation, "--if-update-stamp", str(stamp+1), expected=1)
            require(refused["error"]["type"] == "DocumentUpdateConflict", "wrong stale refusal")
            require(call("stale-after", "document", "inspect", *target)["document"] == before, "stale request changed part")
            # The invalid geometric request must never enter native construction.
            bad = deepcopy(p); bad["holes"][0]["center_mm"]["x"] = 17
            if route == "sdk":
                try:
                    c.client.feature.three_hole_plate(**bad, document_id=doc, expected_update_stamp=stamp, lease_id=token)
                except ValueError as exc:
                    durable(root / "sdk-negative.json", dict(refused=True, error=str(exc)))
                else:
                    raise RuntimeError("SDK tangent accepted")
            elif route == "mcp":
                body, presentation = c.stdio.call("execute", dict(operation=contract.OPERATION,
                    parameters=bad, document_id=doc, expected_update_stamp=stamp, lease_id=token, session_id=session))
                durable(root / "mcp-negative.json", body)
                durable(root / "mcp-negative-presentation.json", presentation)
                require(body["success"] is False and presentation["isError"] is True and "result" not in body,
                        "MCP tangent accepted")
            else:
                rejected = creation.copy()
                rejected[rejected.index("--holes")+1] = json.dumps(bad["holes"])
                call("tangent", *rejected, "--if-update-stamp", str(stamp), expected=2)
            require(call("negative-after", "document", "inspect", *target)["document"] == before, "invalid input changed part")
            if route == "cli":
                result = call("create-plate", *creation, "--if-update-stamp", str(stamp))
            else:
                result = getattr(c, route)(route + "-create-plate", contract.OPERATION, p,
                    document_id=doc, expected_update_stamp=stamp, lease_id=token)
            checked_result(result, contract.OPERATION)
            seen = inspect(c, route, route + "-inspect", result["feature_id"], doc, result["update_stamp"])
            require(seen["sketch_id"] == result["sketch_id"], "wrong absorbed sketch handle")
            stable = call("stable", "document", "inspect", *target)["document"]
            # Current stamp cannot authorize another plate on an occupied part.
            repeated = call("repeat", *creation, "--if-update-stamp", str(stable["update_stamp"]), expected=1)
            require(repeated.get("modification_may_have_happened") is False, "repeat was not prewrite-refused")
            require(call("repeat-after", "document", "inspect", *target)["document"] == stable, "repeat changed part")
            path = root / (route + ".SLDPRT")
            require(not path.exists(), "output collision")
            saved = call("save", "document", "save-as", str(path), *write_target,
                         "--if-update-stamp", str(stable["update_stamp"]))
            require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                    and not saved.get("warnings") and not saved["document"]["modified"]
                    and path.is_file() and path.stat().st_size >= 512 and path.samefile(saved["document"]["path"]), "save failed")
            sha = digest(path)
            require(call("close", "document", "close", *write_target)["closed"], "writer close failed")
            require(call("empty", "document", "list")["count"] == 0 and digest(path) == sha, "writer not empty")
            cases.append(dict(route=route, path=str(path), sha256=sha, old_document_id=doc,
                              old_sketch_id=result["sketch_id"], old_feature_id=result["feature_id"]))
        durable(root / "cases.json", cases)
        return dict(cases=cases, trace=verify_trace(root), qualification=contract.QUALIFICATION)
    finally:
        try:
            c.stdio.close()
        finally:
            durable(root / "mcp-info.json", c.stdio.info)


def read_cases(cases):
    def scenario(root, endpoint, session, cli):
        require(cli("catalog-before", "document", "list")["count"] == 0, "reader already has documents")
        c = Clients(root, endpoint, session, cli)
        results = []
        try:
            for item in cases:
                route, path = item["route"], Path(item["path"])
                def call(label, *args, **kwargs):
                    return cli(route + "-" + label, *args, **kwargs)
                require(digest(path) == item["sha256"], "saved bytes changed before reader")
                opened = call("open", "document", "open", str(path), "--read-only", "--mode", "resolved")
                fresh, mode = opened["document"], opened["open_mode"]
                require(opened["api_errors"] == opened["api_warnings"] == 0 and not opened.get("warnings")
                        and mode["actual_read_only"] is True and mode["view_only"] is False
                        and mode["actual"] == "resolved" and mode["matches_request"] is True
                        and not fresh["modified"] and path.samefile(fresh["path"]), "reader not truly read-only")
                doc = fresh["document_id"]
                target = ["--document", doc]
                catalog = call("features", "feature", "list", *target)["features"]
                sketches = call("sketches", "sketch", "list", *target)["sketches"]
                require(len(catalog) == len(sketches) == 1 and catalog[0]["native_type"] == "Extrusion", "wrong saved feature tree")
                result = inspect(c, route, route + "-inspect", catalog[0]["feature_id"], doc, fresh["update_stamp"])
                require(result["sketch_id"] == sketches[0]["sketch_id"], "reader sketch ownership differs")
                call("old-handle", "feature", "three-hole-plate-inspect", item["old_feature_id"],
                     "--document", item["old_document_id"], expected=1)
                health = call("diagnose", "document", "diagnose", *target)
                require(health["diagnostics"]["healthy"] and not health["diagnostics"]["truncated"]
                        and health["needs_rebuild"] == 0, "reader unhealthy")
                require(call("after", "document", "inspect", *target)["document"] == fresh, "reader mutated part")
                require(call("close", "document", "close", *target)["closed"], "reader close failed")
                require(digest(path) == item["sha256"] and call("empty", "document", "list")["count"] == 0,
                        "reader bytes changed or document remains")
                results.append(dict(route=route, sha256=item["sha256"], verified=True))
            return dict(cases=results, qualification=contract.QUALIFICATION)
        finally:
            try:
                c.stdio.close()
            finally:
                durable(root / "mcp-info.json", c.stdio.info)
    return scenario


def verify_trace(root):
    lines = [json.loads(line) for line in (root / "daemon.stderr").read_text(encoding="utf-8").splitlines()
             if line.startswith("{")]
    expected = ["CreateLine[" + str(i) + "]" for i in range(4)] + [
        "CreateCircleByRadius[" + str(i) + "]" for i in range(3)] + ["blind-boss"]
    requests = {}
    for line in lines:
        if line.get("stage") == "three-hole-plate":
            requests.setdefault(line["request_id"], []).append(line)
    require(len(requests) == 3, "expected exactly three construction requests")
    for records in requests.values():
        require([r["call"] for r in records if r["phase"] == "begin"] == expected
                and [r["call"] for r in records if r["phase"] == "end"] == expected
                and not any(r["phase"] == "error" for r in records), "partial/repeated native construction")
    return dict(construction_requests=3, creation_calls=24)


def lifecycle(writer, reader):
    for report in (writer, reader):
        require(report["success"] is True and not report["forced_cad"] and not report["forced_daemon"]
                and not report["cleanup_errors"] and report["cad_exit"] == report["daemon_exit"] == 0
                and report["native_after"] == [] and "first_error" not in report, "unclean native lifecycle")
    require(writer["daemon_pid"] != reader["daemon_pid"], "same daemon process")
    # PID reuse is possible: host reports also retain OS creation-time identity.
    require(writer["cad_identity"] != reader["cad_identity"], "same CAD lifetime")


def installed_wheel(wheel):
    import swcli
    root = Path(swcli.__file__).parent
    with zipfile.ZipFile(wheel) as archive:
        names = [n for n in archive.namelist() if n.startswith("swcli/") and not n.endswith("/")]
        require(names and len(names) == len(set(names)), "invalid wheel product entries")
        for name in names:
            relative = Path(name).relative_to("swcli")
            require(".." not in relative.parts and (root / relative).read_bytes() == archive.read(name),
                    "installed wheel differs: " + name)
    return dict(wheel_sha256=digest(wheel), verified_product_files=len(names))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-native", action="store_true", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--product-sha", required=True)
    parser.add_argument("--wheel", type=Path, required=True)
    a = parser.parse_args(argv)
    require(os.name == "nt" and sys.flags.isolated, "only explicit Windows python -I invocation is admitted")
    require(re.fullmatch(r"[a-f0-9]{40}", a.product_sha) is not None, "full product SHA required")
    root = a.output.resolve()
    require(root.parent == Path(os.environ["RUNNER_TEMP"]).resolve(), "output must be a direct RUNNER_TEMP child")
    writer = root.with_name(root.name + "-writer")
    reader = root.with_name(root.name + "-reader")
    require(not any(p.exists() for p in (root, writer, reader)), "refuse existing gate directories")
    evidence = installed_wheel(a.wheel)
    root.mkdir()
    durable(root / "provenance.json", dict(product_sha=a.product_sha, **evidence,
            qualification=contract.QUALIFICATION, native_acceptance=False,
            note="SHA is caller-supplied; Codex must independently bind it to the wheel."))
    host = importlib.import_module("verify-cli-batch")
    if host.run_host(writer, write_cases, "k20-writer") != 0:
        return 1  # Never start reader after a partial/forced writer.
    cases = json.loads((writer / "cases.json").read_bytes())
    if host.run_host(reader, read_cases(cases), "k20-reader") != 0:
        return 1
    lifecycle(json.loads((writer / "report.json").read_bytes()), json.loads((reader / "report.json").read_bytes()))
    durable(root / "summary.json", dict(candidate_gate_passed=True, native_acceptance=False,
            qualification=contract.QUALIFICATION, writer=str(writer), reader=str(reader), **evidence))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
