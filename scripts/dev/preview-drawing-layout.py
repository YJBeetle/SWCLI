"""Draw observed plate view outlines and an optional hypothetical translation."""

import argparse
from decimal import Decimal
import json
from pathlib import Path, PureWindowsPath
import runpy
import sys
from xml.etree import ElementTree as ET

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from swcli import drawing_view
from swcli.result_schemas import validate_operation_result


DEV = Path(__file__).resolve().parent
layout = runpy.run_path(str(DEV / "check-drawing-layout.py"))
require, mm = layout["require"], layout["mm"]
INK, MUTED, RULE = "#17354a", "#4a6375", "#b6cbd7"
GREEN, BEFORE, TRIAL, RED = "#00776a", "#526693", "#ab5500", "#b32636"


def load(path):
    return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=layout["snapshot"]["unique_fields"])


def public(root):
    # Only borrow the existing read-only artifact and geometry checks. Never
    # call the hosted scenario, a client, or a path named inside a receipt.
    previous = sys.path[:]
    try:
        gate = runpy.run_path(str(DEV.parent / "ci/verify-drawing-view-public.py"))
    finally:
        sys.path[:] = previous
    writer, reader = load(root / "report.json"), load(root / "reader/report.json")
    require(writer["success"] is reader["success"] is True and writer["session"] != reader["session"],
            "expected successful independent writer and reader")
    files = writer["business"]["files"]
    identity = writer["business"]["identity"]
    require(files == reader["business"]["files"] and identity == reader["business"]["identity"],
            "writer and reader disagree")
    gate["check_files"](root, files)
    require(files["original.SLDDRW"] != files["shifted.SLDDRW"], "identical drawing files")

    def receipt(name, operation):
        result = load(root / (name + ".json"))
        result.pop("request_id")
        validate_operation_result(operation, result)
        host = reader if name.startswith("reader/") else writer
        require(result["ok"] is True and result["action"] == operation and result["session_id"] == host["session"],
                "failed or unrelated receipt")
        return result

    drawing = receipt("drawing", "document.create")
    sheet = drawing["sheet"]
    require(sheet["name"] == identity["sheet"] and sheet["unit"] == "meter"
            and sheet["properties"][5:7] == [.297, .210], "expected matching landscape A4 sheet")
    width, height = map(mm, sheet["properties"][5:7])
    initial = receipt("position", drawing_view.POSITION)
    moved = receipt("move", drawing_view.MOVE)
    final = receipt("reader/position", drawing_view.POSITION)
    for row, shifted in ((initial, False), (moved, True), (final, True)):
        require(gate["geometry"](row, shifted) == identity, "different view, sheet or configuration")
    require(initial["read_only"] is False and final["read_only"] is True
            and initial["snapshot_id"] == moved["snapshot_id"]
            and initial["document"]["path"] == moved["document"]["path"]
            and initial["source_document_id"] == moved["source_document_id"]
            and initial["document"]["document_id"] == moved["document"]["document_id"]
            == drawing["document"]["document_id"], "move or ticket binding differs")
    for row, prefix, name in ((initial, "", "original.SLDDRW"), (final, "reader/", "shifted.SLDDRW")):
        source = receipt(prefix + "source", "document.open")
        require(source["open_mode"]["actual_read_only"] is True
                and source["document"]["document_id"] == row["source_document_id"]
                and PureWindowsPath(source["document"]["path"]).name == "plate.SLDPRT"
                and PureWindowsPath(row["document"]["path"]).name == name, "unexpected model or drawing")
    reopened = receipt("reader/reopen", "document.open")
    require(reopened["open_mode"]["actual_read_only"] is True
            and all(reopened["document"][key] == final["document"][key] for key in ("document_id", "path")),
            "different reopened document")
    for key in ("position_m", "outline_m", "scale_ratio", "transform"):
        require(drawing_view.near(moved[key], final[key]), "reopened view differs from move")

    def frame(row):
        return layout["measure"]({row["view"]: tuple(map(mm, row["outline_m"]))}, width, height)

    return dict(case="public", sheet=identity["sheet"], width_mm=width, height_mm=height,
                original_sha256=files["original.SLDDRW"], drawing_sha256=files["shifted.SLDDRW"],
                before=frame(initial), observed=frame(final),
                position_mm=[list(map(mm, row["position_m"])) for row in (initial, final)])


def report(path, move):
    if not path.is_dir():
        return layout["layout"](load(path), move)
    result = public(path)
    if move is not None:
        name, dx, dy = move
        row, = result["observed"]["views"]
        require(name == row["view"], "expected the exact reopened view name")
        delta = [Decimal(str(layout["number"](v))) for v in (dx, dy)]
        a, b, c, d = row["outline_mm"]
        box = tuple(v + shift for v, shift in zip(row["outline_mm"], delta * 2))
        require(box[2] - box[0] == c - a and box[3] - box[1] == d - b, "translation loses precision")
        measured = layout["measure"]({name: box}, result["width_mm"], result["height_mm"])
        result["hypothetical"] = dict(view=name, translation_mm=delta, **measured)
    return result


def fmt(value):
    return format(float(value), ".9g")


def pair(values):
    return "(" + ", ".join(map(fmt, values)) + ")"


def render(data):
    width, height = data["width_mm"], data["height_mm"]
    trial, before = data.get("hypothetical"), data.get("before")
    rows = []
    if before:
        rows.append(("Before", before["views"][0], BEFORE))
    for i, row in enumerate(data["observed"]["views"]):
        rows.append(("Reopened" if before else "Observed", row, (GREEN, "#2466a5", "#804b90")[i]))
    if trial:
        target = next(row for row in trial["views"] if row["view"] == trial["view"])
        rows.append(("What-if", target, TRIAL))
    boxes = [row["outline_mm"] for _, row, _ in rows]
    xmin = min(0, *(box[0] for box in boxes))
    ymin = min(0, *(box[1] for box in boxes))
    xmax = max(width, *(box[2] for box in boxes))
    ymax = max(height, *(box[3] for box in boxes))
    scale = min(Decimal(820) / (xmax-xmin), Decimal(580) / (ymax-ymin))

    def xy(x, y):
        return float(488 + (x - (xmin+xmax)/2)*scale), float(464 - (y - (ymin+ymax)/2)*scale)

    svg = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", width="1420", height="910",
                     viewBox="0 0 1420 910", **{"font-family": "Arial, sans-serif"})
    add = ET.SubElement
    add(svg, "title").text = "Sheet-space view outlines | Offline preview"
    add(svg, "metadata").text = json.dumps(data, default=float, allow_nan=False)

    def text(x, y, value, size=18, color=INK, bold=False, anchor="start"):
        add(svg, "text", x=str(x), y=str(y), fill=color, **{
            "font-size": str(size), "font-weight": "700" if bold else "400", "text-anchor": anchor
        }).text = value

    def rect(box, color, fill, dash="none", thickness=2):
        l, b, r, t = box
        x, y = xy(l, t)
        add(svg, "rect", x=str(x), y=str(y), width=str(float((r-l)*scale)), height=str(float((t-b)*scale)),
            stroke=color, fill=fill, **{"stroke-width": str(thickness), "stroke-dasharray": dash,
                                       "fill-opacity": "1" if fill == "white" else ".1"})

    add(svg, "rect", width="1420", height="910", fill="white")
    add(svg, "rect", width="1420", height="6", fill=GREEN)
    text(44, 45, "SWCLI   /   SHEET COORDINATES", 15, GREEN, True)
    text(44, 91, "Drawing view outlines", 36, INK, True)
    text(1374, 48, "OFFLINE   /   NO CAD COMMANDS", 16, GREEN, True, "end")
    title = data["sheet"]
    require(title.isprintable() and len(title) <= 40, "unsupported sheet label")
    text(1374, 87, f"{title}    /    {fmt(width)} x {fmt(height)} mm", 19, MUTED, False, "end")
    add(svg, "rect", x="44", y="125", width="888", height="680", fill="#eef3f6")
    rect((0, 0, width, height), INK, "white")
    x, y = xy(0, 0)
    text(x, y+25, "(0, 0)", 15, MUTED)
    x, y = xy(width, height)
    text(x, y-14, pair([width, height]), 15, MUTED, False, "end")
    for i, (kind, row, color) in enumerate(rows):
        view = row["view"]
        require(view.isprintable() and len(view) <= 30, "unsupported view label")
        outside = row["outside_edges"]
        color = RED if outside else color
        dash = {"Before": "6 4", "What-if": "12 5"}.get(kind, "none")
        rect(row["outline_mm"], color, "none" if kind == "Before" else color, dash)
        top = 161 + i * 121
        add(svg, "line", x1="968", x2="1008", y1=str(top-6), y2=str(top-6),
            stroke=color, **{"stroke-width": "3", "stroke-dasharray": dash})
        text(1023, top, kind, 18, color, True)
        text(1374, top, view, min(18, 350 // len(view)), INK, True, "end")
        box = row["outline_mm"]
        corners = f"LL {pair(box[:2])}     UR {pair(box[2:])}"
        text(968, top+33, corners, min(15, 680 // len(corners)), INK)
        status = "Outside " + ", ".join(outside) if outside else "Within sheet"
        text(968, top+64, status, 16, RED if outside else MUTED)
        add(svg, "line", x1="968", x2="1374", y1=str(top+86), y2=str(top+86), stroke=RULE)
    y = 161 + len(rows) * 121
    if before:
        a, b = data["position_mm"]
        text(968, y, "OBSERVED POSITION   /   mm", 15, GREEN, True)
        text(968, y+34, pair(a) + "  to  " + pair(b), 19)
        text(968, y+68, "Measured shift   " + pair([b[0]-a[0], b[1]-a[1]]), 18, GREEN, True)
        y += 122
    if trial:
        text(968, y, "WHAT-IF ONLY   /   NOT EXECUTED", 15, TRIAL, True)
        text(968, y+32, "Shift   " + pair(trial["translation_mm"]) + " mm", 18)
        y += 70
    for title, state in (("Observed", data["observed"]), ("What-if", trial)):
        if state and state["pairs"]:
            gap = state["minimum_pair_gap_mm"]
            status = "overlap" if state["any_overlap"] else "touching" if gap == 0 else f"gap {fmt(gap)} mm"
            text(968, y, title + "   /   " + status, 17, RED if state["any_overlap"] else MUTED)
            y += 31
    text(44, 866, "LL lower left    /    UR upper right    /    mm     +X right     +Y up", 17, MUTED)
    text(1374, 866, "Outlines only. No entity, annotation or print clearance checks.", 17, MUTED, False, "end")
    return ET.tostring(svg, encoding="unicode")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="worker.json or public-view-move directory")
    parser.add_argument("--translate", nargs=3, metavar=("VIEW", "DX_MM", "DY_MM"), action="append")
    args = parser.parse_args(argv)
    try:
        move = None
        if args.translate:
            require(len(args.translate) == 1, "expected one translation")
            name, dx, dy = args.translate[0]
            move = name, float(dx), float(dy)
        output = render(report(args.source, move))
    except (ValueError, RuntimeError, ArithmeticError, TypeError, KeyError, OSError, RecursionError,
            AttributeError, IndexError) as exc:
        print(f"Cannot preview drawing layout: {exc}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
