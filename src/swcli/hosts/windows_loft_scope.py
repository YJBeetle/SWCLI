"""Explicit, leased selection access for a single-body guided loft cut."""
from .native_trace import native_call
from .windows import _com_value as read, _dispatch
from .windows_entity_references import _reference_bytes, resolve_verified_reference
from .windows_equation_guides import _bind_ends, _circle
from .windows_feature_inspection import _same
from .windows_feature_selections import _null_dispatch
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


def _definition(app, doc, data, original, profiles, guide, proof, references):
    for key, member in (("explicit", "FeatureScope"), ("auto_select", "AutoSelect")):
        value = read(data, member)
        require(type(value) is bool, "unknown scope flag")
        proof[key] = value
    count = read(data, "GetFeatureScopeBodiesCount")
    require(type(count) is int, "unknown scope count")
    proof["body_count"] = count
    require(proof["explicit"] and not proof["auto_select"] and count == 1,
            "expected one explicitly scoped loft body")
    scoped, = objects(read(data, "FeatureScopeBodies"), "scope array", 1)
    live, = objects(doc.GetBodies2(0, False), "rollback solids", 1)
    proof["matches_rollback_body"] = same(app, scoped, live)
    proof["matches_tree_end_body"] = same(app, scoped, original)
    # Diagnostic only. A reference can follow the current rollback phase even
    # when the two live COM objects compare unequal. Keep the direct refusal.
    if proof["matches_rollback_body"] and not proof["matches_tree_end_body"]:
        try:
            references.append(_scope_reference(app, doc, scoped))
        except Exception:
            proof["scope_reference_status"] = "capture_failed"
    require(proof["matches_rollback_body"] and proof["matches_tree_end_body"], "loft scope body differs")
    for member, expected in (("GetProfileCount", 2), ("GetGuideCurvesCount", 1)):
        actual = read(data, member)
        require(type(actual) is int and actual == expected, "unexpected loft definition counts")
    actual = objects(read(data, "Profiles"), "profile array", 2)
    anchor, = objects(read(data, "GuideCurves"), "guide array", 1)
    require(same(app, anchor, guide), "loft guide identity differs")
    # Parent enumeration has no guaranteed ordering. Return native profile order.
    order = [[i for i, p in enumerate(profiles) if same(app, item, p)] for item in actual]
    require(sorted(order) == [[0], [1]], "ambiguous loft profile identity")
    proof["profiles"] = [read(profiles[row[0]], "Name") for row in order]
    proof["guide"] = read(guide, "Name")


def verify(app, doc, before, plan, guard, inspect, result):
    name, index = plan["feature_name"], plan["feature_index"]
    targets = [f for f in before["features"] if f["name"] == name]
    require(before["scope"] == "tree_end" and len(targets) == 1 and targets[0]["index"] == index
            and targets[0]["kind"] == "BlendCut" and not targets[0]["suppressed"], "wrong loft cut target")
    baseline = state(doc)
    stamp = before["update_stamp"]
    original, = objects(doc.GetBodies2(0, False), "initial solids", 1)
    cut = doc.FeatureByName(name)
    require(read(cut, "GetTypeName2") == "BlendCut" and read(cut, "Name") == name, "loft changed")
    raw = read(cut, "GetParents")
    require(isinstance(raw, (list, tuple)) and 3 <= len(raw) <= 1000, "unknown loft parents")
    parents = objects(raw, "parents", len(raw))
    profiles = [p for p in parents if read(p, "GetTypeName2") == "ProfileFeature"]
    guides = [p for p in parents if read(p, "GetTypeName2") == "3DProfileFeature"]
    require(len(profiles) == 2 and len(guides) == 1, "expected two sections and one guide")
    guide, = guides
    guide_name = read(guide, "Name")
    items = [f for f in before["features"] if f["name"] == guide_name]
    require(len(items) == 1 and len(items[0].get("equation_curves", [])) == 1
            and same(app, guide, doc.FeatureByName(items[0]["name"])), "unverified equation guide")
    circles = {_feature_id(p): _circle(inspect_sketch_windows(
        app=app, document=doc, sketch_feature=p, max_segments=1), {"name": name, "type": "BlendCut"})
        for p in profiles}
    _bind_ends(items[0]["equation_curves"][0]["endpoints_m"], circles)
    data = read(cut, "GetDefinition")
    require(data is not None and state(doc) == baseline, "loft preflight unavailable or changed")
    guard(stamp)
    proof = result["loft_scope"] = dict(feature_name=name, feature_index=index, stamp_before=stamp,
                                        released=False, identity_verified=False)
    references = []
    result.update(attempted=True, may_have_changed=True)
    try:
        require(native_call("loft-scope", "AccessSelections",
                            lambda: data.AccessSelections(doc, _null_dispatch())) is True,
                "loft access refused")
        result["completed"].append("AccessSelections")
        try:
            _definition(app, doc, data, original, profiles, guide, proof, references)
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
            proof["stamp_after"] = final
            guard(final)
            require((config, dirty) == (baseline[0], baseline[2]), "configuration or save flag changed")
        except Exception as exc:
            result["cleanup_errors"].append("state: " + str(exc))
        # Even when the definition was rejected, report health only after
        # independently proving restoration. Preserve the original exception.
        if proof["released"] and not result["cleanup_errors"]:
            try:
                require(final > stamp, "update stamp did not advance")
                restored, = objects(doc.GetBodies2(0, False), "restored solids", 1)
                require(same(app, original, restored) and same(app, cut, doc.FeatureByName(name)), "restored identity differs")
                if references:
                    try:
                        resolved = resolve_verified_reference(*references[0])
                        matched = same(app, resolved, restored)
                    except Exception:
                        proof["scope_reference_status"] = "resolution_failed"
                    else:
                        proof["scope_reference_status"] = "matches_tree_end" if matched else "different_tree_end"
                reply = inspect()
                frame = reply["parametric"]
                require(frame == dict(before, update_stamp=final), "parametric state changed during loft verification")
                guard(final)
                result.update({k: reply[k] for k in ("diagnostics", "needs_rebuild", "parametric")})
            except Exception as exc:
                result["cleanup_errors"].append("restoration: " + str(exc))
    require(not result["cleanup_errors"], "loft restoration not verified")
    proof["identity_verified"] = True
    result["ok"] = True
