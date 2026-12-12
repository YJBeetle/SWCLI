"""Offline replay of one private hosted move control, using only trusted local code."""
import argparse
import importlib.util
import json
import math
import ntpath
from pathlib import Path

spec = importlib.util.spec_from_file_location("view_audit", Path(__file__).resolve().with_name("audit-drawing-view.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
check, expect, read = base.check, base.expect, base.read

PART = "drilled-plate.SLDPRT"
DRAWING = "drilled-plate.SLDDRW"
MOVED = "drilled-plate-right-1mm.SLDDRW"
BRANCH = "refs/heads/codex/v03-parallel-x64"


def equal(left, right, reason):
    check(json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True), reason)


def one(events, name):
    row, = [row for row in events if row["event"] == name]
    return row


def validate_position(before, row, moved):
    base.view_constraints(row)
    omit = {"position", "transform", "outline"}
    equal({k: v for k, v in row.items() if k not in omit},
          {k: v for k, v in before.items() if k not in omit}, "reference, scale or constraints changed")
    for key, indices in (("position", (0,)), ("transform", (9,)), ("outline", (0, 2))):
        for i, value in enumerate(row[key]):
            shift = .001 if moved and i in indices else 0.
            check(abs(value - before[key][i] - shift) <= 1e-8, key + " increment")


def validate_single(proof):
    frame = proof["snapshot"]
    sheet = frame["sheet"]
    row, = frame["views"]
    expect(sheet, format_available=False, unit="meter")
    props = sheet["properties"]
    check(len(props) == 8 and all(type(n) in (int, float) for n in props)
          and props[:2] == [6, 13] and props[4] == 0 and props[5:7] == [.297, .21]
          and min(props[2:4]) > 0 and sheet["format_path"] in ("", "*.drt"), "blank A4")
    check(all(abs(a-b) <= 1e-9 for a, b in zip(row["transform"], (0,0,1,0,1,0,-1,0,0))),
          "right orientation")
    x, y = row["position"]
    left, bottom, right, top = row["outline"]
    check(.010 < left < x < right < .297-.011 and .055 < bottom < y < top < .210-.010, "swept margins")
    expect(row, role="right", base=None, position_locked=False, dependent_count=0, alignment=0,
           unit="meter", coordinate_system="sheet")
    check(not row["use_parent_scale"] and not proof["targets"][0]["blocked_by"], "move not admissible")
    if row["use_sheet_scale"]:
        check(math.isclose(row["scale_decimal"], props[2]/props[3]), "sheet scale")


def validate_refusal(proof, worker, events, folder):
    target = next((t for t in proof["targets"][::2] if t["blocked_by"]), None)
    check(target and {"alignment", "dependent-views", "derived-or-unsupported"} & set(target["blocked_by"]),
          "expected specific three-view dependency guard")
    message = f"blocked {target['view']}: {target['blocked_by']}"
    expect(worker["first_error"], type="RuntimeError", message=message)
    expect(one(events, "move-first-error"), put_attempted=False, save_attempted=False)
    check([e["event"] for e in events] == ["admitted-empty", "move-first-error", "empty-catalog",
          "before-ExitApp", "ExitApp.begin", "ExitApp.return", "app-released", "after-ExitApp"], "refusal events")
    check("moved_sha256" not in worker and not (folder / "view-move.once").exists()
          and not (folder / "view-reopen").exists(), "unexpected writer or reopen")
    return message


def validate_moved(events, worker, proof, original, moved, sha, size, reopen):
    actions = (["moved-read-only"] if reopen else
               ["position-put-intent", "position-put-return", "view-read", "moved-save-intent", "moved-save-return"])
    close = ["CloseDoc.begin", "CloseDoc.return", "CloseDoc.after", "CloseDoc.catalog"]
    check([e["event"] for e in events] == ["admitted-empty", "move-open", "move-open", "view-read",
          "view-read", *actions, "moved-artifact", *close, *close, "empty-catalog", "before-ExitApp",
          "ExitApp.begin", "ExitApp.return", "app-released", "after-ExitApp"], "move event order")
    check([e["file"] for e in events if e["event"] == "CloseDoc.catalog"] == [MOVED, PART], "close target")
    for event, name in zip(events[1:3], (PART, MOVED if reopen else DRAWING)):
        expect(event, file=name)
        expect(event["receipt"], api_errors=0)
        mode = event["receipt"]["open_mode"]
        expect(mode, requested="resolved", actual="resolved", matches_request=True,
               actual_read_only=(name == PART or reopen), view_only=False)
        if name != PART:
            expect(mode, detailing_mode=False, resolved_count=1, lightweight_count=0, unloaded_count=0)
    expect(worker, moved_sha256=sha)
    expect(one(events, "moved-artifact"), sha256=sha)
    before, = proof["snapshot"]["views"]
    readings = [e["view"] for e in events if e["event"] == "view-read"]
    for index, row in enumerate(readings):
        validate_position(before, row, reopen or index == 2)
    last = one(events, "moved-read-only" if reopen else "moved-save-intent")
    check(type(last["stamp"]) is int and last["stamp"] >= 0, "drawing stamp")
    equal(last["frame"], {"views": [readings[-1]], "sheet": proof["snapshot"]["sheet"]}, "final frame")
    if not reopen:
        intent = one(events, "position-put-intent")
        check(type(intent["original_stamp"]) is int and intent["original_stamp"] >= 0, "original stamp")
        equal(intent["target"], proof["targets"][0], "put target")
        saved = one(events, "moved-save-return")["receipt"]
        expect(saved, action="document.save-as", output=moved, ok=True, save_attempted=True,
               api_saved=True, save_errors=0, save_warnings=0)
        expect(saved["document_before"], path=original, type=3, modified=True)
        expect(saved["document"], path=moved, type=3, modified=False)
        expect(saved["artifact"], path=moved, kind="native-document", format="SLDDRW", size_bytes=size)
        expect(saved["file_verification"], non_empty=True, minimum_size_valid=True)


def audit(root, head, wheel, run_id, control):
    check(control in ("single", "refusal"), "control")
    single = control == "single"
    matrix, hashes = base.envelope(root, head, wheel, run_id, status=int(not single))
    runtime = read(root / "runtime.json")
    expect(runtime, control=control, ref=BRANCH, run_attempt="1",
           image_sha256="911309f7494e806f22914bab40aa65531c01b45888ec482ac555fbd8b4f0a18b",
           drawing_template_sha256="8662d4f8719a39fb18ebdc9e1cf363a71162c1c0c6d660db5ce04fe118d25783")
    expect(matrix, scope="generated-" + ("single" if single else "drawing") + "-view-move-trial")
    folder = root / "evidence"
    fixtures = root / "fixtures"
    check({p.name for p in fixtures.iterdir()} == ({PART, DRAWING, MOVED} if single else {PART, DRAWING}),
          "unexpected file inventory")
    names = ["generate", "view-reader", "view-move"] + (["view-reopen"] if single else [])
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
        validate_single(proof)
        check((folder / "view-move.once").is_file(), "missing exclusive intent")
        moved = fixtures / MOVED
        sha, size = base.digest(moved), moved.stat().st_size
        check(size >= 512 and sha != hashes[DRAWING], "unchanged or invalid new drawing")
        for case in names[2:]:
            validate_moved(events[case], read(folder / case / "worker.json"), proof,
                           ntpath.join(directory, DRAWING), ntpath.join(directory, MOVED),
                           sha, size, case == "view-reopen")
        result.update(moved_sha256=sha, position_puts=1, moved_saves=1)
    else:
        reason = validate_refusal(proof, read(folder / "view-move/worker.json"), events["view-move"], folder)
        result.update(refusal=reason, position_puts=0, moved_saves=0)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--control", choices=("single", "refusal"), required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    print(json.dumps(audit(**vars(parser.parse_args())), indent=2))
