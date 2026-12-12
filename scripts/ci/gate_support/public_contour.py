"""Hosted, installed public contour smoke. Operate only on freshly created parts."""

import hashlib
import json
import math

from swcli.result_schemas import validate_operation_result


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def near(actual, target):
    return type(actual) in (int, float) and math.isclose(actual, target, rel_tol=0, abs_tol=1e-5)


def request(cx, cy, span, radius):
    x0, x1 = cx - span / 2, cx + span / 2
    y0, y1 = cy - radius, cy + radius
    return dict(plane="front", start_mm=dict(x=x0, y=y0), segments=[
        dict(kind="line", end_mm=dict(x=x1, y=y0)),
        dict(kind="arc", center_mm=dict(x=x1, y=cy), end_mm=dict(x=x1, y=y1), direction="ccw"),
        dict(kind="line", end_mm=dict(x=x0, y=y1)),
        dict(kind="arc", center_mm=dict(x=x0, y=cy), end_mm=dict(x=x0, y=y0), direction="ccw"),
    ])


def verify_metrics(metrics, cut, cx, cy, span, radius):
    area = 2 * radius * span + math.pi * radius ** 2
    perimeter = 2 * span + 2 * math.pi * radius
    if cut:
        volume = 12000 - 5 * area
        surface = 3800 + 5 * perimeter
        center = (-cx * area * 5 / volume, -cy * area * 5 / volume, (60000 - 12.5 * area) / volume)
    else:
        volume, surface = area * 10, 2 * area + perimeter * 10
        center = (cx, cy, 5.0)
    require(metrics["solid_body_count"] == 1 and near(metrics["volume_mm3"], volume)
            and near(metrics["surface_area_mm2"], surface)
            and all(near(metrics["centroid_mm"][k], v) for k, v in zip("xyz", center)),
            "contour volume, surface, centroid or body count differs")


def verify_sketch(observed, parameters):
    require(observed["geometry_complete"] and not observed["editing"]
            and observed["segment_count"] == observed["profile_segment_count"] == len(observed["segments"]) == 4,
            "incomplete contour observation")
    start = parameters["start_mm"]
    remaining = list(observed["segments"])

    def matches(a, b):
        return near(a["x"], b["x"]) and near(a["y"], b["y"]) and near(a["z"], 0)

    for edge in parameters["segments"]:
        end = edge["end_mm"]
        candidates = []
        for segment in remaining:
            g = segment["geometry"]
            if segment["construction"] or g["kind"] != edge["kind"]:
                continue
            if g["kind"] == "arc":
                center = edge["center_mm"]
                if (g["complete_circle"] or not matches(g["center_mm"], center)
                        or not near(g["radius_mm"], abs(end["y"] - center["y"]))):
                    continue
            if any(matches(g[a], start) and matches(g[b], end)
                   for a, b in (("start_mm", "end_mm"), ("end_mm", "start_mm"))):
                candidates.append(segment)
        require(len(candidates) == 1, "missing or ambiguous contour edge")
        remaining.remove(candidates[0])
        start = end


def _case(client, output, route, cut, shape):
    params = request(*shape)
    path = output / ("contour-" + route + ".SLDPRT")
    require(not path.exists(), "output already exists")
    prefix = "contour-" + route + "-"

    def cli(label, *args, expected=0):
        return client.cli(prefix + label, *args, expected=expected)

    created = cli("create", "document", "create", "--type", "part")["document"]
    require(created["type"] == 1 and not created["path"], "expected a fresh part")
    doc = created["document_id"]
    target = ["--document", doc]
    lease = cli("lease", "document", "lease", "acquire", *target, "--ttl-seconds", "600")["lease"]
    require(lease["document_id"] == doc and lease["session_id"] == client.session, "wrong lease")
    token = lease["lease_id"]
    guard = [*target, "--lease", token]
    if cut:
        base = cli("rectangle", "sketch", "rectangle", "--plane", "front", "--width-mm", "40",
                   "--height-mm", "30", *guard)
        cli("base", "feature", "extrude", base["sketch"]["sketch_id"], "--depth-mm", "10", *guard)
    before = cli("before", "document", "inspect", *target)["document"]
    stamp = before["update_stamp"]
    args = ["sketch", "contour", "--plane", "front", "--start-mm", json.dumps(params["start_mm"]),
            "--segments", json.dumps(params["segments"]), *guard, "--if-update-stamp"]
    if route == "cli":
        refused = cli("stale", *args, str(stamp + 1), expected=1)
        require(refused["error"]["type"] == "DocumentUpdateConflict", "stale stamp not rejected")
        require(cli("unchanged", "document", "inspect", *target)["document"] == before,
                "rejected contour changed document")
        made = cli("profile", *args, str(stamp))
    else:
        made = getattr(client, route)(prefix + "profile", "sketch.contour", params, document_id=doc,
                                      lease_id=token, expected_update_stamp=stamp)
    validate_operation_result("sketch.contour", {k: v for k, v in made.items() if k != "request_id"})
    require(made["ok"] and made["document"]["document_id"] == doc and made["plane"] == params["plane"]
            and all(made["dimensions"][key] == params[key] for key in ("start_mm", "segments")),
            "contour request binding differs")
    sketch = made["sketch"]
    verify_sketch(cli("raw", "sketch", "inspect", sketch["sketch_id"], *target), params)
    depth = 5 if cut else 10
    feature = cli("solid", "feature", "cut-extrude" if cut else "extrude", sketch["sketch_id"],
                  "--depth-mm", str(depth), *guard, "--if-update-stamp", str(made["document"]["update_stamp"]))
    require(feature["rebuilt"] and feature["diagnostics"]["healthy"] and not feature["diagnostics"]["truncated"]
            and not feature.get("warnings"), "feature rebuild failed or warned")
    initial = cli("measure", "document", "measure", *target)["metrics"]
    verify_metrics(initial, cut, *shape)
    saved = cli("save", "document", "save-as", str(path), *guard)
    require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
            and not saved["document"]["modified"] and path.stat().st_size >= 512, "save failed")
    require(cli("close", "document", "close", *guard)["closed"], "writer close failed")
    require(cli("empty", "document", "list")["count"] == 0, "writer still open")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    reopened = cli("open", "document", "open", str(path), "--read-only", "--mode", "resolved")
    mode, fresh = reopened["open_mode"], reopened["document"]
    require(reopened["api_errors"] == 0 and mode["actual_read_only"] is True
            and mode["actual"] == "resolved" and mode["matches_request"] and not mode["view_only"]
            and fresh["document_id"] != doc and not fresh["modified"] and path.samefile(fresh["path"]),
            "reopen identity or read-only check failed")
    target = ["--document", fresh["document_id"]]
    profiles = cli("profiles", "sketch", "list", *target)["sketches"]
    matches = [s for s in profiles if s["name"] == sketch["name"]]
    require(len(matches) == 1 and matches[0]["sketch_id"] != sketch["sketch_id"], "fresh profile missing")
    verify_sketch(cli("persisted", "sketch", "inspect", matches[0]["sketch_id"], *target), params)
    items = cli("features", "feature", "list", *target)["features"]
    candidates = [f for f in items if f["kind"] == ("cut-extrude" if cut else "boss-extrude")]
    require(len(items) == (2 if cut else 1) and len(candidates) == 1, "ambiguous feature")
    definition = cli("definition", "feature", "inspect", candidates[0]["feature_id"], *target)["definition"]
    require(near(definition["depth_mm"], depth) and definition["end_condition"] == 0
            and definition["reverse_direction"] is cut and not definition["both_directions"]
            and not definition["thin"], "wrong persisted feature")
    final = cli("remeasure", "document", "measure", *target)["metrics"]
    verify_metrics(final, cut, *shape)
    after = cli("after", "document", "inspect", *target)
    require(not after["document"]["modified"] and after["needs_rebuild"] == 0, "dirty reader")
    require(cli("finish", "document", "close", *target)["closed"], "reader close failed")
    require(cli("final", "document", "list")["count"] == 0 and hashlib.sha256(path.read_bytes()).hexdigest() == digest,
            "changed file or residual document")
    return dict(route=route, cut=cut, sha256=digest, profile=sketch["sketch_id"],
                initial=initial, reopened=final, stale_rejected=route == "cli")


def run(client, output):
    require(client.cli("contour-initial", "document", "list")["count"] == 0, "fresh catalog required")
    cases = [_case(client, output, "cli", False, (0, 0, 20, 5)),
             _case(client, output, "sdk", True, (0, 0, 20, 5)),
             _case(client, output, "mcp", False, (3, 2, 16, 3))]
    return dict(cases=cases, success=True)
