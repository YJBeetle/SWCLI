"""Replay the archived public tolerance acceptance without GitHub or SOLIDWORKS."""
import argparse
from collections import Counter, defaultdict
import hashlib
import io
import json
from pathlib import Path, PureWindowsPath
import zipfile

from gate_support.tolerance_geometry import verify_unchanged_geometry

INDEX = Path(__file__).resolve().parents[2] / "docs/evidence/tolerances-main-integration-2026-11-07.json"
BRANCH = "codex/docprops-tolerances"
PREPARED = "swcli-native-smoke/annotation-fixtures/"
PUBLIC = "swcli-native-smoke/tolerance-public/"
CASES = ("SLDPRT", "SLDASM", "SLDDRW")
PROFILES = (("zero", "basic", "0"), ("eight", "basic", "8"), ("final", "none", "3"))
READ, WRITE = "document.tolerances", "document.tolerance-set"
GET = "IModelDocExtension.GetUserPreferenceInteger"
SET = "IModelDocExtension.SetUserPreferenceInteger"
DIRTY = "IModelDoc2.SetSaveFlag"
NO_MUTATION = {"attempted": False, "may_have_changed": False}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_json(data):
    return json.loads(data.decode("utf-8-sig"))


def verify_metadata(run_dir, index):
    run = read_json((run_dir / "run.json").read_bytes())
    run_id, head = index["run_id"], index["head"]
    require((run["id"], run["head_sha"], run["head_branch"], run["run_attempt"], run["event"])
            == (run_id, head, BRANCH, 1, "workflow_dispatch")
            and (run["status"], run["conclusion"]) == ("completed", "success"), "run identity or conclusion differs")
    jobs = read_json((run_dir / "jobs.json").read_bytes())["jobs"]
    require(all((j["run_id"], j["head_sha"], j["run_attempt"]) == (run_id, head, 1)
                and j["status"] == "completed" for j in jobs), "job identity differs")
    by_name = {job["name"]: job for job in jobs}
    require(len(jobs) == len(by_name), "duplicate job names")
    for name in ("Windows / Python 3.9", "Windows / Python 3.14", "Build wheel",
                 "Validate exclusive native dispatch profile", "Public document tolerance acceptance"):
        require(by_name[name]["conclusion"] == "success", f"{name} did not pass")
    profile = by_name["Validate exclusive native dispatch profile"]
    require(any(s["name"] == "Reject mixed modes and invalid tolerance branches" and s["conclusion"] == "success"
                for s in profile["steps"]), "exclusive profile preflight missing")
    native = by_name["Public document tolerance acceptance"]
    steps = {step["name"]: step["conclusion"] for step in native["steps"]}
    require(steps["Accept document default tolerances through public clients"] == "success"
            and steps["Run real SOLIDWORKS modeling and export smoke test"] == "skipped"
            and steps["Calibrate document default tolerances internally"] == "skipped"
            and by_name["Publish original verified version-tag artifacts"]["conclusion"] == "skipped",
            "the run did not execute only the public tolerance gate")
    artifacts = read_json((run_dir / "artifacts.json").read_bytes())["artifacts"]
    matches = [a for a in artifacts if a["id"] == index["artifact_id"]]
    name = f"swcli-windows-hosted-{run_id}-1"
    require(len(matches) == 1 and matches[0]["name"] == name, "native artifact identity differs")
    artifact = matches[0]
    origin = artifact["workflow_run"]
    require((origin["id"], origin["head_sha"], origin["head_branch"]) == (run_id, head, BRANCH),
            "native artifact belongs to another run or head")
    require(artifact["digest"] == "sha256:" + index["sha256"], "archived GitHub digest differs from index")
    return run_dir / (name + ".zip"), artifact["size_in_bytes"]


def verify_copies(archive, record):
    cases = record["tolerance_cases"]
    require([case["kind"] for case in cases] == [1, 2, 3], "document types differ")
    copies = []
    for case, suffix in zip(cases, CASES):
        require(case["success"] is True and len(case["writes"]) == 10, f"{suffix} write plan incomplete")
        require(all(w["ok"] and w["changed"] and w["mutation"] == {"attempted": True, "may_have_changed": True}
                    for w in case["writes"]), f"{suffix} mutation receipts differ")
        source = archive.read(PREPARED + f"annotations.{suffix}")
        require(sha256(source) == case["source_sha256"], f"{suffix} source changed")
        for key in ("options", "document"):
            require(case["observer_read"][key] == case["initial"][key], f"{suffix} observer read differs")
        for guard, error in (("lease", "DocumentLeaseConflict"), ("stamp", "DocumentUpdateConflict"),
                             ("cas", "ValueError")):
            refusal = case[f"{guard}_refusal"]
            require(refusal["error"]["type"] == error and refusal.get("mutation", NO_MUTATION) == NO_MUTATION,
                    f"{suffix} {guard} refusal missing")
        require(case["cas_refusal"]["mutation"] == NO_MUTATION, f"{suffix} CAS receipt missing")
        phases = case["persistence_cases"]
        require([phase["label"] for phase in phases] == [p[0] for p in PROFILES], f"{suffix} profiles differ")
        for phase, (label, style, precision) in zip(phases, PROFILES):
            context = f"{suffix} {label}"
            saved = phase["save"]
            value = saved["result"]
            require(phase["success"] is True and value["api_saved"] is True and value["save_errors"] == 0
                    and value["save_warnings"] is None and value["document"]["modified"] is False,
                    f"{context} clean save failed")
            filename = f"public-tolerances-{label}.{suffix}"
            require(PureWindowsPath(saved["host_path"]).name == filename, f"{context} save path differs")
            data = archive.read(PUBLIC + "document-tolerances/" + filename)
            require(len(data) == saved["size_bytes"] >= 512 and sha256(data) == saved["sha256"],
                    f"{context} saved bytes differ")
            opened = phase["reopen"]
            require(opened["read_only"] is True and opened["api_errors"] == opened["api_warnings"] == 0
                    and opened["document"]["type"] == case["kind"] and opened["document"]["modified"] is False,
                    f"{context} clean read-only reopen failed")
            readback = phase["reopened_options"]
            require(readback["document"]["document_id"] != value["document"]["document_id"],
                    f"{context} reopened ID reused")
            require(readback["options"] == {
                "linear.type": {"value": style, "native_value": int(style == "basic")},
                "linear.precision": {"value": precision, "native_value": int(precision)},
            }, f"{context} persisted options differ")
            require(phase["readonly_refusal"]["mutation"] == NO_MUTATION, f"{context} read-only mutation")
            noops = phase["clean_noops"]
            require(len(noops) == 2 and all(n["ok"] and n["changed"] is False and n["before"] == n["options"]
                    and n["mutation"] == NO_MUTATION and n["document"]["modified"] is False for n in noops),
                    f"{context} clean no-ops differ")
            if suffix == "SLDPRT":
                geometry = case["geometry_initial"]
                require(geometry["solid_body_count"] == 1 and abs(geometry["volume_mm3"] - 12000) <= 1e-5
                        and abs(geometry["surface_area_mm2"] - 3800) <= 1e-5, "analytic box metrics differ")
                verify_unchanged_geometry(geometry, phase["geometry_changed"])
                verify_unchanged_geometry(geometry, phase["geometry_reopened"])
            copies.append(dict(format=suffix, profile=label, sha256=saved["sha256"], bytes=len(data)))
    return copies


def client_responses(record):
    responses = {}

    def register(request_id, operation, result):
        require(request_id and request_id not in responses, "missing or duplicate request ID")
        responses[request_id] = (operation, result)

    for event in record["events"]:
        command = event["command"]
        if "document" in command:
            operation = "document." + command[command.index("document") + 1]
            if operation in (READ, WRITE):
                raw = event["result"]
                register(raw["request_id"], operation, raw)
    require(len(record["client_contracts"]) == 3, "missing SDK/MCP receipts")
    for row in record["client_contracts"]:
        require(set(row) == {"sdk_read", "sdk_noop", "mcp_capabilities", "mcp_execute", "mcp_noop"},
                "SDK/MCP receipt set differs")
        for label, receipt in row.items():
            raw = receipt["raw"]
            require(receipt["state"] == "received" and raw["success"] is True, f"{label} failed")
            result = raw["result"]
            if label == "mcp_capabilities":
                require(result["operation_schemas"][WRITE]["x-swcli-context"] ==
                        dict(document_id="required", expected_update_stamp="required", lease_id="required"),
                        "MCP write context differs")
                continue
            document = result["document"]
            require(result["ok"] is True and all(document[k] is False for k in ("modified", "active", "current")),
                    f"{label} did not preserve clean background state")
            noop = label.endswith("_noop")
            if noop:
                require(result["changed"] is False and result["mutation"] == NO_MUTATION, f"{label} mutated")
            operation = WRITE if noop else READ
            require(result["action"] == operation, f"{label} used the wrong operation")
            register(raw["request_id"], operation, result)
    return responses


def verify_request(sequence, operation, receipt):
    first, last = sequence[0], sequence[-1]
    require(len(sequence) >= 2 and first["sequence"] == last["sequence"] == 0
            and first["call"] == last["call"] == operation and first["phase"] == "begin"
            and last["phase"] in (("end",) if receipt["ok"] else ("end", "error"))
            and all(row["operation"] == operation for row in sequence), "invalid request boundaries")
    calls = sequence[1:-1]
    require(len(calls) % 2 == 0, "incomplete native call")
    for number, (begin, end) in enumerate(zip(calls[::2], calls[1::2]), 1):
        require(begin["sequence"] == end["sequence"] == number and begin["call"] == end["call"]
                and begin["phase"] == "begin" and end["phase"] == "end", "native call sequence differs")
    names = [row["call"] for row in calls[::2] if "UserPreference" in row["call"] or row["call"] == DIRTY]
    dirty = names.count(DIRTY)
    require(dirty <= 1, "repeated dirty call")
    if operation == READ:
        expected = [GET] * 2
    elif receipt["ok"]:
        changed = receipt["changed"]
        expected = [GET, GET, SET, GET, GET] + [DIRTY] * dirty + [GET, GET] if changed else [GET, GET]
        require(receipt["mutation"] == dict(attempted=changed, may_have_changed=changed), "mutation receipt differs")
    else:
        expected = [GET, GET] if "before" in receipt else []
    require(names == expected, "preference call sequence differs")
    return Counter(names)


def verify_trace(raw, record):
    snapshot = record["native_trace_snapshot"]
    size = snapshot["prefix_size_bytes"]
    require(0 < size <= len(raw) and sha256(raw[:size]) == snapshot["prefix_sha256"], "trace prefix digest differs")
    requests = defaultdict(list)
    for line in raw.decode("utf-8-sig").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            require('"swcli.native-call"' not in line, "malformed native call event")
            continue
        if event.get("event") == "swcli.native-call" and event["operation"] in (READ, WRITE):
            requests[event["request_id"]].append(event)
    responses = client_responses(record)
    proofs = record["native_proofs"]
    require(len(proofs) == len(requests) == snapshot["verified_requests"]
            and requests.keys() == responses.keys() == {p["request_id"] for p in proofs},
            "request, response, and proof IDs differ")
    workers, counts = set(), Counter()
    for proof in proofs:
        rid = proof["request_id"]
        rows = requests[rid]
        worker = proof["worker_pid"]
        workers.add(worker)
        operation, receipt = responses[rid]
        require(type(worker) is int and worker > 0 and all(row["worker_pid"] == worker for row in rows)
                and proof["operation"] == operation, "native worker or operation identity differs")
        observed = verify_request(rows, operation, receipt)
        require((observed[SET], observed[GET], observed[DIRTY]) == (proof["setters"], proof["getters"], proof["dirty"]),
                "per-request proof counts differ")
        counts.update(observed)
    require(len(workers) == 1, "native worker changed")
    return dict(native_requests=len(requests), worker_pids=sorted(workers),
                native_preference_setters=counts[SET], native_preference_getters=counts[GET],
                native_dirty_calls=counts[DIRTY])


def audit(run_dir):
    index = read_json(INDEX.read_bytes())
    path, size = verify_metadata(run_dir, index)
    data = path.read_bytes()
    require(len(data) == size and sha256(data) == index["sha256"], "original native ZIP digest or size differs")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        require(len(set(archive.namelist())) == len(archive.namelist()) and archive.testzip() is None,
                "original native ZIP has invalid or duplicate entries")

        def read(path):
            return read_json(archive.read(path))

        record = read(PUBLIC + "document-tolerances/document-tolerances.json")
        require(record["state"] == "completed" and record["success"] is True
                and record["source_commit"] == index["head"] and record["profile"] == "document-tolerances-public"
                and record["full_acceptance_eligible"] is False and record["cleanup_errors"] == []
                and record["request_timeout_seconds"] == 600 and record["group_timeout_seconds"] == 1800
                and 0 < record["elapsed_seconds"] <= 1800 and record["host"] == index["host"],
                "public gate status, scope, or host differs")
        prepared = read(PREPARED + "report.json")
        require(prepared["success"] is True and prepared["cleanup_errors"] == [], "fixture prep failed")
        copies = verify_copies(archive, record)
        counts = verify_trace(archive.read(PUBLIC + "swclid.stderr.log"), record)
        require(copies == index["copies"] and all(index[key] == value for key, value in counts.items()),
                "replayed evidence differs from the main integration index")
        cleanup = record["case_cleanup"]
        stop = read(PUBLIC + "tolerance-exit.json")
        require(len(cleanup) == 9 and all(row["open_document_count"] == 0 for row in cleanup)
                and stop["wait_completed"] is True and stop["exit_code"] == 0
                and read(PUBLIC + "lifecycle-final-comparison.json")["passed"] is True, "daemon cleanup failed")
    return dict(success=True, run_id=index["run_id"], head=index["head"], sha256=index["sha256"],
                saved_readonly_reopens=len(copies), **counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path, help="directory with original ZIP and saved run/jobs/artifacts JSON")
    try:
        result = audit(parser.parse_args().run_dir)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Tolerance evidence replay failed: {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
