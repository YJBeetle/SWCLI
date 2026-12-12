"""Emit one dimensioned SVG for a checked front sketch. Never execute a plan."""

import argparse
from decimal import Decimal
import json
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from swcli.cli import _read_batch
from swcli.sdk import check_batch


INK, TEAL, DIM, LIGHT = "#16354a", "#007b74", "#47657a", "#bdd0d9"


def decimal(value):
    return Decimal(str(value))


def fmt(value):
    """Keep the supplied numeric precision, including very small dimensions."""
    if not value:
        return "0"
    if -4 <= value.adjusted() < 12:
        return format(value.normalize(), "f")
    return format(value.normalize(), "e")


def profile(sketch):
    p = sketch.parameters
    if sketch.operation == "sketch.rectangle":
        x, y = decimal(p["width_mm"]) / 2, decimal(p["height_mm"]) / 2
        return "Rectangle", [(-x, -y), (x, y)], None
    if sketch.operation == "sketch.polygon":
        vertices = [(decimal(v["x"]), decimal(v["y"])) for v in p["vertices_mm"]]
        return "Polygon", vertices, None
    if sketch.operation == "sketch.contour":
        # batch-check requires lower-left and upper-right tangent points,
        # two horizontal lines and two counterclockwise semicircles.
        a, b = p["start_mm"], p["segments"][1]["end_mm"]
        y0, y1 = decimal(a["y"]), decimal(b["y"])
        radius = (y1 - y0) / 2
        return "Horizontal capsule", [(decimal(a["x"]) - radius, y0),
                                      (decimal(b["x"]) + radius, y1)], radius
    raise ValueError("expected a front rectangle, simple polygon or horizontal capsule")


def preview(plan):
    steps = _read_batch(argparse.Namespace(command="batch-check", plan=plan, request_id=None))
    check = check_batch(steps)
    if len(steps) < 2 or steps[1].operation != "feature.extrude":
        raise ValueError("expected a checked sketch and its referenced extrusion")
    name, points, radius = profile(steps[0])
    depth = decimal(steps[1].parameters["depth_mm"])
    xs, ys = zip(*points)
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    width, height = x1 - x0, y1 - y0
    scale = min(Decimal(680) / width, Decimal(440) / height)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    w, h = width * scale, height * scale
    # Fit the geometry independently of the origin. Flip only model Y, never text.
    ox, oy = -cx * scale, cy * scale
    origin = abs(ox) <= 356 and abs(oy) <= 236
    svg = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", width="1200", height="760",
                     viewBox="0 0 1200 760", **{"font-family": "Arial, sans-serif"})
    ET.SubElement(svg, "title").text = f"{name} | Front sketch in millimeters | Offline, not executed"
    ET.SubElement(svg, "metadata").text = json.dumps(check, allow_nan=False)
    add = ET.SubElement

    def text(x, y, value, size=18, color=INK, weight=400, anchor="start", **attrs):
        add(svg, "text", x=str(x), y=str(y), fill=color, **{
            "font-size": str(size), "font-weight": str(weight), "text-anchor": anchor, **attrs
        }).text = value

    def line(parent, x, y, u, v, color=LIGHT, **attrs):
        add(parent, "line", x1=str(x), y1=str(y), x2=str(u), y2=str(v), stroke=color, **attrs)

    add(svg, "rect", width="1200", height="760", fill="white")
    add(svg, "rect", width="1200", height="6", fill=TEAL)
    text(44, 44, "SWCLI   /   FRONT PLANE", 15, TEAL, 700)
    text(44, 87, name, 34, INK, 700)
    text(1154, 58, "OFFLINE   /   NOT EXECUTED", 16, TEAL, 700, "end")
    text(1154, 85, f"Batch checked   /   {check['step_count']} steps", 16, DIM, 400, "end")
    line(svg, 44, 109, 1156, 109)
    line(svg, 865, 138, 865, 666)
    plot = add(svg, "g", transform="translate(464 426)")
    style = {"id": "profile", "fill": "#d9f1ed", "stroke": TEAL, "stroke-width": "2.5",
             "stroke-linejoin": "round"}
    if name == "Polygon":
        coords = " ".join(f"{fmt((x-cx)*scale)},{fmt((cy-y)*scale)}" for x, y in points)
        add(plot, "polygon", points=coords, **style)
    else:
        if radius is not None:
            style["rx"] = style["ry"] = fmt(h / 2)
        add(plot, "rect", x=fmt(-w/2), y=fmt(-h/2), width=fmt(w), height=fmt(h), **style)

    # SVG renderers can lose a subpixel rectangle entirely. Retain a visible
    # stroke along its long axis without changing the nominal profile.
    if name == "Rectangle" and min(w, h) < 1:
        u, v = (w/2, 0) if w > h else (0, h/2)
        line(plot, -u, -v, u, v, TEAL, **{"stroke-width": "2.5"})

    # Keep dimension labels in fixed gutters. Short spans use outside ticks.
    for span, extent, angle, offset in ((w, h, 0, -266), (h, w, -90, -389)):
        group = add(plot, "g", transform=f"rotate({angle})")
        line(group, -span/2-12, offset, span/2+12, offset, DIM)
        for sign in (-1, 1):
            x = sign * span/2
            line(group, x, offset-9, x, -extent/2-7)
            line(group, x-5, offset+5, x+5, offset-5, DIM, **{"stroke-width": "2"})
    text(464, 145, fmt(width) + " mm", 21, INK, 700, "middle")
    text(0, 0, fmt(height) + " mm", 21, INK, 700, "middle", transform="translate(58 426) rotate(-90)")

    for visible, args in ((abs(ox) <= 356, (ox, -236, ox, 236)),
                          (abs(oy) <= 236, (-356, oy, 356, oy))):
        if visible:
            line(plot, *args, DIM, **{"stroke-dasharray": "6 6"})
    if origin:
        add(plot, "circle", id="origin", cx=fmt(ox), cy=fmt(oy), r="5", fill=INK,
            stroke="white", **{"stroke-width": "2"})

    text(898, 155, "EXTRUSION   /   +Z", 15, TEAL, 700)
    text(898, 197, fmt(depth) + " mm", min(30, 360 // (len(fmt(depth)) + 3)), INK, 700)
    line(svg, 898, 230, 1156, 230)
    text(898, 269, "BOUNDS   /   mm", 15, TEAL, 700)
    for i, (label, value) in enumerate((("X min", x0), ("X max", x1), ("Y min", y0), ("Y max", y1))):
        y = 310 + i * 43
        text(898, y, label, 17, DIM)
        text(1156, y, fmt(value), min(19, 300 // len(fmt(value))), INK, 400, "end")
    line(svg, 898, 480, 1156, 480)
    if radius is not None:
        detail = "End radius   " + fmt(radius) + " mm"
    else:
        detail = f"{len(points) if name == 'Polygon' else 4} vertices"
    text(898, 520, detail, min(18, 420 // len(detail)), INK, 700)
    text(898, 567, "Origin (0, 0)", 17, DIM)
    text(898, 593, "Marked by dot" if origin else "Outside plot", 18, INK, 700)
    if min(w, h) < 3:
        text(898, 646, "Thin span below 3 px", 16, TEAL, 700)
    line(svg, 44, 690, 1156, 690)
    text(44, 731, "+X right     +Y up     /     Uniform scale", 17, DIM)
    text(1156, 731, "Nominal dimensions only   /   No CAD measurements", 17, DIM, 400, "end")
    return ET.tostring(svg, encoding="unicode")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", nargs="?", default="-", help="UTF-8 batch JSON path or - for stdin")
    args = parser.parse_args(argv)
    try:
        output = preview(args.plan)
    except (OSError, ValueError, TypeError, ArithmeticError, RecursionError) as exc:
        print(f"Cannot preview batch sketch: {exc}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
