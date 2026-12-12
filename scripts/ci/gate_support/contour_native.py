"""Private mixed-contour probe. No public dispatcher or host acquisition."""

import hashlib
import json
import math
from pathlib import Path
import time
import traceback

from swcli.contour_geometry import TOLERANCE_MM, validate_contour
from swcli.hosts.windows import _com_value
from swcli.hosts.windows_contours import _create_profile, observe_contour
from swcli.hosts.windows_dimension_discovery import _state
from swcli.hosts.windows_documents import _diagnose_features, open_windows_document_with_handle
from swcli.hosts.windows_feature_depth_profiles import _owned_profile, _profile_transform
from swcli.hosts.windows_feature_inspection import _same, _types
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_measurements import measure_part_windows
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_sketches import STANDARD_PLANES, _features


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _mm(value):
    _require(type(value) in (int, float) and math.isfinite(value), "invalid native measurement")
    return value * 1000.0


def capsule(clockwise):
    """20 mm between centers, 5 mm radius. Opposite windings, same material."""
    y = 5 if clockwise else -5
    direction = "cw" if clockwise else "ccw"
    return dict(start_mm=dict(x=-10, y=y), segments=[
        dict(kind="line", end_mm=dict(x=10, y=y)),
        dict(kind="arc", center_mm=dict(x=10, y=0), end_mm=dict(x=10, y=-y), direction=direction),
        dict(kind="line", end_mm=dict(x=-10, y=-y)),
        dict(kind="arc", center_mm=dict(x=-10, y=0), end_mm=dict(x=-10, y=y), direction=direction),
    ])


def probe_capsule(*, app, admitted_pid, plane, clockwise, call, case, live):
    """One fixed case inside an independently supervised, exclusive, new host.

    The owning supervisor supplies a synchronous trace callback, retains the CAD
    process handle, and must always close live['document'] and check native exit.
    """
    _require(type(plane) is str and plane in STANDARD_PLANES and type(clockwise) is bool,
             "expected a standard plane and an explicit boolean winding")
    _require(not case and live["document"] is None, "case requires fresh state")
    case.update(plane=plane, input=capsule(clockwise), full_acceptance_eligible=False,
                geometry_verified=False)
    expected = validate_contour(**case["input"])
    _require(type(admitted_pid) is int and admitted_pid > 0
             and _com_value(app, "GetProcessID") == admitted_pid
             and _com_value(app, "GetDocumentCount") == 0, "owned empty host required")
    made, document = call("create-part", lambda: create_part_windows_with_handle(app=app))
    live["document"] = document
    case["part"] = made
    _require(made["ok"] and document is not None and not made.get("warnings"), "part creation failed")
    result, profile = call("create-contour", lambda: _create_profile(app, document, plane, expected, call))
    case["profile"] = result
    _require(result["ok"] and profile is not None and not result.get("warnings"), "contour creation failed")
    built, boss = call("extrude", lambda: extrude_sketch_windows_with_handle(
        app=app, document=document, sketch_feature=profile, depth_mm=10, reverse=False))
    case["boss"] = built
    _require(built["ok"] and boss is not None and not built.get("warnings"), "extrusion failed")
    parent, _, sketch = call("owned-profile", lambda: _owned_profile(app, document, boss))
    _require(_same(app, profile, parent), "extrusion absorbed a different sketch")
    case["absorbed"] = call("absorbed-contour", lambda: observe_contour(sketch, expected))
    measured = case["measurement"] = call("measure", lambda: measure_part_windows(document=document))
    _require(measured["ok"] and not measured.get("warnings"), "measurement failed")
    _check_metrics(measured["metrics"])
    case["geometry_verified"] = True
    return profile, boss


def _check_metrics(metrics):
    _require(type(metrics["solid_body_count"]) is int and metrics["solid_body_count"] == 1,
             "expected one solid")
    area, perimeter = 200 + 25 * math.pi, 40 + 10 * math.pi
    for key, target in (("volume_mm3", area * 10), ("surface_area_mm2", 2 * area + perimeter * 10)):
        _require(math.isclose(metrics[key], target, rel_tol=0, abs_tol=1e-5), f"{key} differs")


def _check_catalog(app, pid, document):
    _require(_com_value(app, "GetProcessID") == pid, "host PID changed")
    count = _com_value(app, "GetDocumentCount")
    docs = tuple(_com_value(app, "GetDocuments") or ())
    expected = 0 if document is None else 1
    _require(type(count) is int and count == len(docs) == expected, "unexpected document catalog")
    if document is not None:
        _require(_same(app, document, docs[0]), "catalog document identity changed")


def _readback(app, document, case, path, call):
    evidence = case["readback"] = {}
    before = evidence["before"] = _state(document)[0]
    evidence.update(read_only=_com_value(document, "IsOpenedReadOnly"),
                    view_only=_com_value(document, "IsOpenedViewOnly"),
                    modified=_com_value(document, "GetSaveFlag"),
                    path=_com_value(document, "GetPathName"))
    _require(evidence["read_only"] is True and evidence["view_only"] is False
             and evidence["modified"] is False and path.samefile(evidence["path"])
             and not before["editing"] and before["configuration"] == case["saved_state"]["configuration"],
             "wrong read-only reopen state")
    bosses = [f for f in _features(document) if _types(f)[1] == "Extrusion"]
    _require(len(bosses) == 1, "reopened boss missing or ambiguous")
    _, parents, sketch = _owned_profile(app, document, bosses[0])
    evidence["parent_ids"] = parents
    evidence["transform"] = _profile_transform(sketch)
    saved_transform = case["profile"]["model_to_sketch_transform"]
    _require(len(saved_transform) == 16 and all(abs(a - b) <= 1e-9
             for a, b in zip(evidence["transform"], saved_transform)), "sketch transform changed")
    evidence["contour"] = call("readback-contour", lambda:
        observe_contour(sketch, validate_contour(**case["input"])))
    definition = _com_value(bosses[0], "GetDefinition")
    evidence.update(depth_mm=_mm(definition.GetDepth(True)), end_condition=definition.GetEndCondition(True),
                    reverse=_com_value(definition, "ReverseDirection"),
                    both_directions=_com_value(definition, "BothDirections"))
    _require(type(evidence["end_condition"]) is int and evidence["end_condition"] == 0
             and abs(evidence["depth_mm"] - 10) <= TOLERANCE_MM
             and evidence["reverse"] is False and evidence["both_directions"] is False,
             "reopened blind boss definition changed")
    measured = evidence["measurement"] = call("readback-measure", lambda:
        measure_part_windows(document=document))
    _require(measured["ok"] and not measured.get("warnings"), "readback measurement failed")
    _check_metrics(measured["metrics"])
    diagnostic = evidence["diagnostics"] = _diagnose_features(document, 500)
    evidence["needs_rebuild"] = _com_value(document.Extension, "NeedsRebuild2")
    evidence["after"] = _state(document)[0]
    _require(diagnostic["healthy"] and not diagnostic["truncated"]
             and evidence["needs_rebuild"] == 0 and evidence["after"] == before
             and _com_value(document, "GetSaveFlag") is False, "readback unhealthy or changed document")


def run_smoke(app, output_dir, swconst=None, *, admitted_pid):
    """Run once on the supervisor's admitted STA. The caller owns CAD exit.

    No swconst enum lookup is needed. This hook accepts the common supervisor
    argument for compatibility. Its only input model is a newly created part.
    """
    output = Path(output_dir).resolve(strict=True) / "contour-smoke"
    output.mkdir()
    path = output / "Contour.SLDPRT"
    case = {}
    live = {"document": None}
    report = dict(success=False, full_acceptance_eligible=False, admitted_pid=admitted_pid,
                  case=case, cleanup_errors=[])
    report_path = output / "report.json"

    def persist():
        scratch = output / "report.tmp"
        scratch.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        scratch.replace(report_path)

    with (output / "trace.jsonl").open("x", encoding="utf-8", buffering=1) as trace:
        def call(label, action):
            def event(phase):
                trace.write(json.dumps(dict(call=label, phase=phase, time=time.time())) + "\n")
            event("begin")
            persist()
            try:
                result = action()
            except BaseException:
                event("error")
                raise
            event("end")
            return result

        def close():
            _check_catalog(app, admitted_pid, live["document"])
            title = _com_value(live["document"], "GetTitle")
            _require(isinstance(title, str) and title.strip(), "missing exact close title")
            live["document"] = None
            app.CloseDoc(title)
            _check_catalog(app, admitted_pid, None)

        try:
            _require(type(admitted_pid) is int and admitted_pid > 0, "missing admitted PID")
            call("empty-host", lambda: _check_catalog(app, admitted_pid, None))
            probe_capsule(app=app, admitted_pid=admitted_pid, plane="front", clockwise=False,
                          call=call, case=case, live=live)
            _check_catalog(app, admitted_pid, live["document"])
            saved = case["save"] = call("save", lambda:
                save_as_native_windows(str(path), document=live["document"]))
            _require(saved["ok"] and saved["api_saved"] is True
                     and saved["save_errors"] == saved["save_warnings"] == 0
                     and not saved.get("warnings") and path.stat().st_size >= 512,
                     "native save failed or warned")
            case["saved_state"] = _state(live["document"])[0]
            case["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            call("close-writer", close)
            _require(hashlib.sha256(path.read_bytes()).hexdigest() == case["sha256"],
                     "bytes changed on writer close")
            opened, live["document"] = call("reopen", lambda:
                open_windows_document_with_handle(str(path), app=app, read_only=True))
            case["open"] = opened
            _require(opened["ok"] and opened["api_errors"] == 0 and live["document"] is not None,
                     "read-only reopen failed")
            _check_catalog(app, admitted_pid, live["document"])
            call("readback", lambda: _readback(app, live["document"], case, path, call))
            call("close-reader", close)
            case["final_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            _require(case["final_sha256"] == case["sha256"], "read-only reopen changed part bytes")
            report["success"] = True
        except BaseException as exc:
            report["failure"] = dict(type=type(exc).__name__, message=str(exc),
                                     traceback=traceback.format_exc())
            if live["document"] is not None:
                try:
                    call("close-after-failure", close)
                except Exception as cleanup:
                    report["cleanup_errors"].append(str(cleanup))
            raise
        finally:
            persist()
    return report
