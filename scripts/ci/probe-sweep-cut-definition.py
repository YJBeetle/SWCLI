"""Private S14 calibration. Called only by an owning, pinned workstation supervisor.

The caller admits an empty hidden SW 33.5.0 host and checks both installed
type libraries, the wheel and CAD process. No attachment, sweep commit,
file save, retry or public-contract override is provided by this module.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import traceback

from swcli.hosts.windows import _com_value as get, _dispatch
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_sketches import (
    _create_profile_sketch_windows_with_handle, _create_without_inference,
    _rectangle_verification, _unabsorbed_profile, create_circle_sketch_windows_with_handle,
)
from swcli.hosts.windows_sketch_inspection import _segment, inspect_sketch_windows
from swcli.hosts.windows_feature_inspection import _same, _state
from swcli.hosts.windows_sweep_cuts import _healthy, verify_box
from swcli.sweep_cut import verify_sources

TEMPLATE_SHA = "87c9d60f05af1e294b66dbd8302ab0c77ee79f235e5fd7ca90ded92065695c9e"
PINS = {
    "sldworks.tlb": "585e008c1322754e313dfb23d34b681b40fe4664a9c32d2c00f6250cb8741159",
    "swconst.tlb": "95e36f79890b9dcfb6048218af1f46e2244df60e689a7fba62091e37d47005d6",
}
# Installed ISweepFeatureData (DISPID, INVOKEKIND, VARTYPE).
READS = {
    "Direction": (46, 2, 3), "TwistControlType": (6, 2, 2),
    "PathAlignmentType": (37, 2, 3), "FeatureScope": (28, 2, 11),
    "AutoSelect": (29, 2, 11), "CircularProfile": (44, 2, 11),
    "ThinFeature": (53, 2, 11), "IsBossFeature": (20, 1, 11),
    "GetCutSweepOption": (43, 1, 3), "GetGuideCurvesCount": (19, 1, 2),
}


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def record(root, name, value):
    with (root / (name + ".json")).open("x", encoding="utf-8") as file:
        json.dump(value, file, indent=2, ensure_ascii=False, allow_nan=False)
        file.flush()
        os.fsync(file.fileno())


def template_path():
    template = (Path(os.environ["ProgramData"]) / "SOLIDWORKS" / "SOLIDWORKS 2025"
                / "templates" / "gb_part.prtdot")
    check(template.is_file() and not template.is_symlink()
          and hashlib.sha256(template.read_bytes()).hexdigest() == TEMPLATE_SHA, "template mismatch")
    return str(template)


def path_segments(manager):
    line = manager.CreateLine(0., 0., 0., 0., .020, 0.)
    check(line is not None, "line creation failed")
    arc = manager.CreateArc(.030, .020, 0., 0., .020, 0., .030, .050, 0., -1)
    check(arc is not None, "arc creation failed")
    return [line, arc]


def stock_segments(manager):
    corners = [(-.010, -.010), (.030, -.010), (.030, .010), (-.010, .010)]
    lines = []
    for first, second in zip(corners, corners[1:] + corners[:1]):
        line = manager.CreateLine(*first, 0., *second, 0.)
        check(line is not None, "stock edge creation failed")
        lines.append(line)
    return lines


def read_path(sketch):
    segments = [_dispatch(s) for s in get(sketch, "GetSketchSegments") or ()]
    check(len(segments) == 2, "path census")
    return ([_segment(s, i) for i, s in enumerate(segments)],
            [get(s, "GetLength") * 1000 for s in segments])


def sketch(app, doc, *, stock):
    def observe(value):
        if stock:
            return _rectangle_verification(value, dict(min_x=-10, max_x=30, min_y=-10, max_y=10))
        segments, lengths = read_path(value)
        # The full directed shape and frames are checked before marked selection.
        return dict(passed=len(segments) == 2, segments=segments, lengths_mm=lengths)

    warnings = []
    result, feature = _create_profile_sketch_windows_with_handle(
        app=app, document=doc, plane="top" if stock else "front",
        action="private.s14-sketch", dimensions={"unit": "millimeter"},
        create_segments=lambda manager: _create_without_inference(
            manager, lambda: stock_segments(manager) if stock else path_segments(manager),
            warnings, native_method="CreateLine" if stock else "CreateLine/CreateArc",
            shape="box" if stock else "tangent path"),
        verify_sketch=observe)
    if warnings:
        result.setdefault("warnings", []).extend(warnings)
    return result, feature


def with_definition(app, doc, profile, path, root, report, observe):
    selection = get(doc, "SelectionManager")
    before, edit, active = _state(app, doc)
    check(edit is None and _same(app, active, doc) and selection.GetSelectedObjectCount2(-1) == 0,
          "pre-existing edit or selection")
    check(not _same(app, profile, path), "same sketches")
    for source in (profile, path):
        check(_unabsorbed_profile(app, doc, source) is not None, "source no longer available")
    profile_frame, path_frame = [
        inspect_sketch_windows(app=app, document=doc, sketch_feature=s, max_segments=n)
        for s, n in ((profile, 1), (path, 2))]
    record(root, "frames", [profile_frame, path_frame])
    check(profile_frame.get("ok") is True and path_frame.get("ok") is True, "source inspection")
    segments, lengths = read_path(get(path, "GetSpecificFeature2"))
    report["geometry"] = verify_sources(profile_frame, dict(path_frame, segments=segments), lengths)
    body, report["before_mm3"] = verify_box(app, doc)
    _healthy(doc)
    record(root, "before-selection", dict(state=before, geometry=report["geometry"],
                                          volume_mm3=report["before_mm3"]))
    report["stage"] = "selection"
    try:
        for role, source, mark in (("profile", profile, 1), ("path", path, 4)):
            check(source.Select2(mark == 4, mark) is True, role + " Select2")
        check(selection.GetSelectedObjectCount2(-1) == 2, "selection census")
        for role, source, mark in (("profile", profile, 1), ("path", path, 4)):
            check(selection.GetSelectedObjectCount2(mark) == 1, role + " mark count")
            value = selection.GetSelectedObject6(1, mark)
            check(value is not None, "missing " + role)
            same = [app.IsSame(source, value), app.IsSame(value, source)]
            representation = "feature"
            if all(type(v) is int and v == 0 for v in same):
                representation = "sketch"
                sketch_obj = get(source, "GetSpecificFeature2")
                same = [app.IsSame(sketch_obj, value), app.IsSame(value, sketch_obj)]
            record(root, role + "-selection", dict(mark=mark, same=same, representation=representation))
            check(all(type(v) is int and v == 1 for v in same), role + " selection identity")
        check(_state(app, doc)[0] == before, "selection changed state")
        report["stage"] = "definition"
        record(root, "definition-intent", {"swFmSweepCut": 18, "libraries": PINS})
        data = get(doc, "FeatureManager").CreateDefinition(18)
        check(data is not None, "null sweep cut definition")
        observe(data, before, body)
        data = None
    finally:
        try:
            doc.ClearSelection2(True)
            check(selection.GetSelectedObjectCount2(-1) == 0, "selection not cleared")
        except Exception as exc:
            report["cleanup_errors"].append("clear: " + repr(exc))


def read_values(data, names, root, report, key, prefix):
    values = report[key] = {}
    for name in names:
        dispid, kind, vt = READS[name]
        report["stage"] = prefix + name
        check(data._oleobj_.GetIDsOfNames(name) == dispid, name + " DISPID mismatch")
        value = data._oleobj_.InvokeTypes(dispid, 0, kind, (vt, 0), ())
        check(type(value) is (bool if vt == 11 else int), name + " type mismatch")
        values[name] = value
        record(root, key + "-" + name, dict(value=value, dispid=dispid, kind=kind, vt=vt))
    return values


def calibration(app, doc, profile, path, root, report):
    original = {}

    def observe(data, before, body):
        original.update(state=before, body=body)
        values = read_values(data, READS, root, report, "defaults", "")
        report["matches_profile_option"] = values["GetCutSweepOption"] == 1

    with_definition(app, doc, profile, path, root, report, observe)
    before, body = original["state"], original["body"]
    report["stage"] = "final-state"
    after, edit, active = _state(app, doc)
    current, report["after_mm3"] = verify_box(app, doc)
    record(root, "after-definition", dict(state=after, volume_mm3=report["after_mm3"]))
    check(not report["cleanup_errors"] and before == after and edit is None and _same(app, active, doc)
          and _same(app, body, current) and _same(app, current, body), "fixture changed")
    _healthy(doc)


def run_fixture(app, root, observe):
    root = Path(root)
    report = dict(success=False, native_acceptance=False, private_observation_only=True,
                  cleanup_errors=[], stage="admission")
    doc = None

    def owned():
        check(get(app, "GetDocumentCount") == 1 and _same(app, get(app, "ActiveDoc"), doc)
              and get(doc, "GetType") == 1 and get(doc, "GetPathName") == "", "ownership drift")

    def create(name, fn, **kwargs):
        report["stage"] = name
        owned()
        value, handle = fn(app=app, document=doc, **kwargs)
        record(root, name, value)
        check(value.get("ok") is True and not value.get("warnings") and handle is not None, name)
        return handle

    try:
        check(get(app, "GetDocumentCount") == 0 and get(app, "Visible") is False
              and get(app, "RevisionNumber") == "33.5.0", "unexpected host")
        template = template_path()
        record(root, "new-document-intent", dict(template_sha256=TEMPLATE_SHA))
        doc = app.NewDocument(template, 0, 0., 0.)
        check(doc is not None, "no part")
        base = create("base", lambda app, document: sketch(app, document, stock=True))
        create("extrusion", extrude_sketch_windows_with_handle, sketch_feature=base, depth_mm=60.)
        profile = create("circle", create_circle_sketch_windows_with_handle, plane="top", radius_mm=3.)
        path = create("path", lambda app, document: sketch(app, document, stock=False))
        report["stage"] = "geometry"
        owned()
        observe(app, doc, profile, path, root, report)
        report["stage"] = "complete"
    except BaseException as exc:
        report["first_error"] = dict(stage=report["stage"], error=repr(exc), traceback=traceback.format_exc())
        raise
    finally:
        if doc is not None:
            try:
                owned()
                title = get(doc, "GetTitle")
                check(isinstance(title, str) and title.strip(), "no title")
                app.CloseDoc(title)
                check(get(app, "GetDocumentCount") == 0, "part close failed")
            except Exception as exc:
                report["cleanup_errors"].append("close: " + repr(exc))
        report["success"] = report["stage"] == "complete" and not report["cleanup_errors"]
        record(root, "fixture-report", report)
    check(report["success"], "fixture cleanup failed")
    return report


def run(app, root):
    return run_fixture(app, root, calibration)
