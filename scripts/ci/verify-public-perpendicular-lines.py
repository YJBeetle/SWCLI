"""G19 opt-in Windows candidate exercise; coordinator-run only, NOT native certification.

No workflow is wired to this script. Run only on an admitted disposable native x64
Windows / SOLIDWORKS 33.5.0 host, with an installed wheel and python -I.
The shared run_host harness owns its host/document lifecycle and preserves evidence.
"""
import argparse
import importlib
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support.assembly_target_public_plan import digest, durable, require
from swcli.perpendicular_lines import CREATE, INSPECT, check_result


def check(value, operation):
    require(value["ok"] is True and value["native_verified"] is False
            and value["full_acceptance_eligible"] is False and not value["cleanup_errors"]
            and value["relation_type"] == 8 and value["relation_entity_count"] == 2
            and value["relation_count"] == 1 and value["dimension_count"] == 0
            and value["point_count"] == 4 and value["constraint_status"] == 2,
            "candidate graph/receipt differs")
    check_result(operation, value)
    return value


def geometry(value):
    return {key: value[key] for key in ("line_a", "line_b", "perpendicular_residual")}


def negative(cli, label, command, *args, untouched=True):
    value = cli(label, "sketch", command, *args, expected=None)
    require(value.get("ok", value.get("success")) is False, label + ": unexpected success")
    if untouched:
        require(value.get("result", value).get("modification_may_have_happened", False) is False,
                label + ": rejected write changed the document")


def verify_native_trace(text):
    events = [json.loads(line) for line in text.splitlines() if line.startswith('{"event":')]
    add = [e for e in events if e.get("event") == "swcli.native-call" and e.get("operation") == CREATE
           and e.get("stage") == "perpendicular-lines" and e.get("call") == "AddRelation.PERPENDICULAR"]
    groups = {}
    for event in add:
        groups.setdefault((event["request_id"], event["sequence"], event["worker_pid"]), []).append(event["phase"])
    require(len(groups) == 3 and len({key[0] for key in groups}) == 3
            and all(phases == ["begin", "end"] for phases in groups.values()),
            "expected exactly one successful binary write per surface; no retry, incomplete trace or error")
    return len(groups)


def scenario(root, endpoint, session, cli):
    clients = importlib.import_module("verify-public-next").Clients(root, endpoint, session, cli)
    records = []
    require(cli("initial", "document", "list")["count"] == 0, "documents already open")
    try:
        for surface in ("cli", "sdk", "mcp"):
            def run(label, *args, **kwargs):
                return cli(surface + "-" + label, *args, **kwargs)
            doc = run("new", "document", "create", "--type", "part")["document"]
            key = doc["document_id"]
            lease = run("lease", "document", "lease", "acquire", "--document", key,
                        "--ttl-seconds", "600")["lease"]["lease_id"]
            ctx = dict(document_id=key, expected_update_stamp=doc["update_stamp"], lease_id=lease)
            if surface == "cli":
                made = run("create", "sketch", "perpendicular-lines", "--plane", "front", "--document", key,
                           "--lease", lease, "--if-update-stamp", str(doc["update_stamp"]))
            else:
                made = getattr(clients, surface)(surface + "-create", CREATE, dict(plane="front"), **ctx)
            check(made, CREATE)
            sketch = made["sketch_id"]
            stamp = made["update_stamp"]
            negative(run, "stale", "perpendicular-lines", "--plane", "front", "--document", key,
                     "--lease", lease, "--if-update-stamp", str(doc["update_stamp"]))
            negative(run, "duplicate", "perpendicular-lines", "--plane", "front", "--document", key,
                     "--lease", lease, "--if-update-stamp", str(stamp))
            negative(run, "wrong-lease", "perpendicular-lines", "--plane", "front", "--document", key,
                     "--lease", "l-000000000000", "--if-update-stamp", str(stamp))
            observed = check(clients.sdk(surface + "-inspect-sdk", INSPECT, dict(sketch_id=sketch),
                             document_id=key, expected_update_stamp=stamp), INSPECT)
            require(geometry(made) == geometry(observed), "pre-save solved geometry drift")
            part = root / (surface + "-perpendicular.SLDPRT")
            saved = run("save", "document", "save-as", str(part), "--document", key, "--lease", lease,
                "--if-update-stamp", str(stamp))
            require(saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
                    and saved["document"]["modified"] is False and part.samefile(saved["document"]["path"]),
                    "part save failed or used another path")
            before_hash = digest(part)
            run("close", "document", "close", "--document", key, "--lease", lease)
            opened = run("open", "document", "open", str(part), "--mode", "resolved", "--read-only")
            fresh = opened["document"]
            require(fresh["document_id"] != key and fresh["modified"] is False
                    and opened["open_mode"]["actual_read_only"] is True
                    and opened["open_mode"]["actual"] == "resolved" and opened["open_mode"]["view_only"] is False
                    and opened["open_mode"]["matches_request"] is True, "fresh read-only document required")
            sketches = run("sketches", "sketch", "list", "--document", fresh["document_id"])
            require(len(sketches["sketches"]) == 1, "expected sole rediscovered sketch")
            new_sketch = sketches["sketches"][0]["sketch_id"]
            readback = check(clients.mcp(surface + "-inspect-reopened", INSPECT, dict(sketch_id=new_sketch),
                                        document_id=fresh["document_id"],
                                        expected_update_stamp=fresh["update_stamp"]), INSPECT)
            require(geometry(made) == geometry(readback) and readback["document"]["modified"] is False,
                    "save/reopen evidence differs")
            negative(run, "old-sketch", "perpendicular-lines-inspect", sketch, "--document", fresh["document_id"])
            negative(run, "old-document", "perpendicular-lines-inspect", sketch, "--document", key)
            negative(run, "read-only-write", "perpendicular-lines", "--plane", "front",
                     "--document", fresh["document_id"], "--lease", lease,
                     "--if-update-stamp", str(fresh["update_stamp"]))
            run("reader-close", "document", "close", "--document", fresh["document_id"])
            require(digest(part) == before_hash and run("empty", "document", "list")["count"] == 0,
                    "reader modified file or left a document")
            records.append(dict(surface=surface, path=str(part), sha256=before_hash, geometry=geometry(readback)))
        # Existing H/V product is deliberately NOT a binary perpendicular relation.
        doc = cli("hv-new", "document", "create", "--type", "part")["document"]
        key = doc["document_id"]
        lease = cli("hv-lease", "document", "lease", "acquire", "--document", key)["lease"]["lease_id"]
        hv = cli("hv-create", "sketch", "line-constraints", "--plane", "front", "--document", key,
                 "--lease", lease, "--if-update-stamp", str(doc["update_stamp"]))
        negative(cli, "hv-is-not-binary", "perpendicular-lines-inspect", hv["sketch_id"], "--document", key)
        cli("hv-close", "document", "close", "--document", key, "--lease", lease, "--discard")
        require(cli("final", "document", "list")["count"] == 0, "documents remain")
        writes = verify_native_trace((root / "daemon.stderr").read_text(encoding="utf-8"))
        report = dict(candidate_exercise_passed=True, native_verified=False, full_acceptance_eligible=False,
                      source_head=os.environ["G19_EXPECTED_HEAD"], fixtures=records,
                      native_relation_writes=writes, evidence_boundary="coordinator review and wider native negative controls remain")
        durable(root / "g19-candidate.json", report)
        return report
    finally:
        try:
            clients.stdio.close()
        finally:
            durable(root / "mcp-info.json", clients.stdio.info)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--coordinator-approved", action="store_true")
    args = parser.parse_args()
    require(args.coordinator_approved and sys.platform == "win32" and sys.flags.isolated,
            "coordinator authorization and isolated native Windows Python required")
    require(re.fullmatch("[0-9a-f]{40}", args.expected_head), "exact reviewed source head required")
    # Assertion recorded for provenance, not a substitute for installed-wheel hash/attestation.
    os.environ["G19_EXPECTED_HEAD"] = args.expected_head
    return importlib.import_module("verify-cli-batch").run_host(args.output, scenario, "g19")


if __name__ == "__main__":
    raise SystemExit(main())
