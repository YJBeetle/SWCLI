"""Private one-variable R13 control. Never invoked by product or CLI.

Run once under external CAD ownership, on an independent writable copy of the
approved, topology-checked part. Only Merge differs from the 570f6e18 NULL case.
Do not switch the axis, alter direction, retry, save, or infer qualification.
"""
from contextlib import redirect_stderr
import hashlib
import json
import importlib.util
import math
import os
from pathlib import Path
import traceback

from swcli import revcut
from swcli.hosts.native_trace import native_call, trace_native_request
from swcli.hosts.windows import _com_value as get
from swcli.hosts.windows_feature_inspection import _FeatureError, _state
from swcli.hosts.windows_revcut import _single_solid, observe_revcut_definition


def require(value, message):
    if not value:
        raise RuntimeError(message)


helper = Path(__file__).with_name("revcut_workstation.py")
require(hashlib.sha256(helper.read_bytes()).hexdigest() ==
        "caa0207133024d3d48058add0c1360b379dc618ab301c35b0209a443617b947e", "unrecognized helper")
spec = importlib.util.spec_from_file_location("r13_autoselect_stock", helper)
stock = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stock)


def pair(app, a, b):
    require(a is not None and b is not None, "missing native object")
    return [app.IsSame(a, b), app.IsSame(b, a)]


def identical(values):
    return len(values) == 2 and all(type(n) is int and n == 1 for n in values)


def fixed_arguments(constants):
    return (True, True, False, True, False, False,
            constants["swEndCondBlind"], constants["swEndCondBlind"], math.pi / 2, 0.0,
            False, False, 0.0, 0.0, constants["swThinWallOneDirection"], 0.0, 0.0,
            True, False, True)


def check_selection(app, manager, profile, axis, report):
    rows = report["items"] = []
    for index, mark, expected in ((1, 0, profile), (2, 4, axis)):
        rows.append(dict(mark=manager.GetSelectedObjectMark(index),
                         kind=manager.GetSelectedObjectType3(index, -1),
                         count=manager.GetSelectedObjectCount2(mark),
                         by_order=pair(app, manager.GetSelectedObject6(index, -1), expected),
                         by_mark=pair(app, manager.GetSelectedObject6(1, mark), expected)))
    for row, mark, kind in zip(rows, (0, 4), (9, 24)):
        # SelectionManager type 24 is the prior stock observation. The definition
        # GetAxisType has a separate, unchanged expectation in windows_revcut.
        require(all(type(row[k]) is int and row[k] == v for k, v in (
            ("mark", mark), ("kind", kind), ("count", 1))) and
            identical(row["by_order"]) and identical(row["by_mark"]), "selection differs from baseline")
    count = manager.GetSelectedObjectCount2(-1)
    require(type(count) is int and count == 2, "unexpected additional body or sketch selection")


# Independent parallel axial rays from outside the stock. Avoid all seams.
LEVELS = (-7., -2., 5., 12., 17.)
RAYS = tuple((radius, angle) for radius in (1., 7., 13.5)
             for angle in (10, 45, 80, 100, 135, 170, 210, 260, 280, 350))


def origin(radius, angle):
    theta = math.radians(angle)
    return radius * math.cos(theta) / 1000, -.020, -radius * math.sin(theta) / 1000


def classify(count, raw, *, cut):
    require(type(count) is int and count > 0 and isinstance(raw, (list, tuple)) and
            len(raw) == 9 * count, "unexpected intersection array")
    hits = [[] for _ in RAYS]
    for start in range(0, len(raw), 9):
        row = raw[start:start + 9]
        require(all(type(v) in (float, int) and math.isfinite(v) for v in row), "non-finite hit")
        body, index, kind, x, y, z, nx, ny, nz = row
        require(body == 0 and int(index) == index and 0 <= index < len(RAYS) and
                kind in (17, 33), "unexpected body, ray or hit flags")
        px, _, pz = origin(*RAYS[int(index)])
        sign = -1 if kind == 17 else 1
        require(max(abs(x-px), abs(z-pz)) <= 1e-9 and
                max(abs(nx), abs(ny-sign), abs(nz)) <= 1e-8, "wrong hit coordinates or normal")
        hits[int(index)].append((y * 1000, sign))
    masks = []
    for (radius, angle), group in zip(RAYS, hits):
        group.sort()
        cavity = cut and 2 < radius < 12 and 0 < angle < 90
        expected = [-10., -5., 15., 20.] if cavity else [-10., 20.]
        require(len(group) == len(expected) and all(
            abs(y - expected[i]) <= 1e-6 and sign == (-1 if i % 2 == 0 else 1)
            for i, (y, sign) in enumerate(group)), "axial material intervals differ")
        masks.append([sum(y < level for y, _ in group) % 2 == 1 for level in LEVELS])
    return masks


def axial_observation(doc, body, result, *, cut):
    from swcli.hosts.windows_dimensions import _variant
    bases = tuple(c for ray in RAYS for c in origin(*ray))
    directions = (0., 1., 0.) * len(RAYS)
    ext = get(doc, "Extension")
    result.update(levels_mm=LEVELS, rays_mm_deg=RAYS, origins_m=bases)
    count = result["count"] = native_call("revcut-read", "RayIntersections", lambda:
        ext.RayIntersections(_variant("dispatch-array", (body,)),
                             _variant("double-array", bases), _variant("double-array", directions),
                             5, 1e-8, 1e-7, True))
    raw = get(doc, "GetRayIntersectionsPoints")
    result["raw"] = raw if isinstance(raw, (tuple, list)) else str(type(raw))
    result["material"] = classify(count, raw, cut=cut)


def observed_scope_matches(definition):
    """Only replay the exact typed definition observed on the frozen part."""
    expected = dict(cleanup_errors=[], angle_rad=math.pi / 2, second_angle_rad=0.0,
                    reverse=False, kind=0, boss=False, thin=False, axis_type=10,
                    contour_count=0, feature_scope=True, merge=True,
                    rejected_scope=dict(unique_target=True, auto_select=False, count=1,
                                        length=1, same=[1, 1], axis_same=[1, 1],
                                        construction=True, endpoints_mm=[[0., -5., 0.], [0., 15., 0.]]))
    return json.dumps(definition, sort_keys=True) == json.dumps(expected, sort_keys=True)


def read_rejected_cut(app, doc, before, report):
    # No rebuild or second selection access. Preserve the original rejection.
    result = report["static_geometry"] = {"verified": False}
    state, edit, active = _state(app, doc)
    require(edit is None and identical(pair(app, active, doc)) and
            state["configuration"] == before["configuration"] and
            stock._running_command(app)["ui_active"] is False, "post-cut context changed")
    _single_solid(doc)
    result["health"] = health = stock._diagnose_features(doc, 500)
    require(health["healthy"] is True and health["truncated"] is False, "model diagnostics failed")
    result["measurement"] = measured = stock.measure_part_windows(document=doc)
    require(measured["ok"] is True, "measurement unavailable")
    after, edit, active = _state(app, doc)
    require(state == after and edit is None and identical(pair(app, active, doc)), "measurement state drift")
    result["removed_mm3"] = revcut.verify_removal(
        report["preflight"]["measurement"]["metrics"], measured["metrics"])
    result["verified"] = True
    if "stock_rays" in report:
        axial_observation(doc, _single_solid(doc), result.setdefault("cut_rays", {}), cut=True)
        final, edit, active = _state(app, doc)
        require(final == state and edit is None and identical(pair(app, active, doc)), "ray state drift")
        result["rays_verified"] = True


def once(app, doc, profile, axis, constants, root, report):
    before = report["before"]
    target = _single_solid(doc)
    manager = get(doc, "SelectionManager")
    count = manager.GetSelectedObjectCount2(-1)
    require(type(count) is int and count == 0, "occupied selection")
    try:
        require(native_call("revcut-auto", "Sketch.Select2", lambda: profile.Select2(False, 0)) is True,
                "profile selection failed")
        data = get(manager, "CreateSelectData")
        data.Mark = 4
        require(native_call("revcut-auto", "Axis.Select4", lambda: axis.Select4(True, data)) is True,
                "axis selection failed")
        check_selection(app, manager, profile, axis, report)
        state, edit, active = _state(app, doc)
        report["target_same"] = pair(app, target, _single_solid(doc))
        require(identical(report["target_same"]) and state == before and edit is None and
                identical(pair(app, active, doc)) and get(app, "GetDocumentCount") == 1 and
                stock._running_command(app)["ui_active"] is False, "pre-write state or target changed")
        args = fixed_arguments(constants)
        report["arguments"] = args
        stock.record(root / "intent.json", report)
        feature_manager = get(doc, "FeatureManager")
        report["mutation"].update(attempted=True, may_have_changed=True)
        feature = native_call("revcut-auto", "FeatureRevolve2", lambda: feature_manager.FeatureRevolve2(*args))
        report["mutation"]["creation_returned"] = feature is not None
        stock.record(root / "return.json", report["mutation"])
        require(feature is not None, "FeatureRevolve2 returned NULL with Merge and UseAutoSelect enabled")
        report["feature"] = dict(kind=get(feature, "GetTypeName2"), name=get(feature, "Name"))
        require(report["feature"]["kind"] == "RevCut" and type(report["feature"]["name"]) is str and
                report["feature"]["name"].strip(), "not a named RevCut")
        doc.ClearSelection2(True)
        definition = report["definition"] = {}
        try:
            observe_revcut_definition(app, doc, feature, axis, constants, definition,
                                      diagnostic_target=target)
        except _FeatureError as exc:
            try:
                if exc.code == "RevCutDefinitionMismatch" and observed_scope_matches(definition):
                    read_rejected_cut(app, doc, before, report)
            except Exception as diagnostic:
                report["geometry_error"] = str(diagnostic)
            raise
        require(get(doc, "EditRebuild3") is True, "rebuild failed")
        _single_solid(doc)
        health = report["health"] = stock._diagnose_features(doc, 500)
        require(health["healthy"] is True and health["truncated"] is False, "model diagnostics failed")
        measured = report["measured"] = stock.measure_part_windows(document=doc)
        require(measured["ok"] is True, "measurement unavailable")
        report["removed_mm3"] = revcut.verify_removal(
            report["preflight"]["measurement"]["metrics"], measured["metrics"])
    finally:
        try:
            doc.ClearSelection2(True)
            after, edit, active = _state(app, doc)
            report["after"] = after
            left = manager.GetSelectedObjectCount2(-1)
            require(type(left) is int and left == 0 and edit is None and identical(pair(app, active, doc)) and
                    after["configuration"] == before["configuration"], "selection or focus cleanup")
        except Exception as exc:
            report["cleanup_errors"].append(str(exc))
    require(not report["cleanup_errors"], "cleanup failed")


def run(app, root, *, source):
    root, source = Path(root), Path(source)
    require(root.is_dir() and not root.is_symlink() and not any(root.iterdir()), "fresh private root required")
    target = root / "copy.SLDPRT"
    report = dict(success=False, native_acceptance=False, full_acceptance_eligible=False,
                  phase="private-merge-control", source_sha256=stock.STOCK_SHA256,
                  delta=dict(index=18, parameter="Merge", before=False, after=True),
                  mutation=dict(attempted=False, creation_returned=False, may_have_changed=False),
                  cleanup_errors=[])
    old = os.environ.get("SWCLI_TRACE_NATIVE_CALLS")
    try:
        constants = report["constants"] = stock.admit(app)
        report["pid"] = get(app, "GetProcessID")
        stock.copy_source(source, stock.STOCK_SHA256, target)
        stock.record(root / "admission.json", report)
        os.environ["SWCLI_TRACE_NATIVE_CALLS"] = "1"
        with (root / "native.jsonl").open("x", encoding="utf-8") as trace, redirect_stderr(trace), \
                trace_native_request("r13-use-auto-select", "internal.revcut.autoselect"):
            opened, doc = stock.open_windows_document_with_handle(
                str(target), app=app, read_only=False, mode="resolved")
            report["open"] = opened
            mode = opened["open_mode"]
            require(opened["ok"] is True and stock.zero(opened, "api_errors", "api_warnings") and
                    mode["actual"] == "resolved" and mode["actual_read_only"] is False and
                    mode["view_only"] is False and not mode.get("observation_error") and
                    Path(get(doc, "GetPathName")).samefile(target), "unexpected model or open mode")
            before, edit, active = _state(app, doc)
            report["before"] = before
            require(before["modified"] is False and before["update_stamp"] == 142 and edit is None and
                    identical(pair(app, active, doc)) and get(doc, "GetType") == 1 and
                    list(get(doc, "GetConfigurationNames")) == [before["configuration"]] and
                    stock._running_command(app)["ui_active"] is False, "not the known idle part")
            profile = stock.check_document(app, doc, report)
            sketch = get(profile, "GetSpecificFeature2")
            require(get(sketch, "Is3D") is False, "not 2D")
            axis = stock.observe_offset_rectangle_axis(sketch, stock.observe_rectangle_profile(sketch))
            axial_observation(doc, _single_solid(doc), report.setdefault("stock_rays", {}), cut=False)
            once(app, doc, profile, axis, constants, root, report)
            require(stock.sha(source) == stock.sha(target) == stock.STOCK_SHA256, "file drift")
        report["success"] = True
        return report
    except BaseException as exc:
        report["first_error"] = dict(type=type(exc).__name__, message=str(exc), trace=traceback.format_exc())
        raise
    finally:
        if old is None:
            os.environ.pop("SWCLI_TRACE_NATIVE_CALLS", None)
        else:
            os.environ["SWCLI_TRACE_NATIVE_CALLS"] = old
        try:
            report.update(source_after=stock.sha(source), copy_after=stock.sha(target))
        except Exception as exc:
            report["cleanup_errors"].append(str(exc))
        stock.record(root / "fixture-report.json", report)


def replay_static_geometry(report):
    """Recompute sampled geometry of the rejected single-body trial only."""
    def exact(value, expected):
        require(json.dumps(value, sort_keys=True, allow_nan=False) ==
                json.dumps(expected, sort_keys=True, allow_nan=False), "unexpected frozen evidence")

    require(report["success"] is False and report["native_acceptance"] is False
            and report["full_acceptance_eligible"] is False
            and report["first_error"]["message"] == "cut settings differ or a native readback is unknown",
            "expected original refusal")
    require(report["source_sha256"] == report["source_after"] == report["copy_after"] ==
            "c787c84a469a62e1f56db9a2eea5e26792905c772c5fb066ea0048f3ad25bbcb",
            "different source model")
    exact(report["mutation"], dict(attempted=True, creation_returned=True, may_have_changed=True))
    exact(report["arguments"], fixed_arguments(dict(swEndCondBlind=0, swThinWallOneDirection=0)))
    exact(report["items"], [dict(mark=mark, kind=kind, count=1, by_order=[1, 1], by_mark=[1, 1])
                            for mark, kind in ((0, 9), (4, 24))])
    exact(report["target_same"], [1, 1])
    require(observed_scope_matches(report["definition"]), "incomplete scope proof")
    geometry = report["static_geometry"]
    health = geometry["health"]
    require(health["healthy"] is True and health["truncated"] is False, "unhealthy model")
    before = report["preflight"]["measurement"]
    after = geometry["measurement"]
    require(before["ok"] is True and after["ok"] is True, "missing measurements")
    removed = revcut.verify_removal(before["metrics"], after["metrics"])
    exact(geometry["removed_mm3"], removed)
    counts = []
    for cut, data in ((False, report["stock_rays"]), (True, geometry["cut_rays"])):
        exact(data["levels_mm"], LEVELS)
        exact(data["rays_mm_deg"], RAYS)
        bases = [v for ray in RAYS for v in origin(*ray)]
        require(len(data["origins_m"]) == len(bases) and all(
            type(v) in (float, int) and abs(v - base) <= 1e-15
            for v, base in zip(data["origins_m"], bases)), "wrong ray origins")
        masks = classify(data["count"], data["raw"], cut=cut)
        exact(data["material"], masks)
        counts.append([sum(row) for row in zip(*masks)])
    return dict(material_by_level=counts, removed_mm3=removed, native_acceptance=False)
