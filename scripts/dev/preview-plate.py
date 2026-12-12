"""Render checked two-hole plate parameters or a complete offline plan as SVG."""

import argparse
import json
import math
from pathlib import Path
import runpy
import sys
from xml.etree import ElementTree as ET

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from swcli.cli import _strict_json


planner = runpy.run_path(str(Path(__file__).with_name("plan-plate.py")))
MAX_BYTES = planner["MAX_BYTES"]
INK, MUTED, RULE = "#153349", "#496578", "#bdcfd6"
GREEN, BLUE, WEB = "#007769", "#265fa8", "#b34a08"


def checked_plan(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError("plate input exceeds 1 MiB")
    text = raw.decode("utf-8-sig")
    data = _strict_json(text)
    if not isinstance(data, dict) or "parameters" not in data:
        return planner["plan_plate"](raw)
    # Check original tokens before re-encoding parameters can hide rounded values.
    json.loads(text, parse_float=planner["_checked_float"])
    actual = planner["plan_plate"](json.dumps(data["parameters"], allow_nan=False).encode())
    # JSON distinguishes booleans from numbers. Compare the entire regenerated
    # envelope including CLI arguments, all estimates and offline status.
    if json.dumps(data, sort_keys=True) != json.dumps(actual, sort_keys=True):
        raise ValueError("input differs from the regenerated offline plate plan")
    return actual


def label(value):
    return format(value, ".10g") if value else "0"


def preview(raw):
    plan = checked_plan(raw)
    p, metrics = plan["parameters"], plan["estimate"]
    width, height = 2 * p["upper_right_mm"]["x"], 2 * p["upper_right_mm"]["y"]
    scale = min(650 / width, 480 / height)
    w, h = width * scale, height * scale
    svg = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", width="1380", height="850",
                     viewBox="0 0 1380 850", **{"font-family": "Arial, sans-serif"})
    add = ET.SubElement
    add(svg, "title").text = "Two-hole plate in millimeters | Offline, not executed"
    summary = {k: v for k, v in plan.items() if k != "cli_args"}
    add(svg, "metadata").text = json.dumps(summary, allow_nan=False)

    def text(x, y, value, size=18, color=INK, weight=400, anchor="start", **attrs):
        add(svg, "text", x=str(x), y=str(y), fill=color, **{
            "font-size": str(size), "font-weight": str(weight), "text-anchor": anchor, **attrs
        }).text = value

    def line(parent, x, y, u, v, color=RULE, **attrs):
        add(parent, "line", x1=str(x), y1=str(y), x2=str(u), y2=str(v), stroke=color, **attrs)

    add(svg, "rect", width="1380", height="850", fill="white")
    add(svg, "rect", width="1380", height="6", fill=GREEN)
    text(44, 43, "SWCLI   /   FRONT PLANE", 15, GREEN, 700)
    text(44, 87, "Two-hole plate", 36, INK, 700)
    text(1334, 56, "OFFLINE   /   NOT EXECUTED", 16, GREEN, 700, "end")
    text(1334, 87, "Nominal dimensions in millimeters", 18, MUTED, 400, "end")
    line(svg, 44, 110, 1336, 110)
    line(svg, 910, 142, 910, 751)

    plot = add(svg, "g", transform="translate(490 462)")
    add(plot, "rect", id="plate", x=str(-w/2), y=str(-h/2), width=str(w), height=str(h),
        fill="#eaf1f4", stroke=INK, **{"stroke-width": "2"})
    for span, extent, angle, offset in ((w, h, 0, -289), (h, w, -90, -410)):
        group = add(plot, "g", transform=f"rotate({angle})")
        line(group, -span/2-12, offset, span/2+12, offset, MUTED)
        for sign in (-1, 1):
            x = sign * span/2
            line(group, x, offset-9, x, -extent/2-7)
            line(group, x-5, offset+5, x+5, offset-5, MUTED, **{"stroke-width": "2"})
    text(490, 157, label(width) + " mm", 22, INK, 700, "middle")
    text(0, 0, label(height) + " mm", 22, INK, 700, "middle", transform="translate(63 462) rotate(-90)")

    # Hole order is descending X then Y. Opposite-side leaders never pass
    # through the other hole, even for equal X or at the 1 mm web limit.
    holes = p["holes"]
    locations = []
    for i, (hole, color, side) in enumerate(zip(holes, (GREEN, BLUE), (1, -1)), 1):
        center = hole["center_mm"]
        x, y, r = center["x"] * scale, -center["y"] * scale, hole["radius_mm"] * scale
        locations.append((x, y, r))
        line(plot, x, y, 362 * side, y, color, **{"stroke-dasharray": "5 4"})
        add(plot, "circle", id=f"H{i}", cx=str(x), cy=str(y), r=str(r),
            fill="white", stroke=color, **{"stroke-width": "1.8"})
        arm = min(7, r / 2)
        line(plot, x-arm, y, x+arm, y, color)
        line(plot, x, y-arm, x, y+arm, color)
        text(490 + 379*side, 468 + y, f"H{i}", 17, color, 700, "middle")

    (x, y, r), (u, v, s) = locations
    distance = math.hypot(u-x, v-y)
    dx, dy = (u-x)/distance, (v-y)/distance
    line(plot, x+r*dx, y+r*dy, u-s*dx, v-s*dy, WEB, id="web", **{"stroke-width": "2.5"})
    mark = min(6, scale * .32)
    add(plot, "path", d=f"M 0 {-mark} L {mark} 0 L 0 {mark} L {-mark} 0 Z",
        fill="none", stroke=INK, id="origin", **{"stroke-width": str(min(1, mark / 2))})

    # Fine details on narrow plates get a second, explicitly magnified view
    # of the two holes. Keep it outside both the plate and the H1 leader.
    if min(w, h) < 160:
        xmid = (min(x-r, u-s) + max(x+r, u+s)) / 2
        ymid = (min(y-r, v-s) + max(y+r, v+s)) / 2
        zoom = min(16, int(240 / (max(x+r, u+s) - min(x-r, u-s))),
                   int(120 / (max(y+r, v+s) - min(y-r, v-s))))
        if zoom >= 2:
            a, b = (725, 590 if y < 0 else 323) if w < 160 else (490, 632)
            text(a, b-76, f"HOLE DETAIL   /   {zoom}x", 14, MUTED, 700, "middle")
            detail = add(svg, "g", id="detail", transform=f"translate({a} {b})")
            line(detail, (x+r*dx-xmid)*zoom, (y+r*dy-ymid)*zoom,
                 (u-s*dx-xmid)*zoom, (v-s*dy-ymid)*zoom, WEB, **{"stroke-width": "3"})
            for (px, py, pr), color in zip(locations, (GREEN, BLUE)):
                add(detail, "circle", cx=str((px-xmid)*zoom), cy=str((py-ymid)*zoom),
                    r=str(pr*zoom), fill="white", stroke=color, **{"stroke-width": "2"})

    def row(y, title, value, color=INK):
        text(946, y, title, 18, MUTED)
        text(1334, y, label(value), 20, color, 700, "end")

    row(165, "Thickness  (+Z)", p["depth_mm"])
    row(210, "Center distance", metrics["hole_center_distance_mm"])
    row(255, "Wall gap", metrics["hole_wall_gap_mm"], WEB)
    line(svg, 946, 283, 1334, 283)
    text(946, 325, "HOLE DIMENSIONS", 15, MUTED, 700)
    for x, color, index in ((1159, GREEN, 1), (1334, BLUE, 2)):
        text(x, 362, f"H{index}", 18, color, 700, "end")
    clearances = metrics["hole_edge_clearances_mm"]
    for i, (title, values) in enumerate((
        ("Center X", [hole["center_mm"]["x"] for hole in holes]),
        ("Center Y", [hole["center_mm"]["y"] for hole in holes]),
        ("Diameter", [2 * hole["radius_mm"] for hole in holes]),
        *((key.capitalize(), [edges[key] for edges in clearances]) for key in ("left", "right", "bottom", "top")),
    )):
        y = 402 + 38 * i + (109 if i >= 3 else 0)
        text(946, y, title, 17, MUTED)
        for x, value in zip((1159, 1334), values):
            shown = label(value)
            text(x, y, shown, min(18, 185 // len(shown)), INK, 400, "end")
    line(svg, 946, 508, 1334, 508)
    text(946, 551, "WALL TO EDGE", 15, MUTED, 700)
    text(1159, 590, "H1", 18, GREEN, 700, "end")
    text(1334, 590, "H2", 18, BLUE, 700, "end")
    line(svg, 44, 778, 1336, 778)
    text(44, 820, "Diamond = origin     /     +X right     +Y up", 17, MUTED)
    line(svg, 620, 814, 658, 814, WEB, **{"stroke-width": "3"})
    text(673, 820, "Wall gap", 17, WEB)
    text(1334, 820, "Front view   /   No CAD measurements", 17, MUTED, 400, "end")
    return ET.tostring(svg, encoding="unicode")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", nargs="?", default="-", help="UTF-8 plate JSON path or - for stdin")
    args = parser.parse_args(argv)
    try:
        if args.plan == "-":
            raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        else:
            with open(args.plan, "rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
        output = preview(raw)
    except (OSError, ValueError, TypeError, ArithmeticError, RecursionError) as exc:
        print(f"Cannot preview plate: {exc}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
