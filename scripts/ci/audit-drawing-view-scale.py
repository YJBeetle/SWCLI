"""Offline replay of one private hosted scale control, using only trusted local code."""
import argparse
import importlib.util
import json
import sys
import ntpath
from pathlib import Path

spec = importlib.util.spec_from_file_location("view_audit", Path(__file__).resolve().with_name("audit-drawing-view.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
check, expect, read = base.check, base.expect, base.read

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support import drawing_view_scale_contract as contract

PART = "drilled-plate.SLDPRT"
DRAWING = "drilled-plate.SLDDRW"
SCALED = contract.SCALED


def equal(left, right, reason):
    check(json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True), reason)


def one(events, name):
    row, = [row for row in events if row["event"] == name]
    return row


def validate_position(before, row, scaled, sheet):
    base.view_constraints(row)
    contract.geometry({"sheet": sheet, "views": [row]}, scaled)
    for key in ("name", "path", "unit", "coordinate_system", "configuration", "role"):
        equal(row[key], before[key], key + " changed")


def validate_refusal(proof, worker, events, folder):
    contract.refusal(proof)
    message = contract.REFUSAL
    expect(worker["first_error"], type="RuntimeError", message=message)
    expect(one(events, "scale-first-error"), detach_attempted=False, scale_attempted=False, save_attempted=False)
    check([e["event"] for e in events] == ["admitted-empty", "scale-first-error", "empty-catalog",
          "before-ExitApp", "ExitApp.begin", "ExitApp.return", "app-released", "after-ExitApp"], "refusal events")
    check("scaled_sha256" not in worker and not (folder / "view-scale.once").exists()
          and not (folder / "view-scale-reopen").exists(), "unexpected writer or reopen")
    return message


def validate_scaled(events, worker, proof, original, scaled, sha, size, reopen):
    actions = (["scaled-read-only"] if reopen else
               ["detach-intent", "detach-return", "scale-intent", "scale-return",
                "view-read", "scaled-save-intent", "scaled-save-return"])
    close = ["CloseDoc.begin", "CloseDoc.return", "CloseDoc.after", "CloseDoc.catalog"]
    check([e["event"] for e in events] == ["admitted-empty", "scale-open", "scale-open", "view-read",
          "view-read", *actions, "scaled-artifact", *close, *close, "empty-catalog", "before-ExitApp",
          "ExitApp.begin", "ExitApp.return", "app-released", "after-ExitApp"], "scale event order")
    for label in ("CloseDoc.begin", "CloseDoc.return", "CloseDoc.catalog"):
        check([e["file"] for e in events if e["event"] == label] == [SCALED, PART], "close target")
    for row in events:
        if row["event"] == "CloseDoc.after":
            expect(row, signaled=False, code=None)
    for event, name in zip(events[1:3], (PART, SCALED if reopen else DRAWING)):
        expect(event, file=name)
        expect(event["receipt"], api_errors=0)
        mode = event["receipt"]["open_mode"]
        expect(mode, requested="resolved", actual="resolved", matches_request=True,
               actual_read_only=(name == PART or reopen), view_only=False)
        if name != PART:
            expect(mode, detailing_mode=False, resolved_count=1, lightweight_count=0, unloaded_count=0)
    expect(worker, scaled_sha256=sha)
    expect(one(events, "scaled-artifact"), sha256=sha)
    before, = proof["snapshot"]["views"]
    readings = [e["view"] for e in events if e["event"] == "view-read"]
    for index, row in enumerate(readings):
        validate_position(before, row, reopen or index == 2, proof["snapshot"]["sheet"])
    last = one(events, "scaled-read-only" if reopen else "scaled-save-intent")
    check(type(last["stamp"]) is int and last["stamp"] >= 0, "drawing stamp")
    equal(last["frame"], {"views": [readings[-1]], "sheet": proof["snapshot"]["sheet"]}, "final frame")
    if not reopen:
        intent = one(events, "detach-intent")
        check(type(intent["original_stamp"]) is int and intent["original_stamp"] >= 0, "original stamp")
        expect(intent, view=before["name"], use_sheet_scale=0)
        expect(one(events, "detach-return"), use_sheet_scale=False)
        expect(one(events, "scale-intent"), scale_decimal=1.)
        equal(one(events, "scale-intent")["ratio"], [1., 1.], "target ratio")
        saved = one(events, "scaled-save-return")["receipt"]
        expect(saved, action="document.save-as", output=scaled, ok=True, save_attempted=True,
               api_saved=True, save_errors=0, save_warnings=0)
        expect(saved["document_before"], path=original, type=3, modified=True)
        expect(saved["document"], path=scaled, type=3, modified=False)
        expect(saved["artifact"], path=scaled, kind="native-document", format="SLDDRW", size_bytes=size)
        expect(saved["file_verification"], non_empty=True, minimum_size_valid=True)


def audit(root, head, wheel, run_id, control, ref):
    check(control in ("single", "refusal"), "control")
    single = control == "single"
    matrix, hashes = base.envelope(root, head, wheel, run_id, status=int(not single))
    runtime = read(root / "runtime.json")
    check(ref.startswith("refs/heads/"), "branch")
    expect(runtime, control=control, ref=ref, run_attempt="1", workflow_sha=head,
           workflow_ref="YJBeetle/SWCLI/.github/workflows/ci.yml@" + ref,
           image_sha256=contract.IMAGE, drawing_template_sha256=contract.TEMPLATE)
    expect(matrix, scope="generated-view-scale-" + control)
    folder = root / "evidence"
    fixtures = root / "fixtures"
    check({p.name for p in fixtures.iterdir()} == ({PART, DRAWING, SCALED} if single else {PART, DRAWING}),
          "unexpected file inventory")
    names = ["generate", "view-reader", "view-scale"] + (["view-scale-reopen"] if single else [])
    check(list(matrix["cases"]) == names, "phase order")
    seen = set()
    events = {}
    for case in names:
        summary = matrix["cases"][case]
        events[case] = base.phase(folder, case, summary, hashes, single=single)
        expect(one(events[case], "before-ExitApp"), signaled=False, code=None)
        identity = summary["cad_identity"]
        key = identity["pid"], identity["creation_timestamp"]
        check(key not in seen, "reused CAD")
        seen.add(key)
    generator = events["generate"]
    source = one(generator, "single-right-view" if single else "three-standard-views")["result"]
    expect(source, ok=True)
    base.frames(source, events["view-reader"], single=single)
    proof = one(events["view-reader"], "view-preflight")
    part = proof["context"]["source"]["path"]
    directory = ntpath.dirname(part)
    check(ntpath.isabs(part) and ntpath.basename(directory) == "fixtures"
          and ntpath.basename(ntpath.dirname(directory)) == control, "generated directory")
    for name, label in ((PART, "save-part"), (DRAWING, "save-drawing")):
        expect(one(generator, label)["result"], output=ntpath.join(directory, name),
               ok=True, api_saved=True, save_attempted=True, save_errors=0, save_warnings=0)
    result = dict(audit_passed=True, control=control, source_commit=head, run_id=run_id,
                  native_matrix_success=single, original_sha256=hashes, cad_exits=[0]*len(names))
    if single:
        contract.generated_view(source, proof)
        contract.geometry(proof["snapshot"], False)
        expect(proof["targets"][1], blocked_by=["inherited-scale"])
        check((folder / "view-scale.once").is_file(), "missing exclusive intent")
        scaled = fixtures / SCALED
        sha, size = base.digest(scaled), scaled.stat().st_size
        check(size >= 512 and sha != hashes[DRAWING], "unchanged or invalid new drawing")
        for case in names[2:]:
            validate_scaled(events[case], read(folder / case / "worker.json"), proof,
                           ntpath.join(directory, DRAWING), ntpath.join(directory, SCALED),
                           sha, size, case == "view-scale-reopen")
        result.update(scaled_sha256=sha, position_puts=0, detach_puts=1, scale_puts=1, scaled_saves=1)
    else:
        reason = validate_refusal(proof, read(folder / "view-scale/worker.json"), events["view-scale"], folder)
        result.update(refusal=reason, position_puts=0, detach_puts=0, scale_puts=0, scaled_saves=0)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--control", choices=("single", "refusal"), required=True)
    parser.add_argument("--ref", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    print(json.dumps(audit(**vars(parser.parse_args())), indent=2))
