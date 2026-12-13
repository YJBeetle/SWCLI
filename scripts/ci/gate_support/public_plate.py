"""Installed CLI, SDK and MCP two-hole plate test on generated parts."""
import hashlib
import json
import math
import sys

from swcli.result_schemas import validate_operation_result
from .public_contour import near, require


def request():
    return dict(plane="front", lower_left_mm=dict(x=-10, y=-5), upper_right_mm=dict(x=10, y=5),
                holes=[dict(center_mm=dict(x=4, y=2), radius_mm=1),
                       dict(center_mm=dict(x=-3, y=-1), radius_mm=2)], depth_mm=10)


def geometry(params):
    low, high = params["lower_left_mm"], params["upper_right_mm"]
    holes = [(h["center_mm"]["x"], h["center_mm"]["y"], h["radius_mm"]) for h in params["holes"]]
    return low["x"], low["y"], high["x"], high["y"], holes


def verify_metrics(actual, params=None):
    params = request() if params is None else params
    depth = params["depth_mm"]
    left, bottom, right, top, holes = geometry(params)
    width, height = right-left, top-bottom
    gross = width * height
    area = gross - math.pi * sum(r*r for _, _, r in holes)
    perimeter = 2*(width+height) + math.tau * sum(r for _, _, r in holes)
    cx = (gross*(left+right)/2 - math.pi*sum(x*r*r for x, _, r in holes)) / area
    cy = (gross*(bottom+top)/2 - math.pi*sum(y*r*r for _, y, r in holes)) / area
    require(actual["solid_body_count"] == 1 and near(actual["volume_mm3"], depth * area)
            and near(actual["surface_area_mm2"], 2*area + depth*perimeter)
            and all(near(actual["centroid_mm"][key], value)
                    for key, value in zip("xyz", (cx, cy, depth / 2))), "plate volume, surface or centroid differs")


def verify_faces(observation, params=None):
    params = request() if params is None else params
    depth = params["depth_mm"]
    left, bottom, right, top, holes = geometry(params)
    width, height = right-left, top-bottom
    area = width*height - math.pi*sum(r*r for _, _, r in holes)
    faces = observation["entities"]
    walls = [f for f in faces if f["surface_kind"] == "cylinder"]
    planes = [f for f in faces if f["surface_kind"] == "plane"]
    require(len(faces) == observation["face_count"] == 8 and len(walls) == 2
            and len(planes) == 6, "plate face count differs")
    for axis, sign, offset, size in (
            (0, -1, left, depth*height), (0, 1, right, depth*height),
            (1, -1, bottom, depth*width), (1, 1, top, depth*width),
            (2, -1, 0, area), (2, 1, depth, area)):
        normal = [sign if i == axis else 0 for i in range(3)]
        matches = []
        for face in planes:
            data = face["surface_geometry"]["plane"]
            if (near(data["point_mm"][axis], offset) and math.dist(data["outward_normal"], normal) <= 1e-8
                    and abs(face["area_mm2"] - size) <= 1e-4):
                matches.append(face)
        require(len(matches) == 1, "plate planar boundary differs")
    for x, y, radius in holes:
        matches = []
        for wall in walls:
            data = wall["surface_geometry"]["cylinder"]
            a, b, z = data["axis_direction"]
            if (near(a, 0) and near(b, 0) and near(abs(z), 1)
                    and math.dist(data["axis_point_mm"][:2], (x, y)) <= 1e-6
                    and near(data["radius_mm"], radius)
                    and abs(wall["area_mm2"] - math.tau * radius * depth) <= 1e-4):
                matches.append(wall)
        require(len(matches) == 1, "through-hole wall differs")


def verify_sketch(observed, doc, sketch, owner, params=None):
    require(observed["geometry_complete"] and not observed["editing"]
            and observed["document"]["document_id"] == doc
            and observed["sketch"]["sketch_id"] == sketch and observed["sketch"]["absorbed"]
            and observed["sketch"]["owner"] == owner and observed["segment_count"] ==
            observed["profile_segment_count"] == len(observed["segments"]) == 6, "wrong plate profile")
    x0, y0, x1, y1, holes = geometry(request() if params is None else params)
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    edges = list(zip(corners, corners[1:] + corners[:1]))

    def match(point, x, y):
        return near(point["x"], x) and near(point["y"], y) and near(point["z"], 0)

    for segment in observed["segments"]:
        shape = segment["geometry"]
        require(not segment["construction"], "construction segment")
        if shape["kind"] == "line":
            matches = [(p, q) for p, q in edges if any(
                match(shape["start_mm"], *a) and match(shape["end_mm"], *b)
                for a, b in ((p, q), (q, p)))]
            require(len(matches) == 1, "missing or repeated line")
            edges.remove(matches[0])
        else:
            require(shape["kind"] == "arc" and shape["complete_circle"], "incomplete circle")
            matches = [(x, y, r) for x, y, r in holes
                       if match(shape["center_mm"], x, y) and near(shape["radius_mm"], r)]
            require(len(matches) == 1, "missing or repeated circle")
            holes.remove(matches[0])


def exercise(client, output, route, params=None, *, edit=None):
    params = request() if params is None else params
    prefix = "plate-" + route + "-"
    path = output / (prefix + "part.SLDPRT")
    require(not path.exists(), "refuse existing part")
    pending = []

    def cli(label, *args, expected=0):
        return client.cli(prefix + label, *args, expected=expected)

    def close(label):
        args = pending.copy()
        pending.clear()
        require(cli(label, "document", "close", *args)["closed"], "part close failed")
        require(cli(label + "-empty", "document", "list")["count"] == 0, "part still open")
        require(hashlib.sha256(path.read_bytes()).hexdigest() == digest, "part bytes changed")

    def inspect(label, target, sketch_id, feature_id):
        sketches = cli(label + "-profiles", "sketch", "list", *target)["sketches"]
        features = cli(label + "-bosses", "feature", "list", *target)["features"]
        require(len(sketches) == len(features) == 1 and features[0]["kind"] == "boss-extrude",
                "expected one sketch and one boss")
        sketch, boss = sketches[0], features[0]
        require((sketch["sketch_id"] == sketch_id) is (label in ("writer", "edited"))
                and (boss["feature_id"] == feature_id) is (label in ("writer", "edited")), "unexpected handle reuse")
        profile = cli(label + "-inspect", "sketch", "inspect", sketch["sketch_id"], *target)
        verify_sketch(profile, target[1], sketch["sketch_id"], dict(name=boss["name"], type=boss["type"]), params)
        definition = cli(label + "-definition", "feature", "inspect", boss["feature_id"], *target)["definition"]
        require(near(definition["depth_mm"], params["depth_mm"]) and definition["end_condition"] == 0
                and not definition["reverse_direction"] and not definition["both_directions"]
                and not definition["thin"], "wrong blind boss")
        verify_faces(cli(label + "-faces", "entity", "list", *target), params)
        measured = cli(label + "-metrics", "document", "measure", *target)["metrics"]
        verify_metrics(measured, params)
        return measured

    try:
        doc = cli("create", "document", "create", "--type", "part")["document"]["document_id"]
        target = ["--document", doc]
        pending[:] = target
        lease = cli("lease", "document", "lease", "acquire", *target, "--ttl-seconds", "600")["lease"]
        require(lease["document_id"] == doc and lease["session_id"] == client.session, "wrong lease")
        pending.extend(["--lease", lease["lease_id"]])
        before = cli("before", "document", "inspect", *target)["document"]
        stamp = before["update_stamp"]
        if route == "cli":
            args = ["feature", "two-hole-plate", "--plane", "front", "--depth-mm", str(params["depth_mm"]),
                    "--lower-left-mm", json.dumps(params["lower_left_mm"]),
                    "--upper-right-mm", json.dumps(params["upper_right_mm"]),
                    "--holes", json.dumps(params["holes"]), *pending, "--if-update-stamp"]
            rejected = cli("stale", *args, str(stamp + 1), expected=1)
            require(rejected["error"]["type"] == "DocumentUpdateConflict"
                    and cli("unchanged", "document", "inspect", *target)["document"] == before,
                    "stale request was not refused cleanly")
            result = cli("create-plate", *args, str(stamp))
        else:
            result = getattr(client, route)(prefix + "create-plate", "feature.two-hole-plate", params,
                                            document_id=doc, expected_update_stamp=stamp, lease_id=lease["lease_id"])
        validate_operation_result("feature.two-hole-plate", {k: v for k, v in result.items() if k != "request_id"})
        require(result["ok"] and result["document"]["document_id"] == doc and result["dimensions"] == params,
                "unexpected plate receipt")
        ids = result["sketch_id"], result["feature_id"]
        initial = inspect("writer", target, *ids)
        stamp = result["update_stamp"]
        extra = {}
        if edit is not None:
            receipt = edit(client, route, ids[1], doc, pending[-1], stamp, params)
            stamp = receipt["document"]["update_stamp"]
            params = dict(params, depth_mm=receipt["definition_after"]["depth_mm"])
            extra["edited"] = inspect("edited", target, *ids)
        saved = cli("save", "document", "save-as", str(path), *pending,
                    "--if-update-stamp", str(stamp))
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not saved["document"]["modified"] and not saved.get("warnings")
                and path.stat().st_size >= 512 and path.samefile(saved["document"]["path"]), "save failed")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        close("close")
        opened = cli("open", "document", "open", str(path), "--read-only", "--mode", "resolved")
        fresh, mode = opened["document"], opened["open_mode"]
        pending[:] = ["--document", fresh["document_id"]]
        require(opened["api_errors"] == opened["api_warnings"] == 0 and fresh["document_id"] != doc
                and path.samefile(fresh["path"]) and mode["actual_read_only"] and not mode["view_only"]
                and mode["actual"] == "resolved" and mode["matches_request"] and not fresh["modified"],
                "wrong read-only reopen")
        final = inspect("reader", pending, *ids)
        health = cli("health", "document", "diagnose", *pending)
        after = cli("after", "document", "inspect", *pending)["document"]
        require(health["diagnostics"]["healthy"] and not health["diagnostics"]["truncated"]
                and health["needs_rebuild"] == 0 and not after["modified"]
                and after["update_stamp"] == fresh["update_stamp"], "reader changed or unhealthy")
        close("finish")
        return dict(route=route, initial=initial, reopened=final, sha256=digest, **extra)
    except Exception:
        if pending:
            try:
                cli("cleanup", "document", "close", *pending, "--discard")
            except Exception as exc:
                print(f"plate cleanup failed: {exc}", file=sys.stderr)
        raise


def run(client, output):
    return dict(cases=[exercise(client, output, route) for route in ("cli", "sdk", "mcp")])
