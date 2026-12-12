"""Hosted, installed public contour smoke. Operate only on freshly created parts."""

import hashlib
import json
import math
import re
import sys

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


def verify_profile(observed, params, doc, profile_id, transform, owner=None):
    sketch = observed["sketch"]
    actual = observed["model_to_sketch_transform"]
    require(observed["document"]["document_id"] == doc and sketch["sketch_id"] == profile_id
            and len(actual) == len(transform) == 16
            and all(math.isclose(a, b, rel_tol=0, abs_tol=1e-9) for a, b in zip(actual, transform)),
            "sketch handle, document or transform changed")
    require(sketch["absorbed"] is (owner is not None) and sketch["owner"] == owner,
            "contour ownership differs")
    verify_sketch(observed, params)


def _case(client, output, route, cut, shape):
    pending = []
    try:
        return _exercise(client, output, route, cut, shape, pending)
    except Exception:
        if pending:
            try:
                cleanup = client.cli("contour-" + route + "-cleanup", "document", "close", *pending, "--discard")
                require(cleanup["closed"], "cleanup did not close the remaining part")
            except Exception as cleanup_error:
                print(f"contour cleanup failed: {cleanup_error}", file=sys.stderr)
        raise


def _exercise(client, output, route, cut, shape, pending):
    params = request(*shape)
    path = output / ("contour-" + route + ".SLDPRT")
    require(not path.exists(), "output already exists")
    prefix = "contour-" + route + "-"

    def cli(label, *args, expected=0):
        return client.cli(prefix + label, *args, expected=expected)

    created = cli("create", "document", "create", "--type", "part")["document"]
    require(created["type"] == 1 and not created["path"], "expected a fresh part")
    doc = created["document_id"]
    require(re.fullmatch(r"d-[a-z0-9]{6}", doc), "missing created document ID")
    target = ["--document", doc]
    pending[:] = target
    lease = cli("lease", "document", "lease", "acquire", *target, "--ttl-seconds", "600")["lease"]
    require(lease["document_id"] == doc and lease["session_id"] == client.session, "wrong lease")
    token = lease["lease_id"]
    guard = [*target, "--lease", token]
    pending[:] = guard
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
    transform = made["model_to_sketch_transform"]
    verify_profile(cli("raw", "sketch", "inspect", sketch["sketch_id"], *target),
                   params, doc, sketch["sketch_id"], transform)
    depth = 5 if cut else 10
    feature = cli("solid", "feature", "cut-extrude" if cut else "extrude", sketch["sketch_id"],
                  "--depth-mm", str(depth), *guard, "--if-update-stamp", str(made["document"]["update_stamp"]))
    require(feature["sketch_id"] == sketch["sketch_id"] and feature["rebuilt"]
            and feature["diagnostics"]["healthy"] and not feature["diagnostics"]["truncated"]
            and not feature.get("warnings"), "feature rebuild failed or warned")
    initial = cli("measure", "document", "measure", *target)["metrics"]
    verify_metrics(initial, cut, *shape)
    saved = cli("save", "document", "save-as", str(path), *guard)
    require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
            and not saved["document"]["modified"] and path.stat().st_size >= 512, "save failed")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    pending.clear()
    require(cli("close", "document", "close", *guard)["closed"], "writer close failed")
    require(cli("empty", "document", "list")["count"] == 0, "writer still open")
    require(hashlib.sha256(path.read_bytes()).hexdigest() == digest, "writer close changed saved bytes")
    reopened = cli("open", "document", "open", str(path), "--read-only", "--mode", "resolved")
    mode, fresh = reopened["open_mode"], reopened["document"]
    require(re.fullmatch(r"d-[a-z0-9]{6}", fresh["document_id"]) and fresh["document_id"] != doc
            and path.samefile(fresh["path"]), "wrong reopened part")
    target = ["--document", fresh["document_id"]]
    pending[:] = target
    require(reopened["api_errors"] == 0 and reopened["api_warnings"] in (0, 2)
            and mode["actual_read_only"] is True
            and mode["actual"] == "resolved" and mode["matches_request"] and not mode["view_only"]
            and not fresh["modified"],
            "reopen identity or read-only check failed")
    listed = cli("features", "feature", "list", *target)
    items = listed["features"]
    candidates = [f for f in items if f["kind"] == ("cut-extrude" if cut else "boss-extrude")]
    require(listed["count"] == len(items) == (2 if cut else 1) and len(candidates) == 1
            and all(f["feature_id"] != feature["feature"]["feature_id"] for f in items),
            "ambiguous or stale feature")
    current = candidates[0]
    # Compare the two native descriptors in this reopen only. Neither name
    # nor ICE display type is assumed stable across save and close.
    owner = dict(name=current["name"], type=current["type"])
    profiles = cli("profiles", "sketch", "list", *target)["sketches"]
    matches = [s for s in profiles if s["absorbed"] and s["owner"] == owner]
    require(len(matches) == 1 and all(s["sketch_id"] != sketch["sketch_id"] for s in profiles),
            "fresh owned profile missing or ambiguous")
    profile_id = matches[0]["sketch_id"]
    verify_profile(cli("persisted", "sketch", "inspect", profile_id, *target),
                   params, fresh["document_id"], profile_id, transform, owner)
    definition = cli("definition", "feature", "inspect", current["feature_id"], *target)["definition"]
    require(near(definition["depth_mm"], depth) and definition["end_condition"] == 0
            and definition["reverse_direction"] is cut and not definition["both_directions"]
            and not definition["thin"], "wrong persisted feature")
    final = cli("remeasure", "document", "measure", *target)["metrics"]
    verify_metrics(final, cut, *shape)
    health = cli("health", "document", "diagnose", *target)
    require(health["diagnostics"]["healthy"] and not health["diagnostics"]["truncated"]
            and health["needs_rebuild"] == 0, "unhealthy persisted contour")
    after = cli("after", "document", "inspect", *target)
    require(not after["document"]["modified"] and after["needs_rebuild"] == 0, "dirty reader")
    pending.clear()
    require(cli("finish", "document", "close", *target)["closed"], "reader close failed")
    require(cli("final", "document", "list")["count"] == 0 and hashlib.sha256(path.read_bytes()).hexdigest() == digest,
            "changed file or residual document")
    return dict(route=route, cut=cut, sha256=digest, profile=sketch["sketch_id"],
                initial=initial, reopened=final, reopen_warnings=reopened["api_warnings"],
                stale_rejected=route == "cli")


def run(client, output):
    require(client.cli("contour-initial", "document", "list")["count"] == 0, "fresh catalog required")
    cases = [_case(client, output, "cli", False, (0, 0, 20, 5)),
             _case(client, output, "sdk", True, (0, 0, 20, 5)),
             _case(client, output, "mcp", False, (3, 2, 16, 3))]
    return dict(cases=cases, success=True)
