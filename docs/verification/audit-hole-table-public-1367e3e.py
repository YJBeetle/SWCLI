"""Re-audit the frozen public wheel, two gate overlays, and original public evidence."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

HEAD = "1367e3e9dbb402db1007ae0be956230a6f39467b"
PRIVATE = "398587850982876065e122866ffd71419f9f86cd"
ZIP = "5e461c077b363ee50f7bdba4233cfc61bff4b8eba06e9ffd7bc519211503878b"
WHEEL = "1b9507e4d6e9acdc4d890ff3d729a89b3d328c09ec6c48764a920b432f58d66f"
OVERLAY1 = "ab4896861ac69185f08f1be0e66c2afc301eb62fe8505ad73d61a256e7ea4316"
OVERLAY2 = "06bc2d5dd8715ee6daae4d30d8477d524da1d230622c4c0cc117867800c01dbe"
READ, WRITE = "document.hole-table-options", "document.hole-table-option-set"
FIELDS = ("hole.box_border", "hole.grid_border")
IDLE = dict(attempted=False, may_have_changed=False)


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))


def digest(content):
    return sha256(content).hexdigest()


def check_manifest(root):
    records = {row["path"]: row for row in load(root / "guest-original-hashes.json")}
    for path, row in records.items():
        content = (root / path).read_bytes()
        assert len(content) == row["size"] and digest(content) == row["sha256"], path
    return records


def trace(path):
    return [json.loads(row) for row in path.read_text(encoding="utf-8-sig").splitlines()
            if row.startswith("{")]


def audit(first, second):
    startup = first / "guest-original"
    accepted = second / "guest-original"
    first_files, files = check_manifest(startup), check_manifest(accepted)
    for root, overlay in ((startup, OVERLAY1), (accepted, OVERLAY2)):
        receipt = load(root / "setup-receipt.json")
        assert receipt["head"] == HEAD and receipt["private_head"] == PRIVATE
        assert receipt["zip_sha256"] == digest((root / "candidate.zip").read_bytes()) == ZIP
        assert receipt["gate_overlay_sha256"] == overlay
        assert digest((root / "bundle/scripts/ci/verify-hole-table-defaults-public.py").read_bytes()) == overlay
        with ZipFile(root / "candidate.zip") as archive:
            assert receipt["wheel_sha256"] == digest(archive.read("wheel/swcli-0.2.8-py3-none-any.whl")) == WHEEL
            source = archive.read("scripts/ci/verify-hole-table-defaults-public.py")
            assert digest(source) == receipt["gate_original_sha256"] == digest((root / "gate-original.py").read_bytes())
    first_error = (startup / "native/gate.stderr.log").read_text(encoding="utf-8", errors="replace")
    assert "record_path.stat()" in first_error and "FileNotFoundError" in first_error
    assert not (startup / "native/gate/hole-table-defaults-public.json").exists()
    assert not any(row.get("operation") in (WRITE, "document.open", "document.save-as")
                   for row in trace(startup / "native/daemon.native.stderr.jsonl"))
    assert load(startup / "native-finish.json")["exit_code"] == 1
    assert load(first / "owned-stop-retry-transport.json")["exited"] is True

    native = accepted / "native"
    directory = native / "gate"
    r = load(directory / "hole-table-defaults-public.json")
    c = r["case"]
    assert r["success"] is True and r["state"] == "completed" and not r["cleanup_errors"]
    assert r["internal_head"] == PRIVATE and r["host"]["revision"] == "33.5.0"
    assert r["host"]["owned_by_daemon"] is True and not r["host"]["visible"] and not r["host"]["shared_interactive"]
    assert r["case_cleanup"] == [dict(case="hole-table-drawing", open_document_count=0, empty=True, remaining_document_ids=[])]
    assert load(native / "wrapper-result.json") == dict(success=True, native_seconds=600, group_seconds=1800, daemon_exit_confirmed=True)
    assert load(native / "daemon-stop.json")["result"]["stopping"] is True
    assert load(accepted / "native-finish.json")["exit_code"] == 0
    for index in (1, 2):
        state = load(second / f"return-console-{index}.json")
        assert state["session"] == state["active_console"] == 1
        assert all(state[key] == [] for key in ("cad", "worker", "ports"))
    assert set((second / "vm-handoff.txt").read_text().splitlines()) == {"State: running", "  Pause idle: off"}

    current = c["initial"]["options"]
    unchanged = {field: value for field, value in current.items() if field not in FIELDS}
    assert len(unchanged) == 5
    initial_id = c["initial"]["document"]["document_id"]
    reopened_id = c["persisted"]["document"]["document_id"]
    peer_id = c["peer_observations"][0]["document"]["document_id"]
    assert len({initial_id, reopened_id, peer_id}) == 3
    for field, changed, noop in zip(FIELDS, c["writes"], c["noops"]):
        assert changed["field"] == field and changed["before"] == current and current[field]["native_value"] == 0
        current = {**current, field: dict(value="normal", native_value=1)}
        assert changed["options"] == current and changed["native_returned"] is True and changed["changed"] is True
        assert changed["document"] == {**c["initial"]["document"], "modified": True}
        assert noop["options"] == current and noop["changed"] is False and noop["mutation"] == IDLE
    assert len(c["writes"]) == len(c["noops"]) == 2
    assert c["persisted"]["options"] == current and c["persisted"]["document"]["modified"] is False
    assert all(row["options"] == c["peer_observations"][0]["options"] and not row["document"]["modified"]
               for row in c["peer_observations"])
    assert all(row == c["peer_observations"][0] for row in c["peer_observations"][:-1])
    reasons = Counter(row["error"]["type"] for row in c["refusals"])
    assert reasons == {"DocumentTableCalibrationRequired": 6, "DocumentTableConflict": 4, "DocumentLeaseConflict": 1,
                       "DocumentUpdateConflict": 1, "ValueError": 1}
    assert all(row.get("mutation", IDLE) == IDLE for row in c["refusals"])
    for result, read_only in ((c["open"], False), (c["peer_open"], False), (c["reopen"], True)):
        mode = result["open_mode"]
        assert mode["actual_read_only"] is read_only and mode["view_only"] is mode["detailing_mode"] is False
        assert mode["requested"] == "resolved" and mode["actual"] == "unknown" and mode["matches_request"] is None
        assert "observation_error" not in mode
        assert all(type(mode[k]) is int and mode[k] == 0 for k in ("lightweight_count", "resolved_count", "unloaded_count"))
    save = c["saved"]["result"]
    assert save["api_saved"] is True and save["save_errors"] == save["save_warnings"] == 0
    assert c["saved"]["sha256"] == digest((directory / "public-hole-edited.SLDDRW").read_bytes())
    for name in ("hole-source.SLDDRW", "hole-peer.SLDDRW"):
        assert digest((directory / ("public-" + name)).read_bytes()) == r["internal_files"]["native/calibration/" + name]

    (journal,) = directory.glob("*events*.jsonl")
    events = [json.loads(line) for line in journal.read_text(encoding="utf8").splitlines()]
    assert len(events) == 124 and len(r["events"]) == 62
    assert all(row["state"] == "completed" and json.loads(row["stdout"]) == row["result"] for row in r["events"])
    clients = r["client_receipts"]
    assert Counter((row["channel"], row["operation"]) for row in clients) == {
        ("sdk", READ): 1, ("sdk", WRITE): 2, ("mcp", READ): 1, ("mcp", WRITE): 2}
    for channel in ("sdk", "mcp"):
        writes = [row["response"]["result"] for row in clients if row["channel"] == channel and row["operation"] == WRITE]
        assert [row["field"] for row in writes] == list(FIELDS)
        assert all(row["mutation"] == IDLE and row["changed"] is False and row["document"]["document_id"] == initial_id
                   and row["options"] == current for row in writes)

    by_id = {}
    for row in r["events"]:
        response = row["result"]
        by_id[response["request_id"]] = response
    for row in clients:
        assert row["response"]["success"] is True
        by_id[row["response"]["request_id"]] = row["response"]["result"]
    trace_path = native / "daemon.native.stderr.jsonl"
    raw = trace_path.read_bytes()
    snapshot = r["native_trace_snapshot"]
    assert digest(raw[:snapshot["prefix_size_bytes"]]) == snapshot["prefix_sha256"]
    groups = defaultdict(list)
    for row in trace(trace_path):
        if row.get("event") == "swcli.native-call":
            groups[row["request_id"]].append(row)
    worker = snapshot["worker_pid"]
    methods = Counter()
    errors = []
    for request, frames in groups.items():
        assert all(row["worker_pid"] == worker for row in frames)
        assert frames[0]["sequence"] == frames[-1]["sequence"] == 0
        stack = []
        for row in frames:
            if row["phase"] == "begin":
                stack.append((row["sequence"], row["call"]))
                methods[row["call"]] += 1
            else:
                assert stack.pop() == (row["sequence"], row["call"])
                if row["phase"] == "error":
                    assert row["sequence"] == 0 and row["operation"] == WRITE
                    errors.append(by_id[request]["error"]["type"])
        assert not stack
    assert Counter(errors) == {"DocumentLeaseConflict": 1, "DocumentUpdateConflict": 1}
    assert methods["SldWorks.OpenDoc7"] == 4 and methods["SldWorks.OpenDoc6"] == 0
    assert methods["IModelDocExtension.SaveAs3"] == 1 and len(r["file_call_proofs"]) == 5
    assert methods["IModelDocExtension.SetUserPreferenceInteger"] == 2 and methods["IModelDoc2.SetSaveFlag"] == 1
    assert all(not name.startswith(("ISldWorks.SetUserPreference", "SldWorks.SetUserPreference")) for name in methods)
    proofs = r["native_call_proofs"]
    assert len(proofs) == 33 and len({row["request_id"] for row in proofs}) == len(proofs)
    cycle = ["IModelDocExtension.GetUserPreferenceToggle"] + ["IModelDocExtension.GetUserPreferenceInteger"] * 6
    counts = Counter()
    changed_fields = []
    for proof in proofs:
        request = proof["request_id"]
        result = by_id[request]
        names = [row["call"] for row in groups[request] if row["phase"] == "begin"]
        scoped = [name for name in names if "UserPreference" in name or name == "IModelDoc2.SetSaveFlag"]
        change = result.get("changed") is True
        reads = 3 if change else (0 if result.get("error", {}).get("type") not in (None, "DocumentTableConflict") else 1)
        dirty = names.count("IModelDoc2.SetSaveFlag")
        if change:
            expected = cycle + ["IModelDocExtension.SetUserPreferenceInteger"] + cycle + ["IModelDoc2.SetSaveFlag"] * dirty + cycle
            changed_fields.append(result["field"])
        else:
            expected = cycle * reads
        assert scoped == expected
        assert proof["native_setter_calls"] == int(change) and proof["native_getter_calls"] == 7 * reads
        counts.update(setters=int(change), getters=7 * reads, dirty=dirty)
    assert changed_fields == list(FIELDS) and counts == {"setters": 2, "getters": 196, "dirty": 1}
    return dict(success=True, tested_head=HEAD, private_head=PRIVATE, gate_overlay_sha256=OVERLAY2,
                public_host_pid=r["host"]["process_id"], worker_pid=worker, table_requests=33, **counts,
                cli_events=62, journal_records=124, sdk_requests=3, mcp_requests=3, readonly_document_id=reopened_id,
                first_original_files=len(first_files), passing_original_files=len(files),
                elapsed_seconds=r["elapsed_seconds"], saved_sha256=c["saved"]["sha256"],
                vm="running", pause_idle="off", idle_console_checks=2,
                first_original_hashes={path:row["sha256"] for path,row in first_files.items()},
                public_original_hashes={path:row["sha256"] for path,row in files.items()})


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("first_run", type=Path)
    parser.add_argument("successful_run", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.first_run, args.successful_run), indent=2))
