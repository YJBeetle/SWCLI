"""Private, offline measurement of archived two-hole plate sketch observations."""
import argparse
import hashlib
import importlib
import io
import json
import math
from pathlib import Path, PureWindowsPath
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ci"))
from gate_support import public_plate as plate
from gate_support.public_contour import require
from gate_support.public_next_trace import verify_edits

TOL_MM = 1e-6
ROUTES = ("cli", "sdk", "mcp")


def finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def measure(profile):
    """Read only the inspected segments. No request, ordinal or previous handle as input."""
    rows = profile["segments"]
    require(profile["unit"] == "millimeter" and profile["coordinate_system"] == "sketch-local"
            and profile["geometry_complete"] is True and profile["editing"] is False
            and len(rows) == profile["segment_count"] == profile["profile_segment_count"] == 6,
            "incomplete two-hole profile")
    circles = []
    for row in rows:
        shape = row["geometry"]
        code = row["type_code"]
        require(row["construction"] is False and type(code) is int, "unexpected segment")
        if code == 0 and shape["kind"] == "line":
            continue
        require(code == 1 and shape["kind"] == "arc" and shape["complete_circle"] is True,
                "expected a full circle")
        xyz = [shape["center_mm"][key] for key in "xyz"]
        radius = shape["radius_mm"]
        require(all(map(finite, xyz)) and abs(xyz[2]) <= TOL_MM and finite(radius) and radius > 0,
                "invalid circle geometry")
        circles.append(dict(center_mm=xyz[:2], diameter_mm=2 * radius))
    require(len(circles) == 2, "expected exactly one circle pair")
    circles.sort(key=lambda c: c["center_mm"], reverse=True)
    a, b = circles
    distance = math.dist(a["center_mm"], b["center_mm"])
    require(math.isfinite(distance) and distance > (a["diameter_mm"] + b["diameter_mm"]) / 2,
            "coincident or intersecting holes")
    return dict(circles=circles, spacing_mm=distance)


def verify_walls(measured, faces):
    """For these front-plane fixtures only, sketch XY coincides with model XY."""
    walls = [row["surface_geometry"]["cylinder"] for row in faces["entities"]
             if row["surface_kind"] == "cylinder"]
    require(len(walls) == 2, "ambiguous hole walls")
    for circle in measured["circles"]:
        matches = [wall for wall in walls
                   if math.dist(wall["axis_point_mm"][:2], circle["center_mm"]) <= TOL_MM
                   and abs(2 * wall["radius_mm"] - circle["diameter_mm"]) <= TOL_MM]
        require(len(matches) == 1, "sketch and solid holes differ")
        walls.remove(matches[0])


def compare(first, second):
    """Require a unique bijection. Equal diameters or a reversed enumeration are legal."""
    require(len(first["circles"]) == len(second["circles"]) == 2, "ambiguous circle pair")
    matched = set()
    for circle in first["circles"]:
        matches = [i for i, other in enumerate(second["circles"])
                   if math.dist(circle["center_mm"], other["center_mm"]) <= TOL_MM
                   and abs(circle["diameter_mm"] - other["diameter_mm"]) <= TOL_MM]
        require(len(matches) == 1 and matches[0] not in matched, "circle missing or ambiguous after reopen")
        matched.add(matches[0])
    require(abs(first["spacing_mm"] - second["spacing_mm"]) <= TOL_MM, "spacing changed")


def audit_case(raw, report, item, params):
    route = item["route"]
    prefix = "plate-" + route + "-"

    def read(label, action):
        stem = prefix + label
        result = json.loads(raw(stem + ".json"))
        status = json.loads(raw(stem + ".exit.json"))
        require(type(status) is int and status == 0 and result["ok"] is True
                and result["action"] == action and result["session_id"] == report["session"], stem)
        return result

    wire = json.loads(raw(prefix + "create-plate.json"))
    if route == "cli":
        made = read("create-plate", "feature.two-hole-plate")
    else:
        require(wire["success"] is True and not wire.get("replayed"), "transport failed")
        made = wire["result"]
    require(made["action"] == "feature.two-hole-plate" and made["ok"] is True
            and made["dimensions"] == params, "wrong generated plate")
    saved = read("save", "document.save-as")
    opened = read("open", "document.open")
    doc, fresh, mode = saved["document"], opened["document"], opened["open_mode"]
    part = prefix + "part.SLDPRT"
    data = raw(part)
    require(saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
            and doc["document_id"] == made["document"]["document_id"] and doc["modified"] is False
            and doc["path"] == fresh["path"] and PureWindowsPath(doc["path"]).name == part
            and len(data) == saved["artifact"]["size_bytes"] >= 512
            and hashlib.sha256(data).hexdigest() == item["sha256"], "saved part mismatch")
    require(opened["api_errors"] == opened["api_warnings"] == 0 and mode["actual"] == "resolved"
            and mode["actual_read_only"] is True and mode["view_only"] is False
            and mode["matches_request"] is True and fresh["modified"] is False
            and fresh["document_id"] != doc["document_id"]
            and read("after", "document.inspect")["document"] == fresh, "wrong read-only reopen")

    def observe(phase, target, close):
        def get(name, action):
            result = read(phase + "-" + name, action)
            require(result["document"] == target, "mixed document or stamp")
            return result

        profiles = get("profiles", "sketch.list")
        bosses = get("bosses", "feature.list")
        require(profiles["count"] == bosses["count"] == len(profiles["sketches"])
                == len(bosses["features"]) == 1, "ambiguous sketch or boss")
        sketch, boss = profiles["sketches"][0], bosses["features"][0]
        inspected = get("inspect", "sketch.inspect")
        require(inspected["sketch"] == sketch and sketch["absorbed"] is True
                and sketch["type"] == "ProfileFeature" and boss["kind"] == "boss-extrude"
                and sketch["sketch_id"] and boss["feature_id"]
                and (sketch["sketch_id"] == made["sketch_id"]) is (phase == "writer")
                and (boss["feature_id"] == made["feature_id"]) is (phase == "writer"),
                "stale or mismatched handles")
        result = measure(inspected)
        plate.verify_sketch(inspected, target["document_id"], sketch["sketch_id"],
                            dict(name=boss["name"], type=boss["type"]), params)
        faces = get("faces", "entity.list")
        plate.verify_faces(faces, params)
        verify_walls(result, faces)
        closed = read(close, "document.close")
        require(closed["closed"] is True and closed["document"]["document_id"] == target["document_id"]
                and read(close + "-empty", "document.list")["count"] == 0, "document remains")
        return result

    writer = observe("writer", made["document"], "close")
    reader = observe("reader", fresh, "finish")
    compare(writer, reader)
    return dict(route=route, sha256=item["sha256"], writer=writer, reader=reader)


def audit(path, sha256, root):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == sha256, "archive digest mismatch")
    sized = root.split("/")[-1] == "public-plate-sizes"
    expected = (importlib.import_module("verify-public-plate-sizes").cases() if sized
                else {route: plate.request() for route in ROUTES})
    with ZipFile(io.BytesIO(data)) as archive, TemporaryDirectory() as temp:
        members = {name.replace("\\", "/"): name for name in archive.namelist()}
        require(len(members) == len(archive.namelist()), "duplicate zip member")

        def raw(name):
            return archive.read(members[root + "/" + name])

        report = json.loads(raw("report.json"))
        require(report["success"] is True and report["cleanup_errors"] == [] and report["native_after"] == []
                and all(report["forced_" + key] is False and type(report[key + "_exit"]) is int
                        and report[key + "_exit"] == 0 for key in ("daemon", "cad")), "host failed")
        business = report["business"]
        cases = business["cases"]
        require([c["route"] for c in cases] == list(ROUTES)
                and len({c["sha256"] for c in cases}) == 3, "missing or repeated route")
        for name in ["daemon.stderr"] + ["plate-" + route + "-create-plate.json" for route in ROUTES]:
            (Path(temp) / name).write_bytes(raw(name))
        edits = verify_edits(Path(temp), "plate")
        require(edits == business["native_edits"], "native edit trace differs")
        results = []
        for case in cases:
            params = expected[case["route"]]
            if sized:
                require(case["dimensions"] == params, "unexpected size summary")
            results.append(audit_case(raw, report, case, params))
        return dict(archive_sha256=sha256, root=root, native_edits=edits, cases=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--root", default="public-plate-sizes",
                        choices=("public-plate", "public-plate-sizes", "receipt/public-plate-sizes"))
    args = parser.parse_args()
    print(json.dumps(audit(args.archive, args.sha256, args.root), allow_nan=False, indent=2))
