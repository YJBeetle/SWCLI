"""Re-identify a registered sole distance, write it once, verify the entire free sketch."""
import math
from types import SimpleNamespace

from ..point_distance import FIXED_TOL, OP, TOL, plan, point, require, verify_motion, verify_radii
from .native_trace import native_call
from .windows import _com_value as read, _dispatch
from .windows_circle_positions import _length
from .windows_dimensions import _configuration, _CURRENT_CONFIGURATION, _integer, _same_dimension, _variant
from .windows_document_detailing import _native_windows
from .windows_entity_observation import _sequence
from .windows_feature_depth import _running_command
from .windows_link_selection import _both, empty
from .windows_linked_diameter import _health
from .windows_segment_edit import _live
from .windows_sketch_rebuild import force_verified_edit
from .windows_sketch_constraints import Profile, _graph, _resolve


def preflight(owner, roles, graph, mode, readonly, axis):
    require(not readonly and len(graph) == int(mode == "verify")
            and not _sequence(read(owner.feature, "GetChildren"), "sketch children"),
            "binding requires only one driving dimension and no child feature")
    require(all(index == 0 and role == "center" for index, (_, role) in roles), "circle centers required")
    keys = [role[0] for _, role in roles]
    plan(owner.rows, keys, axis, 0.)
    return keys


def _driver(owner, doc, config, relation, axis, expected, original=None):
    display = _dispatch(read(relation, "GetDisplayDimension"))
    facts, dimension = _length(owner.app, doc, owner.feature, display,
                               "center_x" if axis == 0 else "center_y", config, False)
    first = read(owner.feature, "GetFirstDisplayDimension")
    require(first is not None and owner.feature.GetNextDisplayDimension(first) is None
            and abs(facts["value"]-expected) <= TOL, f"unexpected driver count or distance: "
            f"expected_mm={expected!r} actual_mm={facts['value']!r} tolerance_mm={TOL}")
    targets = [first.GetDimension2(0)]
    if original is not None:
        targets.append(original)
    for other in targets:
        require(other is not None and _same_dimension(owner.app, dimension, other)
                and _same_dimension(owner.app, other, dimension), "distance identity changed")
    return dimension


def capture(owner, doc, config, stamp, roles, key, handles, values):
    axis = key[2]-11
    require(len(handles) == 1 and key in handles, "expected sole bound distance")
    dim = _driver(owner, doc, config, handles[key], axis, values["distance_mm"])
    refs = {}
    _live(owner.app, read(doc, "Extension"), owner.sketch, owner.rows, refs)
    return SimpleNamespace(axis=axis, roles=roles, key=key, config=config, stamp=stamp, feature=owner.feature,
                           dimension=dim, sketch=owner.sketch, snapshot=owner.fingerprint(), refs=refs,
                           old=values["distance_mm"], relation=values["relation"], consumed=False)


def _check(app, doc, binding, guard, stamp):
    guard()
    require(_native_windows() and read(app, "RevisionNumber") == "33.5.0"
            and read(app, "Visible") is False and _integer(app, "GetDocumentCount") == 1
            and _both(app, read(app, "ActiveDoc"), doc) and _integer(doc, "GetType") == 1
            and _integer(doc, "GetConfigurationCount") == 1 and _configuration(doc) == binding.config
            and read(doc, "IsOpenedReadOnly") is False and read(doc, "IsOpenedViewOnly") is False
            and read(read(doc, "SketchManager"), "ActiveSketch") is None
            and not _running_command(app)["ui_active"], "expected idle active isolated single-configuration part")
    empty(read(doc, "SelectionManager"))
    if stamp is not None:
        require(_integer(doc, "GetUpdateStamp") == stamp, "stale point distance")


def _observe(app, doc, binding, scope, expected, *, proof=None):
    owner = Profile(app, doc, binding.feature, scope, False)
    require(_both(app, owner.sketch, binding.sketch) and set(owner.rows) == set(binding.refs),
            "registered sketch or segment census changed")
    _live(app, read(doc, "Extension"), owner.sketch, owner.rows, binding.refs)
    if proof is not None:
        # Collect the complete pair before testing the new distance, clearance
        # or fixed geometry. Failed observations must not masquerade as a pass.
        targets = [owner.rows[k]["geometry"] for _, (k, _) in binding.roles]
        require(all(g.get("complete_circle") is True for g in targets), "changed circle type")
        proof.update(after_mm=[list(point(g["center_mm"])) for g in targets],
                     after_radii_mm=[g["radius_mm"] for g in targets])
    key, _, _ = _resolve([owner], binding.roles, dict(relation=binding.relation, distance_mm=expected))
    graph, handles = _graph([owner], doc, binding.config, False)
    keys = preflight(owner, binding.roles, graph, "verify", False, binding.axis)
    require(key == binding.key and key in graph, "wrong driving relation")
    dim = _driver(owner, doc, binding.config, handles[key], binding.axis, expected, binding.dimension)
    return owner, keys, dim, graph[key]


def verify_others(previous, current, keys):
    # Coordinate frame and element membership are identity checks. Never use
    # proximity to match, reorder or replace an entity.
    require(previous.frame == current.frame, f"sketch frame changed: {previous.frame!r} -> {current.frame!r}")
    require(previous.membership == current.membership and previous.rows.keys() == current.rows.keys(),
            "sketch topology changed")
    for k, old in previous.rows.items():
        new = current.rows[k]
        a, b = old["geometry"], new["geometry"]
        require(old["construction"] is new["construction"] is False and a.keys() == b.keys()
                and a["kind"] == b["kind"], f"construction or geometry type changed: segment={k}")
        if a["kind"] == "line":
            require(k not in keys, "target is no longer a circle")
            coords = ("start_mm", "end_mm")
            if "length_mm" in old or "length_mm" in new:
                delta = abs(old["length_mm"]-new["length_mm"])
                require(delta <= FIXED_TOL, f"non-target length changed: segment={k} "
                        f"before_mm={old['length_mm']!r} after_mm={new['length_mm']!r} "
                        f"delta_mm={delta!r} tolerance_mm={FIXED_TOL}")
        else:
            require(a["kind"] == "arc" and a["complete_circle"] is b["complete_circle"] is True,
                    f"circle type changed: segment={k}")
            if k in keys:
                continue
            delta = abs(a["radius_mm"]-b["radius_mm"])
            require(delta <= FIXED_TOL, f"non-target radius changed: segment={k} "
                    f"before_mm={a['radius_mm']!r} after_mm={b['radius_mm']!r} "
                    f"delta_mm={delta!r} tolerance_mm={FIXED_TOL}")
            coords = ("center_mm",)
        for label in coords:
            start, end = (tuple(g[label][axis] for axis in "xyz") for g in (a, b))
            delta = math.dist(start, end)
            require(delta <= FIXED_TOL, f"non-target {label} changed: segment={k} "
                    f"before_mm={start!r} after_mm={end!r} delta_mm={delta!r} tolerance_mm={FIXED_TOL}")
    verify_radii(*([owner.rows[k]["geometry"]["radius_mm"] for k in keys] for owner in (previous, current)))


def edit(app, doc, binding, scope, new, guard, result):
    proof = result["point_distance"]
    old, axis = binding.old, binding.axis
    _check(app, doc, binding, guard, binding.stamp)
    _health(doc, tree_end=True)
    owner, keys, dim, (name, _) = _observe(app, doc, binding, scope, old)
    require(owner.fingerprint() == binding.snapshot, "profile changed since driver registration")
    before, radii = plan(owner.rows, keys, axis, new-old)
    proof.update(before_mm=before, radii_mm=radii, axis="xy"[axis], driver_name=name)
    arg = _variant("empty", None)
    _check(app, doc, binding, guard, binding.stamp)
    proof.update(attempted=True, may_have_changed=True)
    code = native_call(OP, "SetSystemValue3.center-distance",
                       lambda: dim.SetSystemValue3(new/1000, _CURRENT_CONFIGURATION, arg))
    require(type(code) is int, "invalid setter status")
    result["native_status"] = code
    require(code == 0, "driver setter failed")
    _check(app, doc, binding, guard, None)
    result["rebuilt"] = native_call(OP, "EditRebuild3", lambda: read(doc, "EditRebuild3")) is True
    require(result["rebuilt"], "distance rebuild failed")

    def verify():
        stamp = _integer(doc, "GetUpdateStamp")
        _check(app, doc, binding, guard, stamp)
        require(stamp >= binding.stamp, "regressed update stamp")
        result["needs_rebuild"] = _integer(read(doc, "Extension"), "NeedsRebuild2")
        require(result["needs_rebuild"] == 0, "rebuild still required")
        _health(doc, tree_end=True)
        final, final_keys, _, (current_name, actual) = _observe(
            app, doc, binding, (*scope[:-1], stamp), new, proof=proof)
        require(name == current_name and final_keys == keys, "driver or center identity changed")
        after, after_radii = plan(final.rows, keys, axis, 0.)
        proof.update(after_mm=after, after_radii_mm=after_radii, actual_mm=actual)
        verify_others(owner, final, keys)
        verify_motion(before, after, axis, old, new)
        _check(app, doc, binding, guard, stamp)
        return stamp, after, actual

    stamp, after, actual = verify()
    if stamp == binding.stamp:
        def check_force_target():
            _check(app, doc, binding, guard, None)
            require(_both(app, read(binding.feature, "GetSpecificFeature2"), binding.sketch),
                    "changed dimension owner before or after forced rebuild")

        evidence = dict(rebuilt=result["rebuilt"], may_have_changed=proof["may_have_changed"], cleanup_errors=[])
        try:
            force_verified_edit(app, doc, stamp=stamp, operation=OP, result=evidence,
                                check=check_force_target)
        finally:
            if evidence.get("force_rebuild_attempted"):
                for field in ("after_mm", "after_radii_mm", "actual_mm"):
                    proof.pop(field, None)
            for key in ("ordinary_update_stamp", "force_rebuild_attempted", "force_rebuilt"):
                if key in evidence:
                    proof[key] = evidence[key]
        stamp, after, actual = verify()
        require(stamp > binding.stamp, f"distance verified but stamp {stamp} unchanged after ForceRebuild3")
    proof.update(after_mm=after, actual_mm=actual, verified_others=len(owner.rows)-2)
    return stamp
