"""One shared guide edit, with separate native bindings for each configuration."""
import math

from .. import loft_downstream, loft_edit, loft_through_cut
from ..topology_references import document_path
from . import windows_loft_edit as loft
from .windows import _com_value as read
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_feature_depth import _running_command
from .windows_loft_downstream import observe as observe_downstream
from .windows_loft_scope import require, same
from .windows_loft_selection import _private
from . import windows_loft_through_cut as through_cut_native
from .windows_multibody_references import capture_census
from .windows_parametric import state


def _all_hits(app, doc, frame, plan, registry, entry, edited):
    # A resize is ordered pure insertion or removal. The longer sequence
    # includes every new or detached sketch as well as the retained ones.
    if plan["intent"] == "replace-profiles":
        # Old and new profiles can be coplanar. Check each ordered set
        # independently, sharing the registry so all native identities bind.
        names = plan["guides"]
        sets = [plan["profiles"], plan["replacement"]]
    else:
        names = max(plan["guides"], plan["replacement"], key=len)
        sets = [plan["profiles"]]
    hits = [loft._bind(app, doc, frame, profiles, names, registry) for profiles in sets]
    if len(sets) == 2:
        loft_edit.verify_unchanged_sections(*sets, *hits)
    if not edited:
        loft._check_new_sources(plan, frame, registry, entry)
    return names, hits


def _initial(app, doc, frame, plan):
    """The existing explicit cut defines the target, never enumeration order."""
    cut, entry = loft._resolve(app, doc, frame, plan["feature_name"], "BlendCut")
    require(entry["index"] == plan["feature_index"], "stale cut index")
    rows = loft.observe_census(app, doc)
    require(len(rows) == 2, "two solids required in each configuration")
    count = read(cut, "GetFaceCount")
    require(type(count) is int and 1 <= count <= 10000, "missing cut faces")
    faces = loft.objects(read(cut, "GetFaces"), "cut faces", count)
    bodies = [row.body for row in rows]
    owners = [loft._matches(app, read(face, "GetBody"), bodies) for face in faces]
    require(all(matches == owners[0] and len(matches) == 1 for matches in owners),
            "cut must belong to a unique solid")
    target = owners[0][0]
    ordered = [rows[target], rows[1-target]]
    snapshot = dict(bodies=capture_census(app, read(doc, "Extension"), ordered))
    originals = [row.body for row in ordered]
    registry = {}
    _, hits = _all_hits(app, doc, frame, plan, registry, entry, False)
    masses = loft._inventory(app, doc, originals, 0, snapshot)
    # Capture while this configuration is active. A different configuration's
    # rebuild may invalidate even the feature wrappers retained by this one.
    extension = read(doc, "Extension")
    refs = {name: capture_verified_reference(app, extension, obj)
            for name, obj in [(plan["feature_name"], cut), *registry.items()]}
    return snapshot, originals, refs, hits, masses


def _rebind(app, doc, frame, plan, baseline, edited):
    snapshot, originals, refs, hits, masses = baseline
    extension = read(doc, "Extension")
    registry = {name: resolve_verified_reference(extension, ref) for name, ref in refs.items()}
    cut = registry.pop(plan["feature_name"])
    current, entry = loft._resolve(app, doc, frame, plan["feature_name"], "BlendCut")
    require(entry["index"] == plan["feature_index"], "cut index changed across configuration switch")
    require(same(app, cut, current), "cut reference changed across configuration switch")
    bodies = loft.bind_after_cut(app, doc, current, originals, 0, snapshot, "rebuilt", {})
    if not edited:
        census = loft.observe_census(app, doc)
        mapping = loft.compare_census(app, read(doc, "Extension"), snapshot["bodies"], census, bidirectional=True)
        require(all(same(app, census[m["body"]].body, body) for m, body in zip(mapping, bodies)),
                "preflight body topology changed")
    live = loft._inventory(app, doc, bodies, 0, snapshot)
    for a, b in zip(masses[int(edited):], live[int(edited):]):
        require(len(a) == len(b) and all(math.isclose(x, y, abs_tol=1e-12, rel_tol=1e-9)
                                         for x, y in zip(a, b)), "configuration control mass changed")
    names, actual = _all_hits(app, doc, frame, plan, registry, entry, edited)
    for before, after in zip(hits, actual):
        loft_edit.verify_retained(names, names, before, after)
    return snapshot, bodies


def edit_all(app, doc, prior, plan, guard, inspect, result):
    loft_edit.validate(plan, loft.loft_target(plan, prior["parametric"]["update_stamp"]))
    primary, peer = names = plan["all_configurations"]
    path = document_path(read(doc, "GetPathName"))
    proof = result["loft_edit"]
    start = prior["parametric"]["update_stamp"]
    active = primary
    trusted = start
    downstream = plan.get("expected_downstream_pattern")
    downstream_refs = {}
    through_cut = plan.get(loft_through_cut.CUT)
    through_cut_refs = {}
    if downstream is not None:
        proof["downstream_pattern_checks"] = []
    if through_cut is not None:
        proof[loft_through_cut.CHECKS] = []

    def bound(stamp, idle=True):
        nonlocal trusted
        guard(stamp, idle=idle, configuration=active)
        require(_private(app, doc) and document_path(read(doc, "GetPathName")) == path,
                "require sole saved part in an owned hidden host")
        count = read(doc, "GetConfigurationCount")
        actual = read(doc, "GetConfigurationNames")
        require(type(count) is int and count == 2 and isinstance(actual, (list, tuple))
                and len(actual) == 2 and set(actual) == set(names), "unexpected configuration set")
        if idle:
            require(read(read(doc, "Extension"), "HasDesignTable") is False
                    and _running_command(app)["ui_active"] is False, "design table or command active")
            for name in names:
                config = doc.GetConfigurationByName(name)
                require(read(config, "Name") == name and read(config, "GetParent") is None,
                        "named independent configuration required")
        trusted = stamp

    def checked(observed, dirty):
        frame = observed["parametric"]
        bound(frame["update_stamp"])
        require(frame["configuration"] == active and frame["scope"] == "tree_end"
                and not frame["equations"] and observed["diagnostics"]["healthy"]
                and observed["needs_rebuild"] == 0 and state(doc)[2] is dirty,
                "configuration must be healthy at tree end with expected save state and no equations")
        return frame

    def switch(destination, stamp, *, expected=None):
        nonlocal active, trusted
        bound(stamp)
        result.update(attempted=True, may_have_changed=True)
        proof["configuration_restored"] = False
        trusted = None
        active = None  # never issue a second switch after an uncertain transition
        require(loft.call("ShowConfiguration2", lambda: doc.ShowConfiguration2(destination)) is True,
                "configuration switch failed")
        active = destination
        bound(state(doc)[1] if expected is None else expected)
        proof["configuration_restored"] = active == primary

    def check_downstream(phase, observed, baseline, edited, bodies):
        frame = observed["parametric"]

        def cut_wall(current, target, *, verify):
            if through_cut is None:
                return None
            initial = state(doc)
            bound(current["update_stamp"])
            feature, wall, refs, feature_types, mouth = through_cut_native.bind(
                app, doc, current, target, through_cut, through_cut_refs.get(active))
            through_cut_refs[active] = refs
            if verify:
                row = through_cut_native.observe(app, current, feature, wall, target, through_cut, phase,
                                                 feature_types=feature_types, mouth=mouth)
            bound(current["update_stamp"])
            require(state(doc) == initial, "state changed during downstream Cut observation")
            if verify:
                proof[loft_through_cut.CHECKS].append(row)
            return wall

        target = bodies[0]
        if downstream is None:
            cut_wall(frame, target, verify=True)
            return observed
        excluded_wall = cut_wall(frame, target, verify=False)
        cut, _ = loft._resolve(app, doc, frame, plan["feature_name"], "BlendCut")
        after = None

        def refresh():
            nonlocal after
            after = inspect()
            end = checked(after, edited)
            _, current = _rebind(app, doc, end, plan, baseline, edited)
            live, _ = loft._resolve(app, doc, end, plan["feature_name"], "BlendCut")
            return end, current[0], live, cut_wall(end, current[0], verify=True)

        downstream_refs[active] = observe_downstream(
            app, doc, frame, cut, target, downstream, phase, refresh, bound, result, downstream_refs.get(active),
            excluded_wall=excluded_wall,
        )
        return after

    def verify(phase, baseline=None):
        nonlocal trusted
        row = dict(phase=phase, configuration=active, rebuilt=False)
        proof["configuration_checks"].append(row)
        edited = phase != "peer-before"
        if phase == "peer-after":
            bound(trusted)
            row["rebuilt"] = loft.call("ForceRebuild3", lambda: doc.ForceRebuild3(False)) is True
            require(row["rebuilt"], "peer rebuild failed")
            bound(state(doc)[1])
        bound(trusted)
        observed = inspect()
        frame = checked(observed, edited)
        if baseline is None:
            baseline = _initial(app, doc, frame, plan)
        pair = _rebind(app, doc, frame, plan, baseline, edited)
        check = dict(plan, configuration=active, intent="check")
        if edited:
            check["profiles"], check["guides"], _ = loft_edit.desired(plan)
        del check["replacement"], check["all_configurations"]
        check.pop("expected_downstream_pattern", None)
        check.pop(loft_through_cut.CUT, None)
        separate = dict(loft_edit={}, completed=[], cleanup_errors=[])
        try:
            loft._active(app, doc, observed, check, bound, inspect, separate, binding_pair=pair)
        finally:
            # A successful release on this host advances the rollback stamp
            # once. Never adopt an arbitrary observed stamp on a failed probe.
            detail = separate["loft_edit"]
            if detail.get("released") and not separate.get("ok"):
                during = detail["before"].get("stamp_during")
                if type(during) is int and trusted == during:
                    trusted = during + 1
            result["cleanup_errors"].extend(separate["cleanup_errors"])
            row["released"] = separate["loft_edit"].get("released", False)
        end = checked(separate, edited)
        _, bodies = _rebind(app, doc, end, plan, baseline, edited)
        after = check_downstream(phase, separate, baseline, edited, bodies)
        end = checked(after, edited)
        actual = separate["loft_edit"]["after"]
        row.update(guides=actual["guides"], profiles=actual["profiles"], target_verified=actual["target_verified"],
                   stamp_after=end["update_stamp"])
        if phase == "primary-restored":
            result.update({key: after[key] for key in ("parametric", "diagnostics", "needs_rebuild")})
            proof["stamp_after"] = end["update_stamp"]
        return baseline

    original = _initial(app, doc, checked(prior, False), plan)
    proof.update(configuration_checks=[], configuration_stamp_before=start)
    try:
        switch(peer, start)
        second = verify("peer-before")
        switch(primary, proof["configuration_checks"][-1]["stamp_after"], expected=start)
        current = inspect()
        pair = _rebind(app, doc, checked(current, False), plan, original, False)
        current = check_downstream("primary-before", current, original, False, pair[1])
        if downstream is not None:
            pair = _rebind(app, doc, checked(current, False), plan, original, False)
        loft._active(app, doc, current, plan, bound, inspect, result, binding_pair=pair)
        result["ok"] = False  # a local commit cannot prove propagation
        _rebind(app, doc, checked(result, True), plan, original, True)
        switch(peer, proof["stamp_after"])
        verify("peer-after", second)
        switch(primary, proof["configuration_checks"][-1]["stamp_after"], expected=proof["stamp_after"])
        verify("primary-restored", original)
        if downstream is not None:
            rows = proof["downstream_pattern_checks"]
            loft_downstream.check_rows(rows, primary, peer, start, proof["before"], proof["configuration_checks"])
            loft_downstream.check_reply(downstream, rows, result["parametric"])
        if through_cut is not None:
            rows = proof[loft_through_cut.CHECKS]
            loft_through_cut.check_rows(rows, primary, peer, proof["before"], proof["configuration_checks"])
            loft_through_cut.check_reply(through_cut, rows, result["parametric"])
        result["ok"] = True
    finally:
        if active == peer:
            try:
                require(trusted is not None and not result["cleanup_errors"], "uncertain configuration or selection access")
                switch(primary, trusted)
            except Exception as exc:
                result["cleanup_errors"].append("configuration restoration: " + str(exc))
