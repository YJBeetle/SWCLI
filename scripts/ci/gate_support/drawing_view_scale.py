"""Private single-view trial. No caller-supplied model, ratio or save target."""
import importlib.util
import os
from pathlib import Path

from gate_support.drawing_view_preflight import _snapshot
from gate_support.drawing_view_move import _context, digest, obstacles, plan
from gate_support.drawing_view_scale_contract import (
    PART, DRAWING, SCALED, REFUSAL, generated_view, geometry, refusal, require,
)
from swcli.hosts.native_trace import native_call
from swcli.hosts.windows import _dispatch
from swcli.hosts.windows_drawings import _get, _source
from swcli.hosts.windows_feature_inspection import _same
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_open_modes import open_explicit_document


def _put(view, name, value):
    require(name == "ScaleDecimal" and type(value) is float and value == 1., "invalid scale write")
    import pythoncom

    dispatch = view._oleobj_
    dispatch.Invoke(dispatch.GetIDsOfNames(name), 0, pythoncom.DISPATCH_PROPERTYPUT, False, value)


def execute(app, drawing, part, path, generated, proof, note, *, reopen, check_files):
    require(path.name == (SCALED if reopen else DRAWING), "unexpected trial file")
    original = proof["snapshot"]
    geometry(original, False)
    targets, index = plan(original, single=True)
    require(index == 0 and targets == proof["targets"] and proof["off_sheet_rejections"] == 1
            and proof["write_authorized"] is False and targets[1]["blocked_by"] == ["inherited-scale"],
            "not solely blocked by sheet inheritance")
    source = _source(part)
    require(source["type"] == 1 and source["modified"] is False and source["needs_rebuild"] == 0
            and Path(source["path"]).resolve() == path.parent / PART, "invalid source")
    sheet = _get(drawing, "GetCurrentSheet")
    context = dict(source=source, tabs=proof["context"]["tabs"])
    initial = _context(app, drawing, part, path, sheet, source, read_only=reopen, dirty=False)

    def observe(scaled, handle, dirty, stamp):
        frame, (view,) = _snapshot(app, drawing, part, context, generated, note, single=True)
        geometry(frame, scaled)
        require(frame["sheet"] == original["sheet"] and (handle is None or _same(app, handle, view)),
                "sheet or view changed")
        obstacles(drawing, sheet, [view], single=True)
        check_files()
        require(_context(app, drawing, part, path, sheet, source, read_only=reopen, dirty=dirty) == stamp,
                "stale drawing stamp")
        return frame, view

    _, view = observe(reopen, None, False, initial)
    frame, view = observe(reopen, view, False, initial)
    if reopen:
        note("scaled-read-only", frame=frame, stamp=initial)
        return

    # Set View Scale (VBA): changing ScaleDecimal itself releases sheet inheritance.
    # No independent UseSheetScale setter, no fallback if the scale change fails.
    check_files()
    require(_same(app, drawing, _get(app, "ActiveDoc")) and _same(app, sheet, _get(drawing, "GetCurrentSheet"))
            and _same(app, part, _get(view, "ReferencedDocument")) and _source(part) == source
            and _get(view, "GetName2") == frame["views"][0]["name"]
            and _get(view, "PositionLocked") is False and _get(view, "GetBaseView") is None
            and _get(view, "UseSheetScale") is True and _get(view, "UseParentScale") is False
            and _get(view, "GetAlignment") == 0
            and native_call("view-scale", "GetDependentViewCount",
                            lambda: view.GetDependentViewCount(True, 0)) == 0,
            "target changed before scale assignment")
    require(_context(app, drawing, part, path, sheet, source, read_only=False, dirty=False) == initial,
            "stale drawing stamp at scale assignment")
    note("scale-intent", original_stamp=initial, view=frame["views"][0]["name"],
         use_sheet_scale_before=True, scale_decimal=1., ratio=[1., 1.])
    native_call("view-scale", "ScaleDecimal.put", lambda: _put(view, "ScaleDecimal", 1.))
    note("scale-return")
    require(_get(drawing, "EditRebuild3") is True, "rebuild after scaling failed")
    observed = dict(use_sheet_scale=_get(view, "UseSheetScale"), use_parent_scale=_get(view, "UseParentScale"),
                    scale_decimal=_get(view, "ScaleDecimal"))
    note("scale-readback", **observed)
    require(observed["use_sheet_scale"] is False and observed["use_parent_scale"] is False
            and type(observed["scale_decimal"]) is float and observed["scale_decimal"] == 1.,
            "expected independent 1:1 after rebuild")
    stamp = _context(app, drawing, part, path, sheet, source, read_only=False, dirty=True)
    frame, _ = observe(True, view, True, stamp)
    output = path.parent / SCALED
    note("scaled-save-intent", frame=frame, stamp=stamp)
    saved = save_as_native_windows(str(output), document=drawing)
    note("scaled-save-return", receipt=saved)
    require(saved.get("ok") is True and saved["api_saved"] is True
            and saved["save_warnings"] == saved["save_errors"] == 0, "new drawing save failed")
    _context(app, drawing, part, output, sheet, source, read_only=False, dirty=False)
    note("scaled-artifact", sha256=digest(output))


def prior(evidence, fixtures, hashes, control, reopen):
    spec = importlib.util.spec_from_file_location(
        "plate_audit", Path(__file__).resolve().parents[1] / "audit-drawing-view.py")
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    matrix = audit.read(evidence / "matrix.json")
    audit.expect(matrix, scope="generated-view-scale-" + control, source_commit=os.environ["GITHUB_SHA"],
                 runner_arch="X64")
    single = control == "single"
    cases = matrix["cases"]
    expected = ["generate", "view-reader"] + (["view-scale"] if reopen else [])
    require(list(cases) == expected and
            cases["generate"]["cad_identity"] != cases["view-reader"]["cad_identity"],
            "missing independent generated preflight")
    generated, observed = [audit.phase(evidence, tag, cases[tag], hashes, single=single) for tag in ("generate", "view-reader")]
    for event, filename in (("save-part", PART), ("save-drawing", DRAWING)):
        receipt, = [r["result"] for r in generated if r["event"] == event]
        audit.expect(receipt, ok=True, api_saved=True, save_attempted=True, save_errors=0, save_warnings=0)
        require(Path(receipt["output"]).resolve() == fixtures / filename, "wrong generated path")
    label = "single-right-view" if single else "three-standard-views"
    creation, = [r["result"] for r in generated if r["event"] == label]
    audit.expect(creation, ok=True)
    proof, = [r for r in observed if r["event"] == "view-preflight"]
    audit.frames(creation, observed, single=single)
    if single:
        control_result = audit.read(evidence.parents[1] / "refusal" / "audit.json")
        audit.expect(control_result, audit_passed=True, source_commit=os.environ["GITHUB_SHA"],
                     run_id=os.environ["GITHUB_RUN_ID"], control="refusal", refusal=REFUSAL,
                     native_matrix_success=False, scale_puts=0, detach_puts=0, scaled_saves=0, position_puts=0)
    if reopen:
        audit.phase(evidence, "view-scale", cases["view-scale"], hashes, single=True)
    if not single:
        refusal(proof)
        raise RuntimeError(REFUSAL)
    generated_view(creation, proof)
    geometry(proof["snapshot"], False)
    return creation, proof


def run(args, app, note, hashes):
    fixtures, evidence = args.fixtures, args.output.parent
    reopen = args.case == "view-scale-reopen"
    saved = fixtures / SCALED
    if reopen:
        import json
        previous = json.loads((evidence / "view-scale" / "worker.json").read_bytes())
        require(previous["success"] is True, "scale phase failed")
        scaled, = [r["sha256"] for r in previous["events"] if r["event"] == "scaled-artifact"]
    else:
        require(args.case == "view-scale", "wrong phase")

    def verify():
        require(hashes == {k: digest(fixtures / k) for k in (PART, DRAWING)}, "original bytes changed")
        if reopen:
            require(digest(saved) == scaled and scaled != hashes[DRAWING], "scaled drawing bytes changed")
        else:
            require(not saved.exists() and not saved.is_symlink(), "output exists")

    def opened(path, kind, readonly):
        receipt = {}
        document = open_explicit_document(app, path, kind, "resolved", {}, readonly, None, receipt)
        note("scale-open", file=path.name, receipt=receipt)
        mode = receipt["open_mode"]
        require(document is not None and receipt["api_errors"] == 0 and mode["actual"] == "resolved"
                and mode["actual_read_only"] is readonly and mode["view_only"] is False
                and Path(_get(document, "GetPathName")).resolve() == path, "unexpected fixture open")
        return document

    verify()
    generated, proof = prior(evidence, fixtures, hashes, args.scale_control, reopen)
    if not reopen:
        (evidence / "view-scale.once").touch(exist_ok=False)
    path = saved if reopen else fixtures / DRAWING
    part = opened(fixtures / PART, 1, True)
    drawing = opened(path, 3, reopen)
    execute(app, drawing, part, path, generated, proof, note, reopen=reopen, check_files=verify)
    if reopen:
        verify()
        note("scaled-artifact", sha256=scaled)


def close_targets(app, directory):
    owned = {directory / name for name in (PART, DRAWING, SCALED)}
    targets = []
    for raw in _get(app, "GetDocuments") or ():
        document = _dispatch(raw)
        path = Path(_get(document, "GetPathName")).resolve()
        require(path in owned, "unowned document")
        targets.append((path.name, _get(document, "GetTitle")))
    return sorted(targets, key=lambda pair: pair[0] == PART)
