"""Read-only R13 topology evidence on the exact frozen, uncut stock.

Load only in the supervised worker's already-owned CAD STA. No feature creation,
selection change, rebuild or save. No writer fallback for any observation.
"""
from contextlib import redirect_stderr
import hashlib
import importlib.util
import math
import os
from pathlib import Path
import traceback

from swcli.hosts.native_trace import trace_native_request
from swcli.hosts.windows import _com_value as get, _dispatch
from swcli.hosts.windows_edge_geometry import observe_edge_geometry
from swcli.hosts.windows_feature_inspection import _state


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


# Share the already tested frozen-stock admission and inspection code,
# retaining the import-by-filename worker contract under python -I.
helper = Path(__file__).with_name("revcut_workstation.py")
require(hashlib.sha256(helper.read_bytes()).hexdigest() ==
        "caa0207133024d3d48058add0c1360b379dc618ab301c35b0209a443617b947e",
        "unexpected R13 helper")
spec = importlib.util.spec_from_file_location("r13_frozen_stock", helper)
stock = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stock)

CORNERS = ((2., -5., 0.), (12., -5., 0.), (12., 15., 0.), (2., 15., 0.))


def objects(raw):
    require(isinstance(raw, (list, tuple)) and 0 < len(raw) <= 16 and all(v is not None for v in raw),
            "invalid native array")
    return [_dispatch(v) for v in raw]


def pair(app, a, b):
    require(a is not None and b is not None, "missing native object")
    return [app.IsSame(a, b), app.IsSame(b, a)]


def same(values):
    require(all(type(v) is int and v in (0, 1) for v in values) and values[0] == values[1],
            "unsupported or asymmetric IsSame")
    return values[0] == 1


def edge_index(row):
    require(row["curve_kind"] == "line", "nonlinear region boundary")
    start, end = (row["parameter_data"][k] for k in ("start_point_mm", "end_point_mm"))
    matches = [i for i, p in enumerate(CORNERS) if any(
        math.dist(a, p) <= 1e-6 and math.dist(b, CORNERS[(i + 1) % 4]) <= 1e-6
        for a, b in ((start, end), (end, start)))]
    require(len(matches) == 1, "unexpected region edge endpoints")
    return matches[0]


def topology(app, sketch, evidence):
    segments = objects(get(sketch, "GetSketchSegments"))
    require(len(segments) == 7, "unexpected segment count")
    rows = evidence["segments"] = []
    for segment in segments:
        rows.append(dict(construction=get(segment, "ConstructionGeometry"), kind=get(segment, "GetType"),
                         owner=pair(app, get(segment, "GetSketch"), sketch)))
    raw_contours = get(sketch, "GetSketchContours")
    raw_regions = get(sketch, "GetSketchRegions")
    for key, raw in (("contours", raw_contours), ("regions", raw_regions)):
        evidence[key] = dict(native_type=type(raw).__name__,
                             count=len(raw) if isinstance(raw, (list, tuple)) else None)
    contours = objects(raw_contours)
    regions = objects(raw_regions)
    require(len(contours) == len(regions) == 1, "one native contour and one native region required")
    contour, region = contours[0], regions[0]
    evidence["closed"] = get(contour, "IsClosed")
    members = objects(get(contour, "GetSketchSegments"))
    evidence["member_count"] = len(members)
    evidence["membership"] = [[pair(app, member, original) for original in segments] for member in members]
    evidence["region_owner"] = pair(app, get(region, "Sketch"), sketch)
    loop = get(region, "GetFirstLoop")
    require(loop is not None, "no region loop")
    loop = _dispatch(loop)
    evidence["outer"] = get(loop, "IsOuter")
    evidence["has_next"] = get(loop, "GetNext") is not None
    edges = objects(get(loop, "GetEdges"))
    evidence["edge_count"] = len(edges)
    boundary = evidence["edges"] = []
    for edge in edges:
        boundary.append(observe_edge_geometry(edge))

    require(all(type(row["construction"]) is bool and type(row["kind"]) is int and
                row["kind"] == 0 and same(row["owner"]) for row in rows), "invalid source line ownership")
    wanted = [i for i, row in enumerate(rows) if not row["construction"]]
    require(evidence["closed"] is True and len(members) == len(wanted) == 4, "not one closed four-line contour")
    resolved = []
    for identities in evidence["membership"]:
        hits = [i for i, values in enumerate(identities) if same(values)]
        require(len(hits) == 1, "contour member lacks unique native source")
        resolved.extend(hits)
    require(sorted(resolved) == wanted, "contour differs from the four original profile segments")
    require(same(evidence["region_owner"]) and evidence["outer"] is True and not evidence["has_next"],
            "expected one outer loop in original sketch")
    require(sorted(edge_index(row) for row in boundary) == [0, 1, 2, 3], "region differs from fixed rectangle")
    evidence["topology_verified"] = True


def unchanged(app, doc):
    state, edit, active = _state(app, doc)
    count = get(doc, "SelectionManager").GetSelectedObjectCount2(-1)
    require(edit is None and state["modified"] is False and same(pair(app, active, doc)) and
            get(doc, "IsOpenedReadOnly") is True and type(count) is int and count == 0, "not idle read-only")
    return state


def run(app, root, *, source):
    root, source = Path(root), Path(source)
    require(root.is_dir() and not root.is_symlink() and not any(root.iterdir()), "new output required")
    report = dict(success=False, native_acceptance=False, phase="read-only-topology", cleanup_errors=[],
                  source_sha256=stock.STOCK_SHA256, topology_verified=False)
    target = root / "copy.SLDPRT"
    old = os.environ.get("SWCLI_TRACE_NATIVE_CALLS")
    try:
        report["constants"] = stock.admit(app)
        report["pid"] = get(app, "GetProcessID")
        stock.copy_source(source, stock.STOCK_SHA256, target)
        stock.record(root / "admission.json", report)
        os.environ["SWCLI_TRACE_NATIVE_CALLS"] = "1"
        with (root / "native.jsonl").open("x", encoding="utf-8") as trace, redirect_stderr(trace), \
                trace_native_request("r13-read-only-topology", "internal.revcut.topology"):
            opened, doc = stock.open_windows_document_with_handle(
                str(target), app=app, read_only=True, mode="resolved")
            report["open"] = opened
            mode = opened["open_mode"]
            require(opened["ok"] is True and stock.zero(opened, "api_errors", "api_warnings") and
                    mode["actual"] == "resolved" and mode["actual_read_only"] is True and
                    mode["view_only"] is False and not mode.get("observation_error") and
                    Path(get(doc, "GetPathName")).samefile(target), "unexpected model or open mode")
            report["before"] = unchanged(app, doc)
            try:
                feature = stock.check_document(app, doc, report, read_only=True)
                topology(app, get(feature, "GetSpecificFeature2"), report)
            finally:
                # Never mask an observation failure with the close outcome.
                try:
                    report["after"] = unchanged(app, doc)
                    require(report["after"] == report["before"] and
                            Path(get(doc, "GetPathName")).samefile(target) and get(app, "GetDocumentCount") == 1,
                            "state drift")
                    app.CloseDoc(get(doc, "GetTitle"))
                    report.update(source_after=stock.sha(source), copy_after=stock.sha(target))
                    require(get(app, "GetDocumentCount") == 0 and
                            report["source_after"] == report["copy_after"] == stock.STOCK_SHA256,
                            "close or file drift")
                except Exception as error:
                    report["cleanup_errors"].append(str(error))
            require(not report["cleanup_errors"], "read-only cleanup failed")
        report["success"] = True
        return report
    except BaseException as error:
        report["first_error"] = dict(type=type(error).__name__, message=str(error), trace=traceback.format_exc())
        raise
    finally:
        if old is None:
            os.environ.pop("SWCLI_TRACE_NATIVE_CALLS", None)
        else:
            os.environ["SWCLI_TRACE_NATIVE_CALLS"] = old
        stock.record(root / "fixture-report.json", report)
