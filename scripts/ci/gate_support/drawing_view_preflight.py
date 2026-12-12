"""Private, read-only position/scale study for the generated three-view plate."""
import math
from pathlib import Path

from swcli.hosts.drawing_geometry import numbers, require, standard_layout
from swcli.hosts.native_trace import native_call
from swcli.hosts.windows_drawing_sheets import _check_navigation, observe
from swcli.hosts.windows_drawings import _get, _observe, _source
from swcli.hosts.windows_feature_inspection import _same


def _context(app, drawing, part, path, part_path, stamp):
    tabs = observe(app, drawing, expected_path=str(path), expected_stamp=stamp)
    require(tabs["sheet_names"] == [tabs["current_sheet"]], "expected one current sheet")
    require(_get(app, "GetDocumentCount") == 2, "unexpected open documents")
    rebuild = _get(_get(drawing, "Extension"), "NeedsRebuild2")
    require(type(rebuild) is int and rebuild == 0, "drawing needs rebuild")
    _check_navigation(app, drawing)
    state = _source(part)
    require(state["type"] == 1 and Path(state["path"]).resolve() == part_path
            and not state["modified"] and state["needs_rebuild"] == 0
            and _get(part, "IsOpenedReadOnly") is True and _get(part, "IsOpenedViewOnly") is False,
            "unsafe referenced part")
    return dict(tabs=tabs, source=state)


def single_layout(frame):
    """Accept only one native right orientation on an A4 sheet without a format."""
    require(len(frame["views"]) == 1, "expected one independent right view")
    sheet = frame["sheet"]
    props = numbers(sheet["properties"], 8, "single sheet")
    require(props[0] == 6 and props[1] == 13 and props[4] == 0
            and math.isclose(props[5], .297) and math.isclose(props[6], .210)
            and sheet["format_path"] in ("", "*.drt") and sheet["format_available"] is False,
            "expected landscape A4 with swDwgTemplateNone")
    row = frame["views"][0]
    transform = numbers(row["transform"], 16, "single view transform")
    scale = numbers(row["scale"], 2, "single view scale")
    require(min(scale) > 0 and math.isclose(transform[12], scale[0]/scale[1]), "single scale mismatch")
    require(all(abs(a-b) <= 1e-9 for a, b in zip(transform, (0,0,1,0,1,0,-1,0,0))),
            "not the right model orientation")
    x, y = numbers(row["position"], 2, "single view position")
    l, d, r, t = numbers(row["outline"], 4, "single view outline")
    require(.010 < l < x < r < props[5]-.010 and .055 < d < y < t < props[6]-.010,
            "single view enters margin or reserved title strip")


def _snapshot(app, drawing, part, context, generated, note, *, single=False):
    frame = {}
    handles = _observe(drawing, frame)
    sheet = frame["sheet"]
    require(sheet["name"] == context["tabs"]["current_sheet"] == generated["sheet"]["name"],
            "generated sheet identity changed")
    require(sheet["projection"] == "third-angle", "expected third-angle projection")
    count = 1 if single else 3
    if single:
        single_layout(frame)
    else:
        standard_layout(frame, "third-angle")
    names = [row["name"] for row in frame["views"]]
    require(all(isinstance(n, str) and n.strip() for n in names)
            and len({n.casefold() for n in names}) == count, "ambiguous view name")
    original = {row["name"]: row for row in generated["views"]}
    require(len(generated["views"]) == count and set(original) == set(names), "generated views changed")
    source = context["source"]
    require(source["configuration"] == generated["source"]["configuration"]
            and source["configuration"], "generated configuration changed")
    for handle, row in zip(handles, frame["views"]):
        prior = original[row["name"]]
        require(_get(handle, "IsLightweight") is False and _get(handle, "IsModelLoaded") is True
                and _same(app, _get(handle, "ReferencedDocument"), part)
                and Path(row["path"]).resolve() == Path(source["path"]).resolve()
                and row["configuration"] == prior["configuration"] == source["configuration"],
                "view reference or configuration differs")
        require(all(abs(a - b) <= 1e-9 for a, b in zip(row["transform"][:9], prior["transform"][:9])),
                "view orientation changed")
        base = _get(handle, "GetBaseView")
        row.update(role=prior["role"], native_type=_get(handle, "Type"),
                   position_locked=_get(handle, "PositionLocked"), alignment=_get(handle, "GetAlignment"),
                   base=None if base is None else _get(base, "GetName2"),
                   dependent_count=native_call("view-preflight", "GetDependentViewCount",
                                               lambda: handle.GetDependentViewCount(True, 0)),
                   use_sheet_scale=_get(handle, "UseSheetScale"),
                   use_parent_scale=_get(handle, "UseParentScale"),
                   scale_decimal=_get(handle, "ScaleDecimal"))
        require(all(type(row[k]) in (bool, int, float) for k in (
            "native_type", "position_locked", "alignment", "dependent_count",
            "use_sheet_scale", "use_parent_scale", "scale_decimal")), "non-scalar view constraint")
        note("view-read", view=dict(row))
        if base is not None:
            require(row["base"] in names and row["base"] != row["name"]
                    and _same(app, base, handles[names.index(row["base"])]), "unknown base view")
        require(type(row["native_type"]) is int and type(row["position_locked"]) is bool
                and type(row["alignment"]) is int and row["alignment"] in range(4)
                and type(row["dependent_count"]) is int and row["dependent_count"] in range(3)
                and type(row["use_sheet_scale"]) in (int, bool) and row["use_sheet_scale"] in (0, 1)
                and type(row["use_parent_scale"]) in (int, bool) and row["use_parent_scale"] in (0, 1),
                "invalid native view constraints")
        decimal = numbers([row["scale_decimal"]], 1, "scale decimal")[0]
        require(decimal > 0 and math.isclose(decimal, row["scale"][0] / row["scale"][1]),
                "decimal and ratio disagree")
        if row["use_sheet_scale"]:
            props = sheet["properties"]
            require(math.isclose(decimal, props[2] / props[3]), "sheet scale differs")
    by_name = {row["name"]: row for row in frame["views"]}
    for row in frame["views"]:
        if row["use_parent_scale"]:
            require(row["base"] is not None and math.isclose(
                row["scale_decimal"], by_name[row["base"]]["scale_decimal"]), "parent scale differs")
        seen = set()
        while row["base"] is not None:
            require(row["name"] not in seen, "cyclic base views")
            seen.add(row["name"])
            row = by_name[row["base"]]
    return frame, handles


def preflight(frame, *, sheet, view, position_m=None, ratio=None):
    """Conservative screen of a hypothetical absolute target. No setter or rebuild."""
    require((position_m is None) != (ratio is None), "specify exactly one target")
    require(sheet == frame["sheet"]["name"], "unexpected target sheet")
    matches = [item for item in frame["views"] if item["name"] == view]
    require(len(matches) == 1, "unexpected target view")
    row = matches[0]
    reasons = []
    if row["native_type"] not in (6, 7) or row["base"] is not None:
        reasons.append("derived-or-unsupported")
    if row["dependent_count"] or any(v["base"] == view for v in frame["views"]):
        reasons.append("dependent-views")
    if row["alignment"]:
        reasons.append("alignment")
    if row["position_locked"]:
        reasons.append("position-locked")
    x, y = row["position"]
    if ratio is None:
        u, v = numbers(position_m, 2, "target position")
        factor = 1.
    else:
        a, b = numbers(ratio, 2, "target ratio")
        require(min(a, b) > 0, "nonpositive ratio")
        if row["use_parent_scale"] or row["use_sheet_scale"]:
            reasons.append("inherited-scale")
        u, v = x, y
        factor = a / b / row["scale_decimal"]
        require(math.isfinite(factor) and factor > 0, "invalid scale factor")
    if (u, v) == (x, y) and math.isclose(factor, 1.):
        reasons.append("unchanged")
    left, bottom, right, top = row["outline"]
    projected = [u + (left-x)*factor, v + (bottom-y)*factor,
                 u + (right-x)*factor, v + (top-y)*factor]
    l, d, r, t = numbers(projected, 4, "estimated outline")
    width, height = frame["sheet"]["properties"][5:7]
    if not (0 <= l < r <= width and 0 <= d < t <= height):
        reasons.append("outside-sheet")
    for other in frame["views"]:
        if other is row:
            continue
        left, bottom, right, top = other["outline"]
        if l < right and r > left and d < top and t > bottom:
            reasons.append("overlap")
            break
    return dict(sheet=sheet, view=view, position_m=position_m, ratio=ratio,
                estimated_outline_m=projected, blocked_by=reasons, write_authorized=False)


def study(app, drawing, part, path, part_path, generated, note, *, single=False):
    stamp = _get(drawing, "GetUpdateStamp")
    context = _context(app, drawing, part, path, part_path, stamp)
    sheet = _get(drawing, "GetCurrentSheet")
    try:
        observe(app, drawing, expected_path=str(path), expected_stamp=stamp + 1)
    except ValueError as error:
        if str(error) != "drawing update stamp changed":
            raise
        note("stale-stamp-rejected", expected_stamp=stamp + 1)
    else:
        raise RuntimeError("stale stamp accepted")
    frame, views = _snapshot(app, drawing, part, context, generated, note, single=single)
    targets = []
    for row in frame["views"]:
        x, y = row["position"]
        key = dict(sheet=frame["sheet"]["name"], view=row["name"])
        targets.append(preflight(frame, **key, position_m=[x + .001, y]))
        targets.append(preflight(frame, **key, ratio=[row["scale"][0] * .9, row["scale"][1]]))
        require("outside-sheet" in preflight(frame, **key, position_m=[-1., -1.])["blocked_by"],
                "off-sheet control unexpectedly accepted")
    again, handles = _snapshot(app, drawing, part, context, generated, note, single=single)
    require(again == frame and all(_same(app, a, b) for a, b in zip(views, handles))
            and _same(app, sheet, _get(drawing, "GetCurrentSheet")), "native view or sheet drift")
    require(_context(app, drawing, part, path, part_path, stamp) == context, "fixture state drift")
    note("view-preflight", context=context, snapshot=frame, targets=targets,
         off_sheet_rejections=len(views), write_authorized=False)
