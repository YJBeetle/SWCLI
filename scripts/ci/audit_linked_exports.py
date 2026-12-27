"""Offline checks for the trusted synthetic files from verify_linked_exports.

Run audit(writer_receipt, reader_receipt, exported_bytes_by_leaf_name) after
both CAD processes have exited. Requires pypdf in the audit environment only.
This is specific to the SW2025 box fixture, its STEP encoding and the two
unannotated views. It is not a parser for arbitrary STEP files or drawings.
"""
import hashlib
import io
from itertools import product
import re

from verify_projected_depth_sdk import AFTER, BEFORE, check_change, need, near


def step(data, depth, assembly):
    """Check the prototype's own corner points, not its world placement."""
    text = data.decode("latin-1")
    need(text.startswith("ISO-10303-21;") and text.rstrip().endswith("END-ISO-10303-21;"),
         "incomplete STEP")
    units = re.findall(r"SI_UNIT\s*\(\s*([^,()]*)\s*,\s*\.METRE\.\s*\)", text)
    need(units and all(u.strip() == ".MILLI." for u in units), "unexpected STEP length unit")
    points = re.findall(r"#(\d+)\s*=\s*CARTESIAN_POINT\s*\(\s*'[^']*'\s*,\s*\(([^()]*)\)\s*\)\s*;", text)
    lookup = dict(points)
    ids = re.findall(r"=\s*VERTEX_POINT\s*\(\s*'[^']*'\s*,\s*#(\d+)\s*\)\s*;", text)
    need(len(lookup) == len(points) and text.count("VERTEX_POINT") == len(ids) == len(set(ids)) == 8
         and set(ids) <= lookup.keys() and text.count("MANIFOLD_SOLID_BREP") == 1, "incomplete STEP vertices")
    corners = set(product((-5, 5), (-3, 3), (0, depth)))
    for key in ids:
        actual = tuple(map(float, lookup[key].split(",")))
        matches = [point for point in corners if near(actual, point, 1e-6)]
        need(len(matches) == 1, "wrong or duplicate STEP corner")
        corners.remove(matches[0])
    occurrences = re.findall(
        r"NEXT_ASSEMBLY_USAGE_OCCURRENCE\s*\(\s*'([^']*)'\s*,\s*'[^']*'\s*,\s*'[^']*'\s*,"
        r"\s*#(\d+)\s*,\s*#(\d+)\s*,\s*\$\s*\)\s*;", text)
    count = 2 if assembly else 0
    need(text.count("NEXT_ASSEMBLY_USAGE_OCCURRENCE") == len(occurrences)
         == len({row[0] for row in occurrences}) == count, "wrong STEP occurrence count")
    if assembly:
        need(occurrences[0][1:] == occurrences[1][1:] and occurrences[0][1] != occurrences[0][2],
             "STEP occurrences do not share a prototype")


def outlines(operations, depth):
    """Measure the edges of the two stroked rectangles in physical mm."""
    paths, segments, start = [], [], None
    for values, op in operations:
        if op in (b"RG", b"i", b"w", b"j", b"J"):
            continue
        if op == b"S":
            need(start is None and len(segments) == 4, "incomplete outline")
            xs, ys = (sorted({p[j] for segment in segments for p in segment}) for j in (0, 1))
            need(len(xs) == len(ys) == 2, "unexpected PDF vertices")
            edges = {((x, ys[0]), (x, ys[1])) for x in xs} | {((xs[0], y), (xs[1], y)) for y in ys}
            need(set(segments) == edges, "wrong PDF edges")
            paths.append((ys[0], (xs[1] - xs[0]) * 25.4 / 72, (ys[1] - ys[0]) * 25.4 / 72))
            segments = []
            continue
        need(len(values) == 2 and op == (b"m" if start is None else b"l"), "unexpected PDF operation")
        point = tuple(map(float, values))
        if start is None:
            start = point
        else:
            segments.append(tuple(sorted((start, point))))
            start = None
    need(not segments and start is None and len(paths) == 2, "incomplete PDF views")
    top, front = sorted(paths)  # First-angle projection, top view below the front.
    # The native exporter rounds PDF coordinates to tenths of a point.
    need(front[0] > top[0] and near(front[1:], (20, 12), .05)
         and near(top[1:], (20, 2 * depth), .05), "unexpected PDF model size")
    return dict(front_mm=front[1:], top_mm=top[1:])


def pdf(data, depth):
    from pypdf import PdfReader

    doc = PdfReader(io.BytesIO(data))
    need(len(doc.pages) == 1, "wrong page count")
    page = doc.pages[0]
    need(page.rotation == 0 and page.user_unit == 1 and not page.get("/Annots")
         and near(list(map(float, page.mediabox)), [0, 0, 841.89, 595.276], .01), "wrong sheet")
    return outlines(page.get_contents().operations, depth)


def audit(writer, reader, files):
    need(writer["stage"] == "linked-writer" and reader["stage"] == "linked-reader"
         and writer["session_id"] != reader["session_id"] and writer["cad_pid"] != reader["cad_pid"]
         and all(writer[k + "_sha256"] == reader[k + "_sha256"] for k in ("model", "drawing", "assembly")),
         "mismatched reader")
    check_change(writer["before"], writer["saved"], reader["reopened"])
    kinds = ("part.STEP", "assembly.STEP", "drawing.PDF", "drawing.DWG")
    names = {p + "-" + k for p in ("initial", "updated") for k in kinds}
    need(names == set(files) and {k: hashlib.sha256(v).hexdigest() for k, v in files.items()} == writer["outputs"],
         "incomplete or changed exports")
    report = {}
    for phase, depth in (("initial-", BEFORE), ("updated-", AFTER)):
        step(files[phase + "part.STEP"], depth, False)
        step(files[phase + "assembly.STEP"], depth, True)
        report[phase[:-1]] = pdf(files[phase + "drawing.PDF"], depth)
        dwg = files[phase + "drawing.DWG"]
        need(len(dwg) > 128 and dwg.startswith(b"AC10"), "bad DWG header")
    need(files["initial-drawing.DWG"] != files["updated-drawing.DWG"], "identical DWG bytes")
    return report
