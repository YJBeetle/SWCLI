"""One SDK edit on a disposable seed, or a separate read-only verification."""
import hashlib
import json
import math
from pathlib import Path
import shutil
from uuid import uuid4

from swcli.loft_edit import classify
from swcli.sdk import Client


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_plan(seed, reader, *, explicit=False):
    profiles, guides = seed["profiles"][:3], seed["guides"][:2]
    kind = seed["mode"]
    require(kind in ("profiles", "guides", "repair", "repair-auto") and len(profiles) == 3 and len(guides) == 2,
            "unexpected fixture")
    plan = dict(profiles=profiles, guides=guides, intent="check", expected_scope="explicit")
    if explicit:
        require(kind == "repair-auto" and seed["starting_scope"] == "disabled",
                "explicit experiment requires a disabled single-body seed")
    if kind == "repair-auto":
        intent = "repair-explicit" if explicit else "repair-auto"
        if reader:
            require(seed.get("writer_intent", "repair-auto") == intent, "wrong saved experiment")
        else:
            require("writer_intent" not in seed, "expected unedited seed")
        require(seed["starting_scope"] in ("disabled", "empty") and profiles == seed["profiles"]
                and guides == seed["guides"], "invalid single-body seed")
        scope = "explicit" if explicit else "automatic"
        plan.update(intent="check" if reader else intent, expected_scope=scope if reader else seed["starting_scope"])
    elif kind == "repair":
        if not reader:
            plan.update(intent="repair-explicit", expected_scope="disabled")
    else:
        old = plan[kind]
        require(len(seed[kind]) == len(old)+1, "missing replacement sketch")
        new = old.copy()
        new[int(kind == "profiles")] = seed[kind][-1]
        if reader:
            plan[kind] = new
        else:
            plan.update(intent="replace-"+kind, replacement=new)
    return plan


def target_index(bodies):
    require(len(bodies) == 2, "expected two solids")
    matches = []
    for index, body in enumerate(bodies):
        for face in body["faces"]:
            if face["surface_kind"] != "cylinder":
                continue
            c = face["surface_geometry"]["cylinder"]
            for role, x, radius in (("target", 0., 5.), ("control", 30., 2.)):
                if (abs(c["radius_mm"]-radius) < 1e-6 and abs(c["axis_point_mm"][0]-x) < 1e-6
                        and abs(c["axis_point_mm"][2]) < 1e-6 and abs(abs(c["axis_direction"][1])-1) < 1e-8):
                    matches.append((role, index))
    require(len(matches) == 2 and len(dict(matches)) == len(set(dict(matches).values())) == 2,
            "unverified target/control cylinders")
    return dict(matches)["target"]


def verify_single(seed, reply, reader, *, explicit=False):
    scope = "explicit" if explicit else "automatic"
    intent = "repair-explicit" if explicit else "repair-auto"
    proof = reply["loft_edit"]
    before, after = proof["before"], proof["after"]
    require(proof["solid_count"] == 1 and proof["target_body_index"] == 0
            and proof["cut_face_count"] == 4 and proof["needs_rebuild_before"] == 0
            and reply["diagnostics_before"]["healthy"] and reply["diagnostics"]["healthy"]
            and reply["needs_rebuild"] == 0 and proof["released"]
            and proof.get("sole_reference_phases", []) == ([] if reader else ["initial", "rebuilt", "released"])
            and proof["intent"] == ("check" if reader else intent)
            and proof["committed"] is not reader and proof["setter_attempted"] is not reader,
            "incomplete scope-only repair")
    for row, wanted in ((before, scope if reader else seed["starting_scope"]), (after, scope)):
        raw = row["accessed"]
        require(row["profiles"] == seed["profiles"] and row["guides"] == seed["guides"]
                and row["rollback_order"] == [0] and row["scope"] == wanted
                and row["target_verified"] is (wanted == scope)
                and classify(raw) == wanted,
                "unexpected accessed scope or sources")
    hits = proof["intersections_after_mm"]
    prior = seed["intersections"] if reader else proof["intersections_before_mm"]
    require(len(prior) == len(hits) == 2 and all(
        len(a) == len(b) == 3 and all(math.dist(p, q) <= 1e-6 for p, q in zip(a, b))
        for a, b in zip(prior, hits)) and math.isclose(proof["target_volume_before_mm3"],
            proof["target_volume_after_mm3"], rel_tol=1e-8), "changed scope-only geometry")
    if reader:
        require(seed["accessed"] == after["accessed"], "reopened active scope differs")
    else:
        seed.update(writer_intent=intent, accessed=after["accessed"], intersections=hits)


def verify_binding(result, opened, stamp, modified, closed=False):
    doc = result["document"]
    require(result["session_id"] == opened["session_id"]
            and all(doc[key] == opened["document"][key] for key in ("document_id", "path", "type", "title"))
            and doc["current"] is not closed and doc["active"] is not closed
            and doc["modified"] is modified and doc["update_stamp"] == stamp, "document binding changed")


def run(mode, endpoint, base, record):
    reader = mode in ("read", "read-explicit")
    explicit = mode in ("write-explicit", "read-explicit")
    base = Path(base)
    require(mode in ("write", "read", "write-explicit", "read-explicit", "reject-auto") and base.is_absolute(),
            "expected valid stage and absolute root")
    manifest = base/("edited.json" if reader else "seed.json")
    manifest_sha = digest(manifest)
    seed = json.loads(manifest.read_text(encoding="utf-8"))
    path = base/"edited.SLDPRT"
    source = path if reader else base/"seed.SLDPRT"
    require(not source.is_symlink() and not manifest.is_symlink() and digest(source) == seed["sha256"],
            "fixture SHA mismatch")
    plan = make_plan(seed, reader, explicit=explicit)
    require((plan["intent"] == "repair-auto") == (mode == "reject-auto"),
            "automatic scope writes are disabled, use reject-auto for the negative control")
    if explicit:
        record(experiment=mode, manifest_sha256=manifest_sha, input_sha256=seed["sha256"])
    if not reader:
        with source.open("rb") as src, path.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    require(digest(path) == seed["sha256"], "copy changed")
    session = "loft-"+uuid4().hex
    client = Client(endpoint=endpoint, session_id=session, timeout_seconds=180)
    doc, seen = client.document, set()

    def receive(reply):
        record(sdk=reply.raw)
        require(not reply.replayed and reply.request_id not in seen, "duplicate or replayed response")
        seen.add(reply.request_id)
        return reply.require_result()

    require(receive(doc.list())["count"] == 0, "expected empty host")
    opened = receive(doc.open(path=str(path), mode="resolved", read_only=reader))
    desc, actual = opened["document"], opened["open_mode"]
    require(actual["actual"] == "resolved" and not actual["view_only"] and actual["actual_read_only"] is reader
            and Path(desc["path"]) == path and desc["active"] and not desc["modified"], "unexpected open")
    ctx = dict(document_id=desc["document_id"], expected_update_stamp=desc["update_stamp"])
    if explicit:
        require(opened["session_id"] == session and desc["type"] == 1 and desc["current"]
                and opened["api_errors"] == opened["api_warnings"] == 0, "unexpected explicit open")
    acquired = receive(doc.lease.acquire(document_id=ctx["document_id"], ttl_seconds=300))
    if explicit:
        verify_binding(acquired, opened, desc["update_stamp"], False)
    lease = acquired["lease"]
    require(lease["document_id"] == ctx["document_id"], "foreign document lease")
    initial = receive(doc.diagnose(parametric=True, **ctx))
    if explicit:
        verify_binding(initial, opened, desc["update_stamp"], False)
    frame = initial["parametric"]
    cut, = [f for f in frame["features"] if f["kind"] == "BlendCut"]
    require(cut["name"] == seed["cut"] and frame["scope"] == "tree_end", "unexpected cut")
    plan.update(configuration=frame["configuration"], feature_name=cut["name"], feature_index=cut["index"])
    single = seed["mode"] == "repair-auto"
    if single:
        require(initial["diagnostics"]["healthy"] and not initial["diagnostics"]["truncated"]
                and initial["needs_rebuild"] == 0, "unhealthy input")
        inspected = receive(doc.inspect(detail="structure", **ctx))
        if explicit:
            verify_binding(inspected, opened, desc["update_stamp"], False)
            require(frame["update_stamp"] == desc["update_stamp"] and inspected["needs_rebuild"] == 0,
                    "unstable seed")
            if reader:
                require(frame["configuration"] == seed["configuration"] and cut["index"] == seed["cut_index"],
                        "saved configuration or feature changed")
            else:
                seed.update(configuration=frame["configuration"], cut_index=cut["index"])
        bodies = inspected["structure"]["bodies"]
        require(bodies["count"] == len(bodies["items"]) == 1 and bodies["items"][0]["type"]["code"] == 0,
                "expected only one native solid")
    else:
        snapshot = receive(client.entity.reference_snapshot(**ctx))
        require(snapshot["captured_update_stamp"] == ctx["expected_update_stamp"]
                and snapshot["observation"]["unchanged"], "unstable topology")
        plan.update(target_reference=snapshot["reference"], target_body_index=target_index(snapshot["bodies"]))
    ctx["lease_id"] = lease["lease_id"]
    record(request=dict(**plan, **ctx))
    if mode == "reject-auto":
        before = receive(doc.list())["documents"]
        response = doc.edit_loft(**ctx, **plan)
        record(sdk=response.raw)
        result = response.result
        require(not response.replayed and response.request_id not in seen and response.success is False
                and result["ok"] is False and result["error"]["type"] == "LoftAutoSelectUnverified"
                and result["attempted"] is False and result["may_have_changed"] is False
                and not result["completed"] and not result["cleanup_errors"]
                and result["loft_edit"]["intent"] == "repair-auto"
                and all(result["loft_edit"][k] is False
                        for k in ("setter_attempted", "commit_attempted", "committed")),
                "not a clean automatic-scope refusal")
        seen.add(response.request_id)
        require(receive(doc.list())["documents"] == before, "document state changed")
        closed = receive(doc.close(**ctx))
        require(closed["closed"] and not closed["discard"] and receive(doc.list())["count"] == 0
                and digest(path) == digest(source) == seed["sha256"] and digest(manifest) == manifest_sha,
                "close or file mismatch")
        record(complete=True, refused=True, sha256=seed["sha256"])
        return seed["sha256"]
    reply = receive(doc.edit_loft(**ctx, **plan))
    proof = reply["loft_edit"]
    if explicit:
        verify_binding(reply, opened, proof["stamp_after"], not reader)
    if single:
        verify_single(seed, reply, reader, explicit=explicit)
    expected_scope = "automatic" if single and not explicit else "explicit"
    require(proof["committed"] is not reader and proof["after"]["scope"] == expected_scope
            and proof["after"]["target_verified"] and proof["controls_verified"] and proof["released"]
            and reply["document"]["modified"] is not reader and digest(path) == seed["sha256"],
            "unexpected native mutation or scope")
    volume = proof["target_volume_after_mm3"]
    require(0 < volume < 750*math.pi, "missing cut")
    ctx["expected_update_stamp"] = proof["stamp_after"]
    if reader:
        require(math.isclose(volume, seed["volume"], rel_tol=1e-8), "reopened volume differs")
        expected = seed["sha256"]
    else:
        if not single and seed["mode"] != "repair":
            require(abs(volume - proof["target_volume_before_mm3"]) > 1e-5, "target volume did not change")
        saved = receive(doc.save(**ctx))
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not saved["document_after"]["modified"], "unexpected save")
        if explicit:
            verify_binding(saved, opened, proof["stamp_after"], True)
            require(all(saved["document_after"][k] == desc[k] for k in ("path", "title", "type")),
                    "save changed document")
        ctx["expected_update_stamp"] = saved["document_after"]["update_stamp"]
        expected = digest(path)
        require(expected != seed["sha256"], "no new saved file")
    closed = receive(doc.close(**ctx))
    if explicit:
        verify_binding(closed, opened, ctx["expected_update_stamp"], False, closed=True)
        require(not closed["discard"], "unexpected discard")
    require(closed["closed"] and receive(doc.list())["count"] == 0, "close failed")
    require(digest(path) == expected and digest(source) == seed["sha256"] and digest(manifest) == manifest_sha,
            "file or manifest changed")
    if not reader:
        with (base/"edited.json").open("x", encoding="utf-8") as out:
            json.dump(dict(seed, volume=volume, sha256=expected), out, ensure_ascii=False)
    record(complete=True, sha256=expected, volume_mm3=volume)
    return expected
