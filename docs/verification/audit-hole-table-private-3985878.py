from argparse import ArgumentParser
from collections import Counter
import hashlib
import io
import json
from pathlib import Path, PureWindowsPath
from zipfile import ZipFile

HEAD = "398587850982876065e122866ffd71419f9f86cd"
ZIP = "a76d215c5a351d57ea0c4e86cebb099d4bfc9641412fa709dc5cdfcb0171c600"
WHEEL = "d6e5406fbb4f9c18b6b8be0a43174eed637a6243e9a71498ed7f9a087319a829"
FIELDS = ("hole.box_border", "hole.grid_border")
IDLE = {"attempted": False, "may_have_changed": False}
ENTERED = {"attempted": True, "may_have_changed": True}


def data(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(root):
    original = root / "guest-original"
    guest_manifest = data(original / "guest-original-hashes.json")
    paths = {row["path"]: row for row in guest_manifest}
    assert len(paths) == len(guest_manifest) == 15
    for name, row in paths.items():
        path = original / name
        assert path.stat().st_size == row["size"] and digest(path) == row["sha256"], name
    setup = data(original / "setup-receipt.json")
    assert setup["head"] == HEAD
    assert setup["zip_sha256"] == digest(original / "candidate.zip") == ZIP
    assert setup["template_sha256"] == digest(original / "blank-gb_a4.drwdot")
    with ZipFile(original / "candidate.zip") as archive:
        bundle_manifest = json.loads(archive.read("manifest.json"))
        assert bundle_manifest["head"] == HEAD and bundle_manifest["public_writes_admitted"] is False
        assert bundle_manifest["transition_plan"] == {field: [0, 1] for field in FIELDS}
        for name, sha in bundle_manifest["files"].items():
            assert hashlib.sha256(archive.read(name)).hexdigest() == sha
        wheel = archive.read("wheel/swcli-0.2.8-py3-none-any.whl")
        assert hashlib.sha256(wheel).hexdigest() == setup["wheel_sha256"] == WHEEL
        with ZipFile(io.BytesIO(wheel)) as wheel_archive:
            profiles = wheel_archive.read("swcli/document_table_profiles.py").decode()
            assert "'hole." not in profiles and '"hole.' not in profiles
    wrapper = data(original / "native/wrapper-result.json")
    assert wrapper == dict(success=True, worker_exit_code=0, native_seconds=600, group_seconds=1800)
    finish = data(original / "native-finish.json")
    assert finish["exit_code"] == 0 and finish["first_error"] is None and finish["cad"] == []
    post = data(original / "postflight.json")
    assert all(post[key] == [] for key in ("cad", "worker", "ports"))
    assert set((root / "vm-restored.txt").read_text().splitlines()) == {"State: stopped", "  Pause idle: on"}

    native = original / "native"
    calibration = native / "calibration"
    report = data(calibration / "report.json")
    assert report["success"] is True and report["cleanup_errors"] == [] and "failure" not in report
    assert report["diagnostic_case"] == "document-hole-table-defaults-internal"
    assert report["full_acceptance_eligible"] is False
    assert report["host"]["revision"] == "33.5.0" and report["host"]["visible"] is False
    case, = report["cases"]
    assert case["success"] is True and case["document_type"] == 3
    assert case["constants"]["swDetailingHoleTableBorderLineWeight"] == 368
    assert case["constants"]["swDetailingHoleTableGridLineWeight"] == 369
    initial = case["initial"]["document"]
    persisted = case["persisted"]["document"]
    peer = case["peer_observations"][0]["document"]
    assert len({doc["document_id"] for doc in (initial, persisted, peer)}) == 3
    assert initial["active"] is False and initial["current"] is False and initial["modified"] is False
    assert peer["active"] is True and peer["modified"] is False and persisted["modified"] is False
    assert len(case["peer_observations"]) == 4
    assert all(row == case["peer_observations"][0] for row in case["peer_observations"])
    assert case["target_revision_observations"] == [case["initial_revision"]] * 2
    assert case["persisted_revision"] == case["initial_revision"]
    assert case["precondition_refusals"]["stamp"]["type"] == "DocumentUpdateConflict"
    assert case["precondition_refusals"]["lease"]["type"] == "DocumentLeaseConflict"
    assert case["public_write_gate"]["mutation"] == IDLE
    assert case["public_write_gate"]["error"]["type"] == "DocumentTableCalibrationRequired"
    assert case["readonly_refusal"]["mutation"] == IDLE and case["readonly_refusal"]["error"]["type"] == "ValueError"
    current = case["initial"]["options"]
    transitions = []
    assert len(case["writes"]) == len(case["noops"]) == len(case["conflicts"]) == 2
    for field, changed, noop, stale in zip(FIELDS, case["writes"], case["noops"], case["conflicts"]):
        assert changed["field"] == field and changed["before"] == current
        assert current[field] == dict(value="thin", native_value=0)
        assert changed["ok"] and changed["changed"] and changed["native_returned"] is True and changed["mutation"] == ENTERED
        current = {**current, field: dict(value="normal", native_value=1)}
        assert changed["options"] == current and changed["document"] == {**initial, "modified": True}
        assert noop["ok"] and not noop["changed"] and noop["mutation"] == IDLE
        assert noop["options"] == current and noop["document"] == changed["document"]
        assert not stale["ok"] and stale["error"]["type"] == "DocumentTableConflict" and stale["mutation"] == IDLE
        assert stale["before"] == current
        transitions.append(dict(field=field, before=0, after=1, noop=[1, 1]))
    assert case["persisted"]["options"] == case["final_options"] == current
    assert case["after_readonly_refusal"] == case["persisted"]
    assert [entry["read_only"] for entry in case["opens"]] == [False, False, True]
    assert all(entry["ok"] and entry["api_errors"] == entry["api_warnings"] == 0 for entry in case["opens"])
    assert PureWindowsPath(case["opens"][-1]["path"]) == PureWindowsPath(persisted["path"])
    save = case["save"]
    assert save["ok"] and save["save_attempted"] and save["api_saved"]
    assert save["save_errors"] == save["save_warnings"] == 0
    for name, fixture in case["fixtures"].items():
        assert fixture["success"] and fixture["reopen"]["read_only"] is True
        assert digest(calibration / (name + ".SLDDRW")) == fixture["file_sha256"]
    assert digest(calibration / "hole-edited.SLDDRW") == case["saved_sha256"]
    assert (calibration / "hole-edited.SLDDRW").stat().st_size == save["artifact"]["size_bytes"]

    frames = jsonl(native / "worker.native.stderr.jsonl")
    phases = Counter(row["phase"] for row in frames)
    assert phases == {"begin": 3991, "end": 3991}
    assert len({row["worker_pid"] for row in frames}) == 1
    stack = []
    for row in frames:
        assert row["request_id"] == "hole-table-defaults-calibration"
        if row["phase"] == "begin":
            stack.append((row["sequence"], row["call"]))
        else:
            assert stack.pop() == (row["sequence"], row["call"])
    assert not stack
    begin_frames = [row for row in frames if row["phase"] == "begin"]
    counts = Counter(row["call"] for row in begin_frames)
    assert counts["IModelDocExtension.SetUserPreferenceInteger"] == 2
    assert counts["IModelDoc2.SetSaveFlag"] == 1
    assert counts["IModelDocExtension.SaveAs3"] == 3 and counts["SldWorks.OpenDoc6"] == 5
    assert all(not name.startswith(("ISldWorks.SetUserPreference", "SldWorks.SetUserPreference"))
               for name in counts)
    steps = jsonl(calibration / "trace.jsonl")
    assert len(steps) % 2 == 0
    spans = {}
    for start, end in zip(steps[::2], steps[1::2]):
        assert start["phase"] == "begin" and end["phase"] == "end" and start["call"] == end["call"]
        assert 0 <= end["time"] - start["time"] <= 600
        spans.setdefault(start["call"], []).append((start["time"], end["time"]))
    for label in ("acquire-owned-host", "ExitApp", "WaitForOwnedProcess", "CloseProcessHandle", "CoUninitialize"):
        assert len(spans[label]) == 1
    elapsed = steps[-1]["time"] - steps[0]["time"]
    assert elapsed <= 1800
    # ExitApp is traced by both clocks. Bound the wall/monotonic offset by
    # containment, then require the mutating calls to fall within their stages.
    (wall_start, wall_end), = spans["ExitApp"]
    mono_start, mono_end = [row["monotonic_seconds"] for row in frames if row["call"] == "ExitApp"]
    offset_lo = wall_start - mono_start
    offset_hi = wall_end - mono_end
    assert 0 <= offset_hi - offset_lo < 0.10

    def inside(row, label):
        (lo, hi), = spans[label]
        return lo <= row["monotonic_seconds"] + offset_lo <= row["monotonic_seconds"] + offset_hi <= hi

    setters = [row for row in begin_frames if row["call"] == "IModelDocExtension.SetUserPreferenceInteger"]
    for field, row in zip(FIELDS, setters):
        assert inside(row, "internal-hole-write:" + field)
    native_saves = [row for row in begin_frames if row["call"] == "IModelDocExtension.SaveAs3"]
    assert inside(native_saves[-1], "save-hole-defaults-to-new-file")
    opens = [row for row in begin_frames if row["call"] == "SldWorks.OpenDoc6"]
    assert inside(opens[-1], "reopen-edited-hole-target-readonly")
    return dict(success=True, tested_head=HEAD, public_write_acceptance=False, doc_type=3,
        revision=report["host"]["revision"], host_pid=report["host"]["process_id"], worker_pid=frames[0]["worker_pid"],
        transitions=transitions, target_id=initial["document_id"], peer_id=peer["document_id"],
        readonly_reopen_id=persisted["document_id"], dirty_calls=counts["IModelDoc2.SetSaveFlag"],
        table_setters=len(setters), preference_getters=sum(v for k,v in counts.items() if "GetUserPreference" in k),
        save_as3_calls=3, open_doc6_calls=5, original_file_count=len(paths),
        group_seconds=elapsed, maximum_native_call_seconds=max(row["duration_ms"] for row in frames if row["phase"]=="end" and row["sequence"]>0)/1000,
        original_hashes={name:row["sha256"] for name,row in paths.items()},
        won_native_exit=True, vm="stopped", pause_idle="on")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.evidence), ensure_ascii=False, indent=2))
