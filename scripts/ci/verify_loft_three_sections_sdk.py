"""Read-only SDK verification of the isolated three- to eight-section fixture.

The caller supplies one existing, independently copied SLDPRT and an exclusive
empty daemon. No files are created, edited or saved. Selection access can
advance the in-memory stamp. Unexpected failures are left to the supervisor.
"""
import hashlib
import math
from pathlib import Path

from swcli.parametric_edits import LOFT_SCOPE
from swcli.result_schemas import validate_operation_result


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def same_geometry(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isfinite(a) and math.isfinite(b) and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-7)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same_geometry(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same_geometry(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def verify_geometry(original, current, correspondence):
    require(len(original) == len(current) == len(correspondence), "body count changed")
    for body, mapping in zip(original, correspondence):
        new = current[mapping["body"]]
        for kind in ("faces", "edges"):
            indexes = mapping[kind]
            require(sorted(indexes) == list(range(len(new[kind]))) and len(body[kind]) == len(indexes)
                    and all(same_geometry(old, new[kind][index]) for old, index in zip(body[kind], indexes)),
                    kind + " geometry changed")


def roles(structure, bodies):
    """Bind the two fixture solids by separated geometry, never enumeration order."""
    items = structure["bodies"]["items"]
    require(structure["bodies"]["count"] == len(items) == len(bodies) == 2, "expected two solids")

    def side(lo, hi):
        require(math.isfinite(lo) and math.isfinite(hi) and lo <= hi and (hi < 15 or lo > 15),
                "ambiguous body X range")
        return 0 if hi < 15 else 1

    counts = {}
    for item in items:
        box = item["approximate_bounding_box"]
        require(item["type"]["code"] == 0 and box and box["unit"] == "meter"
                and box["coordinate_system"] == "model", "missing solid bounds")
        lo, hi = (1000 * box[key]["x"] for key in ("minimum", "maximum"))
        role = side(lo, hi)
        require(role not in counts and lo <= (0 if role == 0 else 30) <= hi, "unexpected solid layout")
        counts[role] = (item["face_count"], item["edge_count"])
    found = {}
    for index, body in enumerate(bodies):
        xs = []
        for edge in body["edges"]:
            params = edge["parameter_data"]
            xs.extend(params[key][0] for key in ("start_point_mm", "end_point_mm"))
            if edge["curve_kind"] == "circle":
                circle = edge["curve_geometry"]["circle"]
                span = circle["radius_mm"] * math.hypot(*circle["axis_direction"][1:])
                xs.extend([circle["center_mm"][0] - span, circle["center_mm"][0] + span])
        require(xs and all(math.isfinite(x) for x in xs), "missing edge bounds")
        role = side(min(xs), max(xs))
        require(role not in found and counts.get(role) == (len(body["faces"]), len(body["edges"])),
                "ambiguous snapshot body")
        found[role] = index
    return found[0], found[1]


def section_layout(section_count, dual_guides):
    require(type(dual_guides) is bool and type(section_count) is int and 3 <= section_count <= 8,
            "expected boolean dual_guides and section_count 3 through 8")
    ys = sorted((0., 15., 30., 9., 21., 3., 27., 12.)[:section_count])
    return [(2. + .8*(y/30.)*(1.-y/30.), y) for y in ys]


def verify_proof(result, *, wrong, index, before, frame, diagnostics, needs_rebuild,
                 section_count=3, dual_guides=False):
    layout = section_layout(section_count, dual_guides)
    proof = result["loft_scope"]
    cut, = [f for f in frame["features"] if f["kind"] == "BlendCut"]
    require(result["ok"] is not wrong and result["attempted"] and result["may_have_changed"]
            and result["completed"] == ["AccessSelections", "ReleaseSelectionAccess"]
            and not result["cleanup_errors"] and proof["released"] and proof["explicit"]
            and not proof["auto_select"] and proof["body_count"] == 1 and proof["solid_count"] == 2
            and proof["target_body_index"] == index and proof["identity_verified"] is not wrong
            and proof["matches_rollback_body"] is not wrong
            and proof["matches_tree_end_body"] is not wrong and proof["feature_index"] == cut["index"]
            and proof["feature_name"] == cut["name"], "unexpected scope or cleanup result")
    if wrong:
        require(result["error"]["message"] == "loft scope body differs", "wrong target not refused")
    else:
        profiles = proof["profiles"]
        if dual_guides:
            require("guide" not in proof and "guide_intersections" not in proof
                    and len(proof.get("guides", [])) == 2, "expected two guides")
            guides = proof["guides"]
        else:
            require("guides" not in proof and "guide" in proof and "guide_intersections" in proof,
                    "expected one guide")
            guides = [dict(name=proof["guide"], intersections=proof["guide_intersections"])]
        sources = [*profiles, *(g["name"] for g in guides)]
        require(len(profiles) == section_count and all(isinstance(n, str) and n for n in sources)
                and len(set(sources)) == len(sources), "ambiguous fixture sources")
        by_name = {f["name"]: f for f in frame["features"]}
        require(all(by_name[name]["kind"] == "ProfileFeature" for name in profiles),
                "unexpected profile feature")
        for guide, side in zip(guides, (1, -1)):
            feature = by_name[guide["name"]]
            require(feature["kind"] == "3DProfileFeature" and len(feature.get("equation_curves", [])) == 1,
                    "unexpected guide feature")
            hits = guide["intersections"]
            require([row["profile"] for row in hits] == profiles, "unexpected section order")
            for hit, (x, y) in zip(hits, layout):
                require(math.dist(hit["center_mm"], (x, y, 0.)) <= 1e-6
                        and abs(hit["radius_mm"] - .7) <= 1e-6
                        and math.dist(hit["point_mm"], (x + side*.7, y, 0.)) <= 1e-6,
                        "section or guide intersection differs from fixture")
    final = proof["stamp_after"]
    require(proof["stamp_before"] == before < final and before <= proof["stamp_during"] <= final,
            "unverified access stamps")
    require(result["parametric"] == dict(frame, update_stamp=final)
            and proof["diagnostics_before"] == result["diagnostics"] == diagnostics
            and proof["needs_rebuild_before"] == result["needs_rebuild"] == needs_rebuild,
            "feature or model state changed")
    return final


def run_stage(client, path, expected_sha, record, *, section_count=3, dual_guides=False):
    """Open the supplied isolated copy read-only and verify both target roles."""
    section_layout(section_count, dual_guides)
    path = Path(path)
    require(path.is_absolute() and path.is_file() and not path.is_symlink()
            and path.suffix.lower() == ".sldprt" and digest(path) == expected_sha, "wrong isolated copy")
    doc = client.document
    seen = set()

    def receive(reply, *, refusal=False):
        record(sdk=reply.raw)
        require(not reply.replayed and reply.request_id not in seen, "replayed or duplicate response")
        seen.add(reply.request_id)
        if refusal:
            require(not reply.ok and reply.result is not None, "wrong body was not explicitly refused")
            validate_operation_result(LOFT_SCOPE, reply.result)
            return reply.result
        return reply.require_result()

    require(receive(doc.list())["count"] == 0, "exclusive empty host required")
    opened = receive(doc.open(path=str(path), mode="resolved", read_only=True))
    desc, mode = opened["document"], opened["open_mode"]
    require(mode["actual"] == "resolved" and mode["actual_read_only"] is True and not mode["view_only"],
            "expected resolved read-only part")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])

    def binding(result):
        d = result["document"]
        require(d["document_id"] == ctx["document_id"] and d["active"] and d["type"] == 1
                and d["update_stamp"] == ctx["expected_update_stamp"] and not d["modified"]
                and Path(d["path"]) == path, "document state or identity changed")
        return result

    binding(opened)
    lease = receive(doc.lease.acquire(document_id=ctx["document_id"], ttl_seconds=240))["lease"]
    require(lease["document_id"] == ctx["document_id"], "foreign lease")
    initial = binding(receive(doc.diagnose(parametric=True, **ctx)))
    frame, diagnostics, needs = initial["parametric"], initial["diagnostics"], initial["needs_rebuild"]
    require(frame["scope"] == "tree_end" and frame["update_stamp"] == ctx["expected_update_stamp"]
            and diagnostics["healthy"] and not diagnostics["truncated"] and needs == 0,
            "incomplete or unhealthy fixture")
    cut, = [f for f in frame["features"] if f["kind"] == "BlendCut"]
    require(not cut["rolled_back"] and not cut["suppressed"], "inactive loft")
    plan = dict(configuration=frame["configuration"], feature_name=cut["name"], feature_index=cut["index"],
                lease_id=lease["lease_id"])
    structure = binding(receive(doc.inspect(detail="structure", **ctx)))["structure"]
    original = None
    original_target = original_bodies = None
    for wrong in (True, False):
        snapshot = binding(receive(client.entity.reference_snapshot(**ctx)))
        before = ctx["expected_update_stamp"]
        require(snapshot["captured_update_stamp"] == before and snapshot["observation"]["unchanged"],
                "stale or unstable snapshot")
        target, control = roles(structure, snapshot["bodies"])
        if wrong:
            original, original_target = snapshot["reference"], target
            original_bodies = snapshot["bodies"]
        index = control if wrong else target
        record(target_body_index=target, requested_body_index=index, expected_update_stamp=before)
        result = receive(doc.verify_loft_scope(**ctx, **plan, target_reference=snapshot["reference"],
                                               target_body_index=index), refusal=wrong)
        final = verify_proof(result, wrong=wrong, index=index, before=before, frame=frame,
                             diagnostics=diagnostics, needs_rebuild=needs,
                             section_count=section_count, dual_guides=dual_guides)
        ctx["expected_update_stamp"] = final
        binding(result)
        if wrong:
            try:
                doc.verify_loft_scope(**ctx, **plan, target_reference=original, target_body_index=original_target)
            except ValueError as exc:
                require(str(exc) == "stale loft target snapshot", "unexpected stale snapshot failure")
                record(client_rejection=str(exc))
            else:
                raise ValueError("old snapshot reached transport")
        # Compare at each release so a second access cannot hide transient drift.
        comparison = binding(receive(client.entity.reference_compare(reference=original, **ctx)))
        target, control = roles(structure, comparison["bodies"])
        correspondence = comparison["correspondence"]
        require(comparison["observation"]["unchanged"] and comparison["native_status"] == 0
                and correspondence[original_target]["body"] == target
                and correspondence[1-original_target]["body"] == control, "target or control identity changed")
        verify_geometry(original_bodies, comparison["bodies"], correspondence)
    require(receive(doc.close(**ctx, lease_id=lease["lease_id"]))["closed"]
            and receive(doc.list())["count"] == 0, "close failed")
    require(digest(path) == expected_sha, "isolated file changed")
    record(sha256=expected_sha, complete=True)
    return expected_sha
