"""Installed public 10 -> 15 mm capsule edit, using only disposable parts."""

import json

from swcli.result_schemas import validate_operation_result

from .assembly_target_public_plan import digest, durable, require
from .contour_depth import _check_metrics
from .public_contour import near, request, verify_profile


ROUTES = ("cli", "sdk", "mcp")
WRITES = (
    ("feature-depth-stage", "ExtrudeFeatureData.SetDepth"),
    ("feature-depth-stage", "ExtrudeFeatureData.SetChangeToConfigurations"),
    ("feature-depth-commit", "Feature.ModifyDefinition"),
    ("feature-depth-rebuild", "ModelDoc.EditRebuild3"),
)


def verify_trace(root):
    ids = [json.loads((root / (route + "-edit.json")).read_bytes())["request_id"] for route in ROUTES]
    require(len(set(ids)) == 3 and all(ids), "missing or duplicate public edit ID")
    events = []
    with (root / "daemon.stderr").open("rb") as trace:
        for line in trace:
            if b"swcli.native-call" in line:
                event = json.loads(line)
                if (event["stage"], event["call"]) in WRITES:
                    events.append(event)
    expected = [(rid, stage, method, phase) for rid in ids for stage, method in WRITES for phase in ("begin", "end")]
    require([(e["request_id"], e["stage"], e["call"], e["phase"]) for e in events] == expected
            and all(e["operation"] == "feature.set-depth" for e in events)
            and len({e["worker_pid"] for e in events}) == 1
            and all(a["sequence"] == b["sequence"] for a, b in zip(events[::2], events[1::2])),
            "unexpected depth write request, count, sequence or worker")
    return dict(worker_pid=events[0]["worker_pid"], requests=ids, calls=len(events) // 2)


def _edit(client, route, feature_id, doc, token, stamp):
    label = route + "-edit"
    params = dict(feature_id=feature_id, depth_mm=15)
    context = dict(document_id=doc, lease_id=token, expected_update_stamp=stamp)
    if route == "cli":
        result = client.cli(label, "feature", "set-depth", feature_id, "--depth-mm", "15",
                            "--document", doc, "--lease", token, "--if-update-stamp", str(stamp))
    elif route == "sdk":
        durable(client.root / (label + ".intent.json"), dict(method="feature.set_depth", **params, **context))
        response = dict(client.client.feature.set_depth(**params, **context).raw)
        durable(client.root / (label + ".json"), response)
        require(response["success"] is True and not response.get("replayed"), "SDK edit failed or replayed")
        result = response["result"]
    else:
        result = client.mcp(label, "feature.set-depth", params, **context)
    validate_operation_result("feature.set-depth", {k: v for k, v in result.items() if k != "request_id"})
    require(result["ok"] and result["feature_id"] == feature_id and result["document"]["document_id"] == doc
            and not result.get("warnings") and result["depth_changed"] and all(result["mutation"].values())
            and near(result["before_depth_mm"], 10) and near(result["definition_after"]["depth_mm"], 15)
            and result["selection_checks"]["preflight"]["observation"]["before"]["update_stamp"] == stamp,
            "depth receipt differs from request")
    _check_metrics(result["measurement_before"], 10)
    _check_metrics(result["measurement_after"], 15)
    return result


def _case(client, root, route, pending):
    def cli(label, *args, expected=0):
        return client.cli(route + "-" + label, *args, expected=expected)

    def create_lease(doc):
        target = ["--document", doc]
        pending[:] = target
        lease = cli("lease-" + doc, "document", "lease", "acquire", *target, "--ttl-seconds", "600")["lease"]
        require(lease["document_id"] == doc and lease["session_id"] == client.session, "wrong lease")
        pending.extend(["--lease", lease["lease_id"]])
        return target, list(pending)

    def save_close(label, path, guard):
        require(not path.exists(), "refusing existing target")
        saved = cli(label, "document", "save-as", str(path), *guard)
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not saved["document"]["modified"] and path.stat().st_size >= 512, "bad save")
        sha = digest(path)
        pending.clear()
        require(cli(label + "-close", "document", "close", *guard)["closed"], "close failed")
        require(cli(label + "-empty", "document", "list")["count"] == 0 and digest(path) == sha,
                "close changed bytes or left open documents")
        return sha

    def reopen(label, path, old_doc, old_feature, old_profile, depth, read_only):
        args = ["--read-only"] if read_only else []
        opened = cli(label, "document", "open", str(path), "--mode", "resolved", *args)
        descriptor, mode = opened["document"], opened["open_mode"]
        doc = descriptor["document_id"]
        target = ["--document", doc]
        pending[:] = target
        require(doc != old_doc and path.samefile(descriptor["path"]) and not descriptor["modified"]
                and mode["actual_read_only"] is read_only and not mode["view_only"]
                and mode["matches_request"] and mode["actual"] == "resolved"
                and opened["api_errors"] == 0 and opened["api_warnings"] in (0, 2), "wrong reopen")
        retired = cli(label + "-retired", "feature", "inspect", old_feature, *target, expected=1)
        require(retired["error"]["type"] == "FeatureNotFound", "retired feature resolved")
        features = cli(label + "-features", "feature", "list", *target)["features"]
        profiles = cli(label + "-sketches", "sketch", "list", *target)["sketches"]
        require(len(features) == len(profiles) == 1 and features[0]["kind"] == "boss-extrude",
                "reopened part does not have a unique boss and sketch")
        boss, sketch = features[0], profiles[0]
        fid, sid = boss["feature_id"], sketch["sketch_id"]
        require(fid != old_feature and sid != old_profile, "retired handles reused")
        verify_profile(cli(label + "-profile", "sketch", "inspect", sid, *target),
                       params, doc, sid, transform, dict(name=boss["name"], type=boss["type"]))
        definition = cli(label + "-definition", "feature", "inspect", fid, *target)["definition"]
        require(near(definition["depth_mm"], depth) and definition["end_condition"] == 0
                and not definition["reverse_direction"] and not definition["both_directions"]
                and definition["merge"] and not definition["thin"], "wrong persisted boss")
        _check_metrics(cli(label + "-metrics", "document", "measure", *target)["metrics"], depth)
        health = cli(label + "-diagnose", "document", "diagnose", *target)
        require(health["diagnostics"]["healthy"] and not health["diagnostics"]["truncated"]
                and health["needs_rebuild"] == 0 and not health["document"]["modified"], "unhealthy reopen")
        return doc, fid, sid

    params = request(0, 0, 20, 5)
    created = cli("create", "document", "create", "--type", "part")["document"]
    doc = created["document_id"]
    target, guard = create_lease(doc)
    require(created["type"] == 1 and not created["path"], "expected new part")
    made = cli("profile", "sketch", "contour", "--plane", "front", "--start-mm", json.dumps(params["start_mm"]),
               "--segments", json.dumps(params["segments"]), *guard, "--if-update-stamp", str(created["update_stamp"]))
    sid, transform = made["sketch"]["sketch_id"], made["model_to_sketch_transform"]
    boss = cli("boss", "feature", "extrude", sid, "--depth-mm", "10", *guard,
               "--if-update-stamp", str(made["document"]["update_stamp"]))
    fid = boss["feature"]["feature_id"]
    if route == "sdk":
        # Exercise depth editing after writable rediscovery, without a creation handle.
        original = root / "initial.SLDPRT"
        initial_hash = save_close("initial", original, guard)
        doc, fid, sid = reopen("rediscover", original, doc, fid, sid, 10, False)
        target, guard = create_lease(doc)
    before = cli("before", "document", "inspect", *target)["document"]
    stamp = before["update_stamp"]
    if route == "cli":
        for label, depth, value, reason in (("stale", 15, stamp + 1, "DocumentUpdateConflict"),
                                            ("unsupported", 14, stamp, "UnsupportedDepthProfile")):
            rejected = cli(label, "feature", "set-depth", fid, "--depth-mm", str(depth), *guard,
                           "--if-update-stamp", str(value), expected=1)
            require(rejected["error"]["type"] == reason, "unexpected depth refusal")
        require(cli("unchanged", "document", "inspect", *target)["document"] == before,
                "refusal changed document")
    _edit(client, route, fid, doc, guard[-1], stamp)
    path = root / (route + ".SLDPRT")
    sha = save_close("save", path, guard)
    fresh, _, _ = reopen("read", path, doc, fid, sid, 15, True)
    pending.clear()
    require(cli("finish", "document", "close", "--document", fresh)["closed"], "reader close failed")
    require(cli("final", "document", "list")["count"] == 0 and digest(path) == sha, "reader changed file")
    if route == "sdk":
        require(digest(original) == initial_hash, "initial file changed on disk")
    return dict(route=route, sha256=sha)


def run(client, root):
    pending = []
    try:
        require(client.cli("empty", "document", "list")["count"] == 0, "expected empty host")
        cases = [_case(client, root, route, pending) for route in ROUTES]
        return dict(cases=cases, edits=verify_trace(root))
    except Exception as exc:
        if pending:
            try:
                client.cli("discard", "document", "close", *pending, "--discard")
            except Exception as cleanup:
                durable(root / "discard-error.json", dict(original=str(exc), cleanup=str(cleanup)))
        raise
