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


def verify_metrics(actual):
    area = 200 - 5 * math.pi
    require(actual["solid_body_count"] == 1 and near(actual["volume_mm3"], 10 * area)
            and near(actual["surface_area_mm2"], 1000 + 50 * math.pi)
            and all(near(actual["centroid_mm"][key], value)
                    for key, value in zip("xyz", (8 * math.pi / area, 2 * math.pi / area, 5))),
            "plate volume, surface or centroid differs")


def verify_faces(observation):
    faces = observation["entities"]
    walls = [f for f in faces if f["surface_kind"] == "cylinder"]
    require(len(faces) == observation["face_count"] == 8 and len(walls) == 2
            and sum(f["surface_kind"] == "plane" for f in faces) == 6, "plate face count differs")
    for x, y, radius in [(4, 2, 1), (-3, -1, 2)]:
        matches = []
        for wall in walls:
            data = wall["surface_geometry"]["cylinder"]
            a, b, z = data["axis_direction"]
            if (near(a, 0) and near(b, 0) and near(abs(z), 1)
                    and math.dist(data["axis_point_mm"][:2], (x, y)) <= 1e-6
                    and near(data["radius_mm"], radius)
                    and abs(wall["area_mm2"] - math.tau * radius * 10) <= 1e-4):
                matches.append(wall)
        require(len(matches) == 1, "through-hole wall differs")


def verify_sketch(observed, doc, sketch, owner):
    require(observed["geometry_complete"] and not observed["editing"]
            and observed["document"]["document_id"] == doc
            and observed["sketch"]["sketch_id"] == sketch and observed["sketch"]["absorbed"]
            and observed["sketch"]["owner"] == owner and observed["segment_count"] ==
            observed["profile_segment_count"] == len(observed["segments"]) == 6, "wrong plate profile")
    edges = [((-10, -5), (10, -5)), ((10, -5), (10, 5)),
             ((10, 5), (-10, 5)), ((-10, 5), (-10, -5))]
    holes = [(4, 2, 1), (-3, -1, 2)]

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


def exercise(client, output, route):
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
        require((sketch["sketch_id"] == sketch_id) is (label == "writer")
                and (boss["feature_id"] == feature_id) is (label == "writer"), "unexpected handle reuse")
        profile = cli(label + "-inspect", "sketch", "inspect", sketch["sketch_id"], *target)
        verify_sketch(profile, target[1], sketch["sketch_id"], dict(name=boss["name"], type=boss["type"]))
        definition = cli(label + "-definition", "feature", "inspect", boss["feature_id"], *target)["definition"]
        require(near(definition["depth_mm"], 10) and definition["end_condition"] == 0
                and not definition["reverse_direction"] and not definition["both_directions"]
                and not definition["thin"], "wrong blind boss")
        verify_faces(cli(label + "-faces", "entity", "list", *target))
        measured = cli(label + "-metrics", "document", "measure", *target)["metrics"]
        verify_metrics(measured)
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
        params = request()
        if route == "cli":
            args = ["feature", "two-hole-plate", "--plane", "front", "--depth-mm", "10",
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
        saved = cli("save", "document", "save-as", str(path), *pending,
                    "--if-update-stamp", str(result["update_stamp"]))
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
        return dict(route=route, initial=initial, reopened=final, sha256=digest)
    except Exception:
        if pending:
            try:
                cli("cleanup", "document", "close", *pending, "--discard")
            except Exception as exc:
                print(f"plate cleanup failed: {exc}", file=sys.stderr)
        raise


def run(client, output):
    return dict(cases=[exercise(client, output, route) for route in ("cli", "sdk", "mcp")])
