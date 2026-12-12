"""Private horizontal driving length trial on a newly generated two-line part."""

import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path

from swcli.hosts.native_trace import native_call
from swcli.hosts.windows import _com_value as read, _dispatch
from swcli.hosts.windows_circle_positions import _guard
from swcli.hosts.windows_dimensions import (
    _CURRENT_CONFIGURATION, _DRIVING, _annotation_location, _boolean, _configuration, _descriptor,
    _equation_control, _integer, _same, _same_dimension, _variant,
)
from swcli.hosts.windows_documents import _diagnose_features, open_windows_document_with_handle
from swcli.hosts.windows_feature_depth_profiles import _profile_transform
from swcli.hosts.windows_line_constraints import observe, points_match
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_rectangle_center import _collection, _line
from swcli.hosts.windows_rectangle_dimensions import _prompt
from swcli.hosts.windows_sketches import _features
from swcli.hosts.windows_weldments import _require_empty_part
from swcli.line_constraints import KINDS, SOLVED, TOL


spec = importlib.util.spec_from_file_location(
    "line_constraints", Path(__file__).with_name("verify-line-constraints.py"))
lines = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lines)
checked = lines.checked
INITIAL = math.sqrt(101)
TARGET = 11.0


def require_prompt_off(app, case, phase):
    value = case.setdefault("input_on_create", {})[phase] = _prompt(app)
    checked(value is False, "dimension input prompt enabled; preferences will not be changed")


def profile_of(document):
    profiles = [f for f in _features(document) if read(f, "GetTypeName2") == "ProfileFeature"]
    checked(len(profiles) == 1 and read(profiles[0], "GetOwnerFeature") is None,
            "expected exactly one free sketch")
    return profiles[0]


def check_geometry(frame, expected, reference=None):
    # observe() already checks ownership, direction relations, planarity and local IDs.
    coords = frame["lines"]
    horizontal = sorted(coords["horizontal"]["points_mm"])
    a, b = horizontal
    start, end = SOLVED["horizontal"]
    delta = expected - INITIAL
    checked(points_match(coords["vertical"]["points_mm"], SOLVED["vertical"], TOL),
            "vertical endpoints changed")
    checked(abs(a[1] - start[1]) <= TOL and abs(b[1] - end[1]) <= TOL
            and abs(b[0] - a[0] - expected) <= TOL
            and start[0] - delta - TOL <= a[0] <= start[0] + TOL
            and end[0] - TOL <= b[0] <= end[0] + delta + TOL,
            "horizontal length or location changed unexpectedly")
    if reference is not None:
        for role in KINDS:
            checked(points_match(coords[role]["points_mm"], reference[role]["points_mm"], TOL),
                    "persisted geometry differs")
    frame["horizontal_length_mm"] = b[0] - a[0]


def parameter(app, document, feature, display, configuration, expected, readonly, frame):
    checked(display is not None and _integer(display, "Type2") == 11,
            "expected a horizontal display dimension")
    dimension = display.GetDimension2(0)
    checked(dimension is not None and _integer(dimension, "GetType") == 0
            and _same(app, read(dimension, "GetFeatureOwner"), feature),
            "expected a length on this sketch")
    facts = frame["parameter"] = _descriptor(document, dimension, kind="width")
    equation = frame["equation"] = _equation_control(document, facts["native_name"])
    design = frame["design_table"] = _boolean(dimension, "IsDesignTableDimension")
    checked(facts["configuration"] == configuration and facts["driven_state"] == _DRIVING
            and (readonly or not facts["read_only"]) and not equation["controlled"] and not design
            and abs(facts["value"] - expected) <= TOL, "unexpected dimension value or control")
    return dimension


def snapshot(app, document, case, phase, expected, *, binding=None, readonly=False):
    frame = case[phase] = {}
    before = frame["before"] = _guard(app, document, readonly=readonly)
    checked(before["configuration"] == case["initial"]["before"]["configuration"],
            "unexpected active configuration")
    feature = profile_of(document)
    sketch = read(feature, "GetSpecificFeature2")
    transform = frame["transform"] = _profile_transform(sketch)
    checked(math.dist(transform, case["initial"]["transform"]) <= 1e-9, "sketch transform changed")
    observe(app, sketch, KINDS, frame)
    check_geometry(frame, expected, case["edited"]["lines"] if readonly else None)
    display = read(feature, "GetFirstDisplayDimension")
    dimension = parameter(app, document, feature, display, before["configuration"], expected, readonly, frame)
    checked(feature.GetNextDisplayDimension(display) is None, "extra or cyclic dimension display")
    if binding is not None:
        owner, native = binding
        checked(_same(app, owner, feature) and _same_dimension(app, native, dimension),
                "live dimension identity changed")
    health = frame["diagnostics"] = _diagnose_features(document, 500)
    checked(health["healthy"] and not health["truncated"] and _integer(document.Extension, "NeedsRebuild2") == 0,
            "part unhealthy or pending rebuild")
    frame["after"] = _guard(app, document, readonly=readonly)
    checked(frame["after"] == before, "document changed during dimension observation")


def add_length(app, document, case, call, feature, sketch, manager):
    initial = case["initial"]
    checked(feature.Select2(False, 0) is True, "could not select generated profile")
    call("EditSketch", lambda: read(document, "EditSketch"))
    checked(_same(app, read(manager, "ActiveSketch"), sketch), "wrong sketch edit")
    current = observe(app, sketch, KINDS, case.setdefault("in_edit", {}), reference=initial["lines"])
    horizontal = current["horizontal"]
    candidates = [_dispatch(s) for s in _collection(sketch, "GetSketchSegments")]
    edge, = [s for s in candidates if _line(app, sketch, s) == horizontal]
    document.ClearSelection2(True)
    checked(edge.Select4(False, _variant("dispatch", None)) is True, "line selection failed")
    selection = read(document, "SelectionManager")
    count = selection.GetSelectedObjectCount2(-1)
    checked(type(count) is int and count == 1
            and _line(app, sketch, selection.GetSelectedObject6(1, -1)) == horizontal,
            "selection does not identify the horizontal line")
    location = _annotation_location(app, sketch, (2 + INITIAL / 2) / 1000, -.003)
    require_prompt_off(app, case, "before_add")
    checked(_same(app, read(app, "ActiveDoc"), document) and read(document, "GetPathName") == ""
            and read(document, "IsOpenedReadOnly") is False and read(document, "IsOpenedViewOnly") is False
            and _configuration(document) == initial["before"]["configuration"]
            and _same(app, read(manager, "ActiveSketch"), sketch), "lost generated sketch")
    display = call("AddHorizontalDimension2", lambda: native_call(
        "sketch-distance", "ModelDoc2.AddHorizontalDimension2", lambda: document.AddHorizontalDimension2(*location)))
    dimension = parameter(app, document, feature, display, initial["before"]["configuration"],
                          INITIAL, False, case.setdefault("added", {}))
    checked(_same(app, read(manager, "ActiveSketch"), sketch), "lost edit after dimension creation")
    case["exit_attempted"] = True
    call("exit-sketch", lambda: manager.InsertSketch(True))
    document.ClearSelection2(True)
    return dimension


def drive(app, document, case, call):
    initial = case["initial"]
    check_geometry(initial, INITIAL)
    checked(_guard(app, document, readonly=False) == initial["after"], "stale generated part")
    feature = profile_of(document)
    sketch = read(feature, "GetSpecificFeature2")
    manager = read(document, "SketchManager")
    checked(read(feature, "GetFirstDisplayDimension") is None, "already dimensioned")
    try:
        dimension = add_length(app, document, case, call, feature, sketch, manager)
    except Exception:
        try:
            checked(_same(app, document, read(app, "ActiveDoc")), "refusing cleanup on a different part")
            active = read(manager, "ActiveSketch")
            if active is not None:
                checked(_same(app, active, sketch), "refusing to close another sketch")
                checked(not case.get("exit_attempted"), "edit exit already attempted")
                call("cleanup-sketch", lambda: manager.InsertSketch(True))
                checked(read(manager, "ActiveSketch") is None, "edit remained active")
            document.ClearSelection2(True)
        except Exception as error:
            case["edit_cleanup_error"] = str(error)
        raise
    binding = feature, dimension
    snapshot(app, document, case, "created", INITIAL, binding=binding)
    require_prompt_off(app, case, "before_set")
    checked(_guard(app, document, readonly=False) == case["created"]["after"], "stale dimension")
    status = case["setter_status"] = call("SetSystemValue3", lambda: native_call(
        "sketch-distance", "Dimension.SetSystemValue3",
        lambda: dimension.SetSystemValue3(TARGET / 1000, _CURRENT_CONFIGURATION, _variant("empty", None))))
    checked(type(status) is int and status == 0, "length setter rejected or unreadable")
    case["rebuilt"] = call("rebuild", lambda: read(document, "EditRebuild3"))
    checked(case["rebuilt"] is True, "rebuild failed")
    snapshot(app, document, case, "edited", TARGET, binding=binding)


def run_case(app, output, constants, plane, reverse, call, case, report, live, **kwargs):
    pid = report["host"]["process_id"]
    path = output / "SketchDistance.SLDPRT"
    case.update(success=False, initial_mm=INITIAL, target_mm=TARGET)
    checked(plane == "front" and reverse is False and live["document"] is None
            and report["host"]["revision"] == "33.5.0" and not path.exists() and not path.is_symlink(),
            "requires a new front case on SOLIDWORKS 2025 SP5")
    lines.catalog(app, pid, None)
    require_prompt_off(app, case, "preflight")
    case["enums"] = call("constraint-enums", lines.check_enums)
    made, document = call("part", lambda: create_part_windows_with_handle(app=app))
    live["document"] = document
    case["part"] = made
    checked(made["ok"] and made["created"] is True and document is not None and not made.get("warnings"),
            "expected fresh generated part")
    lines.catalog(app, pid, document)
    _guard(app, document, readonly=False)
    _require_empty_part(document)
    lines.build(app, document, call, case)
    lines.catalog(app, pid, document)
    drive(app, document, case, call)
    lines.catalog(app, pid, document)
    require_prompt_off(app, case, "before_save")
    checked(_guard(app, document, readonly=False) == case["edited"]["after"]
            and not path.exists() and not path.is_symlink(), "target changed before save")
    saved = case["save"] = call("save", lambda: save_as_native_windows(str(path), document=document))
    checked(saved["ok"] and saved["api_saved"] is True and not saved.get("warnings")
            and saved["save_errors"] == saved["save_warnings"] == 0 and path.stat().st_size >= 512
            and path.samefile(read(document, "GetPathName")) and read(document, "GetSaveFlag") is False,
            "save failed or warned")
    digest = case["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()

    def close(role):
        nonlocal document
        lines.catalog(app, pid, document)
        title = read(document, "GetTitle")
        checked(isinstance(title, str) and title.strip(), "missing close title")
        document = live["document"] = None
        call("close", lambda: app.CloseDoc(title))
        lines.catalog(app, pid, None)
        actual = case[role + "_close_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        checked(actual == digest, "part bytes changed")

    close("writer")
    opened, document = call("reopen", lambda: open_windows_document_with_handle(
        str(path), app=app, read_only=True))
    live["document"] = document
    case["open"] = opened
    checked(opened["ok"] and opened["api_errors"] == opened["api_warnings"] == 0
            and document is not None, "read-only reopen failed or warned")
    lines.catalog(app, pid, document)
    state = case["reader"] = {key: read(document, key) for key in
                              ("GetPathName", "IsOpenedReadOnly", "IsOpenedViewOnly", "GetSaveFlag")}
    checked(path.samefile(state["GetPathName"]) and state["IsOpenedReadOnly"] is True
            and state["IsOpenedViewOnly"] is False and state["GetSaveFlag"] is False,
            "incorrect reopened part state")
    snapshot(app, document, case, "reopened", TARGET, readonly=True)
    checked(read(document, "GetSaveFlag") is False, "reader dirtied part")
    close("reader")
    require_prompt_off(app, case, "after_close")
    case["success"] = True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-generated-part", action="store_true", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    image = Path(lines.runner.owned.EXPECTED_CI_IMAGE)
    swconst = image.with_name("swconst.tlb")
    if not image.is_file() or not swconst.is_file():
        parser.error("expected the dedicated Windows CI installation")
    args.output_dir.mkdir()
    output = args.output_dir.resolve()
    (output / "preflight.json").write_text(json.dumps(dict(initial_mm=INITIAL, target_mm=TARGET)) + "\n",
                                             encoding="utf-8")
    return lines.runner.run(output, swconst, image, scenario=run_case, label="sketch-distance")


if __name__ == "__main__":
    raise SystemExit(main())
