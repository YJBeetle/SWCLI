"""Leased selection access for a guided loft cut scoped to exactly one solid."""
from ..loft_sections import MAX_SECTIONS, validate_scope_frame
from ..parametric_edits import loft_reference_digest, loft_target
from .native_trace import native_call
from .windows import _com_value as read, _dispatch
from .windows_entity_observation import _sequence
from .windows_entity_references import _reference_bytes, resolve_verified_reference
from .windows_equation_guides import _bind_ends, _circle
from .windows_feature_inspection import _same, _state
from .windows_feature_selections import _null_dispatch
from .windows_loft_sections import crossings
from .windows_multibody_references import compare_census, observe_census, scoped_path
from .windows_parametric import state
from .windows_sketch_inspection import _feature_id, inspect_sketch_windows


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def objects(raw, label, count):
    require(isinstance(raw, (tuple, list)) and len(raw) == count and all(x is not None for x in raw),
            "unexpected " + label)
    return [_dispatch(item) for item in raw]


def same(app, a, b):
    forward, reverse = _same(app, a, b), _same(app, b, a)
    require(forward == reverse, "asymmetric native identity")
    return forward


def _scope_reference(app, doc, scoped):
    from win32com.client.dynamic import DumbDispatch

    extension = DumbDispatch(read(doc, "Extension")._oleobj_)
    raw = native_call("loft-scope", "IModelDocExtension.GetPersistReference3",
                      lambda: extension.GetPersistReference3(scoped))
    token = _reference_bytes(raw)
    require(same(app, resolve_verified_reference(extension, token), scoped),
            "scope reference did not round-trip")
    return extension, token


def _tree_bodies(app, doc, snapshot, phase):
    if snapshot is None:
        return objects(doc.GetBodies2(0, False), phase + " solids", 1)
    # The snapshot stamp is checked once against the request. AccessSelections
    # advances it. After release, resolve the same topology at the new stamp.
    current, _, _ = _state(app, doc)
    require(scoped_path(doc, current) == snapshot["document_path"]
            and current["configuration"] == snapshot["configuration"],
            "loft target snapshot document or configuration differs")
    census = observe_census(app, doc)
    mapping = compare_census(app, read(doc, "Extension"), snapshot["bodies"], census, bidirectional=True)
    observed, _, _ = _state(app, doc)
    require(observed == current and scoped_path(doc, observed) == snapshot["document_path"],
            "document changed during loft topology comparison")
    return [census[row["body"]].body for row in mapping]


def _matches(app, obj, candidates):
    return [i for i, other in enumerate(candidates) if same(app, obj, other)]


def _body_order(app, originals, current):
    matches = [_matches(app, body, current) for body in originals]
    require(sorted(matches) == [[i] for i in range(len(current))], "solid identity differs or is ambiguous")
    return [row[0] for row in matches]


def _read_scope(data, proof, prefix=""):
    for key, member in (("explicit", "FeatureScope"), ("auto_select", "AutoSelect")):
        value = read(data, member)
        require(type(value) is bool, "unknown scope flag")
        proof[prefix + key] = value
    count = read(data, "GetFeatureScopeBodiesCount")
    require(type(count) is int, "unknown scope count")
    proof[prefix + "body_count"] = count


def _source_order(app, actual, candidates, label):
    # Parent enumeration is unordered. Each definition entry must match
    # exactly one parent in both directions, and no parent may be reused.
    order = [_matches(app, item, candidates) for item in actual]
    require(sorted(order) == [[i] for i in range(len(candidates))], "ambiguous loft " + label + " identity")
    return [row[0] for row in order]


def _verify_body(app, doc, data, originals, proof, references):
    require(proof["explicit"] and not proof["auto_select"] and proof["body_count"] == 1,
            "expected one explicitly scoped loft body")
    scoped, = objects(read(data, "FeatureScopeBodies"), "scope array", 1)
    live = objects(doc.GetBodies2(0, False), "rollback solids", len(originals))
    target = proof.get("target_body_index", 0)
    order = [0]
    if len(originals) > 1:
        require(not _sequence(doc.GetBodies2(1, False), "rollback sheets"), "unexpected rollback sheets")
        order = _body_order(app, originals, live)
    current_hits = _matches(app, scoped, live)
    original_hits = _matches(app, scoped, originals)
    proof["matches_rollback_body"] = current_hits == [order[target]]
    proof["matches_tree_end_body"] = original_hits == [target]
    if len(originals) > 1:
        require(len(original_hits) == len(current_hits) == 1,
                "loft scope body identity missing or ambiguous")
        require(order[original_hits[0]] == current_hits[0],
                "loft scope body identity inconsistent across rollback")
    # Diagnostic only. A reference can follow the current rollback phase even
    # when the two live COM objects compare unequal. Keep the direct refusal.
    if len(originals) == 1 and proof["matches_rollback_body"] and not proof["matches_tree_end_body"]:
        try:
            references.append(_scope_reference(app, doc, scoped))
        except Exception:
            proof["scope_reference_status"] = "capture_failed"
    require(proof["matches_rollback_body"] and proof["matches_tree_end_body"], "loft scope body differs")


def _sources(app, data, profiles, guides):
    for member, expected in (("GetProfileCount", len(profiles)), ("GetGuideCurvesCount", len(guides))):
        actual = read(data, member)
        require(type(actual) is int and actual == expected, "unexpected loft definition counts")
    actual = objects(read(data, "Profiles"), "profile array", len(profiles))
    anchors = objects(read(data, "GuideCurves"), "guide array", len(guides))
    guide_order = _source_order(app, anchors, guides, "guide")
    order = _source_order(app, actual, profiles, "profile")
    return order, guide_order


def _ordered_hits(rows, profiles):
    if profiles[0] == rows[-1]["profile"]:
        rows = rows[::-1]
    require([r["profile"] for r in rows] == profiles,
            "native loft profile order differs from guide intersections")
    return rows


def verify(app, doc, reply_before, plan, guard, inspect, result):
    before = reply_before["parametric"]
    name, index = plan["feature_name"], plan["feature_index"]
    targets = [f for f in before["features"] if f["name"] == name]
    require(before["scope"] == "tree_end" and len(targets) == 1 and targets[0]["index"] == index
            and targets[0]["kind"] == "BlendCut" and not targets[0]["suppressed"], "wrong loft cut target")
    baseline = state(doc)
    stamp = before["update_stamp"]
    require(type(stamp) is int and baseline[1] == stamp, "stale loft preflight")
    proof = result["loft_scope"] = dict(feature_name=name, feature_index=index, stamp_before=stamp,
                                        released=False, identity_verified=False)
    proof.update(diagnostics_before=reply_before["diagnostics"],
                 needs_rebuild_before=reply_before["needs_rebuild"])
    snapshot = loft_target(plan, stamp)
    originals = _tree_bodies(app, doc, snapshot, "initial")
    proof["solid_count"] = len(originals)
    if snapshot is not None:
        proof["target_body_index"] = plan["target_body_index"]
        proof["target_reference_sha256"] = loft_reference_digest(plan["target_reference"])
    cut = doc.FeatureByName(name)
    require(read(cut, "GetTypeName2") == "BlendCut" and read(cut, "Name") == name, "loft changed")
    # Keep a passive observation even for an unsupported section or guide.
    # Never reuse this definition for rollback or infer scope from its count.
    passive = read(cut, "GetDefinition")
    require(passive is not None, "loft definition unavailable")
    _read_scope(passive, proof, "passive_")
    raw = read(cut, "GetParents")
    require(isinstance(raw, (list, tuple)) and 3 <= len(raw) <= 1000, "unknown loft parents")
    parents = objects(raw, "parents", len(raw))
    profiles = [p for p in parents if read(p, "GetTypeName2") == "ProfileFeature"]
    guides = [p for p in parents if read(p, "GetTypeName2") == "3DProfileFeature"]
    require(2 <= len(profiles) <= MAX_SECTIONS and len(guides) in (1, 2),
            "expected two to eight sections and one or two guides")
    dual = len(guides) == 2
    guide_names = [read(g, "Name") for g in guides]
    if dual:
        require(len(set(guide_names)) == 2 and not same(app, *guides), "duplicate loft guide")
    ids = [_feature_id(p) for p in profiles]
    names = {key: read(p, "Name") for key, p in zip(ids, profiles)}
    require(len(names) == len(set(names.values())) == len(profiles) and set(guide_names).isdisjoint(names.values()),
            "ambiguous loft section names or IDs")
    circles = {key: _circle(inspect_sketch_windows(
        app=app, document=doc, sketch_feature=p, max_segments=1), {"name": name, "type": "BlendCut"})
        for key, p in zip(ids, profiles)}
    hits = []
    for guide, guide_name in zip(guides, guide_names):
        items = [f for f in before["features"] if f["name"] == guide_name]
        require(len(items) == 1 and len(items[0].get("equation_curves", [])) == 1
                and same(app, guide, doc.FeatureByName(guide_name)), "unverified equation guide")
        observed = items[0]["equation_curves"][0]
        if not dual and len(profiles) == 2:
            _bind_ends(observed["endpoints_m"], circles)
        else:
            hits.append(crossings(app, guide, observed, names, circles))
    if dual:
        # Reject coincident hits and inactive sources before changing the stamp.
        ordered = [r["profile"] for r in hits[0]]
        validate_scope_frame(dict(profiles=ordered, guides=[
            dict(name=g, intersections=_ordered_hits(rows, ordered)) for g, rows in zip(guide_names, hits)
        ]), before)
    data = read(cut, "GetDefinition")
    require(data is not None and state(doc) == baseline, "loft preflight unavailable or changed")
    guard(stamp)
    references = []
    empty_context = None
    result.update(attempted=True, may_have_changed=True)
    try:
        require(native_call("loft-scope", "AccessSelections",
                            lambda: data.AccessSelections(doc, _null_dispatch())) is True,
                "loft access refused")
        result["completed"].append("AccessSelections")
        try:
            during = state(doc)[1]
            require(type(during) is int and during >= stamp, "invalid loft access stamp")
            proof["stamp_during"] = during
            guard(during, idle=False)
            _read_scope(data, proof)
            # A zero count cannot prove scope membership. Check only the surrounding
            # objects, without fetching a scope array or attempting a repair.
            empty = (proof["explicit"] and not proof["auto_select"] and proof["body_count"] == 0
                     and proof["passive_explicit"] and not proof["passive_auto_select"]
                     and proof["passive_body_count"] in (-1, 0))
            if not empty:
                _verify_body(app, doc, data, originals, proof, references)
            sources = {} if empty else proof
            try:
                if empty:
                    live = objects(doc.GetBodies2(0, False), "rollback solids", len(originals))
                    if snapshot is not None:
                        require(not _sequence(doc.GetBodies2(1, False), "rollback sheets"), "unexpected rollback sheets")
                    sources["empty_scope_rollback_order"] = _body_order(app, originals, live)
                profile_order, order = _sources(app, data, profiles, guides)
                # Bind native order to the pre-access intersections. A temporary name swap
                # during rollback must not make a permuted profile array appear valid.
                require(all(read(p, "Name") == names[key] for p, key in zip(profiles, ids)), "loft profiles changed")
                sources["profiles"] = [names[ids[i]] for i in profile_order]
                require([read(g, "Name") for g in guides] == guide_names, "loft guides changed")
                if dual:
                    sources["guides"] = [dict(name=guide_names[i], intersections=_ordered_hits(hits[i], sources["profiles"]))
                                       for i in order]
                else:
                    sources["guide"] = guide_names[0]
                    if hits:
                        sources["guide_intersections"] = _ordered_hits(hits[0], sources["profiles"])
                if hits:
                    validate_scope_frame(sources, before)
                guard(during, idle=False)
            except Exception as exc:
                if not empty:
                    raise
                raise ValueError("expected one explicitly scoped loft body; context not verified: " + str(exc)) from exc
            if empty:
                empty_context = sources
                raise ValueError("expected one explicitly scoped loft body")
        finally:
            try:
                native_call("loft-scope", "ReleaseSelectionAccess", lambda: read(data, "ReleaseSelectionAccess"))
                proof["released"] = True
                result["completed"].append("ReleaseSelectionAccess")
            except Exception as exc:
                result["cleanup_errors"].append("release: " + str(exc))
    finally:
        try:
            config, final, dirty = state(doc)
            require(type(final) is int, "unreadable final stamp")
            proof["stamp_after"] = final
            guard(final)
            require((config, dirty) == (baseline[0], baseline[2]), "configuration or save flag changed")
        except Exception as exc:
            result["cleanup_errors"].append("state: " + str(exc))
        # Even when the definition was rejected, report health only after
        # independently proving restoration. Preserve the original exception.
        if proof["released"] and not result["cleanup_errors"]:
            try:
                require(final > stamp and final >= proof.get("stamp_during", stamp), "update stamp did not advance")
                restored = _tree_bodies(app, doc, snapshot, "restored")
                require(_body_order(app, originals, restored) == list(range(len(originals)))
                        and same(app, cut, doc.FeatureByName(name)), "restored identity differs")
                if references:
                    try:
                        resolved = resolve_verified_reference(*references[0])
                        matched = same(app, resolved, restored[0])
                    except Exception:
                        proof["scope_reference_status"] = "resolution_failed"
                    else:
                        proof["scope_reference_status"] = "matches_tree_end" if matched else "different_tree_end"
                reply = inspect()
                frame = reply["parametric"]
                require(frame == dict(before, update_stamp=final), "parametric state changed during loft verification")
                guard(final)
                require(state(doc) == (config, final, dirty), "configuration, update stamp or save flag changed")
                result.update({k: reply[k] for k in ("diagnostics", "needs_rebuild", "parametric")})
                if empty_context is not None:
                    proof.update(empty_context)
            except Exception as exc:
                result["cleanup_errors"].append("restoration: " + str(exc))
    require(not result["cleanup_errors"], "loft restoration not verified")
    proof["identity_verified"] = True
    result["ok"] = True
