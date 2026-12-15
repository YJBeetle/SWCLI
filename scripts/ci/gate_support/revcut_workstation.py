"""Private R13 stages for an externally supervised, fresh CAD STA.

No launcher, COM activation, attachment, retry, preference toggle or public
operation registration. The supervisor must retain its handle through exit.
"""
from contextlib import redirect_stderr
import hashlib
import json
import math
import os
from pathlib import Path
import traceback

from swcli import revcut
from swcli.hosts.native_trace import native_call, trace_native_request
from swcli.hosts.windows import _com_value as get
from swcli.hosts.windows_documents import _diagnose_features, open_windows_document_with_handle
from swcli.hosts.windows_entity_geometry import observe_surface_geometry
from swcli.hosts.windows_feature_depth import _running_command
from swcli.hosts.windows_feature_inspection import _same, _state
from swcli.hosts.windows_measurements import measure_part_windows
from swcli.hosts.windows_rectangle_profiles import observe_rectangle_profile
from swcli.hosts.windows_revcut import _probe_revcut_windows_with_handle, _single_solid
from swcli.hosts.windows_revolves import (
    _axis_points, _native_constants, _require_standard_origin_plane,
    _sketch_transform, observe_offset_rectangle_axis,
)
from swcli.hosts.windows_save_as import save_as3
from swcli.hosts.windows_sketches import (
    _create_profile_sketch_windows_with_handle, _create_without_inference,
    _features, _unabsorbed_profile, create_circle_sketch_windows_with_handle,
)

TEMPLATE = Path(r"C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2025\templates\gb_part.prtdot")
INSTALL = Path(r"C:\Program Files\SOLIDWORKS Corp 2025\SOLIDWORKS")
PINS = {
    TEMPLATE: "87c9d60f05af1e294b66dbd8302ab0c77ee79f235e5fd7ca90ded92065695c9e",
    INSTALL / "sldworks.tlb": "585e008c1322754e313dfb23d34b681b40fe4664a9c32d2c00f6250cb8741159",
    INSTALL / "swconst.tlb": "95e36f79890b9dcfb6048218af1f46e2244df60e689a7fba62091e37d47005d6",
}


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())


def admit(app, *, selection_only=False):
    constants = _native_constants(app)
    require(constants is not None and get(app, "Visible") is False and
            get(app, "GetDocumentCount") == 0, "expected isolated hidden 33.5.0 Windows host")
    for path, digest in PINS.items():
        require(path.is_file() and sha(path) == digest, f"unexpected installation {path.name}")
    wanted = set(constants) | ({"swSelSKETCHES"} if selection_only else set())
    # Match the four constants used by the existing private RevCut probe.
    import pythoncom
    library = pythoncom.LoadTypeLib(str(INSTALL / "swconst.tlb"))
    found = {}
    for index in range(library.GetTypeInfoCount()):
        info = library.GetTypeInfo(index)
        attr = info.GetTypeAttr()
        if attr.typekind != pythoncom.TKIND_ENUM:
            continue
        for offset in range(attr.cVars):
            desc = info.GetVarDesc(offset)
            name = info.GetDocumentation(desc[0])[0]
            if name in wanted:
                require(name not in found and type(desc.value) is int, "invalid native constant")
                found[name] = desc.value
    require(set(found) == wanted and all(found[k] == constants[k] for k in constants), "swconst differs")
    return found


def near(actual, expected):
    return type(actual) in (float, int) and math.isclose(actual, expected, rel_tol=0, abs_tol=1e-7)


def verify_stock(rows, metrics):
    revcut.verify_metrics(metrics)
    require(len(rows) == 3, "expected two caps and one cylindrical wall")
    planes = sorted((r["plane"] for r in rows if "plane" in r), key=lambda p: p["point_mm"][1])
    walls = [r["cylinder"] for r in rows if "cylinder" in r]
    require(len(planes) == 2 and len(walls) == 1, "unexpected stock topology")
    for plane, y, sign in zip(planes, (-10, 20), (-1, 1)):
        require(near(plane["point_mm"][1], y) and
                all(near(v, t) for v, t in zip(plane["outward_normal"], (0, sign, 0))), "cap mismatch")
    wall = walls[0]
    require(near(wall["radius_mm"], 15) and
            all(near(wall["axis_point_mm"][i], 0) and near(wall["axis_direction"][i], 0)
                for i in (0, 2)) and any(near(wall["axis_direction"][1], sign) for sign in (1, -1)),
            "cylinder offset, axis or radius mismatch")


def check_stock(document, evidence):
    body = _single_solid(document)
    faces = get(body, "GetFaces")
    require(isinstance(faces, (tuple, list)) and len(faces) == get(body, "GetFaceCount") == 3,
            "stock face count")
    rows = evidence["surfaces"] = []
    for face in faces:
        surface = get(face, "GetSurface")
        plane, cylinder = get(surface, "IsPlane"), get(surface, "IsCylinder")
        require(type(plane) is bool and type(cylinder) is bool and plane != cylinder, "unknown surface")
        rows.append(observe_surface_geometry(face, surface, "plane" if plane else "cylinder"))
    measurement = evidence["measurement"] = measure_part_windows(document=document)
    require(measurement["ok"] is True, "stock measurement unavailable")
    verify_stock(rows, measurement["metrics"])
    health = evidence["health"] = _diagnose_features(document, 500)
    require(health["healthy"] is True and health["truncated"] is False, "stock health")


def draw(manager):
    corners = ((.002, -.005), (.012, -.005), (.012, .015), (.002, .015))
    segments = []
    for i, start in enumerate(corners):
        end = corners[(i + 1) % 4]
        edge = native_call("fixture", "CreateLine", lambda: manager.CreateLine(*start, 0., *end, 0.))
        require(edge is not None, "rectangle line creation failed")
        segments.append(edge)
    for start, end in ((corners[0], corners[2]), (corners[1], corners[3]), ((0., -.005), (0., .015))):
        line = native_call("fixture", "CreateCenterLine",
                           lambda: manager.CreateCenterLine(*start, 0., *end, 0.))
        require(line is not None, "construction line creation failed")
        segments.append(line)
    return segments


def profile(sketch):
    rectangle = observe_rectangle_profile(sketch)
    axis = observe_offset_rectangle_axis(sketch, rectangle)
    return dict(passed=True, bounds_mm=rectangle.bounds_mm, axis_mm=_axis_points(axis),
                segments=rectangle.native_segment_count, construction=rectangle.construction_segment_count)


def make_stock(app, report):
    doc = native_call("fixture", "NewDocument", lambda: app.NewDocument(str(TEMPLATE), 0, 0., 0.))
    require(doc is not None and get(app, "GetDocumentCount") == 1 and get(doc, "GetType") == 1 and
            get(doc, "GetPathName") == "" and not doc.GetBodies2(-1, False), "expected new empty part")
    circle, sketch = create_circle_sketch_windows_with_handle(app=app, document=doc, plane="top", radius_mm=15.)
    report["circle"] = circle
    require(circle["ok"] is True and not circle.get("warnings") and sketch is not None and
            _unabsorbed_profile(app, doc, sketch) is not None, "stock circle")
    top = get(sketch, "GetSpecificFeature2")
    require(_require_standard_origin_plane(app, doc, top, _sketch_transform(top)) == "top", "stock plane")
    selection = get(doc, "SelectionManager")
    require(sketch.Select2(False, 0) is True and selection.GetSelectedObjectCount2(-1) == 1 and
            _same(app, selection.GetSelectedObject6(1, 0), sketch), "stock selection")
    boss = native_call("fixture", "FeatureExtrusion3", lambda: get(doc, "FeatureManager").FeatureExtrusion3(
        False, False, False, 0, 0, .020, .010, False, False, False, False, 0., 0.,
        False, False, False, False, True, True, True, 0, 0., False))
    require(boss is not None and get(boss, "GetTypeName2") in ("Boss", "Extrusion"), "stock extrusion")
    doc.ClearSelection2(True)
    require(get(doc, "EditRebuild3") is True, "stock rebuild")
    check_stock(doc, report.setdefault("stock", {}))
    warnings = report["fixture_warnings"] = []
    result, feature = _create_profile_sketch_windows_with_handle(
        app=app, document=doc, plane="front", action="private-revcut-fixture",
        dimensions={"bounds_mm": list(revcut.BOUNDS)},
        create_segments=lambda m: _create_without_inference(
            m, lambda: draw(m), warnings, native_method="CreateLine/CreateCenterLine", shape="R13"),
        verify_sketch=profile)
    report["profile"] = result
    require(result["ok"] is True and not result.get("warnings") and not warnings and
            feature is not None, "front rectangle with axis")
    return doc, feature


def check_document(app, doc, report, *, read_only=False):
    require(get(app, "GetDocumentCount") == 1 and _same(app, get(app, "ActiveDoc"), doc) and
            get(doc, "IsOpenedReadOnly") is read_only and get(doc, "IsOpenedViewOnly") is False and
            get(doc, "GetConfigurationCount") == 1 and
            get(doc, "SelectionManager").GetSelectedObjectCount2(-1) == 0, "unexpected part state")
    features = list(_features(doc))
    report["tree"] = kinds = [get(f, "GetTypeName2") for f in features]
    require(sum(k in ("Boss", "Extrusion") for k in kinds) == 1 and "RevCut" not in kinds, "unexpected tree")
    profiles = [f for f, k in zip(features, kinds)
                if k == "ProfileFeature" and _unabsorbed_profile(app, doc, f) is not None]
    require(len(profiles) == 1, "expected exactly one free sketch")
    sketch = get(profiles[0], "GetSpecificFeature2")
    _require_standard_origin_plane(app, doc, sketch, _sketch_transform(sketch), front_only=True)
    report["observed_profile"] = profile(sketch)
    check_stock(doc, report.setdefault("preflight", {}))
    return profiles[0]


def copy_source(source, expected, target):
    require(source.is_file() and not source.is_symlink() and source.suffix.lower() == ".sldprt"
            and sha(source) == expected, "fixture digest")
    with target.open("xb") as out:
        out.write(source.read_bytes())
    require(sha(target) == expected, "fixture copy digest")


def zero(receipt, *keys):
    return all(type(receipt.get(k)) is int and receipt[k] == 0 for k in keys)


def probe(app, root, source, expected, constants, report):
    target = root / "copy.SLDPRT"
    copy_source(source, expected, target)
    opened, doc = open_windows_document_with_handle(str(target), app=app, read_only=False, mode="resolved")
    report["open"] = opened
    mode = opened["open_mode"]
    require(opened["ok"] is True and zero(opened, "api_errors", "api_warnings") and
            mode["actual"] == "resolved" and mode["actual_read_only"] is False and
            mode["view_only"] is False and not mode.get("observation_error") and
            Path(get(doc, "GetPathName")).samefile(target) and get(doc, "GetSaveFlag") is False, "copy open")
    feature = check_document(app, doc, report)
    stamp = _state(app, doc)[0]["update_stamp"]
    record(root / "probe-intent.json", dict(source_sha256=expected, stamp=stamp, request="r13-private-writer"))
    receipt, cut = _probe_revcut_windows_with_handle(
        app=app, document=doc, sketch_feature=feature, expected_update_stamp=stamp, constants=constants)
    report["probe"] = receipt
    record(root / "probe-result.json", receipt)
    require(receipt["probe_passed"] is True and cut is not None and receipt["ok"] is False and
            receipt["error"]["type"] == "RevCutEvidenceIncomplete" and not receipt["cleanup_errors"] and
            all(receipt["mutation"][k] is True for k in ("attempted", "creation_returned", "may_have_changed")),
            "bounded probe failed, no save or retry")
    return doc


def save_close(app, doc, target, report):
    require(not target.exists() and not target.is_symlink(), "existing output")
    save = report["save"] = {}
    require(save_as3(doc, str(target), receipt=save) is True and zero(save, "save_errors", "save_warnings")
            and get(doc, "GetSaveFlag") is False and Path(get(doc, "GetPathName")).samefile(target)
            and target.stat().st_size >= 512, "SaveAs3 failed or warned")
    report.update(path=str(target), sha256=sha(target))
    app.CloseDoc(get(doc, "GetTitle"))
    require(get(app, "GetDocumentCount") == 0 and sha(target) == report["sha256"], "close or hash drift")


def stage(app, root, source=None, expected=None):
    root = Path(root)
    require(root.is_dir() and not root.is_symlink() and not any(root.iterdir()), "fresh private output required")
    phase = "fixture" if source is None else "writer"
    report = dict(success=False, phase=phase, native_acceptance=False, public_write_gate="closed",
                  source_sha256=expected)
    prior = os.environ.get("SWCLI_TRACE_NATIVE_CALLS")
    try:
        constants = admit(app)
        report.update(pid=get(app, "GetProcessID"), constants=constants, pins={p.name: d for p, d in PINS.items()})
        record(root / "admission.json", report)
        os.environ["SWCLI_TRACE_NATIVE_CALLS"] = "1"
        with (root / "native.jsonl").open("x", encoding="utf-8") as trace, redirect_stderr(trace), \
                trace_native_request("r13-private-" + phase, "internal.revcut." + phase):
            if source is None:
                doc, feature = make_stock(app, report)
                current = check_document(app, doc, report)
                require(_same(app, current, feature) and _same(app, feature, current), "fixture sketch changed")
                save_close(app, doc, root / "stock.SLDPRT", report)
            else:
                doc = probe(app, root, source, expected, constants, report)
                save_close(app, doc, root / "candidate.SLDPRT", report)
                require(sha(source) == expected, "frozen source changed")
        report["success"] = True
        return report
    except BaseException as exc:
        report["first_error"] = dict(type=type(exc).__name__, message=str(exc), trace=traceback.format_exc())
        raise
    finally:
        if prior is None:
            os.environ.pop("SWCLI_TRACE_NATIVE_CALLS", None)
        else:
            os.environ["SWCLI_TRACE_NATIVE_CALLS"] = prior
        record(root / "fixture-report.json", report)


def run(app, root):
    """Default direct worker entry. Only generate the frozen source."""
    return stage(app, root)


def run_probe(app, root, *, source, expected_sha256):
    """Distinct worker and externally pinned, successful fixture required."""
    require(source is not None and expected_sha256, "missing approved fixture")
    return stage(app, root, Path(source), expected_sha256)


STOCK_SHA256 = "c787c84a469a62e1f56db9a2eea5e26792905c772c5fb066ea0048f3ad25bbcb"


def _inspect_selection(app, doc, feature, axis, constants, report):
    selection = get(doc, "SelectionManager")
    count = selection.GetSelectedObjectCount2(-1)
    require(type(count) is int and count == 0, "selection already occupied")
    before, _, foreground = _state(app, doc)
    report["before"] = before
    require(before["modified"] is False and before["editing"] is False and _same(app, doc, foreground)
            and _running_command(app)["ui_active"] is False, "unexpected active state")
    try:
        require(native_call("selection", "Sketch.Select2", lambda: feature.Select2(False, 0)) is True,
                "profile selection")
        data = get(selection, "CreateSelectData")
        data.Mark = 4
        require(native_call("selection", "Axis.Select4", lambda: axis.Select4(True, data)) is True,
                "axis selection")
        report["count"] = selection.GetSelectedObjectCount2(-1)
        require(type(report["count"]) is int and report["count"] == 2, "selection count")
        report["items"] = []
        for index, mark, expected, entity in ((1, 0, "swSelSKETCHES", feature), (2, 4, "swSelSKETCHSEGS", axis)):
            row = dict(index=index, expected_type=expected, expected_mark=mark)
            report["items"].append(row)
            row["mark"] = selection.GetSelectedObjectMark(index)
            row["type"] = selection.GetSelectedObjectType3(index, -1)
            row["count"] = selection.GetSelectedObjectCount2(mark)
            for key, selected in (("by_order", selection.GetSelectedObject6(index, -1)),
                                  ("by_mark", selection.GetSelectedObject6(1, mark))):
                require(selected is not None, "missing selection")
                row[key] = [app.IsSame(selected, entity), app.IsSame(entity, selected)]
        report["during"] = _state(app, doc)[0]
        for row in report["items"]:
            require(all(type(n) is int and n == v for n, v in (
                (row["mark"], row["expected_mark"]), (row["type"], constants[row["expected_type"]]),
                (row["count"], 1))) and all(type(n) is int and n == 1 for n in row["by_order"] + row["by_mark"]),
                "selection mark, type, count or bidirectional identity differs")
        require(report["during"] == before, "selection changed document state")
    finally:
        try:
            native_call("selection", "ClearSelection2", lambda: doc.ClearSelection2(True))
            report["after"] = _state(app, doc)[0]
            left = selection.GetSelectedObjectCount2(-1)
            require(type(left) is int and left == 0 and report["after"] == before, "selection restoration")
        except Exception as exc:
            report["cleanup_errors"].append(str(exc))
    require(not report["cleanup_errors"], "selection cleanup failed")


def run_selection(app, root, *, source):
    """Only inspect marks on an independent read-only copy. Never invoke the cut."""
    root, source = Path(root), Path(source)
    require(root.is_dir() and not root.is_symlink() and not any(root.iterdir()), "fresh private output required")
    report = dict(success=False, phase="selection-only", native_acceptance=False, public_write_gate="closed",
                  source_sha256=STOCK_SHA256, cleanup_errors=[])
    prior = os.environ.get("SWCLI_TRACE_NATIVE_CALLS")
    try:
        constants = admit(app, selection_only=True)
        report.update(pid=get(app, "GetProcessID"), constants=constants)
        target = root / "copy.SLDPRT"
        copy_source(source, STOCK_SHA256, target)
        record(root / "admission.json", report)
        os.environ["SWCLI_TRACE_NATIVE_CALLS"] = "1"
        with (root / "native.jsonl").open("x", encoding="utf-8") as trace, redirect_stderr(trace), \
                trace_native_request("r13-selection-only", "internal.revcut.selection"):
            opened, doc = open_windows_document_with_handle(
                str(target), app=app, read_only=True, mode="resolved")
            report["open"] = opened
            mode = opened["open_mode"]
            require(opened["ok"] is True and zero(opened, "api_errors", "api_warnings") and
                    mode["actual"] == "resolved" and mode["actual_read_only"] is True and
                    mode["view_only"] is False and not mode.get("observation_error") and
                    Path(get(doc, "GetPathName")).samefile(target) and get(doc, "GetSaveFlag") is False,
                    "unexpected read-only mode")
            feature = check_document(app, doc, report, read_only=True)
            sketch = get(feature, "GetSpecificFeature2")
            axis = observe_offset_rectangle_axis(sketch, observe_rectangle_profile(sketch))
            _inspect_selection(app, doc, feature, axis, constants, report)
            require(get(doc, "IsOpenedReadOnly") is True and get(doc, "GetSaveFlag") is False,
                    "unexpected document change")
            app.CloseDoc(get(doc, "GetTitle"))
            report.update(source_after=sha(source), copy_after=sha(target))
            require(get(app, "GetDocumentCount") == 0 and
                    report["source_after"] == report["copy_after"] == STOCK_SHA256, "close or file drift")
        report["success"] = True
        return report
    except BaseException as exc:
        report["first_error"] = dict(type=type(exc).__name__, message=str(exc), trace=traceback.format_exc())
        raise
    finally:
        if prior is None:
            os.environ.pop("SWCLI_TRACE_NATIVE_CALLS", None)
        else:
            os.environ["SWCLI_TRACE_NATIVE_CALLS"] = prior
        record(root / "fixture-report.json", report)
