"""Finite CLI profile -> extrusion -> [inspect] -> save trial, with independent wire checks."""
import json
import math
import re

from .assembly_target_public_evidence import WireProxy
from .assembly_target_public_plan import digest, durable, require


PLAN = [
    dict(operation="sketch.rectangle", parameters=dict(plane="front", width_mm=40, height_mm=30)),
    dict(operation="feature.extrude", parameters=dict(
        sketch_id={"$ref": dict(step=1, field="sketch.sketch_id")}, depth_mm=10)),
    dict(operation="document.save"),
]


FEATURE_PLAN = [
    *PLAN[:2],
    dict(operation="feature.inspect", parameters=dict(
        feature_id={"$ref": dict(step=2, field="feature.feature_id")})),
    PLAN[-1],
]


# A 20 x 5 bar plus a 5 x 10 stem. Area 150, perimeter 70 mm.
ELL = [(-10, -5), (10, -5), (10, 0), (-5, 0), (-5, 10), (-10, 10)]
POLYGON_PLAN = [
    dict(operation="sketch.polygon", parameters=dict(
        plane="front", vertices_mm=[dict(x=x, y=y) for x, y in ELL])),
    *PLAN[1:],
]


def _plan(inspect_feature, polygon, profile_gate=None):
    if profile_gate is not None:
        require(not polygon and not inspect_feature, "custom profile cannot be combined with other trials")
        return [profile_gate.SKETCH, *PLAN[1:]]
    require(not (inspect_feature and polygon), "polygon plan has no inspection step")
    if polygon:
        return POLYGON_PLAN
    return FEATURE_PLAN if inspect_feature else PLAN


def near(value, goal):
    return type(value) in (int, float) and math.isclose(value, goal, abs_tol=1e-6, rel_tol=0)


def verify_polygon(result):
    proof = result["geometry_verification"]
    actual = proof["actual_vertices_mm"]
    require(result["dimensions"] == dict(unit="millimeter", vertices_mm=POLYGON_PLAN[0]["parameters"]["vertices_mm"])
            and proof["method"] == "sketch-local-polygon-edge-cycle" and proof["native_closed"] is True
            and proof["contour_count"] == 1 and proof["vertex_count"] == proof["segment_count"] == len(actual) == 6
            and all(math.dist((p["x"], p["y"]), goal) <= 1e-6 for p, goal in zip(actual, ELL))
            and near(proof["signed_area_mm2"], 150) and near(proof["perimeter_mm"], 70)
            and near(proof["centroid_mm"]["x"], -2.5) and near(proof["centroid_mm"]["y"], 0),
            "wrong L profile")


def verify_wire(requests, responses, context, stamp, reply=None, *,
                inspect_feature=False, polygon=False, profile_gate=None):
    """Validate a prefix before forwarding its last request, or audit the complete exchange."""
    plan = _plan(inspect_feature, polygon, profile_gate)
    count = len(requests)
    require(1 <= count <= len(plan) and len(responses) == count - (reply is None), "unexpected wire length")
    if reply is not None:
        require(reply["ok"] is True and count == len(reply["receipts"]) == len(plan), "incomplete batch")
    require(len({r["request_id"] for r in requests}) == count, "duplicate request ID")
    sid = fid = None
    for i, request in enumerate(requests):
        operation = plan[i]["operation"]
        read = operation == "feature.inspect"
        params = {
            plan[0]["operation"]: plan[0]["parameters"],
            "feature.extrude": dict(sketch_id=sid, depth_mm=10),
            "feature.inspect": dict(feature_id=fid),
            "document.save": {},
        }[operation]
        expected = dict(context)
        if read:
            expected.pop("lease_id")
            require("lease_id" not in request, "unexpected inspection lease")
        require(request["operation"] == operation and request["parameters"] == params
                and all(request.get(k) == v for k, v in expected.items()) and type(stamp) is int and stamp >= 0
                and type(request["expected_update_stamp"]) is int and request["expected_update_stamp"] == stamp,
                "unplanned modeling request")
        if i == len(responses):
            return
        response = responses[i]
        if reply is not None:
            item = reply["receipts"][i]
            require(item["status"] == "succeeded" and item["operation"] == request["operation"]
                    and item["request_id"] == request["request_id"] and item["response"] == response,
                    "batch receipt differs from wire")
        result = response["result"]
        doc = result["document"]
        require(response["request_id"] == request["request_id"] and not response.get("replayed")
                and response["success"] is True and result["ok"] is True
                and result["action"] == request["operation"] and result["session_id"] == context["session_id"]
                and doc["document_id"] == context["document_id"] and doc["type"] == 1
                and doc["path"] and not result.get("warnings"), "wrong modeling response")
        stamp = doc["update_stamp"]
        if i == 0:
            sid = result["sketch"]["sketch_id"]
            if profile_gate is not None:
                profile_gate.verify_receipt(result)
                continue
            check = result["geometry_verification"]
            require(re.fullmatch("s-[a-z0-9]{6}", sid) and result["sketch"]["type"] == "ProfileFeature"
                    and result["plane"] == "front" and result["editing"] is False and doc["modified"] is True
                    and check["passed"] is True, "unexpected sketch")
            if polygon:
                verify_polygon(result)
            else:
                require(check["profile_segment_count"] == 4
                        and all(near(check["actual_bounds_mm"][k], v) for k, v in
                                dict(min_x=-20, max_x=20, min_y=-15, max_y=15).items()), "unexpected rectangle")
        elif i == 1:
            fid = result["feature"]["feature_id"]
            check = result["geometry_verification"]
            require(re.fullmatch("f-[a-z0-9]{6}", fid) and result["sketch_id"] == sid
                    and result["feature"]["type"] in ("Boss", "Extrusion", "BaseBody")
                    and result["rebuilt"] and result["diagnostics"]["healthy"] and doc["modified"] is True
                    and check["passed"] and check["solid_body_count"] == 1 and near(check["actual_depth_mm"], 10)
                    and check["actual_merge"] and not check["both_directions"] and not check["actual_reverse"]
                    and check["end_condition"] == 0, "wrong extrusion")
        elif read:
            source = responses[1]["result"]
            feature, observation = result["feature"], result["observation"]
            definition = result["definition"]
            require(feature["feature_id"] == fid and feature["kind"] == "boss-extrude"
                    and feature["type"] == feature["native_type"] == source["feature"]["type"]
                    and feature["name"] == source["feature"]["name"]
                    and doc["modified"] is True and type(stamp) is int
                    and all(doc[k] == source["document"][k] for k in ("path", "title", "update_stamp"))
                    and observation["unchanged"] is True and observation["before"] == observation["after"]
                    and observation["before"]["update_stamp"] == stamp
                    and observation["before"]["modified"] is True and observation["before"]["editing"] is False
                    and observation["before"]["configuration"].strip(), "inspection identity or state changed")
            require(near(definition["depth_mm"], 10) and definition["from_type"] == definition["end_condition"] == 0
                    and definition["merge"] is True and all(definition[k] is False for k in
                    ("reverse_direction", "both_directions", "thin", "forward_draft", "reverse_draft")),
                    "unexpected inspected definition")
        else:
            after = result["document_after"]
            require(result["api_saved"] and result["save_errors"] == result["save_warnings"] == 0
                    and after["modified"] is False and after.get("document_id", doc["document_id"]) == doc["document_id"]
                    and all(after[k] == doc[k] for k in ("path", "title", "type")), "wrong save")
    return sid, fid


def verify_reopen(sketch, boss, profile, definition, metrics, doc, *, polygon=False):
    corners = [(x, y, 0) for x, y in ELL] if polygon else [(-20, -15, 0), (20, -15, 0), (20, 15, 0), (-20, 15, 0)]
    require(boss["kind"] == "boss-extrude" and profile["sketch"]["absorbed"]
            and profile["sketch"]["owner"] == dict(name=boss["name"], type=boss["type"])
            and profile["document"]["document_id"] == doc and profile["sketch"]["sketch_id"] == sketch["sketch_id"]
            and profile["geometry_complete"] and not profile["editing"]
            and profile["profile_segment_count"] == len(corners), "wrong reopened profile or owner")
    if polygon:
        require(profile["segment_count"] == len(profile["segments"]) == 6 and definition["from_type"] == 0
                and not definition["forward_draft"] and not definition["reverse_draft"], "wrong polygon boss")
    edges = list(zip(corners, corners[1:] + corners[:1]))
    for item in profile["segments"]:
        if item["construction"]:
            continue
        line = item["geometry"]
        require(line["kind"] == "line", "nonlinear profile")
        start, end = ([line[k][axis] for axis in "xyz"] for k in ("start_mm", "end_mm"))
        matches = [(a, b) for a, b in edges if any(math.dist(start, x) <= 1e-6 and math.dist(end, y) <= 1e-6
                                                   for x, y in ((a, b), (b, a)))]
        require(len(matches) == 1, "wrong rectangle edge")
        edges.remove(matches[0])
    require(not edges and near(definition["depth_mm"], 10) and definition["end_condition"] == 0
            and not definition["reverse_direction"] and not definition["both_directions"]
            and definition["merge"] and not definition["thin"], "wrong persisted boss")
    verify_mass(metrics, polygon=polygon)


def verify_mass(metrics, *, polygon):
    volume, surface, center = (1500, 1000, (-2.5, 0, 5)) if polygon else (12000, 3800, (0, 0, 5))
    require(type(metrics["solid_body_count"]) is int and metrics["solid_body_count"] == 1
            and near(metrics["volume_mm3"], volume)
            and near(metrics["surface_area_mm2"], surface)
            and all(near(metrics["centroid_mm"][axis], v) for axis, v in zip("xyz", center)),
            "wrong persisted solid")


def verify_measurement(measured, document, session, previous_ids, *, polygon):
    """Bind one CLI document.measure receipt to the saved or reopened target."""
    from swcli.result_schemas import validate_operation_result

    result = dict(measured)
    rid = result.pop("request_id", None)
    require(isinstance(rid, str) and rid.strip() and rid not in previous_ids, "missing or reused measure request ID")
    validate_operation_result("document.measure", result)
    require(result["ok"] is True and result["session_id"] == session, "wrong measure session")
    state = result["document"]
    require(state["active"] is True and state["current"] is True and state["modified"] is False
            and all(state[k] == document[k] for k in ("document_id", "path", "title", "type", "update_stamp")),
            "wrong measured document or save state")
    metrics = result["metrics"]
    verify_mass(metrics, polygon=polygon)
    require(len(result["bodies"]) == 1 and result["bodies"][0]["index"] == 0 and
            all(result["bodies"][0][k] == metrics[k] for k in ("volume_mm3", "surface_area_mm2", "centroid_mm")),
            "single solid differs from mass summary")
    return rid


def drive(root, endpoint, cli, part, context, stamp, *, inspect_feature=False, polygon=False, profile_gate=None):
    target = ["--document", context["document_id"], "--lease", context["lease_id"]]
    plan = _plan(inspect_feature, polygon, profile_gate)
    durable(root / "plan.json", plan)
    if profile_gate is not None:
        profile_gate.preflight(root, cli, target, stamp)
    requests = []

    def response(request):
        return json.loads((root / "wire" / request["request_id"] / "response.bin").read_bytes())

    def authorize(request):
        prior = [response(r) for r in requests]
        if profile_gate is not None:
            require(all(part.samefile(r["result"]["document"]["path"]) for r in prior),
                    "wrong part before forwarding")
        verify_wire(requests + [request], prior, context, stamp,
                    inspect_feature=inspect_feature, polygon=polygon, profile_gate=profile_gate)
        requests.append(request)

    proxy = WireProxy(endpoint, root / "wire", authorize=authorize)
    proxy.start()
    try:
        reply = cli("batch", "batch", str(root / "plan.json"), *target,
                    "--if-update-stamp", str(stamp), address=proxy.endpoint)
    finally:
        proxy.close()
        durable(root / "wire.json", dict(records=proxy.records, errors=proxy.errors))
    require(not proxy.errors and len(proxy.records) == len(plan), "unexpected batch traffic")
    responses = [response(r) for r in requests]
    sid, fid = verify_wire(requests, responses, context, stamp, reply,
                           inspect_feature=inspect_feature, polygon=polygon, profile_gate=profile_gate)
    require(all(part.samefile(r["result"]["document"]["path"]) for r in responses), "wrong part")
    # Keep measurements outside the batch, without changing its three requests.
    writer_hash = None
    sent = {r["request_id"] for r in requests}
    if profile_gate is not None:
        profile_gate.verify_writer(cli, context["document_id"], part)
    elif not inspect_feature:
        saved = dict(responses[-1]["result"]["document_after"], document_id=context["document_id"])
        writer_hash = digest(part)
        writer = cli("writer-metrics", "document", "measure", *target[:2])
        sent.add(verify_measurement(writer, saved, context["session_id"], sent, polygon=polygon))
    require(cli("close", "document", "close", *target)["closed"], "close failed")
    require(cli("closed", "document", "list")["count"] == 0, "part still open")
    saved_hash = digest(part)
    if writer_hash is not None:
        require(saved_hash == writer_hash, "saved part changed during measurement or close")
    opened = cli("reopen", "document", "open", str(part), "--read-only", "--mode", "resolved")
    mode, fresh = opened["open_mode"], opened["document"]
    doc = fresh["document_id"]
    require(mode["actual_read_only"] is True and mode["actual"] == "resolved" and mode["matches_request"]
            and mode["view_only"] is False and opened["api_errors"] == 0 and opened["api_warnings"] in (0, 2)
            and fresh["modified"] is False and fresh["type"] == 1 and doc != context["document_id"]
            and part.samefile(fresh["path"]), "wrong reopen")
    target = ["--document", doc]
    for kind, old, error in (("feature", fid, "FeatureNotFound"), ("sketch", sid, "SketchNotFound")):
        refused = cli("retired-" + kind, kind, "inspect", old, *target, expected=1)
        require(refused["error"]["type"] == error, "retired handle unexpectedly resolved")
    sketch, = cli("sketches", "sketch", "list", *target)["sketches"]
    boss, = cli("features", "feature", "list", *target)["features"]
    require(sketch["sketch_id"] != sid and boss["feature_id"] != fid, "stale handle reused")
    profile = cli("profile", "sketch", "inspect", sketch["sketch_id"], *target)
    reread = cli("definition", "feature", "inspect", boss["feature_id"], *target)
    definition = reread["definition"]
    if inspect_feature:
        original = responses[2]["result"]
        require(reread["document"]["document_id"] == doc and reread["feature"] == boss
                and all(boss[k] == original["feature"][k] for k in ("name", "type", "native_type", "kind"))
                and definition == original["definition"], "wrong persisted feature or definition")
    if polygon:
        original_boss = responses[1]["result"]["feature"]
        require(reread["document"]["document_id"] == doc and reread["feature"] == boss
                and all(boss[k] == original_boss[k] for k in ("name", "type"))
                and sketch["name"] == responses[0]["result"]["sketch"]["name"], "wrong reopened polygon identity")
    measured = cli("metrics", "document", "measure", *target)
    if writer_hash is not None:
        verify_measurement(measured, fresh, context["session_id"], sent, polygon=polygon)
    metrics = measured["metrics"]
    if profile_gate is None:
        verify_reopen(sketch, boss, profile, definition, metrics, doc, polygon=polygon)
    else:
        require(measured["document"] == fresh, "wrong measured part")
        profile_gate.verify_reader(sketch, boss, profile, reread, metrics, fresh, responses)
    health = cli("model-health", "document", "diagnose", *target)
    if profile_gate is not None:
        require(health["document"] == fresh, "reopened part changed")
    require(health["diagnostics"]["healthy"] and not health["diagnostics"]["truncated"]
            and health["needs_rebuild"] == 0 and not health["document"]["modified"], "unhealthy part")
    require(cli("finish", "document", "close", *target)["closed"], "reader not closed")
    require(cli("final", "document", "list")["count"] == 0 and digest(part) == saved_hash,
            "reader changed part or left documents open")
    business = dict(part_sha256=saved_hash, sent=[r["request_id"] for r in requests], persisted=True,
                    sketch_id=sid, feature_id=fid, reopened_sketch_id=sketch["sketch_id"],
                    reopened_feature_id=boss["feature_id"], metrics=metrics)
    if inspect_feature:
        business["inspected_definition"] = responses[2]["result"]["definition"]
    return business
