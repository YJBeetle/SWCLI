"""Verify extracted hosted view evidence. No imports from the artifact or installed product."""
import argparse
from collections import Counter
import hashlib
import json
import math
import ntpath
from pathlib import Path
import re
from zipfile import ZipFile


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def decode(raw):
    def pairs(items):
        check(len(dict(items)) == len(items), "duplicate JSON key")
        return dict(items)

    def number(token):
        result = float(token)
        check(math.isfinite(result), "non-finite number")
        return result

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=number, parse_float=number)


def read(path):
    check(not path.is_symlink(), str(path))
    return decode(path.read_bytes())


def digest(path):
    check(path.is_file() and not path.is_symlink(), str(path))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expect(row, **fields):
    for key, value in fields.items():
        check(type(row[key]) is type(value) and row[key] == value, key)


def trace(path, case, pid, *, single=False):
    stack, calls = [], []
    for line in path.read_bytes().splitlines():
        if b"swcli.native-call" not in line:
            continue
        row = decode(line)
        expect(row, event="swcli.native-call", worker_pid=pid, request_id="plate-" + case,
               operation="private.view." + case)
        key = row["sequence"], row["stage"], row["call"]
        check(type(key[0]) is int, "trace sequence type")
        if row["phase"] == "begin":
            check(type(key[0]) is int and key[0] == len(calls) and (stack or not calls), "trace sequence")
            stack.append(key)
            calls.append(key[1:])
        else:
            check(stack and stack.pop() == key and row["phase"] in ("end", "error"), "trace pair")
            if (key[0] == 0 or case in ("view-reader", "view-move", "view-reopen", "view-scale",
                                        "view-scale-reopen") or key[2] == "IModelDocExtension.SaveAs3"):
                expect(row, phase="end")
    check(not stack and calls and calls[0] == ("operation", "private.view." + case), "incomplete trace")
    counts = Counter(calls)
    if case in ("view-move", "view-scale") and not single:
        allowed = {"GetProcessID", "StartupProcessCompleted", "RevisionNumber", "Visible", "UserControl",
                   "UserControlBackground", "GetDocumentCount", "GetDocuments", "ExitApp"}
        check(all(stage in ("drawing", "read") and name in allowed for stage, name in calls[1:]),
              "refusal opened or touched a document")
        check(("read", "GetDocuments") in calls and ("read", "ExitApp") in calls, "refusal cleanup")
    elif case in ("view-scale", "view-scale-reopen"):
        from gate_support.drawing_view_scale_contract import trace_scale
        trace_scale(calls, counts, writing=case == "view-scale")
    elif case in ("view-reader", "view-move", "view-reopen"):
        writing = case == "view-move"
        reads = 3 if writing else 2 if single else 6
        check(counts["document-open", "SldWorks.OpenDoc7"] == 2
              and counts["view-preflight", "GetDependentViewCount"] == reads, "open and dependencies")
        for member in ("PositionLocked", "GetAlignment", "ScaleDecimal", "UseParentScale",
                       "UseSheetScale", "ScaleRatio", "Position", "GetBaseView"):
            check(counts["read", member] == reads, member)
        operations = [pair for pair in calls if re.search(
            r"SaveAs|^Save[0-9]*$|SetPosition|SetScale|ActivateSheet|Rebuild3|\.put$", pair[1])]
        check(operations == ([("view-move", "Position.put"), ("drawing", "EditRebuild3"),
                              ("read", "EditRebuild3"), ("native-save-as", "IModelDocExtension.SaveAs3")]
                             if writing else []), "unexpected write sequence")
        if case != "view-reader":
            order = [pair for pair in calls if pair in {("view-move", "GetOLEObjectCount"),
                     ("view-preflight", "GetDependentViewCount"), ("view-move", "Position.put"),
                     ("native-save-as", "IModelDocExtension.SaveAs3"), ("document-open", "SldWorks.OpenDoc7")}]
            inventory = [("view-preflight", "GetDependentViewCount"), ("view-move", "GetOLEObjectCount")]
            check(order == [("document-open", "SldWorks.OpenDoc7")]*2 + inventory*2 + (
                [("view-move", "Position.put")] + inventory +
                [("native-save-as", "IModelDocExtension.SaveAs3")] if writing else []), "inventory order")
    else:
        if single:
            check(counts["view-fixture", "CreateDrawViewFromModelView3"] == 1
                  and not any(call in ("Create1stAngleViews2", "Create3rdAngleViews2")
                              for _, call in calls), "single creation trace")
        check(counts["native-save-as", "IModelDocExtension.SaveAs3"] == 2, "generator saves")


def phase(root, case, summary, hashes, *, single=False):
    folder = root / case
    supervisor = read(folder / "supervisor.json")
    worker = read(folder / "worker.json")
    refused = case in ("view-move", "view-scale") and not single
    check(json.dumps(supervisor, sort_keys=True) == json.dumps(summary, sort_keys=True), "supervisor summary")
    expect(supervisor, case=case, success=not refused, forced=False, observation_complete=not refused,
           naturally_signaled=True, worker_exit_code=int(refused), cad_exit_code=0)
    expect(worker, case=case, success=not refused, business_complete=not refused, cad_exit_code=0,
           worker_pid=supervisor["worker_pid"], fixture_sha256=hashes)
    for item in (supervisor, worker):
        check((not item.get("first_error") or (refused and item is worker)) and not item.get("cleanup_error"), "phase error")
        expect(item["cad_machine"], process_machine=0, native_machine=0x8664)
    check(type(worker["worker_pid"]) is int and worker["worker_pid"] > 0, "worker PID")
    expect(worker["python_machine"], process_machine=0, native_machine=0x8664)
    expect(worker["host"], RevisionNumber="33.5.0", UserControl=True, Visible=True)
    identity = supervisor["cad_identity"]
    check(identity == read(folder / "offer.json") == read(folder / "admitted.json"), "CAD admission")
    obs = read(folder / "identity.json")
    expect(obs, observed_identity=identity, requested_pid=identity["pid"], terminate_right=True)
    check(type(identity["pid"]) is int and identity["pid"] > 0 and
          obs["launch_timestamp"] <= identity["creation_timestamp"] <= obs["observed_timestamp"], "CAD PID/time")
    expect(obs["image_query"], success=True, image=identity["image"], nul_at_returned_index=True)
    info = obs["image_path_identity"]
    expect(info, raw_image=identity["image"], samefile=True, file_ids_available=True,
           expanded_matches_expected=True, recorded_file_ids_match=True, raw_stat=info["expected_stat"])
    check(info["raw_stat"]["inode"] > 0 and ntpath.normcase(info["expansion"]["expanded_image"]) ==
          ntpath.normcase(r"C:\Program Files\SOLIDWORKS\SLDWORKS.exe"), "image")
    events = worker["events"]
    catalogs = [r["count"] for r in events if r["event"] == "CloseDoc.catalog"]
    check(all(type(n) is int for n in catalogs) and catalogs == ([] if refused else [1, 0])
          and events[-1]["event"] == "after-ExitApp", "close/exit events")
    expect(events[-1], signaled=True, code=0)
    trace(folder / "worker.stderr.log", case, worker["worker_pid"], single=single)
    return events


def view_constraints(row):
    for field in ("use_sheet_scale", "use_parent_scale"):
        check(type(row[field]) in (bool, int) and row[field] in (0, 1), "scale inheritance flag")
    check(type(row["native_type"]) is int and type(row["position_locked"]) is bool
          and type(row["alignment"]) is int and row["alignment"] in range(4)
          and type(row["dependent_count"]) is int and row["dependent_count"] in range(3),
          "native view constraint type or range")
    check(type(row["scale_decimal"]) in (int, float) and row["scale_decimal"] > 0,
          "scale decimal type or range")
    for field, size in (("scale", 2), ("position", 2), ("outline", 4), ("transform", 16)):
        values = row[field]
        check(type(values) is list and len(values) == size and all(
            type(v) in (int, float) and math.isfinite(v) for v in values), "numeric " + field)


def frames(generated, events, *, single=False):
    count = 1 if single else 3
    opened = [row for row in events if row["event"] == "OpenDoc7.return"]
    check([row["file"] for row in opened] == ["drilled-plate.SLDPRT", "drilled-plate.SLDDRW"], "reopen order")
    for row in opened:
        expect(row["receipt"], api_errors=0)
        expect(row["receipt"]["open_mode"], actual="resolved", actual_read_only=True, view_only=False)
    event, = [r for r in events if r["event"] == "view-preflight"]
    expect(event, off_sheet_rejections=count, write_authorized=False)
    sheet = generated["sheet"]["name"]
    frame = event["snapshot"]
    expect(frame["sheet"], name=sheet, projection="third-angle")
    tabs = event["context"]["tabs"]
    expect(tabs, sheet_names=[sheet], current_sheet=sheet)
    stale, = [r for r in events if r["event"] == "stale-stamp-rejected"]
    expect(stale, expected_stamp=tabs["update_stamp"] + 1)
    source = event["context"]["source"]
    expect(source, modified=False, needs_rebuild=0, type=1, configuration=generated["source"]["configuration"])
    check(ntpath.basename(source["path"]) == "drilled-plate.SLDPRT", "source path")
    rows = frame["views"]
    readings = [r["view"] for r in events if r["event"] == "view-read"]
    for view in rows + readings:
        view_constraints(view)
    # Python's equality considers true, 1 and 1.0 equal. Preserve raw VARIANT projections.
    check(json.dumps(readings, sort_keys=True) == json.dumps(rows * 2, sort_keys=True), "two raw inventories")
    check(len(rows) == count and len({r["name"].casefold() for r in rows}) == count and
          {r["role"] for r in rows} == ({"right"} if single else {"front", "right", "top"})
          and len(event["targets"]) == 2*count, "views")
    original = {r["name"]: r for r in generated["views"]}
    for i, row in enumerate(rows):
        prior = original[row["name"]]
        expect(row, role=prior["role"], configuration=source["configuration"])
        check(ntpath.normcase(row["path"]) == ntpath.normcase(source["path"]), "reference")
        a, b = row["scale"]
        check(min(a, b) > 0 and math.isclose(row["scale_decimal"], a/b)
              and math.isclose(row["transform"][12], a/b), "view scale")
        x, y = row["position"]
        move, scale = event["targets"][2*i:2*i+2]
        expect(move, position_m=[x + .001, y], ratio=None)
        expect(scale, position_m=None, ratio=[a*.9, b])
        for target, factor, offset in ((move, 1., .001), (scale, .9, 0.)):
            expect(target, sheet=sheet, view=row["name"], write_authorized=False)
            box = target["estimated_outline_m"]
            expected = [origin + (c-origin)*factor + delta for c, origin, delta in
                        zip(row["outline"], (x, y, x, y), (offset, 0., offset, 0.))]
            check(len(box) == 4 and all(math.isclose(v, w, abs_tol=1e-12)
                                         for v, w in zip(box, expected)), "estimated bounds")
            l, d, r, t = box
            w, h = frame["sheet"]["properties"][5:7]
            constraints = {
                "derived-or-unsupported": row["native_type"] not in (6, 7) or row["base"] is not None,
                "dependent-views": row["dependent_count"] or any(v["base"] == row["name"] for v in rows),
                "alignment": row["alignment"], "position-locked": row["position_locked"],
                "inherited-scale": target is scale and (row["use_parent_scale"] or row["use_sheet_scale"]),
                "outside-sheet": not (0 <= l < r <= w and 0 <= d < t <= h),
                "overlap": any(l < v["outline"][2] and r > v["outline"][0] and d < v["outline"][3]
                               and t > v["outline"][1] for v in rows if v is not row)}
            check(target["blocked_by"] == [k for k, v in constraints.items() if v], "constraint verdict")
    return event["targets"]


def envelope(root, head, wheel, run_id, status=0):
    check(re.fullmatch("[a-f0-9]{40}", head) and run_id.isdigit(), "head/run")
    check((root / "status.txt").read_text(encoding="ascii").strip() == str(status), "outer exit")
    runtime = read(root / "runtime.json")
    expect(runtime, status=status, abi="win-amd64", source_commit=head, run_id=run_id,
           wheel=wheel.name, wheel_sha256=digest(wheel))
    packages = runtime["packages"]
    check(int(packages["pywin32"].split(".")[0]) >= 312 and
          tuple(map(int, packages["jsonschema"].split(".")[:2])) >= (4, 18), "runtime dependencies")
    check(ntpath.normcase(runtime["template"]) ==
          ntpath.normcase(r"C:\Program Files\SOLIDWORKS\data\templates\gb.drwdot"), "unexpected template")
    with ZipFile(wheel) as archive:
        expect(runtime, installed_files=sum(n.startswith("swcli/") for n in archive.namelist()))
    folder = root / "evidence"
    matrix = read(folder / "matrix.json")
    expect(matrix, success=status == 0, source_commit=head,
           runner_arch="X64", python_version=runtime["python"], image_sha256=runtime["image_sha256"],
           drawing_template_sha256=runtime["drawing_template_sha256"])
    check(runtime["python"].startswith("3.14."), "runtime")
    expect(matrix["process_machine"], process_machine=0, native_machine=0x8664)
    hashes = read(folder / "fixture-sha256.json")
    check(hashes == {f: digest(root / "fixtures" / f) for f in ("drilled-plate.SLDPRT", "drilled-plate.SLDDRW")},
          "fixture hashes")
    return matrix, hashes


def audit(root, head, wheel, run_id):
    matrix, hashes = envelope(root, head, wheel, run_id)
    folder = root / "evidence"
    expect(matrix, scope="generated-drawing-view-read-only")
    check(set(matrix["cases"]) == {"generate", "view-reader"}, "cases")
    generated, reader = [phase(folder, case, matrix["cases"][case], hashes) for case in ("generate", "view-reader")]
    check(matrix["cases"]["generate"]["cad_identity"] != matrix["cases"]["view-reader"]["cad_identity"],
          "same CAD instance")
    for event, filename in (("save-part", "drilled-plate.SLDPRT"), ("save-drawing", "drilled-plate.SLDDRW")):
        result, = [r["result"] for r in generated if r["event"] == event]
        expect(result, ok=True, api_saved=True, save_attempted=True, save_errors=0,
               save_warnings=0)
        check(ntpath.basename(result["output"]) == filename, "generator file")
    creation, = [r["result"] for r in generated if r["event"] == "three-standard-views"]
    expect(creation, ok=True)
    return dict(success=True, source_commit=head, targets=frames(creation, reader), write_authorized=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--head", required=True)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    print(json.dumps(audit(**vars(parser.parse_args())), indent=2))
